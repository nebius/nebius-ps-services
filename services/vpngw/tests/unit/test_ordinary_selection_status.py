from __future__ import annotations

import base64
import fcntl
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from nebius_vpngw import ordinary_operations as operations
from nebius_vpngw.agent import ordinary_selection as selection
from nebius_vpngw.agent.vm_ha.tunnels import STATE_NAME, TunnelController


@pytest.fixture
def guest(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    boot = tmp_path / "boot"
    state = tmp_path / "state"
    state.mkdir()
    lock = tmp_path / "routing.lock"
    monkeypatch.setattr(selection, "CONFIG", config)
    monkeypatch.setattr(selection, "STATE_DIR", state)
    monkeypatch.setattr(operations, "BOOT", boot)
    monkeypatch.setattr(operations, "JOURNAL", tmp_path / "operation.json")
    monkeypatch.setattr(operations, "ROUTING_LOCK", lock)

    def publish(name):
        cfg = {"gateway": {"name": name}, "connections": []}
        config.write_text(yaml.safe_dump(cfg))
        boot.write_text(name)
        controller = TunnelController(cfg, state / STATE_NAME, Mock())
        controller.bind(selection.authority(cfg, name))
        return controller.state

    value = SimpleNamespace(publish=publish, lock=lock, service="active", calls=0)
    value.state = publish("before")
    native_runner = operations.bounded

    def service_probe(args, **kwargs):
        assert args == ["systemctl", "is-active", "nebius-vpngw-agent.service"]
        value.calls += 1
        # Exercise the real bounded/Popen contract without needing systemd.
        return native_runner([sys.executable, "-c", f"print({value.service!r})"], **kwargs)

    monkeypatch.setattr(operations, "bounded", service_probe)
    return value


@pytest.mark.parametrize("is_request", [False, True])
def test_selection_action_uses_real_bounded_runner(guest, monkeypatch, capsys, is_request):
    runtime = Mock()
    runtime.step.return_value = guest.state
    monkeypatch.setattr(selection, "OrdinarySelectionRuntime", lambda: runtime)
    encoded = (
        base64.b64encode(
            json.dumps({"verb": "failback", "target": None, "config_sha256": "a" * 64}).encode()
        ).decode()
        if is_request
        else None
    )
    assert selection.action(encoded) == 0
    assert json.loads(capsys.readouterr().out) == guest.state
    assert guest.calls == 1
    assert runtime.step.call_count == int(is_request)


@pytest.mark.parametrize("outcome", ["release", "deadline", "changed-authority", "operation"])
def test_status_waits_for_lock_and_reads_fresh_authority(guest, monkeypatch, capsys, outcome):
    held = [os.open(guest.lock, os.O_CREAT | os.O_RDWR, 0o600)]
    fcntl.flock(held[0], fcntl.LOCK_EX | fcntl.LOCK_NB)
    clock = SimpleNamespace(now=100.0, sleeps=0)

    def sleep(seconds):
        clock.now += seconds
        clock.sleeps += 1
        if outcome != "deadline" and held:
            guest.state = guest.publish("after")
            if outcome == "changed-authority":
                operations.BOOT.write_text("foreign")
            os.close(held.pop())

    def idle():
        if outcome == "operation" and not held:
            raise operations.OperationBlocked("ordinary_operation_in_progress")

    fake_time = SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep)
    monkeypatch.setattr(selection, "time", fake_time)
    monkeypatch.setattr(operations, "time", fake_time)
    monkeypatch.setattr(operations, "require_idle", idle)
    try:
        result = selection.action(None)
    finally:
        for fd in held:
            os.close(fd)
    assert result == (0 if outcome == "release" else 1)
    observed = json.loads(capsys.readouterr().out)
    if outcome == "release":
        assert observed == guest.state
        assert observed["authority"]["boot_id"] == "after"
    else:
        assert observed == {"error": "ordinary-tunnel-authority-or-request-unavailable"}
        assert guest.calls == 0
    assert clock.sleeps > 0 and clock.now <= 105


def test_status_rejects_inactive_service(guest, capsys):
    guest.service = "inactive"
    assert selection.action(None) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": "ordinary-tunnel-authority-or-request-unavailable"
    }
    assert guest.calls == 1


def test_status_does_not_retry_permission_failure(guest, monkeypatch, capsys):
    acquire = Mock(side_effect=PermissionError("unavailable"))
    sleep = Mock()
    monkeypatch.setattr(fcntl, "flock", acquire)
    monkeypatch.setattr(operations, "time", SimpleNamespace(monotonic=lambda: 100, sleep=sleep))
    monkeypatch.setattr(selection, "time", SimpleNamespace(monotonic=lambda: 100))
    assert selection.action(None) == 1
    assert json.loads(capsys.readouterr().out)["error"]
    acquire.assert_called_once()
    sleep.assert_not_called()
    assert guest.calls == 0
