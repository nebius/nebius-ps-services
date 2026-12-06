"""Native file/metadata counterfactuals for the optional installed consumer."""

import base64
import csv
import hashlib
import importlib.util
import io
import json
import sys
import sysconfig
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "agent_runtime_proof.py"
SPEC = importlib.util.spec_from_file_location("agent_runtime_proof_test", SCRIPT)
assert SPEC and SPEC.loader
proof = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(proof)


def record_bytes(content, record):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    for name, data in sorted(content.items()):
        if name == record:
            continue
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        writer.writerow([name, "sha256=" + digest, len(data)])
    writer.writerow([record, "", ""])
    return stream.getvalue().encode()


def wheel(path, name, version, requirements=(), extras=()):
    root = name.replace("-", "_") + f"-{version}.dist-info"
    metadata = f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
    metadata += "".join(f"Requires-Dist: {r}\n" for r in requirements)
    metadata += "".join(f"Provides-Extra: {e}\n" for e in extras)
    content = {
        root + "/METADATA": metadata.encode(),
        root + "/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        name.replace("-", "_") + ".py": b"VALUE = 1\n",
    }
    content[root + "/RECORD"] = record_bytes(content, root + "/RECORD")
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for member, data in content.items():
            archive.writestr(member, data)
    return content, root


@pytest.fixture
def installation(tmp_path):
    prefix = tmp_path / "env"
    location = prefix / "lib"
    location.mkdir(parents=True)
    wheels = {}
    expected = {"demo": "1.0", "openai-agents": "0.24.0", "dependency": "1.0"}
    report = {
        "prefix": str(prefix),
        "python": sys.version.split()[0],
        "platform": sysconfig.get_platform(),
        "abi": sysconfig.get_config_var("SOABI"),
        "paths": {
            "purelib": str(location),
            "platlib": str(location),
            "scripts": str(prefix / "bin"),
        },
        "executable": str(prefix / "bin/python"),
        "distributions": [],
    }
    for name, version in expected.items():
        path = tmp_path / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        requirements = {
            "demo": ['openai-agents==0.24.0; extra == "agent-runtime"'],
            "openai-agents": ["dependency>=1"],
            "dependency": [],
        }[name]
        content, root = wheel(
            path, name, version, requirements, ["agent-runtime"] if name == "demo" else []
        )
        installed = {**content, root + "/INSTALLER": b"uv", root + "/REQUESTED": b""}
        installed[root + "/RECORD"] = record_bytes(installed, root + "/RECORD")
        for member, data in installed.items():
            target = location / member
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        report["distributions"].append(
            {"name": name, "version": version, "metadata_path": str(location / root / "METADATA")}
        )
        wheels[name] = path
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in wheels.items()}
    return report, wheels, expected, "demo", hashes


def test_actual_wheel_records_and_transitive_dependencies(installation):
    result = proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))
    assert result == {"distributions": 3, "payload_files": 9, "qualified_for_runtime": False}


