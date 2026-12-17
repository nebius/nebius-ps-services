import copy

import pytest

from nebius_cxcli.deployment_live_values import authored_values
from nebius_cxcli.soperator_adapter import (
    compile_upstream_soperator_values,
    render_soperator_adapter_documents,
    soperator_adapter_state_from_documents,
)
from test_soperator_upstream_adapter import _RELEASE, _values


@pytest.mark.parametrize("profile", ["standard", "fast-dev-test"])
def test_live_source_round_trip_preserves_custom_settings_and_physical_bindings(profile):
    old = _values()
    old["deploymentProfile"] = profile
    old["slurmNodes"]["controller"]["customInitContainers"] = [
        {"name": "custom-check", "image": "example.invalid/check:v1"}
    ]
    upstream, _ = compile_upstream_soperator_values(old, release=_RELEASE)
    docs, _ = render_soperator_adapter_documents(old, release=_RELEASE)
    adapter = soperator_adapter_state_from_documents(docs)
    desired = copy.deepcopy(old)
    desired["nodesets"] = []
    restored = authored_values(desired, upstream, adapter, release=_RELEASE)
    assert isinstance(restored["nodesets"], list) and restored["nodesets"]
    actual, _ = compile_upstream_soperator_values(restored, release=_RELEASE)
    assert actual == upstream
    documents, _ = render_soperator_adapter_documents(restored, release=_RELEASE)
    assert soperator_adapter_state_from_documents(documents) == adapter


def test_modified_generated_gate_is_rejected_instead_of_discarded():
    old = _values()
    upstream, _ = compile_upstream_soperator_values(old, release=_RELEASE)
    docs, _ = render_soperator_adapter_documents(old, release=_RELEASE)
    adapter = soperator_adapter_state_from_documents(docs)
    upstream["slurmCluster"]["overrideValues"]["slurmNodes"]["controller"]["customInitContainers"][
        0
    ]["image"] = "altered"
    restored = authored_values(old, upstream, adapter, release=_RELEASE)
    with pytest.raises(ValueError, match="collides"):
        compile_upstream_soperator_values(restored, release=_RELEASE)


def test_observed_source_does_not_inherit_new_operator_controls():
    old = _values()
    upstream, _ = compile_upstream_soperator_values(old, release=_RELEASE)
    docs, _ = render_soperator_adapter_documents(old, release=_RELEASE)
    adapter = soperator_adapter_state_from_documents(docs)
    desired = copy.deepcopy(old)
    desired["controllerManager"] = {"replicas": 99}
    desired["priorityClasses"] = {"arbitrary": "new"}
    restored = authored_values(desired, upstream, adapter, release=_RELEASE)
    actual, _ = compile_upstream_soperator_values(restored, release=_RELEASE)
    assert actual == upstream
    assert restored.get("controllerManager", {}).get("replicas") != 99


def test_projected_observability_drops_only_pins_to_the_installed_release():
    from nebius_cxcli.deployment_live_values import _without_release_pins

    live = {
        "dcgmExporter": {"enabled": True, "version": "4.1.5", "values": {"version": "4.1.5"}},
        "vmStack": {"version": "0.39.*", "crds": {"version": "0.0.3"}},
        "items": [{"version": "4.1.5", "name": "kept"}],
    }

    assert _without_release_pins(live, "4.1.5") == {
        "dcgmExporter": {"enabled": True, "values": {}},
        "vmStack": {"version": "0.39.*", "crds": {"version": "0.0.3"}},
        "items": [{"name": "kept"}],
    }
    assert _without_release_pins(live, "4.1.18") == live


def test_projected_values_keep_only_overrides_of_the_installed_release_defaults():
    from nebius_cxcli.deployment_live_values import _without_defaults

    defaults = {
        "vmStack": {"version": "0.39.*", "timeout": "5m", "values": {"grafana": {}}},
        "dcgmExporter": {"enabled": True, "values": {}},
        "list": [1, 2],
    }
    live = {
        "vmStack": {"version": "0.39.*", "timeout": "15m", "values": {"grafana": {}}},
        "dcgmExporter": {"enabled": True, "values": {"validateToolkit": False}},
        "list": [1, 2, 3],
        "custom": {"kept": True},
    }

    assert _without_defaults(live, defaults) == {
        "vmStack": {"timeout": "15m"},
        "dcgmExporter": {"values": {"validateToolkit": False}},
        "list": [1, 2, 3],
        "custom": {"kept": True},
    }
    assert _without_defaults(live, {}) == live
    assert _without_defaults({"empty": {}}, {"empty": {}}) == {}


