"""Local payload tests; mocked manifest authentication is explicitly unit-only."""

import copy
import dataclasses
import gzip
import hashlib
import io
import json
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support import release_artifacts, release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
INDEX_TYPE = "application/vnd.oci.image.index.v1+json"
CONFIG_TYPE = "application/vnd.oci.image.config.v1+json"
CHART_CONFIG = "application/vnd.cncf.helm.config.v1+json"
CHART_LAYER = "application/vnd.cncf.helm.chart.content.v1.tar+gzip"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def put(arguments, data, media="application/octet-stream"):
    if type(data) is dict:
        data = canonical_json(data)
    identity = digest(data)
    path = arguments["artifact_root"] / identity
    path.write_bytes(data)
    arguments["payload_paths"][identity] = identity
    return {"digest": "sha256:" + identity, "size": len(data), "mediaType": media}


def rewrite_manifest(arguments, value):
    arguments["raw_manifest"] = canonical_json(value)
    arguments["detached_signature"]["manifest_digest"] = digest(arguments["raw_manifest"])


def chart_archive(name, version):
    stream = io.BytesIO()
    data = f"apiVersion: v2\nname: {name}\nversion: {version}\n".encode()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        entry = tarfile.TarInfo(name + "/Chart.yaml")
        entry.size = len(data)
        archive.addfile(entry, io.BytesIO(data))
    return gzip.compress(stream.getvalue(), mtime=0)


@pytest.fixture
def inputs(tmp_path):
    original = strict_json(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    arguments = {
        "raw_manifest": b"",
        "detached_signature": {},
        "trust_policy": {},
        "public_key_pem": b"",
        "bundle_bytes": b"",
        "cosign_executable": tmp_path / "no-tool",
        "artifact_root": tmp_path,
        "payload_paths": {},
        "configuration_schema_bytes": b"{}",
    }
    layer = put(arguments, b"opaque layer bytes; this test does not qualify archives")
    leaves = []
    for arch in ("amd64", "arm64"):
        config = put(arguments, {"os": "linux", "architecture": arch}, CONFIG_TYPE)
        leaf = put(
            arguments,
            {"schemaVersion": 2, "mediaType": MANIFEST_TYPE, "config": config, "layers": [layer]},
            MANIFEST_TYPE,
        )
        leaf["platform"] = {"os": "linux", "architecture": arch}
        leaves.append(leaf)
    image = put(
        arguments, {"schemaVersion": 2, "mediaType": INDEX_TYPE, "manifests": leaves}, INDEX_TYPE
    )
    chart = next(
        copy.deepcopy(row)
        for row in original["artifacts"]
        if row["artifact_id"] == "chart:aep-foundation"
    )
    archive = put(arguments, chart_archive(chart["name"], chart["version"]), CHART_LAYER)
    chart_config = put(
        arguments, {"name": chart["name"], "version": chart["version"]}, CHART_CONFIG
    )
    chart_manifest = put(
        arguments, {"schemaVersion": 2, "config": chart_config, "layers": [archive]}, MANIFEST_TYPE
    )
    blob = put(arguments, b"exact local blob")
    artifacts = []
    for artifact_id, payload in (
        ("image:aep-backend", image),
        ("wheel:aep-python", blob),
        ("chart:aep-foundation", chart_manifest),
    ):
        row = next(
            copy.deepcopy(row) for row in original["artifacts"] if row["artifact_id"] == artifact_id
        )
        row.update(digest=payload["digest"][7:], dependencies=[])
        for evidence in row["evidence"]:
            evidence["subject_digest"] = row["digest"]
        if artifact_id == "image:aep-backend":
            row["dependencies"] = ["wheel:aep-python"]
        if row["kind"] == "chart":
            row["archive_digest"] = archive["digest"][7:]
        if row["kind"] == "wheel":
            row.update(
                transport="https",
                digest_kind="blob",
                repository="https://example.invalid/wheel.whl",
            )
        artifacts.append(row)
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
        "required_artifact_dependencies": [
            {"catalog_id": artifacts[0]["catalog_id"], "requires": [artifacts[1]["catalog_id"]]}
        ],
    }
    arguments.update(
        packaging_catalog_bytes=canonical_json(packaging),
        deployment_catalog_bytes=canonical_json(deployment),
    )
    original.update(artifacts=artifacts, selected_workload_ids=["fixture"])
    for name in ("packaging_catalog", "deployment_catalog", "configuration_schema"):
        original[name + "_digest"] = digest(arguments[name + "_bytes"])
    rewrite_manifest(arguments, original)
    return arguments