@pytest.mark.parametrize(
    "failure",
    [
        "missing_wheel",
        "tampered_wheel",
        "missing_dependency",
        "incompatible_dependency",
        "unexpected_distribution",
        "modified_payload",
        "rewritten_record",
        "unknown_installer_file",
        "unrecorded_payload",
    ],
)
def test_causal_rejections(installation, failure):
    report, wheels, expected, _, hashes = installation
    location = Path(report["paths"]["purelib"])
    if failure == "missing_wheel":
        wheels["dependency"].unlink()
    elif failure == "tampered_wheel":
        with wheels["dependency"].open("ab") as stream:
            stream.write(b"unexpected bytes")
    elif failure == "missing_dependency":
        report["distributions"].pop()
    elif failure == "incompatible_dependency":
        report["distributions"][-1]["version"] = "0.5"
    elif failure == "unexpected_distribution":
        report["distributions"].append({"name": "unreviewed", "version": "1"})
    elif failure in {"modified_payload", "rewritten_record"}:
        (location / "dependency.py").write_bytes(b"VALUE = 2\n")
        if failure == "rewritten_record":
            record = location / "dependency-1.0.dist-info/RECORD"
            content = {
                name: (location / name).read_bytes() for name in proof._record(record.read_bytes())
            }
            record.write_bytes(record_bytes(content, "dependency-1.0.dist-info/RECORD"))
    elif failure == "unrecorded_payload":
        (location / "unrecorded.py").write_bytes(b"VALUE = 1\n")
    else:
        record = location / "dependency-1.0.dist-info/RECORD"
        content = {
            name: (location / name).read_bytes() for name in proof._record(record.read_bytes())
        }
        content["dependency-1.0.dist-info/INSTALLER"] = b"unreviewed installer\n"
        (record.parent / "INSTALLER").write_bytes(content["dependency-1.0.dist-info/INSTALLER"])
        record.write_bytes(record_bytes(content, "dependency-1.0.dist-info/RECORD"))
    with pytest.raises(ValueError, match="agent_runtime_"):
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))


def test_requires_dist_rejects_incompatible_declared_version(installation):
    report, wheels, expected, app, hashes = installation
    path = wheels["openai-agents"]
    content, root = wheel(path, "openai-agents", "0.24.0", ["dependency>=2"])
    location = Path(report["paths"]["purelib"])
    installed = {**content, root + "/INSTALLER": b"uv", root + "/REQUESTED": b""}
    installed[root + "/RECORD"] = record_bytes(installed, root + "/RECORD")
    for name, data in installed.items():
        (location / name).write_bytes(data)
    hashes["openai-agents"] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="agent_runtime_requirement"):
        proof.verify_installation(
            report, wheels, expected, app, hashes, owned_prefix=Path(report["prefix"])
        )


@pytest.mark.parametrize(
    "line",
    [
        "openai-agents>=0.24.0",
        "openai-agents==0.23.0",
        "openai-agents @ https://example.com/sdk.whl",
        "openai-agents==0.24.0 --hash=md5:abc",
        "openai-agents==0.24.0 --unknown=1",
    ],
)
def test_export_rejects_unpinned_or_unsupported(line):
    with pytest.raises(ValueError):
        proof.selected_requirements(line)


def test_export_selects_target_markers_and_requires_hashes():
    digest = "sha256:" + "a" * 64
    raw = f'openai-agents==0.24.0 \\\n    --hash={digest}\nnot-selected==1; python_version < "2" --hash={digest}\n'
    assert proof.selected_requirements(raw) == {"openai-agents": ("0.24.0", frozenset([digest]))}


def test_archive_rejects_unrecorded_payload(tmp_path):
    path = tmp_path / "demo-1.0-py3-none-any.whl"
    wheel(path, "demo", "1.0")
    with ZipFile(path, "a") as archive:
        archive.writestr("unexpected.py", "pass")
    with pytest.raises(ValueError, match="agent_runtime_record_members"):
        proof.wheel_contents(path)


def test_unsupported_os_does_not_use_weaker_consumer(monkeypatch):
    monkeypatch.setattr(proof.sys, "platform", "unsupported")
    with pytest.raises(RuntimeError, match="local proof not qualified"):
        proof.sandbox_prefix()


def test_uv_long_shebang_uses_exact_shell_launcher():
    executable = "/" + "a" * 130 + "/python"
    actual = proof._script("uvicorn.main", "main", executable)
    expected_prefix = f"#!/bin/sh\n'''exec' '{executable}' \"$0\" \"$@\"\n' '''\n".encode()
    assert actual.startswith(expected_prefix)
    assert actual.endswith(b"    sys.exit(main())\n")


@pytest.mark.parametrize("executable", ["/a b/python", "/a 'b/python", "/" + "ü" * 70 + "/python"])
def test_uv_shell_launcher_quotes_exact_executable(executable):
    import shlex

    launcher = proof._shebang(executable).splitlines()[1]
    assert shlex.split(launcher.removeprefix("'''exec' ").removesuffix(' "$0" "$@"')) == [
        executable
    ]


