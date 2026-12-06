"""Raw-lock projection and independent archive/installed-consumer refusals."""

from __future__ import annotations

import importlib.util
import io
import os
import tarfile
from pathlib import Path
from zipfile import ZipFile

import pytest
from setuptools import Distribution
from setuptools.errors import FileError


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROJECT = Path(__file__).resolve().parents[2]
build = load("runtime_lock_build", PROJECT / "src/_aep_build.py")
smoke = load("runtime_lock_smoke", PROJECT / "scripts/smoke-wheel.py")


@pytest.fixture
def command(tmp_path, monkeypatch):
    root = tmp_path / "project"
    package = root / "src/ai_support"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("VALUE = 1\n")
    (root / "uv.lock").write_bytes(b"version = 1\r\n# exact bytes\n")
    monkeypatch.setattr(build, "_ROOT", root)
    monkeypatch.chdir(root)
    dist = Distribution(
        {
            "packages": ["ai_support"],
            "package_dir": {"": str(root / "src")},
            "include_package_data": False,
        }
    )
    dist.script_name = str(root / "setup.py")
    result = build.BuildPy(dist)
    result.build_lib = str(tmp_path / "build")
    result.ensure_finalized()
    return result, root, Path(result.build_lib) / build._RESOURCE


@pytest.mark.parametrize("value", [b"v=1\r\n", b"\xff\x00\r\n", b"x" * (1024 * 1024)])
def test_exact_raw_bytes_and_source_immutability(command, value):
    item, root, output = command
    (root / "uv.lock").write_bytes(value)
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    item.run()
    assert output.read_bytes() == value
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    assert not (Path(item.build_lib) / "_aep_build.py").exists()


@pytest.mark.parametrize("invalid", ["missing", "empty", "large", "symlink", "directory", "fifo"])
def test_unsafe_source_refused_before_output(command, invalid):
    item, root, output = command
    source = root / "uv.lock"
    source.unlink()
    if invalid == "empty":
        source.touch()
    elif invalid == "large":
        source.write_bytes(b"x" * (1024 * 1024 + 1))
    elif invalid == "symlink":
        target = root / "other"
        target.write_bytes(b"v=1")
        source.symlink_to(target)
    elif invalid == "directory":
        source.mkdir()
    elif invalid == "fifo":
        os.mkfifo(source)
    with pytest.raises(FileError, match="^agent_runtime_lock_input$"):
        item.run()
    assert not output.exists()
    assert not Path(item.build_lib).exists()


def test_overwrites_newer_output_and_replaces_leaf_symlink(command, tmp_path):
    item, root, output = command
    output.parent.mkdir(parents=True)
    output.write_bytes(b"stale")
    os.utime(output, (4102444800, 4102444800))
    item.run()
    assert output.read_bytes() == (root / "uv.lock").read_bytes()
    outside = tmp_path / "outside"
    outside.write_bytes(b"untouched")
    output.unlink()
    output.symlink_to(outside)
    item.run()
    assert not output.is_symlink()
    assert output.read_bytes() == (root / "uv.lock").read_bytes()
    assert outside.read_bytes() == b"untouched"


