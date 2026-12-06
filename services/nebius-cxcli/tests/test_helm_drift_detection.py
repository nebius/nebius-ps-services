from __future__ import annotations

from nebius_cxcli import flux_render
from nebius_cxcli.component_sources import load_component_sources

# Charts qualified live with Flux Helm drift detection. Add a chart here only
# after confirming on a cluster that it settles without correction loops.
QUALIFIED_DRIFT_DETECTION_CHARTS = {"cert-manager": "enabled"}


def _release_doc(**overrides: object) -> dict:
    arguments: dict = {
        "release_name": "cert-manager",
        "namespace": "cert-manager",
        "source_name": "helm-cert-manager",
        "source_kind": "OCIRepository",
        "chart_ref": "cert-manager",
        "chart_version": "v1.19.2",
        "interval": "5m",
        "timeout": "5m",
        "values": {},
    }
    arguments.update(overrides)
    return flux_render._helm_release_doc(**arguments)


def test_helm_release_omits_drift_detection_by_default() -> None:
    assert "driftDetection" not in _release_doc()["spec"]


def test_helm_release_renders_requested_drift_detection_mode() -> None:
    assert _release_doc(drift_detection="enabled")["spec"]["driftDetection"] == {"mode": "enabled"}


def test_bundled_catalog_enables_drift_detection_only_for_qualified_charts() -> None:
    catalog = load_component_sources()

    opted_in = {
        chart.name: chart.release_drift_detection
        for chart in catalog.helm_charts
        if chart.release_drift_detection
    }

    assert opted_in == QUALIFIED_DRIFT_DETECTION_CHARTS