@pytest.mark.parametrize("bad", ["/python\nmalicious", "/python\0", "/python\r"])
def test_uv_shebang_rejects_injected_lines(bad):
    with pytest.raises(ValueError, match="agent_runtime_executable"):
        proof._shebang(bad)


@pytest.mark.parametrize("filename", ["direct_url.json", "uv_cache.json"])
def test_uv_local_wheel_metadata_is_exact(installation, filename):
    report, wheels, _, app, _ = installation
    root = Path(report["distributions"][0]["metadata_path"]).parent
    ctime = wheels[app].stat().st_ctime_ns
    document = {
        "direct_url.json": {"url": wheels[app].resolve().as_uri(), "archive_info": {}},
        "uv_cache.json": {
            "timestamp": {
                "secs_since_epoch": ctime // 1_000_000_000,
                "nanos_since_epoch": ctime % 1_000_000_000,
            },
            "commit": None,
            "tags": None,
            "env": {},
            "directories": {},
        },
    }[filename]
    (root / filename).write_text(json.dumps(document, separators=(",", ":")))
    location = root.parent
    content = {
        name: (location / name).read_bytes()
        for name in proof._record((root / "RECORD").read_bytes())
    }
    content[root.name + "/" + filename] = (root / filename).read_bytes()
    (root / "RECORD").write_bytes(record_bytes(content, root.name + "/RECORD"))
    assert (
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))[
            "distributions"
        ]
        == 3
    )


@pytest.mark.parametrize("failure", ["other_url", "cache_time", "cache_field", "dependency_cache"])
def test_uv_metadata_cannot_hide_unexpected_data(installation, failure):
    report, wheels, _, app, _ = installation
    index = -1 if failure == "dependency_cache" else 0
    root = Path(report["distributions"][index]["metadata_path"]).parent
    ctime = wheels[app].stat().st_ctime_ns
    filename = "direct_url.json" if failure == "other_url" else "uv_cache.json"
    document = (
        {"url": "file:///different.whl", "archive_info": {}}
        if failure == "other_url"
        else {
            "timestamp": {
                "secs_since_epoch": ctime // 1_000_000_000,
                "nanos_since_epoch": ctime % 1_000_000_000,
            },
            "commit": None,
            "tags": None,
            "env": {},
            "directories": {},
        }
    )
    if failure == "cache_time":
        document["timestamp"]["nanos_since_epoch"] += 1
    elif failure == "cache_field":
        document["unexpected"] = "must not be accepted"
    (root / filename).write_text(json.dumps(document, separators=(",", ":")))
    location = root.parent
    content = {
        name: (location / name).read_bytes()
        for name in proof._record((root / "RECORD").read_bytes())
    }
    content[root.name + "/" + filename] = (root / filename).read_bytes()
    (root / "RECORD").write_bytes(record_bytes(content, root.name + "/RECORD"))
    with pytest.raises(ValueError, match="agent_runtime_"):
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))


@pytest.mark.parametrize(
    "value", ["mcp.cli:app [cli]", "mcp.cli:app[cli]", "mcp.cli:app [one,two]"]
)
def test_uv_entrypoint_optional_labels_do_not_select_extras(value):
    content = {"demo.dist-info/entry_points.txt": f"[console_scripts]\nmcp = {value}\n".encode()}
    assert proof._entrypoints(content, "demo.dist-info") == {"mcp": ("mcp.cli", "app")}


@pytest.mark.parametrize(
    "value", ["mcp.cli:app [cli", "mcp.cli:app [cli; true]", "mcp.cli:app [cli] trailing"]
)
def test_uv_entrypoint_invalid_labels_fail_closed(value):
    content = {"demo.dist-info/entry_points.txt": f"[console_scripts]\nmcp = {value}\n".encode()}
    with pytest.raises(ValueError):
        proof._entrypoints(content, "demo.dist-info")


