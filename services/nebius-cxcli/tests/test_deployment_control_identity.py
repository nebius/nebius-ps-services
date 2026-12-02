"""Console defaults cannot split recovery for a project without Slurm."""

from dataclasses import replace

import pytest

from nebius_cxcli import cli
from nebius_cxcli.deployment_cli import DeployOptions, deployment_controls
from nebius_cxcli.deployment_local import LocalObjectStore
from nebius_cxcli.deployment_plan import (
    DeploymentAction,
    DeploymentPlan,
    DeploymentStage,
    DeploymentStageKind,
)
from nebius_cxcli.deployment_state import DeploymentGeneration
from nebius_cxcli.deployment_workflow import run_deployment
from test_deployment_local import attempt
from test_deployment_workflow import Executor


def config(enabled=False):
    return {
        "version": "v2",
        "apps": {"charts": [{"id": "soperator", "target_ref": "cluster", "enabled": enabled}]},
    }


def terminal_options(monkeypatch, terminal):
    monkeypatch.setattr(cli, "_is_tty_session", lambda: terminal)
    return DeployOptions(job_policy=cli._soperator_runtime_job_policy(None), job_wait_timeout="1h")


@pytest.mark.parametrize("payload", [{"version": "v2"}, config()])
def test_non_slurm_attempt_controls_do_not_depend_on_console(monkeypatch, payload):
    terminal = terminal_options(monkeypatch, True)
    unattended = terminal_options(monkeypatch, False)
    assert terminal.job_policy != unattended.job_policy  # Exercise the real default difference.
    assert deployment_controls(payload, terminal) == deployment_controls(payload, unattended)


@pytest.mark.parametrize(
    "change",
    [
        {"job_policy": "cancel-all"},
        {"cancel_job_ids": ("42",)},
        {"requeue_job_ids": ("42",)},
        {"job_wait_timeout": "2h"},
        {"job_refresh_interval": "10s"},
    ],
)
def test_job_controls_remain_bound_only_when_slurm_is_enabled(change):
    original = DeployOptions()
    changed = replace(original, **change)
    assert deployment_controls(config(), original) == deployment_controls(config(), changed)
    assert deployment_controls(config(True), original) != deployment_controls(config(True), changed)


@pytest.mark.parametrize(
    "change",
    [
        {"target_ref": "cluster"},
        {"all_targets": True},
        {"skip_validations": True},
        {"skip_validation_kinds": frozenset({"gpu-visibility"})},
    ],
)
def test_target_and_validation_controls_remain_bound(change):
    original = DeployOptions()
    assert deployment_controls(config(), original) != deployment_controls(
        config(), replace(original, **change)
    )


def test_cross_console_resume_and_redeploy_preserve_history(tmp_path, monkeypatch):
    payload = config()
    generation = DeploymentGeneration(
        {
            "runtime_config": payload,
            "schema": "nebius-cxcli-generated/v3",
            "execution": {
                "backend": {},
                "targets": [],
                "required_component_outputs": [],
                "status_watchers": [],
                "validations": [],
            },
        },
        {},
    )
    plan = DeploymentPlan(
        DeploymentAction.RECONCILE,
        "",
        "",
        "",
        (),
        (DeploymentStage(DeploymentStageKind.RECONCILE, payload),),
    )
    store = LocalObjectStore(tmp_path)
    historical = attempt(store, generation, {"jobPolicy": "interactive"})
    historical.begin(generation, plan={"controls": {"jobPolicy": "interactive"}})
    historical_bytes = (tmp_path / historical.record_key).read_bytes()
    live = []

    def run(terminal, *, interrupt=False):
        controls = deployment_controls(payload, terminal_options(monkeypatch, terminal))
        state = attempt(store, generation, controls)
        executor = Executor(live, interrupt=interrupt)
        run_deployment(
            generation=generation,
            plan=plan,
            state=state,
            executor=executor,
            dry_run=False,
            controls=controls,
        )
        return state, executor

    with pytest.raises(RuntimeError, match="interrupted"):
        run(True, interrupt=True)
    resumed, executor = run(False)
    assert executor.restored and live.count("admit-all") == 1
    assert resumed.read().value["active"] is None
    repeated, executor = run(True)
    assert repeated.record_key == resumed.record_key
    assert not executor.restored and live.count("admit-all") == 2
    assert live.count("completed") == 1
    assert (tmp_path / historical.record_key).read_bytes() == historical_bytes
