from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from nebius_cxcli import terraform_module_mirror as mirror


def _git(cwd: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    """A repository with two module folders and a large unrelated folder on two refs."""
    repo = tmp_path / "remote"
    (repo / "platform-infra/modules/alpha").mkdir(parents=True)
    (repo / "platform-infra/modules/alpha/main.tf").write_text("# alpha on main\n")
    (repo / "VERSION").write_text("1\n")
    (repo / "courses").mkdir()
    (repo / "courses/video.bin").write_bytes(b"x" * 4096)
    _git(repo, "init", "--quiet", "--initial-branch", "main")
    _git(repo, "add", "--all")
    _git(repo, "commit", "--quiet", "--message", "main")
    _git(repo, "checkout", "--quiet", "-b", "release")
    (repo / "platform-infra/modules/alpha/main.tf").write_text("# alpha on release\n")
    _git(repo, "commit", "--quiet", "--all", "--message", "release")
    _git(repo, "checkout", "--quiet", "main")
    return repo


def _infra(tmp_path: Path, *sources: str) -> Path:
    infra = tmp_path / "infra"
    infra.mkdir()
    blocks = [
        f'module "m{index}" {{\n  source = "{source}"\n}}\n' for index, source in enumerate(sources)
    ]
    (infra / "main.tf").write_text("\n".join(blocks))
    return infra


def test_requests_group_git_sources_and_skip_commit_ids_and_local_paths(tmp_path: Path) -> None:
    infra = _infra(
        tmp_path,
        "git::https://example.invalid/org/repo.git//platform-infra/modules/a?ref=main",
        "git::https://example.invalid/org/repo.git//platform-infra/modules/b?ref=main",
        "git::https://example.invalid/org/repo.git//other/modules/c?ref=v1.2.3",
        "git::https://example.invalid/org/pinned.git//modules/d?ref=main",
        "git::https://example.invalid/org/pinned.git//modules/e?ref=0123abcd",
        "../local/module",
    )

    # A repository with any commit-pinned module is not mirrored at all.
    assert mirror.git_module_requests(infra) == {
        "https://example.invalid/org/repo.git": {"main": {"platform-infra"}, "v1.2.3": {"other"}}
    }


def test_mirror_serves_each_ref_without_unrelated_folders(tmp_path: Path, remote: Path) -> None:
    url = remote.as_uri()
    infra = _infra(
        tmp_path,
        f"git::{url}//platform-infra/modules/alpha?ref=main",
        f"git::{url}//platform-infra/modules/alpha?ref=release",
    )

    with mirror.git_module_mirror_env(infra) as env:
        assert env["GIT_CONFIG_COUNT"] == "1"
        assert env["GIT_CONFIG_VALUE_0"] == url
        mirror_path = Path(env["GIT_CONFIG_KEY_0"].removeprefix("url.").removesuffix(".insteadOf"))
        for ref, expected in (("main", "# alpha on main\n"), ("release", "# alpha on release\n")):
            # The same two commands Terraform runs for a Git module source.
            clone = tmp_path / f"clone-{ref}"
            subprocess.run(
                ["git", "clone", "--quiet", "--", url, str(clone)],
                check=True,
                capture_output=True,
                env={**os.environ, **env},
            )
            _git(clone, "checkout", "--quiet", ref)
            assert (clone / "platform-infra/modules/alpha/main.tf").read_text() == expected
            assert (clone / "VERSION").read_text() == "1\n"
            assert not (clone / "courses").exists()

    assert not mirror_path.exists()


def test_unreachable_repository_leaves_terraform_to_download_modules(tmp_path: Path) -> None:
    infra = _infra(
        tmp_path, f"git::{(tmp_path / 'missing').as_uri()}//platform-infra/modules/a?ref=main"
    )

    with mirror.git_module_mirror_env(infra) as env:
        assert env == {}


def test_existing_git_config_entries_are_kept(
    tmp_path: Path, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "advice.detachedHead")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")
    infra = _infra(tmp_path, f"git::{remote.as_uri()}//platform-infra/modules/alpha?ref=main")

    with mirror.git_module_mirror_env(infra) as env:
        assert env["GIT_CONFIG_COUNT"] == "2"
        assert "GIT_CONFIG_KEY_0" not in env
        assert env["GIT_CONFIG_VALUE_1"] == remote.as_uri()


def test_repository_with_submodules_is_not_mirrored(tmp_path: Path, remote: Path) -> None:
    (remote / ".gitmodules").write_text("")
    _git(remote, "add", "--all")
    _git(remote, "commit", "--quiet", "--message", "submodules")
    infra = _infra(tmp_path, f"git::{remote.as_uri()}//platform-infra/modules/alpha?ref=main")

    with mirror.git_module_mirror_env(infra) as env:
        assert env == {}


def test_caller_git_config_entries_are_not_overwritten(tmp_path: Path, remote: Path) -> None:
    infra = _infra(tmp_path, f"git::{remote.as_uri()}//platform-infra/modules/alpha?ref=main")
    caller = {
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "advice.detachedHead",
        "GIT_CONFIG_VALUE_0": "false",
        "GIT_CONFIG_KEY_1": "advice.statusHints",
        "GIT_CONFIG_VALUE_1": "false",
    }

    with mirror.git_module_mirror_env(infra, extra_env=caller) as env:
        assert env["GIT_CONFIG_COUNT"] == "3"
        assert set(env) == {"GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_2", "GIT_CONFIG_VALUE_2"}