@pytest.mark.parametrize("encoded", [False, True])
def test_local_version_url_names_exact_retained_wheel(installation, encoded):
    report, wheels, _, app, _ = installation
    original = wheels[app]
    renamed = original.with_name("demo-1.0+local-py3-none-any.whl")
    original.rename(renamed)
    wheels[app] = renamed
    root = Path(report["distributions"][0]["metadata_path"]).parent
    url = renamed.resolve().as_uri()
    if not encoded:
        url = url.replace("%2B", "+")
    document = {"url": url, "archive_info": {}}
    name = root.name + "/direct_url.json"
    location = root.parent
    content = {
        member: (location / member).read_bytes()
        for member in proof._record((root / "RECORD").read_bytes())
    }
    content[name] = json.dumps(document, separators=(",", ":")).encode()
    (root / "direct_url.json").write_bytes(content[name])
    (root / "RECORD").write_bytes(record_bytes(content, root.name + "/RECORD"))
    assert (
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))[
            "distributions"
        ]
        == 3
    )


@pytest.mark.parametrize(
    "failure",
    [
        "scheme",
        "authority",
        "query",
        "fragment",
        "control",
        "wrong",
        "double",
        "escape",
        "fields",
        "duplicate",
        "archive",
        "single_slash",
    ],
)
def test_local_url_rejects_foreign_or_malformed_identity(tmp_path, failure):
    path = tmp_path / "demo+local.whl"
    url = path.as_uri()
    if failure == "scheme":
        url = url.replace("file:", "https:")
    elif failure == "authority":
        url = url.replace("file:///", "file://foreign/")
    elif failure == "query":
        url += "?"
    elif failure == "fragment":
        url += "#fragment"
    elif failure == "control":
        url = "\n" + url
    elif failure == "wrong":
        url += ".other"
    elif failure == "double":
        url = url.replace("%2B", "%252B")
    elif failure == "escape":
        url += "%GG"
    elif failure == "single_slash":
        url = url.replace("file:///", "file:/")
    document = {"url": url, "archive_info": {}}
    if failure == "fields":
        document["other"] = True
    if failure == "archive":
        document["archive_info"] = {"hash": "unverified"}
    raw = json.dumps(document, separators=(",", ":")).encode()
    if failure == "duplicate":
        raw = raw.replace(b'{"url":', b'{"url":"ignored","url":')
    assert not proof._local_wheel_url(raw, path)


def test_diagnostic_snapshot_retains_only_public_metadata_bytes(installation):
    report = installation[0]
    observed = proof.observe_installation(report, owned_prefix=Path(report["prefix"]))
    location = Path(report["paths"]["purelib"])
    payload = (location / "dependency.py").read_bytes()
    relative = "lib/dependency.py"
    assert observed["files"][relative]["identity"] == hashlib.sha256(payload).hexdigest()
    assert observed["files"][relative]["size"] == len(payload)
    assert relative not in observed["installer_metadata_base64"]
    record = "lib/dependency-1.0.dist-info/RECORD"
    assert (
        base64.b64decode(observed["installer_metadata_base64"][record])
        == (Path(report["prefix"]) / record).read_bytes()
    )


