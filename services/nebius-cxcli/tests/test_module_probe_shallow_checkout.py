"""Git module sources are fetched shallowly once per repository, not cloned per module."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from nebius_cxcli import runtime_introspection as ri

SOURCE = "git::https://example.com/org/repo.git//modules/{name}?ref=v1"


@pytest.fixture(autouse=True)
def _fresh_caches():
    ri._module_inspection_path.cache_clear()
    ri._shallow_git_checkout.cache_clear()
    yield
    ri._module_inspection_path.cache_clear()
    ri._shallow_git_checkout.cache_clear()
    ri._cleanup_module_probe_roots()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (SOURCE.format(name="vpc"), ("https://example.com/org/repo.git", "v1", "modules/vpc")),
        ("git::https://example.com/org/repo.git?ref=v1", None),
        ("git::https://example.com/org/repo.git//modules/vpc", None),
        ("git::https://example.com/org/repo.git//modules/vpc?ref=v1&depth=1", None),
        ("./modules/vpc", None),
    ],
)
def test_only_plain_ref_pinned_git_subdirectory_sources_are_split(source, expected):
    assert ri._git_module_source_parts(source) == expected


def test_modules_of_one_repository_share_a_single_shallow_fetch(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, *, cwd, **_kwargs):
        commands.append(command[1:])
        if command[1] == "checkout":
            for name in ("vpc", "mk8s"):
                (Path(cwd) / "modules" / name).mkdir(parents=True)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ri.shutil, "which", lambda _name: "/usr/bin/git")
    monkeypatch.setattr(ri.subprocess, "run", fake_run)
    monkeypatch.setattr(
        ri, "resolve_terraform_binary", lambda: pytest.fail("Terraform probe must not run")
    )

    first, first_error = ri._module_inspection_path(SOURCE.format(name="vpc"))
    second, second_error = ri._module_inspection_path(SOURCE.format(name="mk8s"))

    assert (first_error, second_error) == (None, None)
    assert Path(first).name == "vpc" and Path(second).name == "mk8s"
    assert Path(first).parents[1] == Path(second).parents[1]
    assert [command[0] for command in commands] == [
        "init",
        "remote",
        "sparse-checkout",
        "fetch",
        "checkout",
    ]
    assert commands[1] == ["remote", "add", "--", "origin", "https://example.com/org/repo.git"]
    # Only the folder holding the modules is checked out, and no other file is downloaded.
    assert commands[2] == ["sparse-checkout", "set", "--cone", "--", "modules"]
    assert commands[3] == [
        "fetch",
        "--quiet",
        "--depth",
        "1",
        "--filter=blob:none",
        "--",
        "origin",
        "v1",
    ]


def test_failed_shallow_fetch_falls_back_to_the_terraform_probe(monkeypatch):
    def failing_git(command, **_kwargs):
        raise subprocess.CalledProcessError(128, command)

    monkeypatch.setattr(ri.shutil, "which", lambda _name: "/usr/bin/git")
    monkeypatch.setattr(ri.subprocess, "run", failing_git)
    reached = []

    def terraform_binary():
        reached.append("terraform")
        raise RuntimeError("no terraform in this test")

    monkeypatch.setattr(ri, "resolve_terraform_binary", terraform_binary)

    path, error = ri._module_inspection_path(SOURCE.format(name="vpc"))

    assert path is None and "terraform is required" in error
    assert reached == ["terraform"]
    assert not ri._MODULE_PROBE_ROOTS
