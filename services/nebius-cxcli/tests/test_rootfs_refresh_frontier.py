from __future__ import annotations

import json
from dataclasses import asdict, replace

import pytest

from nebius_cxcli import soperator_release_reconciler as reconcile
from soperator_fixtures import sample_snapshot
from test_soperator_release_reconciler import _artifacts, _callbacks, _paths, _source, _spec


def recorded_frontier(tmp_path, *, fail=False, fast=False):
    paths = _paths(tmp_path)
    if fast:
        import yaml

        path = paths.flux_dir / "configmap-terraform-fluxcd-values.yaml"
        document = yaml.safe_load(path.read_text())
        values = yaml.safe_load(document["data"]["values.yaml"])
        from nebius_cxcli.soperator_deployment_profile import _coverage

        values["cxcliDiagnostics"] = _coverage()
        document["data"]["values.yaml"] = yaml.safe_dump(values)
        path.write_text(yaml.safe_dump(document))
    snapshot = sample_snapshot()
    strategy = reconcile.resolve_soperator_reconcile_strategy(
        current_release="4.1.6",
        target_release=snapshot.release,
        source_contract="upstream-flux-v1",
        target_contract=snapshot.capability_contract,
    )
    spec = _spec(snapshot, strategy, paths)
    if fast:
        spec = replace(
            spec,
            stage_plan_sha256=reconcile.soperator_reconcile_stage_plan_sha256(
                strategy=strategy.strategy.value,
                rendered_graph_sha256=reconcile.soperator_stage_plan_sha256(paths),
                deployment_profile="fast-dev-test",
            ),
        )
    population = {"receiptSha256": "sha256:" + "b" * 64, "jobUid": "bound-job"}
    callbacks = _callbacks([])

    def apply():
        if fail:
            raise RuntimeError("interrupted activation")

    callbacks = replace(callbacks, establish_storage=lambda: population, apply_desired_state=apply)
    try:
        reconcile.reconcile_soperator_release(
            paths=paths,
            target_ref="cluster-a",
            ownership="managed",
            strategy=strategy,
            snapshot=snapshot,
            source=_source(snapshot),
            artifacts=_artifacts(snapshot),
            callbacks=callbacks,
            operation_spec=spec,
        )
    except RuntimeError:
        if not fail:
            raise
    receipt = json.loads(
        next(paths.reports_dir.glob("soperator-release-reconcile-*.json")).read_text()
    )
    return receipt, asdict(spec), population


@pytest.mark.parametrize("fail", [False, True])
def test_activation_frontier_accepts_exact_completed_or_partial_apply(tmp_path, fail):
    receipt, spec, population = recorded_frontier(tmp_path, fail=fail)
    step = reconcile.validate_rootfs_refresh_activation_frontier(
        receipt, expected_spec=spec, population=population
    )
    assert step["phase"] == "apply-declarative-release"
    assert step["status"] == ("failed" if fail else "complete")


@pytest.mark.parametrize(
    "change", ["spec", "operation", "population", "intent", "frontier", "attempt", "predecessor"]
)
def test_activation_frontier_rejects_foreign_or_incomplete_authority(tmp_path, change):
    receipt, spec, population = recorded_frontier(tmp_path, fail=True)
    apply = next(
        row for row in receipt["transitions"] if row["phase"] == "apply-declarative-release"
    )
    if change == "spec":
        spec = {**spec, "target_release": "foreign"}
    elif change == "operation":
        receipt["operationId"] = "foreign"
    elif change == "population":
        population = {**population, "jobUid": "foreign"}
    elif change == "intent":
        apply["intent"] = {}
    elif change == "frontier":
        receipt["irreversibleIntent"] = None
    elif change == "attempt":
        apply["attempts"] = 0
    else:
        apply["predecessorReceiptSha256"] = "sha256:" + "f" * 64
    with pytest.raises((RuntimeError, ValueError)):
        reconcile.validate_rootfs_refresh_activation_frontier(
            receipt, expected_spec=spec, population=population
        )


def test_fast_profile_activation_uses_its_frozen_final_smoke_transition(tmp_path):
    receipt, spec, population = recorded_frontier(tmp_path, fast=True)
    assert receipt["transitions"][-1]["phase"] == "wait-final-service-and-slurm-smoke"
    reconcile.validate_rootfs_refresh_activation_frontier(
        receipt, expected_spec=spec, population=population, deployment_profile="fast-dev-test"
    )
    with pytest.raises(RuntimeError, match="transition plan"):
        reconcile.validate_rootfs_refresh_activation_frontier(
            receipt, expected_spec=spec, population=population
        )
