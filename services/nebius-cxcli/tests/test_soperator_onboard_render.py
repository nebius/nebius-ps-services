"""Onboarding renders a cluster handoff from adopted topology, not a release."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nebius_cxcli import cli, compatibility_execution, soperator_registration
from nebius_cxcli.compatibility_runtime import _observed_kubernetes_minor
from nebius_cxcli.soperator_registration_observation import (
    observe_existing_soperator_for_registration,
)
from source_inspection import function_source


def _group(version: str) -> dict:
    return {"labels": {"nebius.com/node-version": version}}


def test_adopted_cluster_kubernetes_minor_comes_from_its_observed_nodes() -> None:
    target = {
        "inventory": {
            "node_groups": {"a": _group("v1.36.3-nebius-node.83"), "b": _group("v1.36.1")}
        }
    }

    assert _observed_kubernetes_minor(target) == "1.36"
    target["inventory"]["node_groups"]["b"] = _group("v1.35.2")
    assert _observed_kubernetes_minor(target) == ""
    assert _observed_kubernetes_minor({}) == ""


def test_handoff_target_needs_no_release_compatibility_evidence(monkeypatch) -> None:
    from nebius_cxcli import flux_render

    subject = {
        "enabled": True,
        "kind": "helm",
        "component_id": "soperator",
        "instance_id": "existing",
        "release": "4.1.18",
    }
    monkeypatch.setattr(flux_render, "_registered_source_release_is_handoff", lambda *a, **k: True)
    monkeypatch.setattr(
        compatibility_execution,
        "soperator_evidence",
        lambda *a, **k: pytest.fail("a handoff target has no rendered release"),
    )
    source = function_source(compatibility_execution.freeze_compatibility)

    assert source.index("_registered_source_release_is_handoff(") < source.index(
        "soperator_evidence(subject, paths)"
    )
    try:
        compatibility_execution.freeze_compatibility(
            {"apps": {"charts": []}}, None, inventory=[subject]
        )
    except Exception as exc:  # later stages need a full project; the subject must be skipped first
        assert "rendered release" not in str(exc)


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        ("", ""),
        (json.dumps({"data": {"graph.json": json.dumps({"readiness": {}})}}), ""),
        (
            json.dumps(
                {
                    "data": {
                        "graph.json": json.dumps(
                            {"readiness": {"deploymentProfile": "fast-dev-test"}}
                        )
                    }
                }
            ),
            "fast-dev-test",
        ),
    ],
)
def test_recorded_deployment_profile_is_read_from_the_release_graph(
    monkeypatch, stdout: str, expected: str
) -> None:
    monkeypatch.setattr(
        soperator_registration.kubernetes_process,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=stdout, stderr=""),
    )

    assert soperator_registration.recorded_soperator_deployment_profile("ctx") == expected


def test_observation_adopts_a_recorded_fast_profile() -> None:
    source = function_source(observe_existing_soperator_for_registration)

    assert 'recorded_deployment_profile(collection_context) == "fast-dev-test"' in source
    assert '"deploymentProfile": "fast-dev-test"' in source


def test_onboarded_values_are_hydrated_before_chart_validation() -> None:
    source = function_source(cli._validate_enabled_chart_sources)

    assert source.index("_materialize_soperator_render_only_values(payload)") < source.index(
        "_dynamic_enabled_app_chart_rows(payload)"
    )


def test_render_summary_skips_targets_without_a_rendered_release() -> None:
    source = function_source(cli.render_command)

    assert source.index('"configmap-terraform-fluxcd-values.yaml").is_file()') < source.index(
        "deployment_profile_summary("
    )