@pytest.fixture
def unit_inputs(inputs, monkeypatch):
    def unit_only_authentication(**arguments):
        ContractRegistry().validate("ReleaseManifest", strict_json(arguments["raw_manifest"]))
        return SimpleNamespace(
            manifest_bytes=arguments["raw_manifest"],
            manifest_sha256=digest(arguments["raw_manifest"]),
        )

    monkeypatch.setattr(release_inventory, "verify_release_manifest", unit_only_authentication)
    return inputs


def artifact(arguments, artifact_id="image:aep-backend"):
    manifest = strict_json(arguments["raw_manifest"])
    row = next(row for row in manifest["artifacts"] if row["artifact_id"] == artifact_id)
    return manifest, row


def body(arguments, descriptor):
    return strict_json(
        (
            arguments["artifact_root"] / arguments["payload_paths"][descriptor["digest"][7:]]
        ).read_bytes()
    )


def replace_root(arguments, manifest, row, content):
    row["digest"] = put(arguments, content)["digest"][7:]
    rewrite_manifest(arguments, manifest)


def test_exact_local_closure_is_detached_and_unqualified(unit_inputs):
    before = copy.deepcopy(unit_inputs)
    result = release_artifacts.verify_release_artifacts(**unit_inputs)
    assert unit_inputs == before
    assert set(result.payload_digests) == set(unit_inputs["payload_paths"])
    assert result.payload_bytes == sum(
        path.stat().st_size for path in unit_inputs["artifact_root"].iterdir()
    )
    manifest, image = artifact(unit_inputs)
    index = body(unit_inputs, {"digest": "sha256:" + image["digest"]})
    assert result.selected_image_manifests == (
        (image["artifact_id"], index["manifests"][0]["digest"][7:]),
    )
    chart = artifact(unit_inputs, "chart:aep-foundation")[1]
    assert result.verified_chart_structures == ((chart["artifact_id"], chart["archive_digest"]),)
    assert (
        result.evidence_verified
        is result.archive_contents_verified
        is result.qualified_for_runtime
        is False
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.payload_bytes = 0


@pytest.mark.parametrize(
    "target", ["root", "child", "config", "layer", "blob", "archive", "unselected_child"]
)
@pytest.mark.parametrize("mutation", ["missing", "substitution"])
def test_every_declared_dependency_requires_exact_local_bytes(unit_inputs, target, mutation):
    _, row = artifact(unit_inputs)
    selected = row["digest"]
    index = body(unit_inputs, {"digest": "sha256:" + selected})
    child = index["manifests"][0]
    image = body(unit_inputs, child)
    if target == "child":
        selected = child["digest"][7:]
    elif target == "unselected_child":
        selected = index["manifests"][1]["digest"][7:]
    elif target == "config":
        selected = image["config"]["digest"][7:]
    elif target == "layer":
        selected = image["layers"][0]["digest"][7:]
    elif target == "blob":
        selected = artifact(unit_inputs, "wheel:aep-python")[1]["digest"]
    elif target == "archive":
        selected = artifact(unit_inputs, "chart:aep-foundation")[1]["archive_digest"]
    path = unit_inputs["artifact_root"] / unit_inputs["payload_paths"][selected]
    if mutation == "missing":
        del unit_inputs["payload_paths"][selected]
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="payload_(missing|digest|size)"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


@pytest.mark.parametrize(
    "case",
    [
        "size",
        "boolean_size",
        "algorithm",
        "media",
        "platform",
        "config_platform",
        "duplicate_json",
        "chart_archive",
        "chart_name",
    ],
)
def test_descriptor_and_semantic_content_reject(unit_inputs, case):
    manifest, row = artifact(unit_inputs)
    index = body(unit_inputs, {"digest": "sha256:" + row["digest"]})
    if case == "size":
        index["manifests"][0]["size"] += 1
    elif case == "boolean_size":
        index["manifests"][0]["size"] = True
    elif case == "algorithm":
        index["manifests"][0]["digest"] = "sha512:" + "a" * 128
    elif case == "media":
        index["manifests"][0]["mediaType"] = "application/unknown"
    elif case == "platform":
        index["manifests"][0]["platform"]["architecture"] = "arm64"
    elif case == "config_platform":
        index["manifests"] = [index["manifests"][1]]
    elif case == "duplicate_json":
        row["digest"] = put(unit_inputs, b'{"schemaVersion":2,"schemaVersion":2}')["digest"][7:]
        rewrite_manifest(unit_inputs, manifest)
    else:
        manifest, row = artifact(unit_inputs, "chart:aep-foundation")
        index = body(unit_inputs, {"digest": "sha256:" + row["digest"]})
        if case == "chart_archive":
            row["archive_digest"] = "a" * 64
        else:
            index["config"] = put(
                unit_inputs, {"name": "wrong", "version": row["version"]}, CHART_CONFIG
            )
    if case != "duplicate_json":
        replace_root(unit_inputs, manifest, row, index)
    with pytest.raises(ValueError):
        release_artifacts.verify_release_artifacts(**unit_inputs)


@pytest.mark.parametrize(
    "case", ["parent", "absolute", "symlink", "directory", "executable", "fifo", "path_length"]
)
def test_safe_file_boundary(unit_inputs, case):
    _, row = artifact(unit_inputs, "wheel:aep-python")
    identity = row["digest"]
    path = unit_inputs["artifact_root"] / identity
    if case == "parent":
        unit_inputs["payload_paths"][identity] = "../outside"
    elif case == "path_length":
        unit_inputs["payload_paths"][identity] = "x" * 4097
    elif case == "absolute":
        unit_inputs["payload_paths"][identity] = str(path)
    elif case == "executable":
        path.chmod(0o700)
    else:
        content = path.read_bytes()
        path.unlink()
        if case == "directory":
            path.mkdir()
        elif case == "fifo":
            os.mkfifo(path)
        else:
            target = unit_inputs["artifact_root"] / "target"
            target.write_bytes(content)
            path.symlink_to(target)
    with pytest.raises(ValueError):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_authentication_precedes_file_access_and_cannot_be_injected(inputs):
    inputs["artifact_root"] = Path("/nonexistent-artifact-root")
    with pytest.raises(ValueError, match="release_schema"):
        release_artifacts.verify_release_artifacts(**inputs)
    with pytest.raises(TypeError):
        release_artifacts.verify_release_artifacts(verified_inventory=True, **inputs)


def test_direct_image_and_https_chart_use_exact_blob_semantics(unit_inputs):
    manifest, row = artifact(unit_inputs)
    index = body(unit_inputs, {"digest": "sha256:" + row["digest"]})
    row["digest"] = index["manifests"][0]["digest"][7:]
    chart = next(row for row in manifest["artifacts"] if row["kind"] == "chart")
    chart.update(
        transport="https",
        digest_kind="blob",
        digest=chart["archive_digest"],
        repository="https://example.invalid/chart.tgz",
    )
    rewrite_manifest(unit_inputs, manifest)
    result = release_artifacts.verify_release_artifacts(**unit_inputs)
    assert result.selected_image_manifests == ((row["artifact_id"], row["digest"]),)
    assert chart["archive_digest"] in result.payload_digests
    assert len(result.payload_digests) < len(unit_inputs["payload_paths"])


@pytest.mark.parametrize("transport", ["oci", "https"])
def test_correct_digest_does_not_qualify_an_opaque_chart_archive(unit_inputs, transport):
    manifest, chart = artifact(unit_inputs, "chart:aep-foundation")
    content = body(unit_inputs, {"digest": "sha256:" + chart["digest"]})
    archive = put(unit_inputs, b"opaque chart archive; correct digest is insufficient", CHART_LAYER)
    content["layers"] = [archive]
    chart["archive_digest"] = archive["digest"][7:]
    chart["digest"] = put(unit_inputs, content)["digest"][7:]
    if transport == "https":
        chart.update(
            transport="https",
            digest_kind="blob",
            digest=chart["archive_digest"],
            repository="https://example.invalid/chart.tgz",
        )
    for evidence in chart["evidence"]:
        evidence["subject_digest"] = chart["digest"]
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_chart_inspection_rehashes_a_previously_observed_file(unit_inputs, monkeypatch):
    original = release_artifacts._Payloads.read

    def changed(payloads, identity, size=None, **options):
        if options.get("archive"):
            path = unit_inputs["artifact_root"] / unit_inputs["payload_paths"][identity]
            data = path.read_bytes()
            path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        return original(payloads, identity, size, **options)

    monkeypatch.setattr(release_artifacts._Payloads, "read", changed)
    with pytest.raises(ValueError, match="payload_digest"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_chart_parses_retained_bytes_not_a_later_path_read(unit_inputs, monkeypatch):
    original = release_artifacts._Payloads.read

    def changed_after_read(payloads, identity, size=None, **options):
        result = original(payloads, identity, size, **options)
        if options.get("archive"):
            path = unit_inputs["artifact_root"] / unit_inputs["payload_paths"][identity]
            path.write_bytes(b"replaced after the exact bytes were retained")
        return result

    monkeypatch.setattr(release_artifacts._Payloads, "read", changed_after_read)
    result = release_artifacts.verify_release_artifacts(**unit_inputs)
    assert len(result.verified_chart_structures) == 1
    with pytest.raises(ValueError, match="payload_(size|digest)"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_local_descriptors_never_fetch_urls_or_use_embedded_data(unit_inputs):
    manifest, row = artifact(unit_inputs)
    index = body(unit_inputs, {"digest": "sha256:" + row["digest"]})
    index["manifests"][0].update(
        urls=["https://unreachable.example.invalid/child"], data="untrusted"
    )
    replace_root(unit_inputs, manifest, row, index)
    release_artifacts.verify_release_artifacts(**unit_inputs)
    del unit_inputs["payload_paths"][index["manifests"][0]["digest"][7:]]
    with pytest.raises(ValueError, match="payload_missing"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_nested_index_and_resource_bounds(unit_inputs, monkeypatch):
    manifest, row = artifact(unit_inputs)
    descriptor = {
        "digest": "sha256:" + row["digest"],
        "size": (unit_inputs["artifact_root"] / row["digest"]).stat().st_size,
        "mediaType": INDEX_TYPE,
    }
    for _ in range(17):
        descriptor = put(
            unit_inputs,
            {"schemaVersion": 2, "mediaType": INDEX_TYPE, "manifests": [descriptor]},
            INDEX_TYPE,
        )
    row["digest"] = descriptor["digest"][7:]
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="payload_graph_depth"):
        release_artifacts.verify_release_artifacts(**unit_inputs)
    monkeypatch.setattr(release_artifacts, "_MAX_OBJECTS", 1)
    with pytest.raises(ValueError, match="payload_paths"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


def test_changed_file_stat_is_rejected(unit_inputs, monkeypatch):
    original = release_artifacts.os.fstat
    count = 0

    def changed(descriptor):
        nonlocal count
        count += 1
        value = original(descriptor)
        if count == 2:
            return SimpleNamespace(
                st_size=value.st_size,
                st_mtime_ns=value.st_mtime_ns,
                st_ctime_ns=value.st_ctime_ns + 1,
            )
        return value

    monkeypatch.setattr(release_artifacts.os, "fstat", changed)
    with pytest.raises(ValueError, match="payload_changed"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


@pytest.mark.parametrize(
    "field,value",
    [("mediaType", {}), ("mediaType", None), ("schemaVersion", True), ("manifests", {})],
)
def test_malformed_oci_shapes_fail_closed(unit_inputs, field, value):
    manifest, row = artifact(unit_inputs)
    index = body(unit_inputs, {"digest": "sha256:" + row["digest"]})
    index[field] = value
    replace_root(unit_inputs, manifest, row, index)
    with pytest.raises(ValueError, match="payload_"):
        release_artifacts.verify_release_artifacts(**unit_inputs)


@pytest.mark.parametrize(
    "limit,expected",
    [
        ("_MAX_TOTAL", "payload_total"),
        ("_MAX_METADATA", "payload_metadata_total"),
        ("_MAX_JSON", "payload_file"),
    ],
)
def test_byte_limits_are_enforced_before_reading_payloads(
    unit_inputs, monkeypatch, limit, expected
):
    monkeypatch.setattr(release_artifacts, limit, 1)
    with pytest.raises(ValueError, match=expected):
        release_artifacts.verify_release_artifacts(**unit_inputs)


@pytest.mark.parametrize("chart_transport", ["oci", "https"])
def test_native_authenticated_payload_composition(inputs, chart_transport):
    """Actual native signature; protected signing fixture is removed before verification."""
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for actual authenticated payload composition")
    if chart_transport == "https":
        manifest, chart = artifact(inputs, "chart:aep-foundation")
        chart.update(
            transport="https",
            digest_kind="blob",
            digest=chart["archive_digest"],
            repository="https://example.invalid/chart.tgz",
        )
        for evidence in chart["evidence"]:
            evidence["subject_digest"] = chart["digest"]
        rewrite_manifest(inputs, manifest)
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert digest(tool_bytes) == expected
    with tempfile.TemporaryDirectory(prefix="aep-payload-signing-") as directory:
        root = Path(directory)
        tool = root / "cosign"
        tool.write_bytes(tool_bytes)
        tool.chmod(0o500)
        environment = {
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": "/usr/bin:/bin",
            "COSIGN_PASSWORD": secrets.token_urlsafe(32),
        }

        def sign(*command):
            subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )

        try:
            sign("generate-key-pair", "--output-key-prefix", str(root / "signer"))
            assert (root / "signer.key").stat().st_mode & 0o077 == 0
            source = root / "manifest.json"
            source.write_bytes(inputs["raw_manifest"])
            source.chmod(0o600)
            config = root / "signing-config.json"
            config.write_text(
                json.dumps(
                    {
                        "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
                        "rekorTlogConfig": {},
                        "tsaConfig": {},
                    }
                )
            )
            config.chmod(0o600)
            sign(
                "sign-blob",
                "--key",
                str(root / "signer.key"),
                "--signing-config",
                str(config),
                "--bundle",
                str(root / "bundle.json"),
                "--yes",
                str(source),
            )
            public_pem = (root / "signer.pub").read_bytes()
            public_der = serialization.load_pem_public_key(public_pem).public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            bundle = (root / "bundle.json").read_bytes()
        finally:
            environment.clear()
    assert not root.exists()
    signer = strict_json(inputs["raw_manifest"])["signer_identity"]
    inputs.update(
        public_key_pem=public_pem,
        bundle_bytes=bundle,
        cosign_executable=Path(executable),
        trust_policy={
            "trusted_keys": [{"signer_identity": signer, "public_key_digest": digest(public_der)}]
        },
        detached_signature={
            "manifest_digest": digest(inputs["raw_manifest"]),
            "bundle_digest": digest(bundle),
            "signer_identity": signer,
            "bundle_url": "https://example.invalid/bundle",
        },
    )
    result = release_artifacts.verify_release_artifacts(**inputs)
    # HTTPS consumes the archive without the two unreferenced OCI metadata blobs.
    assert len(result.payload_digests) == (10 if chart_transport == "oci" else 8)
    chart = artifact(inputs, "chart:aep-foundation")[1]
    assert result.verified_chart_structures == ((chart["artifact_id"], chart["archive_digest"]),)
    assert result.qualified_for_runtime is result.evidence_verified is False
    _, row = artifact(inputs, "wheel:aep-python")
    (inputs["artifact_root"] / row["digest"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="payload_digest"):
        release_artifacts.verify_release_artifacts(**inputs)
