from __future__ import annotations

from nebius_cxcli.project_creation import (
    HEADLESS_MK8S_SYSTEM_NODE_GROUP,
    seed_headless_mk8s_system_node_groups,
)


def _payload(*rows: dict) -> dict:
    return {"infra": {"components": list(rows)}}


def _mk8s(instance_id: str = "mk8s", **inputs: object) -> dict:
    return {"id": "mk8s", "instance_id": instance_id, "enabled": True, "inputs": dict(inputs)}


def test_cluster_without_node_groups_gets_the_default_system_group() -> None:
    payload = _payload(_mk8s())

    seed_headless_mk8s_system_node_groups(payload)

    groups = payload["infra"]["components"][0]["inputs"]["node_groups"]
    assert groups == {"system": HEADLESS_MK8S_SYSTEM_NODE_GROUP}
    assert groups["system"] is not HEADLESS_MK8S_SYSTEM_NODE_GROUP


def test_authored_node_groups_are_kept() -> None:
    authored = {"workers": {"node_count": 5, "platform": "cpu-d3", "preset": "16vcpu-64gb"}}
    payload = _payload(_mk8s(node_groups=dict(authored)))

    seed_headless_mk8s_system_node_groups(payload)

    assert payload["infra"]["components"][0]["inputs"]["node_groups"] == authored


def test_only_selected_instances_and_enabled_clusters_are_changed() -> None:
    disabled = _mk8s("old")
    disabled["enabled"] = False
    payload = _payload(_mk8s("existing"), _mk8s("added"), disabled, {"id": "vpc", "enabled": True})

    seed_headless_mk8s_system_node_groups(payload, instance_ids={"added", "old"})

    rows = payload["infra"]["components"]
    assert "node_groups" not in rows[0]["inputs"]
    assert rows[1]["inputs"]["node_groups"] == {"system": HEADLESS_MK8S_SYSTEM_NODE_GROUP}
    assert "node_groups" not in rows[2]["inputs"]
    assert "inputs" not in rows[3]


def test_soperator_cluster_keeps_its_profile_owned_node_groups() -> None:
    payload = _payload(_mk8s("slurm"), _mk8s("plain"))
    payload["apps"] = {"charts": [{"id": "soperator", "enabled": True, "target_ref": "slurm"}]}

    seed_headless_mk8s_system_node_groups(payload)

    rows = payload["infra"]["components"]
    assert "node_groups" not in rows[0]["inputs"]
    assert rows[1]["inputs"]["node_groups"] == {"system": HEADLESS_MK8S_SYSTEM_NODE_GROUP}
