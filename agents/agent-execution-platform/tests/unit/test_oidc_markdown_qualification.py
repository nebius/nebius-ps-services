"""Exact documentation-tool inventory and explicit current runtime qualification."""

from __future__ import annotations

import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT = Path(__file__).resolve().parents[2]
DRIVER = PROJECT / "tests/fixtures/oidc_login/check.py"
MANIFEST = PROJECT / "tests/fixtures/oidc_login/markdown-tool.json"


@pytest.fixture
def gate():
    spec = importlib.util.spec_from_file_location("markdown_qualification_gate", DRIVER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def actual_inventory_tree(tmp_path_factory):
    """Use every original row; payload digests are a mocked unit boundary only."""
    root = tmp_path_factory.mktemp("markdown-inventory")
    package = root / "package"
    tool = json.loads(MANIFEST.read_bytes())
    for row in tool["package_inventory"]:
        path = package / row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if row["kind"] == "symlink":
            path.symlink_to(row["target"])
        else:
            path.write_bytes(b"")
            path.chmod(row["mode"])
    runtime = root / "node"
    runtime.write_bytes(b"unit-runtime")
    return package, runtime, tool


def test_original_manifest_order_does_not_reject_identical_complete_inventory(
    gate, actual_inventory_tree, monkeypatch
):
    package, runtime, tool = actual_inventory_tree
    assert len(tool["package_inventory"]) == 1403
    assert tool["package_inventory"] != sorted(
        tool["package_inventory"], key=lambda row: row["path"]
    )
    rows = {row["path"]: row for row in tool["package_inventory"]}
    entry = package / tool["entry_relative"]

    def file_identity(path, _limit):
        if path == runtime:
            return tool["node_sha256"], 12, 0o755
        row = rows[path.relative_to(package).as_posix()]
        return row["sha256"], row["bytes"], row["mode"]

    monkeypatch.setattr(gate, "file_sha256", file_identity)
    monkeypatch.setattr(
        gate.shutil, "which", lambda name: str(runtime if name == "node" else entry)
    )
    # Isolate inventory ordering from the separately qualified runtime transition.
    monkeypatch.setattr(
        gate,
        "CURRENT_MARKDOWN_NODE",
        {
            "original_manifest_sha256": gate.digest(MANIFEST.read_bytes()),
            "original_node_sha256": tool["node_sha256"],
            "sha256": tool["node_sha256"],
            "version": "v26.13.1",
            "platform": "darwin",
            "architecture": "arm64",
        },
        raising=False,
    )
    monkeypatch.setattr(
        gate.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=b'{"version":"v26.13.1","platform":"darwin","arch":"arm64"}\n',
            stderr=b"",
        ),
    )
    assert gate.markdown_tool(
        PROJECT, {"markdownlint_file": "tests/fixtures/oidc_login/markdown-tool.json"}
    ) == str(entry)


def test_original_inventory_mapping_preserves_every_row(gate):
    tool = json.loads(MANIFEST.read_bytes())
    rows = tool["package_inventory"]
    expected = gate.markdown_inventory(rows)
    assert len(expected) == 1403
    assert gate.markdown_inventory(list(reversed(rows))) == expected
    assert gate.digest(gate.encode(rows)) == tool["package_tree_sha256"]


def file_row():
    return {
        "path": "node_modules/pkg/index.js",
        "kind": "file",
        "bytes": 10,
        "mode": 0o644,
        "sha256": "a" * 64,
    }


