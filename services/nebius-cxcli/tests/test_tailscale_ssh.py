"""Pinned SSH startup and bootstrap failures stay separate from guest operations."""

import subprocess
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest

from nebius_cxcli import tailscale_ssh as transport


@pytest.fixture
def connection(monkeypatch):
    guest = object.__new__(transport.Guest)
    guest.sdk = None
    guest.output = {"public_ip": "192.0.2.10/32"}
    guest.inputs = {"ssh_user_name": "ubuntu", "ssh_public_key": "fixture"}
    guest.private_key = None
    guest.known_hosts = None
    guest.binding = ("fixture",)
    monkeypatch.setattr(transport, "_binding", lambda *_: guest.binding)
    monkeypatch.setattr(transport, "ssh_identity_options", lambda *_, **__: nullcontext([]))
    monkeypatch.setattr(transport, "ssh_host_trust_options", lambda *_: [])
    calls = []
    responses = []

    def run(args, **kwargs):
        calls.append((args[-1], kwargs))
        result = responses.pop(0) if responses else NS(returncode=0, stdout="{}", stderr="")
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(transport.subprocess, "run", run)
    return guest, calls, responses


def test_install_waits_for_management_ssh_then_checks_bootstrap(connection, monkeypatch):
    guest, calls, responses = connection
    responses.append(NS(returncode=255, stdout="", stderr="Connection refused PRIVATE-SENTINEL"))
    monkeypatch.setattr(transport.time, "sleep", lambda _: None)
    guest.install({"content": "fixture", "sha256": "fixture"})
    assert [c[0] for c in calls[:2]] == ["printf '{}'", "printf '{}'"]
    assert "cloud-init status --wait" in calls[2][0]
    assert "python3 -c" not in calls[2][0]
    assert "python3 -c" in calls[3][0]
    assert "cloud-init" not in calls[3][0]


@pytest.mark.parametrize("exit_code", [1, 2, 124])
def test_cloud_init_failure_is_not_reported_as_ssh_failure(connection, exit_code):
    guest, calls, responses = connection
    responses.extend(
        [
            NS(returncode=0, stdout="{}", stderr=""),
            NS(returncode=exit_code, stdout="PRIVATE-SENTINEL", stderr="PRIVATE-SENTINEL"),
        ]
    )
    with pytest.raises(RuntimeError, match=rf"cloud-init bootstrap.*status {exit_code}") as error:
        guest.install({"content": "fixture", "sha256": "fixture"})
    assert "PRIVATE-SENTINEL" not in str(error.value)
    assert "/var/log/cloud-init-output.log" in str(error.value)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "reason",
    [
        "Permission denied (publickey)",
        "Host key verification failed",
        "Permission denied (publickey)\nConnection closed",
        "REMOTE HOST IDENTIFICATION HAS CHANGED\nConnection closed",
    ],
)
def test_identity_failure_is_never_retried(connection, reason):
    guest, calls, responses = connection
    responses.append(NS(returncode=255, stdout="", stderr=reason + " PRIVATE-SENTINEL"))
    with pytest.raises(RuntimeError) as error:
        guest.install({})
    assert "PRIVATE-SENTINEL" not in str(error.value)
    assert "host key" in str(error.value).lower() or "authentication" in str(error.value)
    assert len(calls) == 1


def test_probe_timeout_retries_but_guest_timeout_does_not(connection, monkeypatch):
    guest, calls, responses = connection
    responses.append(subprocess.TimeoutExpired("ssh PRIVATE-SENTINEL", 15))
    monkeypatch.setattr(transport.time, "sleep", lambda _: None)
    guest.install({})
    assert calls[0][0] == calls[1][0] == "printf '{}'"
    calls.clear()
    responses.append(subprocess.TimeoutExpired("ssh PRIVATE-SENTINEL", 360))
    with pytest.raises(RuntimeError, match="outcome unknown") as error:
        guest.call("reconcile")
    assert "PRIVATE-SENTINEL" not in str(error.value)
    assert len(calls) == 1


def test_startup_deadline_is_bounded(connection, monkeypatch):
    guest, calls, responses = connection
    clock = [0.0]
    monkeypatch.setattr(transport.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        transport.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    responses.extend([NS(returncode=255, stdout="", stderr="Connection timed out")] * 151)
    with pytest.raises(RuntimeError, match="management SSH.*300 seconds"):
        guest.install({})
    assert clock[0] == 300
    assert all(command == "printf '{}'" for command, _ in calls)


def test_mutating_connection_failure_is_not_retried(connection):
    guest, calls, responses = connection
    responses.append(NS(returncode=255, stdout="PRIVATE-SENTINEL", stderr="Connection reset"))
    with pytest.raises(RuntimeError, match="outcome unknown"):
        guest.call("reconcile")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "stdout", ["[]", "not-json", "x" * (1024 * 1024 + 1)], ids=["array", "invalid", "oversized"]
)
def test_invalid_or_oversized_guest_output_is_sanitized(connection, stdout):
    guest, calls, responses = connection
    responses.append(NS(returncode=0, stdout=stdout, stderr="PRIVATE-SENTINEL"))
    with pytest.raises(RuntimeError, match="report") as error:
        guest.call("status")
    assert "PRIVATE-SENTINEL" not in str(error.value)
    assert len(calls) == 1
