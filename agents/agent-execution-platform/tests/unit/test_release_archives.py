"""Chart inspection tests; unit authentication seams never claim signature proof."""

from __future__ import annotations

import copy
import dataclasses
import gzip
import hashlib
import importlib.util
import io
import json
import os
import platform
import secrets
import subprocess
import tarfile
import tempfile
import threading
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives import serialization

from ai_support import release_archives, release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_spec = importlib.util.spec_from_file_location(
    "archive_payload_fixtures", Path(__file__).with_name("test_release_artifacts.py")
)
payload_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(payload_fixtures)
payload_inputs = payload_fixtures.inputs

METADATA = b'apiVersion: v2\nname: aep-foundation\nversion: "0.0.1"\nappVersion: "2.0"\n'
FIRST_PARTY_FILES = (
    "Chart.yaml",
    "values.yaml",
    "values.schema.json",
    "README.md",
    "templates/_helpers.tpl",
    "templates/NOTES.txt",
)


def tar_bytes(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, content in members:
            entry = name if isinstance(name, tarfile.TarInfo) else tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


def chart_bytes(metadata=METADATA, extras=(), *, include_required=True):
    # Opaque placeholders intentionally prove presence, never chart qualification.
    required = (
        [("aep-foundation/" + name, b"opaque file observation") for name in FIRST_PARTY_FILES[1:]]
        if include_required
        else []
    )
    return gzip.compress(tar_bytes([("aep-foundation/Chart.yaml", metadata), *required, *extras]))


def replace_chart(arguments, data, *, https=False, upstream=False):
    manifest, chart = payload_fixtures.artifact(arguments, "chart:aep-foundation")
    descriptor = payload_fixtures.put(arguments, data, payload_fixtures.CHART_LAYER)
    if https:
        chart.update(
            transport="https", digest_kind="blob", repository="https://example.invalid/chart.tgz"
        )
        chart["digest"] = descriptor["digest"][7:]
    else:
        body = payload_fixtures.body(arguments, {"digest": "sha256:" + chart["digest"]})
        body["layers"] = [descriptor]
        chart["digest"] = payload_fixtures.put(arguments, body)["digest"][7:]
    chart["archive_digest"] = descriptor["digest"][7:]
    for evidence in chart["evidence"]:
        evidence["subject_digest"] = chart["digest"]
    if upstream:
        chart["origin"] = "upstream_vendor"
        packaging = strict_json(arguments["packaging_catalog_bytes"])
        next(row for row in packaging["artifacts"] if row["id"] == chart["catalog_id"])[
            "origin"
        ] = "upstream_vendor"
        arguments["packaging_catalog_bytes"] = canonical_json(packaging)
        manifest["packaging_catalog_digest"] = payload_fixtures.digest(
            arguments["packaging_catalog_bytes"]
        )
    payload_fixtures.rewrite_manifest(arguments, manifest)
    return chart


@pytest.fixture
def inputs(payload_inputs):
    replace_chart(payload_inputs, chart_bytes())
    return payload_inputs


@pytest.fixture
def unit_inputs(inputs, monkeypatch):
    from types import SimpleNamespace

    def unit_only_authentication(**arguments):
        ContractRegistry().validate("ReleaseManifest", strict_json(arguments["raw_manifest"]))
        return SimpleNamespace(
            manifest_bytes=arguments["raw_manifest"],
            manifest_sha256=payload_fixtures.digest(arguments["raw_manifest"]),
        )

    monkeypatch.setattr(release_inventory, "verify_release_manifest", unit_only_authentication)
    return inputs


@pytest.mark.parametrize("https", [False, True])
def test_exact_chart_metadata_presence_and_immutable_observations(unit_inputs, https):
    metadata = (
        METADATA
        + b'dependencies:\n- name: sample\n  version: ">=1.0"\n  repository: "https://example.invalid/charts"\n'
    )
    replace_chart(
        unit_inputs,
        chart_bytes(
            metadata,
            [
                ("aep-foundation/Chart.lock", b"opaque lock observation"),
                ("aep-foundation/charts/dependency.tgz", b"opaque nested archive"),
                ("aep-foundation/README", b"observed actual path"),
            ],
        ),
        https=https,
    )
    before = copy.deepcopy(unit_inputs)
    originals = {p.name: p.read_bytes() for p in unit_inputs["artifact_root"].iterdir()}
    constructors = dict(yaml.SafeLoader.yaml_constructors)
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    chart = result.charts[0]
    assert unit_inputs == before
    assert originals == {p.name: p.read_bytes() for p in unit_inputs["artifact_root"].iterdir()}
    assert constructors == yaml.SafeLoader.yaml_constructors
    assert chart.name == "aep-foundation" and chart.version == "0.0.1"
    assert chart.files == (
        "Chart.lock",
        "Chart.yaml",
        "README",
        "README.md",
        "charts/dependency.tgz",
        "templates/NOTES.txt",
        "templates/_helpers.tpl",
        "values.schema.json",
        "values.yaml",
    )
    assert chart.chart_lock_present is True
    assert json.loads(chart.metadata_json)["appVersion"] == "2.0"
    assert json.loads(chart.declared_dependencies_json)[0]["version"] == ">=1.0"
    assert result.artifacts.archive_contents_verified is False
    assert (
        result.dependencies_verified
        is result.nested_charts_verified
        is result.evidence_verified
        is result.rendering_verified
        is result.qualified_for_runtime
        is False
    )
    assert result.inspected_members == 9
    with pytest.raises(dataclasses.FrozenInstanceError):
        chart.name = "changed"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.charts = ()


def test_dependency_and_lock_observations_do_not_claim_closure(unit_inputs):
    replace_chart(
        unit_inputs,
        chart_bytes(METADATA + b"dependencies: [{name: absent, alias: alternate, version: '*'}]\n"),
    )
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert result.charts[0].chart_lock_present is False
    assert result.charts[0].declared_dependencies_json is not None
    assert result.dependencies_verified is False


def test_authenticated_chain_is_required_before_archive_work(inputs, monkeypatch):
    def refuse(**kwargs):
        raise ValueError("original_authentication_failure")

    monkeypatch.setattr(release_archives, "verify_release_artifacts", refuse)
    with pytest.raises(ValueError, match="^original_authentication_failure$"):
        release_archives.verify_release_archives(**inputs, cancel_event=threading.Event())
    with pytest.raises(TypeError):
        release_archives.verify_release_archives(
            **inputs, verified=True, cancel_event=threading.Event()
        )


def test_exact_archive_rehash_detects_change_after_payload_verification(unit_inputs, monkeypatch):
    verify = release_archives.verify_release_artifacts

    def change_after_verification(**arguments):
        result = verify(**arguments)
        _, chart = payload_fixtures.artifact(arguments, "chart:aep-foundation")
        (
            arguments["artifact_root"] / arguments["payload_paths"][chart["archive_digest"]]
        ).write_bytes(b"changed")
        return result

    monkeypatch.setattr(release_archives, "verify_release_artifacts", change_after_verification)
    with pytest.raises(ValueError, match="^payload_digest$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("field,value", [("name", "other"), ("version", "0.0.2"), ("version", 0.1)])
def test_metadata_identity_must_match_exact_signed_strings(unit_inputs, field, value):
    metadata = yaml.safe_load(METADATA)
    metadata[field] = value
    replace_chart(unit_inputs, chart_bytes(yaml.safe_dump(metadata).encode()))
    with pytest.raises(ValueError, match="^chart_identity$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field,value",
    [
        ("apiVersion", "v1"),
        ("apiVersion", None),
        ("appVersion", None),
        ("appVersion", 2),
        ("appVersion", " "),
    ],
)
def test_first_party_conventions_are_enforced(unit_inputs, field, value):
    metadata = yaml.safe_load(METADATA)
    metadata[field] = value
    replace_chart(unit_inputs, chart_bytes(yaml.safe_dump(metadata).encode()))
    with pytest.raises(ValueError, match="^chart_first_party_metadata$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


def test_upstream_v1_without_application_version_keeps_its_convention(unit_inputs):
    metadata = b'apiVersion: v1\nname: aep-foundation\nversion: "0.0.1"\n'
    replace_chart(unit_inputs, chart_bytes(metadata, include_required=False), upstream=True)
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert result.charts[0].origin == "upstream_vendor"
    assert "appVersion" not in json.loads(result.charts[0].metadata_json)
    assert result.charts[0].files == ("Chart.yaml",)


@pytest.mark.parametrize("api_version", ["v3", 2, None])
def test_upstream_metadata_requires_supported_api_version(unit_inputs, api_version):
    metadata = yaml.safe_load(METADATA)
    metadata["apiVersion"] = api_version
    replace_chart(unit_inputs, chart_bytes(yaml.safe_dump(metadata).encode()), upstream=True)
    with pytest.raises(ValueError, match="^chart_metadata$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("name", FIRST_PARTY_FILES)
@pytest.mark.parametrize("mutation", ["missing", "directory", "wrong_root"])
def test_first_party_requires_exact_regular_file_paths(unit_inputs, name, mutation):
    members = [
        ("aep-foundation/" + path, METADATA if path == "Chart.yaml" else b"")
        for path in FIRST_PARTY_FILES
        if path != name
    ]
    if mutation == "directory":
        directory = tarfile.TarInfo("aep-foundation/" + name)
        directory.type = tarfile.DIRTYPE
        members.append((directory, b""))
    elif mutation == "wrong_root":
        members.append(("other/" + name, METADATA if name == "Chart.yaml" else b""))
    replace_chart(unit_inputs, gzip.compress(tar_bytes(members)))
    expected = (
        "chart_root"
        if mutation == "wrong_root"
        else "chart_metadata_missing"
        if name == "Chart.yaml"
        else "chart_first_party_files"
    )
    with pytest.raises(ValueError, match="^" + expected + "$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


def test_minimum_first_party_presence_requires_no_fixtures_or_resource_filenames(unit_inputs):
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    chart = result.charts[0]
    assert chart.files == tuple(sorted(FIRST_PARTY_FILES))
    assert chart.chart_lock_present is False and chart.declared_dependencies_json is None
    assert (
        result.rendering_verified
        is result.dependencies_verified
        is result.qualified_for_runtime
        is False
    )


def test_shipped_product_chart_paths_satisfy_selected_convention(unit_inputs):
    source = Path(__file__).resolve().parents[2] / "deployment/src/aep_deployment/data/charts/aep"
    members = [
        ("aep/" + str(path.relative_to(source)), path.read_bytes())
        for path in sorted(source.rglob("*"))
        if path.is_file()
    ]
    actual_files = {name.removeprefix("aep/") for name, _ in members}
    assert set(FIRST_PARTY_FILES) <= actual_files
    assert len(actual_files) == 8 and not any(name.startswith("tests/") for name in actual_files)
    manifest, chart = payload_fixtures.artifact(unit_inputs, "chart:aep-foundation")
    # The generic archive fixture keeps its original artifact identity; the
    # selected current payload and OCI chart name are the actual product chart.
    chart["name"] = "aep"
    chart["repository"] = chart["repository"].rsplit("/", 1)[0] + "/aep"
    packaging = strict_json(unit_inputs["packaging_catalog_bytes"])
    next(row for row in packaging["artifacts"] if row["id"] == chart["catalog_id"])["name"] = "aep"
    unit_inputs["packaging_catalog_bytes"] = canonical_json(packaging)
    manifest["packaging_catalog_digest"] = payload_fixtures.digest(
        unit_inputs["packaging_catalog_bytes"]
    )
    chart["version"] = yaml.safe_load((source / "Chart.yaml").read_bytes())["version"]
    body = payload_fixtures.body(unit_inputs, {"digest": "sha256:" + chart["digest"]})
    body["config"] = payload_fixtures.put(
        unit_inputs,
        {"name": chart["name"], "version": chart["version"]},
        payload_fixtures.CHART_CONFIG,
    )
    chart["digest"] = payload_fixtures.put(unit_inputs, body)["digest"][7:]
    payload_fixtures.rewrite_manifest(unit_inputs, manifest)
    replace_chart(unit_inputs, gzip.compress(tar_bytes(members)))
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert result.charts[0].files == tuple(sorted(actual_files))
    assert result.rendering_verified is result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "metadata",
    [
        b"[]",
        b"",
        b"null",
        b"\xff",
        METADATA + b"---\nother: document\n",
        METADATA + b"x: &anchor safe\n",
        METADATA + b"x: &anchor safe\ny: *anchor\n",
        METADATA + b"name: aep-foundation\n",
        METADATA + b'"\\x6eame": aep-foundation\n',
        METADATA + b"nested: {x: 1, x: 2}\n",
        METADATA + b"1: value\n",
        METADATA + b"true: value\n",
        METADATA + b"? [a, b]\n: value\n",
        METADATA + b"x: {<<: {a: 1}}\n",
        METADATA + b'x: {"<<": {a: 1}}\n',
        METADATA + b"x: 2026-12-03\n",
        METADATA + b"x: !!binary aGVsbG8=\n",
        METADATA + b"x: !!set {a: null}\n",
        METADATA + b"x: !!python/object:sample {}\n",
        METADATA + b"x: !custom value\n",
        METADATA + b"x: .nan\n",
        METADATA + b"x: .inf\n",
        METADATA + b"x: -.inf\n",
        METADATA + b'x: "\\uD800"\n',
        METADATA + b"x: !!int untrusted-error-value\n",
    ],
)
def test_strict_metadata_rejects_ambiguous_or_non_json_yaml(unit_inputs, metadata):
    replace_chart(unit_inputs, chart_bytes(metadata))
    with pytest.raises(ValueError) as failure:
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert str(failure.value) == "chart_metadata"
    assert "untrusted-error-value" not in str(failure.value)


@pytest.mark.parametrize("case", ["bytes", "depth", "events"])
def test_metadata_bounds_apply_before_construction(unit_inputs, monkeypatch, case):
    if case == "bytes":
        metadata = METADATA + b"#" * (1024**2)
    elif case == "depth":
        metadata = METADATA + b"x: " + b"[" * 33 + b"0" + b"]" * 33
    else:
        metadata = METADATA + b"x: [" + b"0," * 100_001 + b"]"
    replace_chart(unit_inputs, chart_bytes(metadata))

    def must_not_construct(*args, **kwargs):
        pytest.fail("metadata construction ran before preflight denial")

    monkeypatch.setattr(release_archives.yaml, "load", must_not_construct)
    with pytest.raises(ValueError, match="^chart_metadata_limit$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "path",
    [
        "/absolute",
        "../escape",
        "aep-foundation/../escape",
        "aep-foundation//empty",
        "aep-foundation/./dot",
        "aep-foundation/back\\slash",
        "aep-foundation/a:b",
        "aep-foundation/control\x01",
        "other/file",
        "aep-foundation/Chart.yaml",
    ],
)
def test_archive_unsafe_duplicate_or_wrong_root_paths_reject(unit_inputs, path):
    replace_chart(unit_inputs, chart_bytes(extras=[(path, b"untrusted-marker")]))
    with pytest.raises(ValueError) as failure:
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert str(failure.value) in {"chart_archive", "chart_root"}
    assert "untrusted-marker" not in str(failure.value)


@pytest.mark.parametrize(
    "kind",
    [
        tarfile.SYMTYPE,
        tarfile.LNKTYPE,
        tarfile.CHRTYPE,
        tarfile.BLKTYPE,
        tarfile.FIFOTYPE,
        tarfile.GNUTYPE_SPARSE,
        tarfile.CONTTYPE,
    ],
)
def test_links_devices_sparse_and_nonregular_members_reject(unit_inputs, kind):
    member = tarfile.TarInfo("aep-foundation/unsafe")
    member.type = kind
    member.linkname = "Chart.yaml"
    replace_chart(unit_inputs, chart_bytes(extras=[(member, b"")]))
    with pytest.raises(ValueError, match="^chart_(archive|member)$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


def test_regular_file_cannot_be_a_parent_directory(unit_inputs):
    replace_chart(
        unit_inputs,
        chart_bytes(extras=[("aep-foundation/a", b"file"), ("aep-foundation/a/b", b"child")]),
    )
    with pytest.raises(ValueError, match="^chart_path$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


def test_directory_headers_and_observed_schema_bytes_are_not_qualification(unit_inputs):
    directory = tarfile.TarInfo("aep-foundation/templates/")
    directory.type = tarfile.DIRTYPE
    replace_chart(
        unit_inputs,
        chart_bytes(
            extras=[
                (directory, b""),
                ("aep-foundation/templates/" + "x" * 120, b"opaque template"),
            ]
        ),
    )
    result = release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert len(result.charts[0].files) == 7
    assert result.inspected_members == 8
    assert result.rendering_verified is False


def test_missing_chart_metadata_rejects(unit_inputs):
    replace_chart(unit_inputs, gzip.compress(tar_bytes([("aep-foundation/values.yaml", b"{}")])))
    with pytest.raises(ValueError, match="^chart_metadata_missing$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


def test_invalid_utf8_member_path_rejects(unit_inputs):
    replace_chart(unit_inputs, chart_bytes(extras=[("aep-foundation/invalid-\udcff", b"safe")]))
    with pytest.raises(ValueError, match="^chart_archive$"):
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case",
    [
        "raw",
        "gzip-tail",
        "gzip-second",
        "gzip-truncated",
        "gzip-crc",
        "tar-tail",
        "tar-second",
        "tar-invalid-header",
        "tar-truncated-member",
        "tar-short-terminator",
    ],
)
def test_complete_archive_validation_cannot_stop_after_valid_metadata(unit_inputs, case):
    raw = tar_bytes([("aep-foundation/Chart.yaml", METADATA)])
    content = gzip.compress(raw)
    if case == "raw":
        content = raw
    elif case == "gzip-tail":
        content += b"untrusted-trailing-data"
    elif case == "gzip-second":
        content += gzip.compress(b"")
    elif case == "gzip-truncated":
        content = content[:-1]
    elif case == "gzip-crc":
        content = content[:-8] + bytes(8)
    elif case == "tar-tail":
        content = gzip.compress(raw + b"untrusted-trailing-data")
    elif case == "tar-second":
        content = gzip.compress(raw + raw)
    elif case == "tar-invalid-header":
        content = gzip.compress(raw[:1024] + b"!" * 512 + raw)
    elif case == "tar-truncated-member":
        content = gzip.compress(raw[:530])
    else:
        content = gzip.compress(raw[:1024] + bytes(512))
    replace_chart(unit_inputs, content)
    with pytest.raises(ValueError) as failure:
        release_archives.verify_release_archives(**unit_inputs, cancel_event=threading.Event())
    assert str(failure.value) in {"chart_archive", "chart_compression"}


@pytest.mark.parametrize(
    "limits",
    [
        {"max_bytes": 128, "max_members": 4096, "max_depth": 8},
        {"max_bytes": 30_000, "max_members": 4096, "max_depth": 8},
        {"max_bytes": 16 * 1024**2, "max_members": 1, "max_depth": 8},
        {"max_bytes": 16 * 1024**2, "max_members": 4096, "max_depth": 2},
    ],
)
def test_shared_compression_member_and_path_depth_budgets(unit_inputs, limits):
    replace_chart(unit_inputs, chart_bytes(extras=[("aep-foundation/a/b", b"x" * 50_000)]))
    with pytest.raises(ValueError, match="^(chart_limit|payload_file)$"):
        release_archives.verify_release_archives(
            **unit_inputs, limits=limits, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_bytes", 64 * 1024**2 + 1),
        ("max_members", 10_001),
        ("max_depth", 33),
        ("max_depth", True),
        ("max_bytes", 0),
    ],
)
def test_hard_budget_ceilings_reject(inputs, field, value):
    limits = {"max_bytes": 16 * 1024**2, "max_members": 4096, "max_depth": 8}
    limits[field] = value
    with pytest.raises(ValueError, match="^chart_limits$"):
        release_archives.verify_release_archives(
            **inputs, limits=limits, cancel_event=threading.Event()
        )


def test_native_signed_archive_composition(inputs):
    """Real native Cosign, with ephemeral signing material deleted before verification."""
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for native authenticated chart inspection")
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert hashlib.sha256(tool_bytes).hexdigest() == expected
    with tempfile.TemporaryDirectory(prefix="aep-chart-signing-") as directory:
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
            manifest = root / "manifest.json"
            manifest.write_bytes(inputs["raw_manifest"])
            manifest.chmod(0o600)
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
                str(manifest),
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
            "trusted_keys": [
                {
                    "signer_identity": signer,
                    "public_key_digest": payload_fixtures.digest(public_der),
                }
            ]
        },
        detached_signature={
            "manifest_digest": payload_fixtures.digest(inputs["raw_manifest"]),
            "bundle_digest": payload_fixtures.digest(bundle),
            "signer_identity": signer,
            "bundle_url": "https://example.invalid/bundle",
        },
    )
    result = release_archives.verify_release_archives(**inputs, cancel_event=threading.Event())
    assert result.charts[0].files == tuple(sorted(FIRST_PARTY_FILES))
    assert result.qualified_for_runtime is False
    digest = result.charts[0].archive_digest
    (inputs["artifact_root"] / inputs["payload_paths"][digest]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="^payload_(digest|size)$"):
        release_archives.verify_release_archives(**inputs, cancel_event=threading.Event())