@pytest.mark.parametrize(
    "path",
    [
        "",
        ".",
        "../outside",
        "/absolute",
        "pkg/../file",
        "pkg//file",
        "pkg/./file",
        "pkg\\file",
        "nul\0path",
        "bad\npath",
        "\ud800",
    ],
)
def test_unsafe_inventory_paths_are_rejected(gate, path):
    row = file_row()
    row["path"] = path
    with pytest.raises(gate.DriverError, match="inventory-path"):
        gate.markdown_inventory([row])


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "directory"),
        ("bytes", True),
        ("bytes", -1),
        ("bytes", 1024 * 1024 + 1),
        ("mode", True),
        ("mode", 0o4755),
        ("sha256", "a" * 63),
        ("sha256", "A" * 64),
        ("extra", 1),
    ],
)
def test_malformed_closed_file_rows_are_rejected(gate, field, value):
    row = file_row()
    row[field] = value
    with pytest.raises(gate.DriverError):
        gate.markdown_inventory([row])


@pytest.mark.parametrize(
    "target", ["", "/absolute", "../../../outside", "bad\\path", "bad\0path", "bad\udfff"]
)
def test_unsafe_link_targets_are_rejected(gate, target):
    with pytest.raises(gate.DriverError, match="inventory-link"):
        gate.markdown_inventory(
            [{"path": "node_modules/.bin/cli", "kind": "symlink", "target": target}]
        )


def test_safe_parent_relative_link_stays_exact(gate):
    row = {"path": "node_modules/.bin/cli", "kind": "symlink", "target": "../pkg/cli.js"}
    assert gate.markdown_inventory([row]) == {row["path"]: row}


@pytest.mark.parametrize("different", [False, True])
def test_duplicate_path_is_never_collapsed(gate, different):
    first = file_row()
    second = {**first, "sha256": "b" * 64} if different else dict(first)
    with pytest.raises(gate.DriverError, match="inventory-path"):
        gate.markdown_inventory([first, second])


@pytest.mark.parametrize("rows", [None, {}, [], [None], [file_row()] * 4097])
def test_inventory_shape_and_count_are_bounded(gate, rows):
    with pytest.raises(gate.DriverError):
        gate.markdown_inventory(rows)


@pytest.fixture
def configured_tool(gate, actual_inventory_tree, monkeypatch):
    package, runtime, tool = actual_inventory_tree
    entry = package / tool["entry_relative"]
    rows = {row["path"]: deepcopy(row) for row in tool["package_inventory"]}
    state = {"node_sha256": gate.CURRENT_MARKDOWN_NODE["sha256"], "calls": []}

    def file_identity(path, _limit):
        if path == runtime:
            return state["node_sha256"], 12, 0o755
        row = rows[path.relative_to(package).as_posix()]
        return row["sha256"], row["bytes"], row["mode"]

    def run(argv, **kwargs):
        state["calls"].append((argv, kwargs))
        if state.get("drift_after_exec"):
            state["node_sha256"] = "c" * 64
        return SimpleNamespace(
            returncode=state.get("exit", 0),
            stderr=state.get("stderr", b""),
            stdout=state.get(
                "stdout", b'{"version":"v26.13.1","platform":"darwin","arch":"arm64"}\n'
            ),
        )

    monkeypatch.setattr(gate, "file_sha256", file_identity)
    monkeypatch.setattr(
        gate.shutil, "which", lambda name: str(runtime if name == "node" else entry)
    )
    monkeypatch.setattr(gate.subprocess, "run", run)
    return SimpleNamespace(
        package=package,
        runtime=runtime,
        entry=entry,
        tool=tool,
        rows=rows,
        state=state,
        call=lambda: gate.markdown_tool(
            PROJECT, {"markdownlint_file": "tests/fixtures/oidc_login/markdown-tool.json"}
        ),
    )


