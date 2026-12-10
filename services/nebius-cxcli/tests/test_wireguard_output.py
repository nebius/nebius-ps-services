from __future__ import annotations

import os
import subprocess

import pytest

from nebius_cxcli import wireguard_output


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_unsafe_ignore_file_is_not_modified(tmp_path, link):
    source = tmp_path / "user-rules"
    source.write_text("node_modules/\n")
    ignore = tmp_path / ".gitignore"
    if link == "symlink":
        ignore.symlink_to(source)
    else:
        os.link(source, ignore)
    with pytest.raises(RuntimeError, match="regular file"):
        wireguard_output.protect_client_output(tmp_path / "client.conf", repair=True)
    assert source.read_text() == "node_modules/\n"


def test_git_error_cannot_be_treated_as_untracked_or_outside_repository(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        wireguard_output, "_git", lambda *args: subprocess.CompletedProcess([], 128, b"", b"")
    )
    with pytest.raises(RuntimeError, match="Cannot determine"):
        wireguard_output.protect_client_output(tmp_path / "client.conf", repair=True)
    assert not (tmp_path / ".gitignore").exists()


def test_ambient_index_cannot_hide_a_tracked_destination(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    path = tmp_path / "client.conf"
    path.write_text("public fixture")
    subprocess.run(["git", "-C", str(tmp_path), "add", "client.conf"], check=True)
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "another-index"))
    with pytest.raises(RuntimeError, match="tracked"):
        wireguard_output.protect_client_output(path, repair=True)


def test_atomic_secret_staging_is_git_ignored_before_content_write(tmp_path, monkeypatch):
    from nebius_cxcli import wireguard_clients

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    output = tmp_path / "client.conf"
    wireguard_output.protect_client_output(output, repair=True)
    original = wireguard_clients.os.fdopen
    observed = []

    def verify_before_write(fd, *args, **kwargs):
        if args and args[0] == "w":
            staged = list(tmp_path.glob(".client.conf.*.tmp.conf"))
            assert len(staged) == 1 and staged[0].read_bytes() == b""
            for path in (output, staged[0]):
                assert (
                    subprocess.run(
                        ["git", "-C", str(tmp_path), "check-ignore", "-q", path.name]
                    ).returncode
                    == 0
                )
            observed.append(staged[0])
        return original(fd, *args, **kwargs)

    monkeypatch.setattr(wireguard_clients.os, "fdopen", verify_before_write)
    wireguard_clients._atomic_write_secret_text(output, "private fixture\n")
    assert observed and not observed[0].exists()
    assert output.stat().st_mode & 0o777 == 0o600
