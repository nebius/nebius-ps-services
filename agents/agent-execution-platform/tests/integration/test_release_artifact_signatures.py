"""Fresh signed originals for source and ordinary installed artifact verification.

Fixture signing is independent cryptography over exact raw bytes. Product
authentication always uses the unchanged original chain and pinned Cosign.
Passive process/descriptor observations are not proof of child network absence;
that remains a separately observed qualification condition.
"""

from __future__ import annotations

import base64
import copy
import ctypes
import dataclasses
import errno
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from ai_support import _protected_key, release_artifacts, release_evidence, release_manifest
from ai_support import release_artifact_signatures as product

MIB = 1024 * 1024
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
INDEX = "application/vnd.oci.image.index.v1+json"
IMAGE_CONFIG = "application/vnd.oci.image.config.v1+json"
CHART_CONFIG = "application/vnd.cncf.helm.config.v1+json"
CHART_LAYER = "application/vnd.cncf.helm.chart.content.v1.tar+gzip"
TOOL_PINS = {
    ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
    ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def json_bytes(value):
    # Fixture values use ASCII keys, strings and integers only. This encoding is
    # independently specified and agrees with RFC8785 for this restricted corpus.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def b64(value):
    return base64.b64encode(value).decode("ascii")


class Signer:
    """Ephemeral private key stays in memory; neither repr nor files expose it."""

    def __init__(self, profile="p256"):
        assert profile in {"p256", "ed25519"}
        self.key = (
            ec.generate_private_key(ec.SECP256R1())
            if profile == "p256"
            else ed25519.Ed25519PrivateKey.generate()
        )
        public = self.key.public_key()
        self.pem = public.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.spki = digest(
            public.public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )

    def bundle(self, raw, *, hint=None):
        signature = (
            self.key.sign(raw, ec.ECDSA(hashes.SHA256()))
            if isinstance(self.key, ec.EllipticCurvePrivateKey)
            else self.key.sign(raw)
        )
        return json_bytes(
            {
                "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
                "verificationMaterial": {
                    "publicKey": {"hint": b64(bytes.fromhex(hint or self.spki))}
                },
                "messageSignature": {
                    "messageDigest": {
                        "algorithm": "SHA2_256",
                        "digest": b64(hashlib.sha256(raw).digest()),
                    },
                    "signature": b64(signature),
                },
            }
        )


def put(root, paths, content, media="application/octet-stream"):
    if type(content) is dict:
        content = json_bytes(content)
    identity = digest(content)
    path = root / identity
    if path.exists():
        assert path.read_bytes() == content
    else:
        with path.open("xb") as output:
            output.write(content)
        path.chmod(0o600)
    paths[identity] = identity
    return {"mediaType": media, "digest": "sha256:" + identity, "size": len(content)}


class Release:
    """Independent fixture assembly; construction and faults precede invocation."""

    def __init__(
        self,
        root,
        executable,
        *,
        kinds=("blob", "index", "chart"),
        profile="p256",
        origin="first_party",
    ):
        self.signer = Signer(profile)
        self.root = root
        self.arguments = {
            "artifact_root": root / "artifacts",
            "payload_paths": {},
            "evidence_root": root / "evidence",
            "evidence_paths": {},
            "public_key_pem": self.signer.pem,
            "cosign_executable": executable,
            "configuration_schema_bytes": b"{}",
            "trust_policy": {
                "trusted_keys": [
                    {"signer_identity": "fixture-release", "public_key_digest": self.signer.spki}
                ]
            },
        }
        root.mkdir(mode=0o700)
        self.arguments["artifact_root"].mkdir(mode=0o700)
        self.arguments["evidence_root"].mkdir(mode=0o700)
        self.raw_subjects = {}
        self.alternate_subjects = {}
        self.manifest = {
            "schema_version": 2,
            "release_id": "artifact-signature-fixture",
            "signer_identity": "fixture-release",
            "platforms": ["linux/amd64"],
            "selected_workload_ids": ["fixture"],
            "minimum_supported_data_version": 1,
            "maximum_supported_data_version": 1,
            "upgrade_edges": [],
            "compatibility_record": {
                "record_id": "unqualified-fixture-reference",
                "url": "https://evidence.example.invalid/compatibility",
                "digest": digest(b"opaque compatibility evidence"),
                "subject_digest": digest(b"fixture release subject"),
            },
            "artifacts": [],
        }
        self.manifest["sbom_digest"] = self.evidence_bytes(b"opaque release SBOM")
        for position, kind in enumerate(kinds):
            self.add_artifact(position, kind, origin)
        self.publish()

    def payload(self, content, media="application/octet-stream"):
        return put(self.arguments["artifact_root"], self.arguments["payload_paths"], content, media)

    def evidence_bytes(self, content):
        return put(self.arguments["evidence_root"], self.arguments["evidence_paths"], content)[
            "digest"
        ][7:]

    def reference(self, artifact, kind, content, *, issuer="release", suffix="original"):
        identity = self.evidence_bytes(content)
        return {
            "kind": kind,
            "issuer": issuer,
            "digest": identity,
            "subject_digest": artifact["digest"],
            "url": "https://evidence.example.invalid/" + identity + "/" + suffix,
        }

    def add_artifact(self, position, kind, origin):
        name = "fixture-" + str(position) + "-" + kind
        artifact_kind = (
            "image" if kind in {"index", "manifest"} else "chart" if kind == "chart" else "wheel"
        )
        archive = None
        if kind == "blob":
            subject = self.payload(b"exact wheel-like bytes; archive contents are not qualified")
        elif kind == "chart":
            archive = self.payload(
                b"exact chart archive bytes; rendering is not qualified", CHART_LAYER
            )
            config = self.payload({"name": name, "version": "1.0.0"}, CHART_CONFIG)
            subject = self.payload(
                {"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": [archive]},
                MANIFEST,
            )
        else:
            layer = self.payload(b"exact image layer bytes; extraction is not qualified")
            leaves = []
            for architecture in ("amd64", "arm64"):
                config = self.payload({"os": "linux", "architecture": architecture}, IMAGE_CONFIG)
                leaf = self.payload(
                    {
                        "schemaVersion": 2,
                        "mediaType": MANIFEST,
                        "config": config,
                        "layers": [layer],
                    },
                    MANIFEST,
                )
                leaves.append({**leaf, "platform": {"os": "linux", "architecture": architecture}})
            subject = (
                self.payload({"schemaVersion": 2, "mediaType": INDEX, "manifests": leaves}, INDEX)
                if kind == "index"
                else leaves[0]
            )
        row = {
            "artifact_id": artifact_kind + ":" + name,
            "catalog_id": artifact_kind + ":" + name,
            "kind": artifact_kind,
            "name": name,
            "version": "1.0.0",
            "origin": origin,
            "source_commit": "1" * 40,
            "transport": "https" if kind == "blob" else "oci",
            "repository": "https://artifacts.example.invalid/" + name
            if kind == "blob"
            else "artifacts.example.invalid/product/" + name,
            "digest_kind": "blob" if kind == "blob" else "oci_manifest",
            "digest": subject["digest"][7:],
            "platforms": ["linux/amd64"] if artifact_kind == "image" else [],
            "dependencies": [],
            "evidence": [],
        }
        if archive is not None:
            row["archive_digest"] = archive["digest"][7:]
        raw = (self.arguments["artifact_root"] / row["digest"]).read_bytes()
        self.raw_subjects[row["artifact_id"]] = raw
        if kind == "index":
            self.alternate_subjects[row["artifact_id"]] = (
                self.arguments["artifact_root"] / leaves[0]["digest"][7:]
            ).read_bytes()
        elif archive is not None:
            self.alternate_subjects[row["artifact_id"]] = (
                self.arguments["artifact_root"] / archive["digest"][7:]
            ).read_bytes()
        else:
            self.alternate_subjects[row["artifact_id"]] = digest(raw).encode()
        kinds = (
            ("signature", "sbom", "provenance", "license", "vulnerability", "qualification")
            if origin in {"first_party", "upstream_assembly"}
            else ("license", "qualification")
        )
        for evidence_kind in kinds:
            content = (
                self.signer.bundle(raw)
                if evidence_kind == "signature"
                else (name + ":opaque:" + evidence_kind).encode()
            )
            reference = self.reference(row, evidence_kind, content)
            row["evidence"].append(reference)
            if evidence_kind == "license":
                row["license_manifest_digest"] = reference["digest"]
        self.manifest["artifacts"].append(row)

    def signature(self, artifact=None):
        artifact = self.manifest["artifacts"][0] if artifact is None else artifact
        return next(
            row
            for row in artifact["evidence"]
            if row["kind"] == "signature" and row["issuer"] == "release"
        )

    def replace_signature(self, content, artifact=None):
        self.signature(artifact)["digest"] = self.evidence_bytes(content)

    def publish(self):
        artifacts = self.manifest["artifacts"]
        packaging = {
            "schema_version": 2,
            "platforms": ["linux/amd64"],
            "pin_authority": "ReleaseManifest",
            "artifacts": [
                {
                    "id": row["catalog_id"],
                    "kind": row["kind"],
                    "origin": row["origin"],
                    "name": row["name"],
                }
                for row in artifacts
            ],
            "workloads": [
                {
                    "id": "fixture",
                    "condition": "baseline",
                    "artifact_ids": [row["catalog_id"] for row in artifacts],
                }
            ],
        }
        deployment = {
            "schema_version": 1,
            "packaging_catalog": "packaging.json",
            "units": [{"id": "fixture", "workload_ids": ["fixture"]}],
            "excluded_workload_ids": [],
            "required_artifact_dependencies": [],
        }
        self.arguments["packaging_catalog_bytes"] = json_bytes(packaging)
        self.arguments["deployment_catalog_bytes"] = json_bytes(deployment)
        for name in ("packaging_catalog", "deployment_catalog", "configuration_schema"):
            self.manifest[name + "_digest"] = digest(self.arguments[name + "_bytes"])
        raw = json_bytes(self.manifest)
        bundle = self.signer.bundle(raw)
        self.arguments.update(
            raw_manifest=raw,
            bundle_bytes=bundle,
            detached_signature={
                "manifest_digest": digest(raw),
                "bundle_digest": digest(bundle),
                "signer_identity": "fixture-release",
                "bundle_url": "https://evidence.example.invalid/final-manifest",
            },
        )


@pytest.fixture(scope="module")
def executable():
    value = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not value:
        pytest.skip("Explicit pinned AEP_COSIGN_EXECUTABLE required")
    path = Path(value).resolve(strict=True)
    assert digest(path.read_bytes()) == TOOL_PINS.get((platform.system(), platform.machine()))
    return path


@pytest.fixture(autouse=True)
def package_origins(record_property):
    expected = os.environ.get("AEP_EXPECTED_PACKAGE_ROOT")
    for name, module in (
        ("composition", product),
        ("crypto", _protected_key),
        ("evidence", release_evidence),
        ("artifacts", release_artifacts),
        ("manifest", release_manifest),
    ):
        origin = Path(module.__file__).resolve(strict=True)
        record_property("artifact_signature_" + name + "_origin", str(origin))
        if expected:
            assert origin.is_relative_to(Path(expected).resolve(strict=True))


def filesystem_snapshot(arguments):
    snapshot = {}
    for field in ("artifact_root", "evidence_root"):
        root = arguments[field]
        files = {}
        for path in sorted(root.iterdir()):
            info = path.stat(follow_symlinks=False)
            files[path.name] = (
                info.st_dev,
                info.st_ino,
                info.st_mode,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
                info.st_nlink,
                digest(path.read_bytes()),
            )
        snapshot[field] = files
    return snapshot


def input_snapshot(arguments):
    return copy.deepcopy(arguments), filesystem_snapshot(arguments)


@contextmanager
def original_calls(monkeypatch, *, after=None):
    original = product.verify_release_evidence
    observed = {"calls": 0, "completed": 0}

    def invoke(**arguments):
        observed["calls"] += 1
        result = original(**arguments)
        observed["completed"] += 1
        if after is not None:
            after(arguments)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(product, "verify_release_evidence", invoke)
        yield observed


def cleanup_root_errors(roots, retained_root=None):
    """Inspect complete captured roots; only exact pending custody may remain."""
    unique = tuple(dict.fromkeys(roots))
    errors = []
    for root in unique:
        if root == retained_root:
            if not root.is_dir() or root.is_symlink():
                errors.append("pending-root-missing-or-replaced")
        elif os.path.lexists(root):
            errors.append("completed-root-retained")
    if retained_root is not None and retained_root not in unique:
        errors.append("pending-root-unobserved")
    return tuple(errors)


def report_cleanup_errors(pending, errors):
    """A failing custody exception stays primary, with explicit oracle findings."""
    if errors:
        message = "C111 cleanup observation: " + ", ".join(errors)
        if pending is None:
            raise AssertionError(message)
        pending.add_note(message)


class DarwinProcessInfo(ctypes.Structure):
    """Apple SDK proc_bsdinfo, including the process birth timestamp."""

    _fields_ = (
        [
            (name, ctypes.c_uint32)
            for name in (
                "flags",
                "status",
                "xstatus",
                "pid",
                "ppid",
                "uid",
                "gid",
                "ruid",
                "rgid",
                "svuid",
                "svgid",
                "reserved",
            )
        ]
        + [("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32)]
        + [(name, ctypes.c_uint32) for name in ("nfiles", "pgid", "jobc", "tdev", "tpgid")]
        + [
            ("nice", ctypes.c_int32),
            ("start_sec", ctypes.c_uint64),
            ("start_usec", ctypes.c_uint64),
        ]
    )


def process_observation(pid):
    """Read a generation and state without signaling or consuming child status."""
    if platform.system() == "Darwin":
        native = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        native.proc_pidinfo.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        native.proc_pidinfo.restype = ctypes.c_int
        info = DarwinProcessInfo()
        ctypes.set_errno(0)
        count = native.proc_pidinfo(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info))
        if count == 0:
            error = ctypes.get_errno()
            if error == errno.ESRCH:
                # Darwin may omit an unreaped zombie from PROC_PIDTBSDINFO.
                # Zero signal changes no process state. An extant PID with no
                # readable birth stays unresolved, never confirmed absent.
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return None
                return (pid, None, None), None
            raise OSError(error or errno.EIO, "Cannot observe process generation")
        if count != ctypes.sizeof(info) or info.pid != pid:
            raise RuntimeError("Ambiguous process generation")
        return (pid, info.start_sec, info.start_usec), info.status == 5
    if platform.system() == "Linux":
        try:
            raw = Path(f"/proc/{pid}/stat").read_text()
        except FileNotFoundError:
            return None
        fields = raw[raw.rindex(")") + 2 :].split()
        if int(raw.split("(", 1)[0]) != pid or len(fields) < 20:
            raise RuntimeError("Ambiguous process generation")
        return (pid, int(fields[19])), fields[0] == "Z"
    raise RuntimeError("Process generation observation is unsupported")


def completed_process_errors(process, birth, lookup=process_observation):
    """Inspect the captured generation; never reap or supply product cleanup."""
    if process.returncode is None:
        return ("child-not-joined",)
    if birth is None:
        return ("child-identity-unobserved",)
    if any(part is None for part in birth):
        return ("child-identity-unobserved",)
    if birth[0] != process.pid:
        return ("child-identity-mismatch",)
    current = lookup(process.pid)
    if current is not None:
        if current[0][0] != process.pid:
            return ("child-identity-mismatch",)
        if any(part is None for part in current[0]):
            return ("child-generation-unresolved",)
        if current[0] == birth:
            return ("child-generation-retained",)
    return ()


@contextmanager
def execution_observation(monkeypatch):
    """Read process/cwd and descriptors without replacing authentication outcomes."""
    native = _protected_key.subprocess
    original_init = release_artifacts._Payloads.__init__
    original_snapshot = _protected_key._snapshot_tool
    observations = []
    descriptors = []
    snapshots = []
    snapshot_roots = []
    pending_cleanup = None

    def group_absent(pid):
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def snapshot_tool(*args, **kwargs):
        snapshot_roots.append(Path(args[1] if len(args) > 1 else kwargs["destination"]).parent)
        result = original_snapshot(*args, **kwargs)
        snapshots.append(result)
        return result

    def popen(argv, **kwargs):
        cwd = Path(kwargs["cwd"])
        added = argv[-1].startswith("sha256:")
        # Capture only: assertions run after product cleanup, so observation
        # never supplies cleanup or prevents a criterion-relevant native launch.
        prior_groups_absent = all(group_absent(row["process"].pid) for row in observations)
        digest_file_absent = not (cwd / argv[-1]).exists() if added else None
        command = tuple(argv)
        options = dict(kwargs)
        options["env"] = dict(kwargs["env"])
        process = native.Popen(argv, **kwargs)
        observation = {
            "birth": None,
            "identity_error": None,
        }
        observations.append(observation)
        observation.update(
            {
                "process": process,
                "cwd": cwd,
                "tool": Path(argv[0]),
                "subject": argv[-1],
                "added": added,
                "command": command,
                "options": options,
                "prior_groups_absent": prior_groups_absent,
                "digest_file_absent": digest_file_absent,
                "snapshot_count": len(snapshots),
            }
        )
        # Custody is recorded first. A measurement failure is deferred until
        # after the product has received and cleaned its actual Popen handle.
        try:
            observed = process_observation(process.pid)
            observation["birth"] = None if observed is None else observed[0]
        except Exception as error:
            observation["identity_error"] = type(error).__name__
        return process

    class ProcessModule:
        Popen = staticmethod(popen)

        def __getattr__(self, name):
            return getattr(native, name)

    def payload_init(self, *args, **kwargs):
        try:
            original_init(self, *args, **kwargs)
        finally:
            if hasattr(self, "root"):
                descriptors.append(self.root)

    def check_completed():
        for descriptor in descriptors:
            try:
                os.fstat(descriptor)
            except OSError as error:
                assert error.errno == errno.EBADF
            else:
                raise AssertionError("Product retained a payload descriptor")
        for observation in observations:
            process = observation["process"]
            if pending_cleanup is not None and process is pending_cleanup.process:
                continue
            assert observation["identity_error"] is None
            assert not completed_process_errors(process, observation["birth"])
            assert group_absent(process.pid)
            assert observation["prior_groups_absent"]
            if pending_cleanup is None or observation["tool"].parent != pending_cleanup.directory:
                assert not observation["cwd"].exists()
            options = observation["options"]
            command = observation["command"]
            assert options["start_new_session"] is True
            assert options["stdin"] == options["stdout"] == options["stderr"] == native.DEVNULL
            assert set(options["env"]) == {"HOME", "TMPDIR", "PATH"}
            assert options["env"]["PATH"] == "/usr/bin:/bin"
            assert len(command) == 8
            assert command[1:3] == ("verify-blob", "--key")
            assert command[4] == "--bundle"
            assert command[6] == "--insecure-ignore-tlog=true"
            assert Path(command[3]).is_absolute()
            assert Path(command[3]).is_relative_to(observation["tool"].parent)
            assert Path(command[5]) == observation["cwd"] / "bundle.json"
            for name in ("HOME", "TMPDIR"):
                assert Path(options["env"][name]).is_relative_to(observation["tool"].parent)
            if observation["added"]:
                assert observation["digest_file_absent"]
                assert len(command[-1]) == 71
                assert all(character in "0123456789abcdef" for character in command[-1][7:])

    with monkeypatch.context() as patch:
        patch.setattr(_protected_key, "subprocess", ProcessModule())
        patch.setattr(_protected_key, "_snapshot_tool", snapshot_tool)
        patch.setattr(release_artifacts._Payloads, "__init__", payload_init)
        try:
            yield observations
        except _protected_key._CleanupPending as error:
            pending_cleanup = error
            raise
        finally:
            errors = ()
            try:
                retained = None if pending_cleanup is None else pending_cleanup.directory
                errors = cleanup_root_errors(snapshot_roots, retained)
                if pending_cleanup is not None:
                    owned = [
                        row for row in observations if row["process"] is pending_cleanup.process
                    ]
                    if len(owned) != 1:
                        errors += ("pending-process-unobserved",)
                    elif owned[0]["tool"].parent != retained:
                        errors += ("pending-process-root-mismatch",)
                check_completed()
            except Exception as error:
                if pending_cleanup is None:
                    raise
                errors += ("completed-observation-" + type(error).__name__,)
            report_cleanup_errors(pending_cleanup, errors)


def verify(release, *, cancel_event=None, cancellation_expected=None):
    event = threading.Event() if cancel_event is None else cancel_event
    expected = event.is_set() if cancellation_expected is None else cancellation_expected
    before = input_snapshot(release.arguments)
    try:
        return product.verify_release_artifact_signatures(**release.arguments, cancel_event=event)
    finally:
        assert input_snapshot(release.arguments) == before
        assert event.is_set() is expected


def assert_result(result, release):
    arguments = release.arguments
    expected = []
    required = []
    upstream = 0
    total = 0
    for artifact in release.manifest["artifacts"]:
        if artifact["origin"] in {"first_party", "upstream_assembly"}:
            required.append(artifact["artifact_id"])
        for index, evidence in enumerate(artifact["evidence"]):
            if evidence["kind"] == "signature" and evidence["issuer"] == "release":
                expected.append(
                    (artifact["artifact_id"], index, artifact["digest"], evidence["digest"])
                )
                total += (
                    (arguments["evidence_root"] / arguments["evidence_paths"][evidence["digest"]])
                    .stat()
                    .st_size
                )
            elif evidence["issuer"] == "upstream" and evidence["kind"] in {
                "signature",
                "upstream_signature",
            }:
                upstream += 1
    assert [
        (row.artifact_id, row.evidence_index, row.subject_sha256, row.bundle_sha256)
        for row in result.signatures
    ] == expected
    assert result.required_artifact_ids == tuple(required)
    assert result.selected_reference_count == len(expected)
    assert result.selected_bundle_bytes == total
    assert result.unverified_upstream_signature_reference_count == upstream
    assert result.manifest_sha256 == digest(arguments["raw_manifest"])
    assert result.manifest_bundle_sha256 == digest(arguments["bundle_bytes"])
    assert result.detached_signature_sha256 == digest(json_bytes(arguments["detached_signature"]))
    assert result.trust_policy_sha256 == digest(json_bytes(arguments["trust_policy"]))
    assert result.public_key_spki_sha256 == release.signer.spki
    assert result.signer_identity == "fixture-release"
    assert result.release_id == release.manifest["release_id"]
    for name in ("packaging_catalog", "deployment_catalog", "configuration_schema"):
        assert getattr(result, name + "_sha256") == digest(arguments[name + "_bytes"])
    assert result.verifier_version == "v3.1.6"
    assert result.manifest_verifier_sha256 == TOOL_PINS[(platform.system(), platform.machine())]
    assert result.artifact_verifier_sha256 == (
        result.manifest_verifier_sha256 if expected else None
    )
    assert result.scope == "local-release-artifact-signatures"
    assert (
        result.evidence_authenticity_verified
        is result.qualification_verified
        is result.qualified_for_runtime
        is False
    )
    for field in (
        "scope",
        "evidence_authenticity_verified",
        "qualification_verified",
        "qualified_for_runtime",
    ):
        with pytest.raises(ValueError):
            dataclasses.replace(result, **{field: "forged"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.selected_reference_count = 0
    if result.signatures:
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.signatures[0].artifact_id = "forged"


@pytest.mark.parametrize(
    "field", ["trust_policy", "detached_signature", "payload_paths", "evidence_paths"]
)
def test_fixture_snapshot_detects_nested_input_mutations(tmp_path, executable, field):
    """Oracle negative control only; this does not execute or qualify the product."""
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    before = input_snapshot(release.arguments)
    assert input_snapshot(release.arguments) == before
    if field == "trust_policy":
        release.arguments[field]["trusted_keys"][0]["signer_identity"] = "changed"
    elif field == "detached_signature":
        release.arguments[field]["signer_identity"] = "changed"
    else:
        release.arguments[field]["0" * 64] = "unused"
    assert input_snapshot(release.arguments) != before
    assert filesystem_snapshot(release.arguments) == before[1]


@pytest.mark.parametrize("case", ["retained-parent", "prelaunch"])
def test_fixture_root_oracle_rejects_incomplete_cleanup(tmp_path, case):
    """Predicate negative controls; no product, snapshot or process is executed."""
    root = tmp_path / "owned-root"
    root.mkdir(mode=0o700)
    (root / "partial-tool").write_bytes(b"fixture-only marker")
    if case == "retained-parent":
        child = root / "0000"
        child.mkdir(mode=0o700)
        child.rmdir()
        assert not child.exists()
    errors = cleanup_root_errors([root])
    assert errors == ("completed-root-retained",)
    with pytest.raises(AssertionError, match="completed-root-retained"):
        report_cleanup_errors(None, errors)
    assert root.exists()
    shutil.rmtree(root)
    assert cleanup_root_errors([root]) == ()


def control_child_waitable(pid):
    """Fixture-only WNOWAIT synchronization; the passive oracle never calls this."""
    if platform.system() == "Linux":
        info = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        return info is not None and info.si_pid == pid
    if platform.system() != "Darwin":
        raise RuntimeError("Fixture exit synchronization is unsupported")

    class SignalInfo(ctypes.Structure):
        # Current Apple SDK siginfo_t; sigval is pointer-sized and aligned.
        _fields_ = [
            ("signo", ctypes.c_int),
            ("error", ctypes.c_int),
            ("code", ctypes.c_int),
            ("pid", ctypes.c_int),
            ("uid", ctypes.c_uint),
            ("status", ctypes.c_int),
            ("address", ctypes.c_void_p),
            ("value", ctypes.c_void_p),
            ("band", ctypes.c_long),
            ("pad", ctypes.c_ulong * 7),
        ]

    native = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    native.waitid.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_void_p, ctypes.c_int]
    native.waitid.restype = ctypes.c_int
    info = SignalInfo()
    # Apple sys/wait.h: P_PID=1, WEXITED=4, WNOHANG=1, WNOWAIT=32.
    if native.waitid(1, pid, ctypes.byref(info), 4 | 1 | 32) != 0:
        raise OSError(ctypes.get_errno(), "Cannot observe fixture exit")
    return info.pid == pid


def test_fixture_completed_observation_does_not_reap_exited_child():
    # This child belongs to this negative control, never to the product trial.
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", "import sys; sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        observed = process_observation(process.pid)
        assert observed is not None and all(part is not None for part in observed[0])
        birth = observed[0]
        process.stdin.write(b"x")
        process.stdin.close()
        deadline = time.monotonic() + 5
        while not control_child_waitable(process.pid):
            assert time.monotonic() < deadline, "Fixture exit was not waitable before its deadline"
            time.sleep(0.001)
        observed = process_observation(process.pid)
        assert observed is not None
        # A bookkeeping double supplies a misleading cached code. The actual
        # child remains unreaped; the oracle must reject without consuming it.
        cached = SimpleNamespace(pid=process.pid, returncode=0)
        expected = "child-generation-retained" if observed[1] else "child-generation-unresolved"
        assert completed_process_errors(cached, birth) == (expected,)
        assert process_observation(process.pid) == observed
        joined, status = os.waitpid(process.pid, os.WNOHANG)
        assert joined == process.pid and os.waitstatus_to_exitcode(status) == 0
        process.returncode = os.waitstatus_to_exitcode(status)
        assert process_observation(process.pid) is None
    finally:
        # Actual owner cleanup is outside the passive oracle.
        process.stdin.close()
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            process.wait(timeout=5)


@pytest.mark.parametrize(
    "birth,current,expected",
    [
        (None, None, "child-identity-unobserved"),
        ((12, 1), None, "child-identity-mismatch"),
        ((11, 1), ((12, 1), False), "child-identity-mismatch"),
        ((11, 1), ((11, 1), False), "child-generation-retained"),
        ((11, 1), ((11, 1), True), "child-generation-retained"),
        ((11, 1), ((11, 2), False), None),
        ((11, 1), None, None),
        ((11, None), None, "child-identity-unobserved"),
        ((11, 1), ((11, None), None), "child-generation-unresolved"),
    ],
)
def test_fixture_completed_observation_binds_exact_identity(birth, current, expected):
    process = SimpleNamespace(pid=11, returncode=0)
    errors = completed_process_errors(process, birth, lookup=lambda pid: current)
    assert errors == (() if expected is None else (expected,))


def test_fixture_completed_observation_requires_owner_join():
    process = SimpleNamespace(pid=11, returncode=None)
    assert completed_process_errors(process, (11, 1)) == ("child-not-joined",)


def test_fixture_completed_observation_preserves_measurement_errors():
    def denied(pid):
        raise PermissionError("synthetic measurement denial")

    with pytest.raises(PermissionError, match="synthetic measurement denial"):
        completed_process_errors(SimpleNamespace(pid=11, returncode=0), (11, 1), denied)


def test_fixture_pending_oracle_preserves_custody_and_reports_unrelated_leaks(tmp_path):
    """Accepted simulated custody must inspect findings; it is never product proof."""
    retained = tmp_path / "retained"
    retained.mkdir(mode=0o700)
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir(mode=0o700)
    process = object()
    pending = RuntimeError("fixture-only pending custody")
    pending.process = process
    pending.directory = retained
    errors = cleanup_root_errors([retained, unrelated], retained)
    assert errors == ("completed-root-retained",)
    with pytest.raises(RuntimeError) as caught:
        try:
            raise pending
        finally:
            report_cleanup_errors(pending, errors)
    assert caught.value is pending
    assert pending.process is process and pending.directory is retained
    assert pending.__notes__ == ["C111 cleanup observation: completed-root-retained"]
    assert retained.is_dir() and unrelated.is_dir()
    shutil.rmtree(unrelated)
    assert cleanup_root_errors([retained, unrelated], retained) == ()
    assert cleanup_root_errors([unrelated], retained) == ("pending-root-unobserved",)


@pytest.mark.parametrize("kind", ["blob", "manifest", "index", "chart"])
def test_exact_raw_subject_authenticates_with_real_pinned_tool(
    tmp_path, executable, monkeypatch, kind
):
    release = Release(tmp_path / "release", executable, kinds=(kind,))
    with original_calls(monkeypatch) as chain, execution_observation(monkeypatch) as processes:
        result = verify(release)
    assert chain == {"calls": 1, "completed": 1}
    assert [row["added"] for row in processes] == [False, True]
    assert processes[1]["subject"] == "sha256:" + release.manifest["artifacts"][0]["digest"]
    assert_result(result, release)


def test_mixed_subjects_share_one_tool_snapshot_and_preserve_order(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable)
    with original_calls(monkeypatch) as chain, execution_observation(monkeypatch) as processes:
        result = verify(release)
    assert chain == {"calls": 1, "completed": 1}
    added = [row for row in processes if row["added"]]
    assert len(added) == 3 and len({row["tool"] for row in added}) == 1
    assert len({row["cwd"] for row in added}) == 3
    assert processes[0]["snapshot_count"] == 1
    assert {row["snapshot_count"] for row in added} == {2}
    assert_result(result, release)


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("signature", "artifact_signature_invalid"),
        ("key", "artifact_signature_invalid"),
        ("hint", "artifact_signature_bundle"),
        ("subject", "artifact_signature_bundle"),
        ("shape", "artifact_signature_bundle"),
    ],
)
def test_signed_manifest_does_not_authenticate_invalid_artifact_bundle(
    tmp_path, executable, monkeypatch, mutation, reason
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    row = release.manifest["artifacts"][0]
    raw = release.raw_subjects[row["artifact_id"]]
    value = json.loads(release.signer.bundle(raw))
    if mutation == "signature":
        signature = bytearray(base64.b64decode(value["messageSignature"]["signature"]))
        signature[-1] ^= 1
        value["messageSignature"]["signature"] = b64(signature)
    elif mutation == "key":
        value = json.loads(Signer().bundle(raw, hint=release.signer.spki))
    elif mutation == "hint":
        value["verificationMaterial"]["publicKey"]["hint"] = b64(bytes.fromhex("0" * 64))
    elif mutation == "subject":
        value = json.loads(release.signer.bundle(b"different exact subject"))
    else:
        value["verificationMaterial"]["tlogEntries"] = []
    release.replace_signature(json_bytes(value))
    release.publish()
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch),
        pytest.raises(ValueError, match="^" + reason + "$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1}


@pytest.mark.parametrize("kind", ["blob", "index", "chart"])
def test_digest_text_oci_child_and_chart_archive_are_not_the_subject(
    tmp_path, executable, monkeypatch, kind
):
    release = Release(tmp_path / "release", executable, kinds=(kind,))
    artifact = release.manifest["artifacts"][0]
    release.replace_signature(
        release.signer.bundle(release.alternate_subjects[artifact["artifact_id"]])
    )
    release.publish()
    with (
        original_calls(monkeypatch) as chain,
        pytest.raises(ValueError, match="^artifact_signature_bundle$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1}


def test_invalid_additional_signature_cannot_hide_behind_valid_coverage(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    row = release.manifest["artifacts"][0]
    wrong = Signer().bundle(release.raw_subjects[row["artifact_id"]], hint=release.signer.spki)
    row["evidence"].append(release.reference(row, "signature", wrong, suffix="additional"))
    release.publish()
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch),
        pytest.raises(ValueError, match="^artifact_signature_invalid$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1}


def test_mirrored_local_paths_preserve_exact_signature_observations(tmp_path, executable):
    release = Release(tmp_path / "release", executable)
    first = verify(release)
    for root_key, paths_key in (
        ("artifact_root", "payload_paths"),
        ("evidence_root", "evidence_paths"),
    ):
        source = release.arguments[root_key]
        target = tmp_path / ("mirror-" + root_key)
        shutil.copytree(source, target)
        paths = {}
        for identity, name in release.arguments[paths_key].items():
            (target / name).rename(target / ("mirror-" + name))
            paths[identity] = "mirror-" + name
        release.arguments[root_key] = target
        release.arguments[paths_key] = paths
    assert verify(release) == first
    assert_result(first, release)


def test_current_trust_removal_is_an_inherited_denial(tmp_path, executable, monkeypatch):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    assert_result(verify(release), release)
    release.arguments["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(ValueError, match="^release_trust_policy$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 0} and processes == []


def test_existing_raw_ed25519_admission_does_not_bypass_new_key_profile(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, kinds=("blob",), profile="ed25519")
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(ValueError, match="^artifact_signature_key_profile$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1}
    assert [row["added"] for row in processes] == [False]


def test_upstream_signature_bytes_remain_unverified_and_empty_coverage_is_explicit(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, origin="upstream_vendor")
    for artifact in release.manifest["artifacts"]:
        for kind in ("signature", "upstream_signature"):
            artifact["evidence"].append(
                release.reference(
                    artifact,
                    kind,
                    b"opaque upstream signature; not authenticated",
                    issuer="upstream",
                    suffix=kind,
                )
            )
    release.publish()
    with original_calls(monkeypatch) as chain, execution_observation(monkeypatch) as processes:
        result = verify(release)
    assert chain == {"calls": 1, "completed": 1}
    assert [row["added"] for row in processes] == [False]
    assert result.signatures == () and result.required_artifact_ids == ()
    assert result.unverified_upstream_signature_reference_count == 6
    assert_result(result, release)


def test_optional_release_signature_on_upstream_artifact_is_still_checked(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, kinds=("blob",), origin="upstream_vendor")
    row = release.manifest["artifacts"][0]
    row["evidence"].append(
        release.reference(
            row, "signature", release.signer.bundle(release.raw_subjects[row["artifact_id"]])
        )
    )
    release.publish()
    with original_calls(monkeypatch) as chain:
        result = verify(release)
    assert chain == {"calls": 1, "completed": 1}
    assert result.required_artifact_ids == () and len(result.signatures) == 1
    assert_result(result, release)


@pytest.mark.parametrize("origin", ["first_party", "upstream_assembly"])
def test_required_signature_coverage_is_an_inherited_boundary(
    tmp_path, executable, monkeypatch, origin
):
    release = Release(tmp_path / "release", executable, kinds=("blob",), origin=origin)
    row = release.manifest["artifacts"][0]
    row["evidence"] = [evidence for evidence in row["evidence"] if evidence["kind"] != "signature"]
    release.publish()
    with (
        original_calls(monkeypatch) as chain,
        pytest.raises(ValueError, match="^evidence_missing_kind$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 0}


@pytest.mark.parametrize(
    "count,reason", [(256, "artifact_signature_bundle"), (257, "artifact_signature_limits")]
)
def test_reference_boundary_precedes_bundle_parsing_and_tool_launch(
    tmp_path, executable, monkeypatch, count, reason
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    row = release.manifest["artifacts"][0]
    row["evidence"] = [evidence for evidence in row["evidence"] if evidence["kind"] != "signature"]
    for index in range(count):
        row["evidence"].append(
            release.reference(row, "signature", b"{}", suffix="reference-" + str(index))
        )
    release.publish()
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(ValueError, match="^" + reason + "$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1}
    assert [item["added"] for item in processes] == [False]


@pytest.mark.parametrize("size", [MIB, MIB + 1])
def test_bundle_limit_uses_original_bytes_including_trailing_whitespace(
    tmp_path, executable, monkeypatch, size
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    row = release.manifest["artifacts"][0]
    bundle = release.signer.bundle(release.raw_subjects[row["artifact_id"]])
    release.replace_signature(bundle + b" " * (size - len(bundle)))
    release.publish()
    with original_calls(monkeypatch) as chain, execution_observation(monkeypatch) as processes:
        if size == MIB:
            assert_result(verify(release), release)
        else:
            with pytest.raises(ValueError, match="^artifact_signature_bundle_file$"):
                verify(release)
            assert [item["added"] for item in processes] == [False]
    assert chain == {"calls": 1, "completed": 1}


@pytest.mark.parametrize("count", [16, 17])
def test_aggregate_limit_counts_each_repeated_reference(tmp_path, executable, monkeypatch, count):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    row = release.manifest["artifacts"][0]
    bundle = release.signer.bundle(release.raw_subjects[row["artifact_id"]])
    padded = bundle + b" " * (MIB - len(bundle))
    row["evidence"] = [evidence for evidence in row["evidence"] if evidence["kind"] != "signature"]
    for index in range(count):
        row["evidence"].append(
            release.reference(row, "signature", padded, suffix="reference-" + str(index))
        )
    release.publish()
    with original_calls(monkeypatch) as chain, execution_observation(monkeypatch) as processes:
        if count == 16:
            result = verify(release)
            assert result.selected_bundle_bytes == 16 * MIB
            assert len([row for row in processes if row["added"]]) == 16
            assert_result(result, release)
        else:
            with pytest.raises(ValueError, match="^artifact_signature_limits$"):
                verify(release)
            assert [row["added"] for row in processes] == [False]
    assert chain == {"calls": 1, "completed": 1}


def test_selected_bundle_is_reread_after_original_evidence_observation(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    values = copy.deepcopy(release.arguments)
    expected_files = []

    def substitute(_arguments):
        # Declared fixture fault after genuine authentication, before the new
        # consumer. The expected failed reread is not ordinary unchanged-input proof.
        identity = release.signature()["digest"]
        path = release.arguments["evidence_root"] / release.arguments["evidence_paths"][identity]
        path.write_bytes(path.read_bytes() + b" ")
        expected_files.append(filesystem_snapshot(release.arguments))

    with (
        original_calls(monkeypatch, after=substitute) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(ValueError, match="^artifact_signature_bundle_file$"),
    ):
        product.verify_release_artifact_signatures(
            **release.arguments, cancel_event=threading.Event()
        )
    assert chain == {"calls": 1, "completed": 1}
    assert release.arguments == values
    assert filesystem_snapshot(release.arguments) == expected_files[0]
    assert [row["added"] for row in processes] == [False]


def test_cancel_after_authentication_prevents_added_crypto(tmp_path, executable, monkeypatch):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    event = threading.Event()
    with (
        original_calls(monkeypatch, after=lambda _arguments: event.set()) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(RuntimeError, match="^verification_cancelled$"),
    ):
        verify(release, cancel_event=event, cancellation_expected=True)
    assert event.is_set() and chain == {"calls": 1, "completed": 1}
    assert [row["added"] for row in processes] == [False]


def test_pre_cancelled_operation_never_enters_original_chain(tmp_path, executable, monkeypatch):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    event = threading.Event()
    event.set()
    with (
        original_calls(monkeypatch) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(RuntimeError, match="^verification_cancelled$"),
    ):
        verify(release, cancel_event=event)
    assert chain == {"calls": 0, "completed": 0} and processes == []


def test_controlled_added_phase_expiry_preserves_original_authentication(
    tmp_path, executable, monkeypatch
):
    release = Release(tmp_path / "release", executable, kinds=("blob",))
    phase = {"authenticated": False, "clock_calls": 0}

    def after(_arguments):
        phase["authenticated"] = True

    def monotonic():
        if phase["authenticated"]:
            phase["clock_calls"] += 1
        return time.monotonic() + (121 if phase["clock_calls"] > 1 else 0)

    # Replace only the composition module's clock reference. Earlier owners,
    # pinned-tool deadlines and cleanup retain real clocks. This is a controlled
    # phase-expiry fault, not wall-clock deadline qualification.
    monkeypatch.setattr(product, "time", SimpleNamespace(monotonic=monotonic))
    with (
        original_calls(monkeypatch, after=after) as chain,
        execution_observation(monkeypatch) as processes,
        pytest.raises(RuntimeError, match="^artifact_signature_deadline$"),
    ):
        verify(release)
    assert chain == {"calls": 1, "completed": 1} and phase["clock_calls"] > 1
    assert [row["added"] for row in processes] == [False]