def test_only_current_runtime_has_exact_version_platform_architecture(gate, configured_tool):
    control = configured_tool
    assert control.call() == str(control.entry)
    assert gate.CURRENT_MARKDOWN_NODE["sha256"] != control.tool["node_sha256"]
    assert len(control.state["calls"]) == 1
    argv, kwargs = control.state["calls"][0]
    assert argv[0] == str(control.runtime) and argv[1] == "-p"
    assert kwargs["timeout"] == 10 and kwargs["env"] == {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


@pytest.mark.parametrize("which", ["historical", "unknown"])
def test_old_or_unknown_node_is_rejected_before_execution(gate, configured_tool, which):
    control = configured_tool
    control.state["node_sha256"] = (
        control.tool["node_sha256"] if which == "historical" else "b" * 64
    )
    with pytest.raises(gate.DriverError, match="runtime-identity"):
        control.call()
    assert not control.state["calls"]


@pytest.mark.parametrize(
    "identity",
    [
        {"version": "v26.14.0", "platform": "darwin", "arch": "arm64"},
        {"version": "v26.13.1", "platform": "linux", "arch": "arm64"},
        {"version": "v26.13.1", "platform": "darwin", "arch": "x64"},
        {"version": "v26.13.1", "platform": "darwin", "arch": "arm64", "extra": 1},
    ],
)
def test_runtime_identity_cannot_change(gate, configured_tool, identity):
    configured_tool.state["stdout"] = json.dumps(identity).encode()
    with pytest.raises(gate.DriverError, match="current-runtime-binding"):
        configured_tool.call()


@pytest.mark.parametrize(
    "field,value",
    [("exit", 1), ("stderr", b"unexpected"), ("stdout", b"not-json"), ("stdout", b"x" * 1025)],
)
def test_failed_or_unbounded_runtime_observation_is_rejected(gate, configured_tool, field, value):
    configured_tool.state[field] = value
    with pytest.raises(gate.DriverError, match="runtime-observation"):
        configured_tool.call()


def test_runtime_drift_during_observation_is_rejected(gate, configured_tool):
    configured_tool.state["drift_after_exec"] = True
    with pytest.raises(gate.DriverError, match="current-runtime-binding"):
        configured_tool.call()


@pytest.mark.parametrize("field,value", [("sha256", "b" * 64), ("bytes", 42), ("mode", 0o600)])
def test_same_path_package_payload_changes_are_rejected(gate, configured_tool, field, value):
    configured_tool.rows["package.json"][field] = value
    with pytest.raises(gate.DriverError, match="package-identity"):
        configured_tool.call()
    assert not configured_tool.state["calls"]


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_package_members_cannot_be_removed_or_added(gate, configured_tool, monkeypatch, change):
    original_walk = gate.os.walk

    def walk(*args, **kwargs):
        for parent, directories, files in original_walk(*args, **kwargs):
            if Path(parent) == configured_tool.package:
                files = (
                    [name for name in files if name != "package.json"]
                    if change == "missing"
                    else files
                )
            yield parent, directories, files

    extra = configured_tool.package / "unexpected.js"
    if change == "extra":
        extra.write_bytes(b"")
        configured_tool.rows[extra.name] = {**file_row(), "path": extra.name}
    monkeypatch.setattr(gate.os, "walk", walk)
    try:
        with pytest.raises(gate.DriverError):
            configured_tool.call()
    finally:
        if change == "extra":
            extra.unlink()


def test_link_target_change_is_rejected(gate, configured_tool, monkeypatch):
    original = gate.os.readlink
    target = next(
        row for row in configured_tool.tool["package_inventory"] if row["kind"] == "symlink"
    )
    monkeypatch.setattr(
        gate.os,
        "readlink",
        lambda path, **kwargs: (
            "../changed.js"
            if Path(path) == configured_tool.package / target["path"]
            else original(path, **kwargs)
        ),
    )
    with pytest.raises(gate.DriverError, match="package-identity"):
        configured_tool.call()


def test_original_manifest_drift_cannot_replace_qualification(gate, tmp_path):
    path = tmp_path / "manifest.json"
    path.write_bytes(MANIFEST.read_bytes() + b"\n")
    with pytest.raises(gate.DriverError, match="original-manifest-binding"):
        gate.markdown_tool(tmp_path, {"markdownlint_file": "manifest.json"})
