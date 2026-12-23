"""Owned POSIX children exercise bounds and cleanup, not Git server behavior."""

import hashlib
import os
import signal
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support.deployment_control.installation_git import GitCleanupPending, InstallationGit
from ai_support.deployment_control.installation_intent_state import IntentError


@pytest.fixture
def process_state(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    fake = root / "owned-git-fixture"
    fake.write_text(
        "#!" + sys.executable + "\n"
        "import os, signal, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "if 'init' in sys.argv: sys.exit(0)\n"
        "if 'output' in sys.argv: os.write(1, b'x' * 300000)\n"
        "if 'file-limit' in sys.argv:\n"
        "    fd = os.open('oversize', os.O_WRONLY | os.O_CREAT, 0o600)\n"
        "    os.lseek(fd, 256 * 1024 * 1024 + 1, os.SEEK_SET)\n"
        "    os.write(fd, b'x')\n"
        "if 'wait' in sys.argv: time.sleep(30)\n"
        "if 'descendant' in sys.argv:\n"
        "    child = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(30)'])\n"
        "    Path(sys.argv[-1]).write_text(str(child.pid))\n"
        "    def terminate(*args):\n"
        "        child.wait(timeout=2)\n"
        "        sys.exit(0)\n"
        "    signal.signal(signal.SIGTERM, terminate)\n"
        "    child.wait()\n"
    )
    fake.chmod(0o700)
    ca, credential = root / "ca", root / "credential"
    ca.write_bytes(b"unused controlled-executable fixture CA")
    credential.write_bytes(b"fixture:controlled-executable-password")
    ca.chmod(0o600)
    credential.chmod(0o600)
    yield SimpleNamespace(
        root=root,
        value={
            "transport": {
                "git_executable": str(fake),
                "git_exec_path": str(root),
                "ca_file": str(ca),
                "ca_sha256": hashlib.sha256(ca.read_bytes()).hexdigest(),
                "credential_file": str(credential),
            }
        },
    )
    assert not list(root.glob(".installation-git-*"))


@pytest.mark.parametrize("operation", ["output", "file-limit", "wait", "descendant"])
def test_bounds_and_cancellation_join_owned_process_group(process_state, operation):
    event = threading.Event()
    pid_path = process_state.root / "child-pid"
    timer = threading.Timer(0.3, event.set)
    with InstallationGit(process_state, event) as owner:
        timer.start()
        try:
            with pytest.raises(IntentError):
                owner.run(operation, str(pid_path))
            assert owner.child is None
        finally:
            timer.cancel()
            timer.join()
    if operation == "descendant":
        pid = int(pid_path.read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_deadline_refuses_before_launch(process_state):
    with InstallationGit(process_state, threading.Event()) as owner:
        owner.deadline = 0
        with pytest.raises(IntentError):
            owner.run("wait")
        assert owner.child is None


def test_credential_symlink_is_rejected_before_workspace_creation(process_state):
    path = Path(process_state.value["transport"]["credential_file"])
    original = path.with_name("original")
    path.rename(original)
    path.symlink_to(original)
    with pytest.raises(IntentError), InstallationGit(process_state, threading.Event()):
        pytest.fail("symlink credential admitted")


@pytest.mark.parametrize("fault", ["cancel", "deadline"])
def test_final_child_cleanup_cannot_admit_expired_output(process_state, monkeypatch, fault):
    event = threading.Event()
    with InstallationGit(process_state, event) as owner:
        original = owner.stop

        def finish():
            quiet = original()
            if fault == "cancel":
                event.set()
            else:
                owner.deadline = 0
            return quiet

        monkeypatch.setattr(owner, "stop", finish)
        with pytest.raises(IntentError):
            owner.run("empty")
        assert owner.child is None


def test_transient_unknown_group_probe_is_reconciled_within_cleanup_budget(
    process_state, monkeypatch
):
    event = threading.Event()
    original = os.killpg
    sent, injected = False, False

    def probe(group, sig):
        nonlocal sent, injected
        if sig == signal.SIGTERM:
            sent = True
        if sig == 0 and sent and not injected:
            injected = True
            raise PermissionError(1, "controlled uncertain observation")
        return original(group, sig)

    with InstallationGit(process_state, event) as owner:
        with monkeypatch.context() as patch:
            patch.setattr(os, "killpg", probe)
            timer = threading.Timer(0.2, event.set)
            timer.start()
            try:
                with pytest.raises(IntentError):
                    owner.run("wait")
            finally:
                timer.cancel()
                timer.join()
        assert sent and injected and owner.child is None


def test_persistent_unknown_group_probe_retains_cleanup_custody(process_state, monkeypatch):
    event = threading.Event()
    owner = InstallationGit(process_state, event).__enter__()
    original = os.killpg
    sent = False

    def probe(group, sig):
        nonlocal sent
        if sig == signal.SIGTERM:
            sent = True
        if sig == 0 and sent:
            raise PermissionError(1, "controlled persistent uncertainty")
        return original(group, sig)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "killpg", probe)
            timer = threading.Timer(0.2, event.set)
            timer.start()
            try:
                with pytest.raises(GitCleanupPending) as pending:
                    owner.run("wait")
                assert pending.value.owner is owner and owner.directory.is_dir()
            finally:
                timer.cancel()
                timer.join()
    finally:
        # Removing the declared observer fault permits the same retained owner
        # to prove cleanup; it must not repeat the original command.
        owner.close()
