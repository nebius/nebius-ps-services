"""Source and image-binding controls; native fixture qualification is separate."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

PATH = Path(__file__).resolve().parents[1] / "fixtures/domain_image/prepare.py"
spec = importlib.util.spec_from_file_location("domain_image_preparation", PATH)
assert spec is not None and spec.loader is not None
preparation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preparation)


@pytest.fixture
def source(tmp_path, monkeypatch):
    for name in preparation.SOURCE_FILES:
        (tmp_path / name).write_bytes((PATH.parent / name).read_bytes())
    monkeypatch.setattr(preparation, "ROOT", tmp_path)
    monkeypatch.setattr(preparation, "RECEIPTS", tmp_path / "receipts")
    return tmp_path


def test_source_identity_binds_every_declared_input(source):
    first = preparation.inputs()[2]
    path = source / "Dockerfile"
    path.write_bytes(path.read_bytes() + b"\n# changed build input\n")
    assert preparation.inputs()[2] != first
    path = source / "prepare.py"
    before = preparation.inputs()[2]
    path.write_bytes(path.read_bytes() + b"\n# changed verification owner\n")
    assert preparation.inputs()[2] != before


@pytest.mark.parametrize("change", ["base", "platform", "duplicate", "path", "digest", "module"])
def test_malformed_or_unpinned_inputs_fail_closed(source, change):
    path = source / "dependencies.json"
    value = json.loads(path.read_bytes())
    if change == "base":
        value["builder_image"] = "docker.io/library/golang:latest"
    elif change == "platform":
        value["platform"] = "linux/amd64"
    elif change == "duplicate":
        value["packages"].append(value["packages"][0])
    elif change == "path":
        value["packages"][0]["name"] = "../escape"
    elif change == "digest":
        value["packages"][0]["sha256"] = "unknown"
    else:
        value["modules"][0]["version"] = "latest"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        preparation.inputs()


def image_result(identity, *, image="sha256:" + "1" * 64, architecture="arm64"):
    return SimpleNamespace(
        returncode=0,
        stderr="",
        stdout=json.dumps(
            [
                {
                    "Id": image,
                    "Os": "linux",
                    "Architecture": architecture,
                    "Config": {
                        "Labels": {preparation.LABEL: identity, preparation.OWNER: "a" * 32}
                    },
                }
            ]
        ),
    )


def test_runtime_resolves_only_current_source_bound_immutable_image(source, monkeypatch):
    identity = preparation.inputs()[2]
    preparation.write_receipt(identity, "sha256:" + "1" * 64, "a" * 32)
    calls = []

    def fake_docker(*arguments, **_options):
        calls.append(arguments)
        return image_result(identity)

    monkeypatch.setattr(preparation, "docker", fake_docker)
    assert preparation.require_image() == "sha256:" + "1" * 64
    assert calls == [("image", "inspect", "aep-domain-fixture:" + identity)]


def test_source_change_during_image_resolution_is_rejected(source, monkeypatch):
    identity = preparation.inputs()[2]
    preparation.write_receipt(identity, "sha256:" + "1" * 64, "a" * 32)

    def racing_inspect(*_arguments, **_options):
        path = source / "Dockerfile"
        path.write_bytes(path.read_bytes() + b"\n# concurrent change\n")
        return image_result(identity)

    monkeypatch.setattr(preparation, "docker", racing_inspect)
    with pytest.raises(RuntimeError, match="changed during resolution"):
        preparation.require_image()


@pytest.mark.parametrize(
    "defect", ["old_source", "wrong_platform", "mutable_id", "absent", "retagged_derivative"]
)
def test_missing_or_unbound_image_never_builds_implicitly(source, monkeypatch, defect):
    identity = preparation.inputs()[2]
    preparation.write_receipt(identity, "sha256:" + "1" * 64, "a" * 32)
    result = image_result(identity)
    if defect == "old_source":
        result = image_result("0" * 64)
    elif defect == "wrong_platform":
        result = image_result(identity, architecture="amd64")
    elif defect == "mutable_id":
        result = image_result(identity, image="fixture:latest")
    elif defect == "retagged_derivative":
        # Both source and owner labels survive FROM, but the content ID changes.
        result = image_result(identity, image="sha256:" + "2" * 64)
    else:
        result = SimpleNamespace(returncode=1, stdout="", stderr="No such image")
    calls = []

    def fake_docker(*arguments, **_options):
        calls.append(arguments)
        return result

    monkeypatch.setattr(preparation, "docker", fake_docker)
    with pytest.raises(RuntimeError):
        preparation.require_image()
    assert len(calls) == 1 and calls[0][:2] == ("image", "inspect")


def test_labels_without_a_preparation_receipt_are_insufficient(source, monkeypatch):
    monkeypatch.setattr(preparation, "docker", lambda *_args, **_kwargs: pytest.fail("No receipt"))
    with pytest.raises(RuntimeError, match="receipt is absent"):
        preparation.require_image()


@pytest.mark.parametrize("change", ["world_readable", "symlink", "wrong_identity"])
def test_unsafe_or_substituted_receipt_is_rejected(source, change):
    identity = preparation.inputs()[2]
    preparation.write_receipt(identity, "sha256:" + "1" * 64, "a" * 32)
    path = preparation.receipt_path(identity)
    if change == "world_readable":
        path.chmod(0o644)
    elif change == "symlink":
        target = path.with_suffix(".other")
        path.rename(target)
        path.symlink_to(target)
    else:
        value = json.loads(path.read_text())
        value["inputs_sha256"] = "0" * 64
        path.write_text(json.dumps(value))
    with pytest.raises(RuntimeError):
        preparation.read_receipt(identity)


def test_ambient_remote_builder_cannot_override_verified_local_daemon(tmp_path, monkeypatch):
    endpoint = tmp_path / "mock-local.sock"
    endpoint.touch()
    monkeypatch.setenv("DOCKER_HOST", "unix://" + str(endpoint))
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("BUILDX_BUILDER", "configured-remote-builder")
    monkeypatch.setenv("BUILDKIT_HOST", "tcp://builder.example.invalid:1234")
    monkeypatch.setenv("DOCKER_BUILDKIT", "0")
    # The transport is a unit seam; this test exercises child selection only.
    monkeypatch.setattr(preparation.stat, "S_ISSOCK", lambda _mode: True)
    calls = []

    def capture(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(preparation.subprocess, "run", capture)
    preparation.docker("build", "/fixture-context")
    command, options = calls[0]
    assert command[3:6] == ["build", "--builder", "default"]
    assert "BUILDX_BUILDER" not in options["env"]
    assert "BUILDKIT_HOST" not in options["env"]
    assert options["env"]["DOCKER_BUILDKIT"] == "1"


@pytest.mark.parametrize("body", [b"changed", b"expected plus extra"])
def test_substituted_or_oversized_package_is_not_written(tmp_path, monkeypatch, body):
    expected = b"expected"
    stream = io.BytesIO(body)
    stream.url = "https://snapshot.debian.org/archive/debian/input.deb"
    opener = SimpleNamespace(open=lambda *_args, **_kwargs: stream)
    monkeypatch.setattr(preparation.urllib.request, "build_opener", lambda *_args: opener)
    destination = tmp_path / "input.deb"
    with pytest.raises(RuntimeError, match="bytes differ"):
        preparation.download(
            {
                "url": stream.url,
                "size": len(expected),
                "sha256": hashlib.sha256(expected).hexdigest(),
            },
            destination,
        )
    assert not destination.exists()


@pytest.mark.parametrize("url", ["http://snapshot.debian.org/file", "https://example.invalid/file"])
def test_redirect_is_rejected_before_another_destination_is_contacted(url):
    with pytest.raises(RuntimeError, match="pinned source"):
        preparation.SnapshotRedirects().redirect_request(None, None, 302, "", {}, url)


def test_probe_cleanup_never_stops_a_different_owner(monkeypatch):
    calls = []

    def foreign_container(*arguments, **_options):
        calls.append(arguments)
        if arguments[0] == "run":
            raise RuntimeError("Synthetic probe failure")
        return SimpleNamespace(returncode=0, stdout=json.dumps({preparation.OWNER: "b" * 32}))

    monkeypatch.setattr(preparation, "docker", foreign_container)
    with pytest.raises(RuntimeError, match="cleanup ownership differs"):
        preparation.verify_binaries("sha256:" + "1" * 64, {}, "a" * 32)
    assert [row[0] for row in calls] == ["run", "container"]
    assert calls[1][:2] == ("container", "inspect")