@pytest.mark.parametrize("parent", ["root", "package", "data"])
def test_symlink_parent_cannot_redirect_any_build_write(command, tmp_path, parent):
    item, _, output = command
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sentinel").write_bytes(b"unchanged")
    target = {"root": Path(item.build_lib), "package": output.parent.parent, "data": output.parent}[
        parent
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(outside, target_is_directory=True)
    with pytest.raises(FileError, match="^agent_runtime_lock_output$"):
        item.run()
    assert sorted(p.name for p in outside.iterdir()) == ["sentinel"]
    assert (outside / "sentinel").read_bytes() == b"unchanged"


def test_symlink_build_ancestor_cannot_redirect_any_write(command, tmp_path):
    item, _, _ = command
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sentinel").write_bytes(b"unchanged")
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    item.build_lib = str(alias / "lib")
    with pytest.raises(FileError, match="^agent_runtime_lock_output$"):
        item.run()
    assert sorted(p.name for p in outside.iterdir()) == ["sentinel"]
    assert (outside / "sentinel").read_bytes() == b"unchanged"


@pytest.mark.parametrize("existing", [False, True])
def test_dry_run_does_not_write(command, existing):
    item, _, output = command
    if existing:
        output.parent.mkdir(parents=True)
        output.write_bytes(b"existing")
    item.dry_run = True
    item.run()
    assert output.read_bytes() == b"existing" if existing else not output.exists()


def test_declared_inputs_outputs_do_not_need_execution(command):
    item, _, output = command
    assert {"uv.lock", "src/_aep_build.py"} <= set(item.get_source_files())
    assert str(output) in item.get_outputs()
    assert str(output) not in item.get_output_mapping()
    assert not output.exists()


def test_editable_does_not_project_or_require_lock(command):
    item, root, output = command
    (root / "uv.lock").unlink()
    item.editable_mode = True
    item.run()
    assert str(output) not in item.get_outputs()
    assert not output.exists()
    assert not (root / "src/ai_support/data").exists()


def archives(
    tmp_path,
    content=b"version=1\r\n",
    *,
    source=None,
    wheel=None,
    hook=True,
    source_copy=False,
    wheel_hook=False,
):
    tar = tmp_path / "source.tar.gz"
    whl = tmp_path / "application.whl"
    with tarfile.open(tar, "w:gz") as archive:
        members = {"pkg/uv.lock": content if source is None else source}
        if hook:
            members["pkg/src/_aep_build.py"] = b"# hook\n"
        if source_copy:
            members["pkg/src/ai_support/" + smoke.RUNTIME_LOCK] = content
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    with ZipFile(whl, "w") as archive:
        archive.writestr("ai_support/" + smoke.RUNTIME_LOCK, content if wheel is None else wheel)
        if wheel_hook:
            archive.writestr("_aep_build.py", b"# not runtime\n")
    return tar, whl, content


def test_raw_archive_parity(tmp_path):
    source, wheel, content = archives(tmp_path)
    result = smoke.verify_lock_archives(source, wheel, content)
    assert result["source_sha256"] == result["sdist_sha256"] == result["wheel_sha256"]
    assert result["size"] == len(content)
    smoke.verify_source_archive(source, "package")


@pytest.mark.parametrize(
    "change",
    [
        {"source": b"version=1\n"},
        {"wheel": b"version=1\n"},
        {"hook": False},
        {"source_copy": True},
        {"wheel_hook": True},
    ],
)
def test_archive_refusals(tmp_path, change):
    source, wheel, content = archives(tmp_path, **change)
    with pytest.raises(RuntimeError, match="runtime lock"):
        smoke.verify_lock_archives(source, wheel, content)


@pytest.mark.parametrize("value", [b"", b"x" * (1024 * 1024 + 1), "text"])
def test_archive_expected_input_bounds(tmp_path, value):
    source, wheel, _ = archives(tmp_path)
    with pytest.raises(RuntimeError, match="runtime lock source"):
        smoke.verify_lock_archives(source, wheel, value)


def test_installed_consumer_compares_raw_bytes(tmp_path, monkeypatch):
    import importlib.resources
    import json
    import sys

    prefix = tmp_path / "installed"
    resource = prefix / "ai_support/data/agent-runtime.uv.lock"
    resource.parent.mkdir(parents=True)
    resource.write_bytes(b"exact\r\n")
    expected = tmp_path / "expected"
    expected.write_bytes(b"exact\r\n")
    report = tmp_path / "report.json"
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(importlib.resources, "files", lambda _: prefix / "ai_support")
    monkeypatch.setattr(
        sys,
        "argv",
        ["consumer", json.dumps(["ai_support", smoke.RUNTIME_LOCK, str(expected), str(report)])],
    )
    exec(smoke.VERIFY_LOCK, {})
    assert json.loads(report.read_bytes())["size"] == 7
    resource.write_bytes(b"exact\n")
    report.unlink()
    with pytest.raises(AssertionError, match="runtime lock mismatch"):
        exec(smoke.VERIFY_LOCK, {})
    assert not report.exists()