@pytest.mark.parametrize(
    "kind", ["report_escape", "symlink_file", "symlink_directory", "record_escape"]
)
def test_diagnostics_never_read_external_record_or_report_paths(installation, tmp_path, kind):
    report = installation[0]
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "INSTALLER").write_bytes(b"not a package file")
    root = Path(report["distributions"][0]["metadata_path"]).parent
    if kind == "report_escape":
        report["distributions"][0]["metadata_path"] = str(outside / "METADATA")
        with pytest.raises(ValueError):
            proof.observe_installation(report, owned_prefix=Path(report["prefix"]))
    elif kind == "symlink_file":
        (root / "INSTALLER").unlink()
        (root / "INSTALLER").symlink_to(outside / "INSTALLER")
        with pytest.raises(ValueError):
            proof.observe_installation(report, owned_prefix=Path(report["prefix"]))
    elif kind == "symlink_directory":
        alias = root.parent / "alias.dist-info"
        alias.symlink_to(outside, target_is_directory=True)
        report["distributions"][0]["metadata_path"] = str(alias / "METADATA")
        observed = proof.observe_installation(report, owned_prefix=Path(report["prefix"]))
        assert not any("alias.dist-info/" in p for p in observed["installer_metadata_base64"])
    else:
        (root / "RECORD").write_text("../../../outside/INSTALLER,,\n")
        observed = proof.observe_installation(report, owned_prefix=Path(report["prefix"]))
        assert not any("outside" in p for p in observed["files"])


def test_mismatch_exposes_bounded_hashes_not_payloads(installation):
    report = installation[0]
    root = Path(report["distributions"][0]["metadata_path"]).parent
    content = {
        name: (root.parent / name).read_bytes()
        for name in proof._record((root / "RECORD").read_bytes())
    }
    content[root.name + "/INSTALLER"] = b"unexpected public metadata"
    (root / "INSTALLER").write_bytes(content[root.name + "/INSTALLER"])
    (root / "RECORD").write_bytes(record_bytes(content, root.name + "/RECORD"))
    with pytest.raises(proof.InstallationMismatch) as caught:
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))
    details = caught.value.details
    assert details["distribution"] == "demo" and details["relative_file"].endswith("/INSTALLER")
    assert details["expected_sha256"] == hashlib.sha256(b"uv").hexdigest()
    assert details["observed_size"] == len(b"unexpected public metadata")
    assert "unexpected public metadata" not in json.dumps(details)


def test_diagnostic_file_budget_precedes_hashing(installation, monkeypatch):
    monkeypatch.setattr(proof, "MAX_WHEEL", 1)
    with pytest.raises(ValueError, match="agent_runtime_installed_budget"):
        proof.observe_installation(installation[0], owned_prefix=Path(installation[0]["prefix"]))


@pytest.mark.parametrize("owner", ["observer", "verifier"])
def test_changed_report_prefix_fails_before_any_read(installation, tmp_path, monkeypatch, owner):
    report = installation[0]
    owned = Path(report["prefix"])
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    report["prefix"] = str(foreign)

    def forbid(*args, **kwargs):
        raise AssertionError("foreign tree was read")

    monkeypatch.setattr(proof, "environment_files", forbid)
    monkeypatch.setattr(Path, "read_bytes", forbid)
    monkeypatch.setattr(Path, "open", forbid)
    with pytest.raises(ValueError, match="agent_runtime_owned_prefix"):
        if owner == "observer":
            proof.observe_installation(report, owned_prefix=owned)
        else:
            proof.verify_installation(*installation, owned_prefix=owned)


def test_uv_environment_lock_is_exact_generated_file(installation):
    lock = Path(installation[0]["prefix"]) / ".lock"
    lock.write_bytes(b"")
    lock.chmod(0o666)
    assert (
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))[
            "distributions"
        ]
        == 3
    )


@pytest.mark.parametrize("failure", ["nonempty", "symlink", "othername", "mode", "special_mode"])
def test_uv_environment_lock_has_no_broad_file_exemption(installation, tmp_path, failure):
    lock = Path(installation[0]["prefix"]) / (".other-lock" if failure == "othername" else ".lock")
    if failure == "symlink":
        outside = tmp_path / "empty"
        outside.write_bytes(b"")
        lock.symlink_to(outside)
    else:
        lock.write_bytes(b"unexpected" if failure == "nonempty" else b"")
        lock.chmod(0o644 if failure == "mode" else 0o4666 if failure == "special_mode" else 0o666)
    with pytest.raises(ValueError, match="agent_runtime_"):
        proof.verify_installation(*installation, owned_prefix=Path(installation[0]["prefix"]))
