"""Pair inspection preserves owner diagnostics without trusting exception text."""

import io
import json
import subprocess
from unittest.mock import Mock

import pytest
from tests.unit.test_pair_apply import prepared_pair
from typer.testing import CliRunner

from nebius_vpngw import pair_apply, pair_config, pair_control, pair_orchestration
from nebius_vpngw.cli import app
from nebius_vpngw.deploy.recovery import BootstrapKeyFailure, RegionalFailure


@pytest.mark.parametrize("network", [False, True])
@pytest.mark.parametrize("code", ["bootstrap-key-required", "untrusted-cause"])
def test_pair_inspection_reports_only_allowlisted_regional_recovery(
    tmp_path, monkeypatch, network, code
):
    path = prepared_pair(tmp_path, False, False)
    manifest, _ = pair_config.load(path)
    private_text = "do-not-display-provider-details"
    response = {"recovery": {"reason_code": code, "reason": private_text, "cause_code": None}}
    if network:
        response["error"] = "network-operation-failed"
    monkeypatch.setattr(
        pair_orchestration.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 1, json.dumps(response), private_text),
    )

    def fail_inspection(*args, **kwargs):
        return pair_orchestration._invoke(
            manifest,
            path,
            "b",
            tmp_path / "candidate.whl",
            request={"action": "network-inspect"} if network else None,
        )

    monkeypatch.setattr(pair_orchestration, "run", fail_inspection)
    result = CliRunner().invoke(app, ["pair", "apply", str(path)])
    assert result.exit_code == 1
    assert (
        "bootstrap-key-required" if code == "bootstrap-key-required" else "unknown-failure"
    ) in result.output
    assert "Region b" in result.output
    assert "next_action" in result.output and "resume_command" in result.output
    assert private_text not in result.output and "untrusted-cause" not in result.output


@pytest.mark.parametrize("known", [False, True])
def test_network_control_uses_existing_sanitized_recovery_owner(monkeypatch, capsys, known):
    private_text = "do-not-display-provider-details"

    def fail(request):
        raise (BootstrapKeyFailure if known else ValueError)(private_text)

    monkeypatch.setattr(pair_control, "network", fail)
    monkeypatch.setattr(pair_control.sys, "stdin", io.StringIO('{"action":"network-inspect"}'))
    with pytest.raises(SystemExit) as stopped:
        pair_control.main()
    assert stopped.value.code == 1
    output = capsys.readouterr()
    assert private_text not in output.out + output.err
    result = json.loads(output.out)
    assert result["error"] == "network-operation-failed"
    assert result["recovery"] == {
        "reason_code": "bootstrap-key-required" if known else "unknown-failure",
        "cause_code": None,
    }


@pytest.mark.parametrize(
    "secondary", ["regional", "malformed", "timeout", "missing-digest", "missing-kind"]
)
def test_failed_reinspection_preserves_original_deployment_failure(
    tmp_path, monkeypatch, secondary
):
    path = prepared_pair(tmp_path, False, False)
    artifact = tmp_path / "candidate.whl"
    artifact.write_bytes(b"local test artifact")
    monkeypatch.setattr(pair_apply, "artifact", lambda: artifact)
    monkeypatch.setattr(
        pair_orchestration, "_network", lambda *args, **kwargs: {"plan": {"requests": []}}
    )
    monkeypatch.setattr(pair_orchestration, "review_table", lambda *args, **kwargs: None)
    monkeypatch.setattr(pair_orchestration, "_confirm", lambda _: True)
    plans = {
        side: {"planner": "ordinary-command", "kind": "disruption", "digest": side * 64}
        for side in pair_config.SIDES
    }
    private_text = "do-not-display-secondary-provider-details"
    failures = {
        "regional": RegionalFailure(
            "b",
            {"recovery": {"reason_code": "authentication-or-provider-unavailable"}},
        ),
        "malformed": RuntimeError(private_text),
        "timeout": subprocess.TimeoutExpired([private_text], 30),
        "missing-digest": {
            "a": {"planner": "ordinary-command", "kind": "unchanged"},
            "b": plans["b"],
        },
        "missing-kind": {
            "a": {"planner": "ordinary-command", "digest": "a" * 64},
            "b": plans["b"],
        },
    }
    inspect = Mock(side_effect=[plans, failures[secondary]])
    monkeypatch.setattr(pair_orchestration, "deployment_plans", inspect)
    primary = RegionalFailure(
        "a", {"recovery": {"reason_code": "bootstrap-key-required"}}
    )
    execute = Mock(side_effect=primary)
    monkeypatch.setattr(pair_apply, "apply", execute)
    original_run = pair_orchestration.run
    raised = []

    def run(*args, **kwargs):
        try:
            return original_run(*args, **kwargs)
        except Exception as error:
            raised.append(error)
            raise

    monkeypatch.setattr(pair_orchestration, "run", run)

    result = CliRunner().invoke(app, ["pair", "apply", str(path)])

    assert result.exit_code == 1
    assert "Region a" in result.output and "bootstrap-key-required" in result.output
    assert "Region b" not in result.output
    assert "authentication-or-provider-unavailable" not in result.output
    assert private_text not in result.output
    assert raised == [primary]
    execute.assert_called_once()
    assert inspect.call_count == 2
    retained = json.loads((path.parent / ".pair-orchestration.json").read_text())
    assert retained["phase"] == "deploying" and retained["deployment_pending"] is True
    assert retained["deployment"] == plans