@pytest.mark.parametrize("profile", ["standard", "fast-dev-test"])
def test_values_read_from_a_4x_cluster_compile_for_soperator_5(profile):
    """An upgrade compiles the installed cluster's values for the target generation."""
    from nebius_cxcli.soperator_deployment_profile import WAIVED_CHECKS, WAIVED_CHECKS_V5
    from soperator_fixtures import sample_snapshot

    old = _values()
    old["deploymentProfile"] = profile
    old["soperator-activechecks"] = {
        "enabled": True,
        "checks": {"ensure-healthy-nodes": {"runAfterCreation": True}},
    }
    upstream, _ = compile_upstream_soperator_values(old, release=_RELEASE)
    docs, _ = render_soperator_adapter_documents(old, release=_RELEASE)
    adapter = soperator_adapter_state_from_documents(docs)
    target = sample_snapshot(release="5.0.0")
    restored = authored_values(copy.deepcopy(old), upstream, adapter, release=target)
    checks = restored.get("soperator-activechecks", {}).get("checks", {})
    # Authored intent survives; switches the 4.x profile generated do not.
    assert checks.get("ensure-healthy-nodes") == {"runAfterCreation": True}
    assert not (set(checks) & (set(WAIVED_CHECKS) - {"ensure-healthy-nodes"}))
    assert "enroot-cleanup" not in checks
    compiled, _ = compile_upstream_soperator_values(restored, release=target)
    if profile == "fast-dev-test":
        assert set(compiled["cxcliDiagnostics"]["waived"]) == set(WAIVED_CHECKS_V5)
    else:
        assert "cxcliDiagnostics" not in compiled
    # The same-generation round trip is unchanged.
    same = authored_values(copy.deepcopy(old), upstream, adapter, release=_RELEASE)
    assert compile_upstream_soperator_values(same, release=_RELEASE)[0] == upstream


@pytest.mark.parametrize("profile", ["standard", "fast-dev-test"])
def test_values_read_from_a_soperator_5_cluster_round_trip(profile):
    """A later deploy on Soperator 5 reads its own translated values back."""
    from nebius_cxcli.soperator_config_materialization import (
        _SOPERATOR_NODESET_RUNTIME_MOUNTS,
        _materialize_soperator_nodeset_runtime_mounts,
    )
    from nebius_cxcli.soperator_worker_docker import materialize_worker_docker
    from soperator_fixtures import sample_snapshot

    target = sample_snapshot(release="5.0.0")
    saved = _values()
    saved["deploymentProfile"] = profile
    _materialize_soperator_nodeset_runtime_mounts(saved)
    materialize_worker_docker(saved)
    upstream, _ = compile_upstream_soperator_values(saved, release=target)
    cluster = upstream["slurmCluster"]["overrideValues"]["clusterName"]
    live_node = upstream["nodesets"]["overrideValues"]["nodesets"][0]
    names = [
        mount.get("volumeSource", {}).get("configMap", {}).get("name")
        for mount in live_node["slurmd"]["volumes"]["customVolumeMounts"]
    ]
    assert f"{cluster}-slurm-scripts" in names
    docs, _ = render_soperator_adapter_documents(saved, release=target)
    adapter = soperator_adapter_state_from_documents(docs)
    restored = authored_values(copy.deepcopy(saved), upstream, adapter, release=target)
    # The saved, release-independent shape comes back, so materialization accepts it.
    _materialize_soperator_nodeset_runtime_mounts(restored)
    materialize_worker_docker(restored)
    mounts = restored["nodesets"][0]["slurmd"]["volumes"]["customVolumeMounts"]
    assert mounts[: len(_SOPERATOR_NODESET_RUNTIME_MOUNTS)] == list(
        _SOPERATOR_NODESET_RUNTIME_MOUNTS
    )
    assert compile_upstream_soperator_values(restored, release=target)[0] == upstream
