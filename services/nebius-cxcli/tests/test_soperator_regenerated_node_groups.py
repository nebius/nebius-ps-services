"""Authored node-group fields that the Soperator profile replaces are reported, not dropped silently."""

from __future__ import annotations

import copy

from nebius_cxcli import soperator_config_materialization as materialization


def _payload(groups):
    return {
        "infra": {"components": [{"id": "mk8s", "inputs": {"node_groups": groups}}]},
        "apps": {"charts": [{"id": "soperator", "enabled": True}]},
    }


def _profile(monkeypatch, rendered_groups):
    def materialize(payload):
        payload["infra"]["components"][0]["inputs"]["node_groups"] = copy.deepcopy(rendered_groups)
        return True

    monkeypatch.setattr(materialization, "_materialize_soperator_component_defaults", materialize)
    monkeypatch.setattr(
        materialization,
        "soperator_rows",
        lambda payload: [row for row in payload["apps"]["charts"] if row["id"] == "soperator"],
    )


def test_replaced_scale_and_shape_fields_are_named(monkeypatch):
    _profile(
        monkeypatch,
        {"worker": {"node_count": 2, "preset": "1gpu", "boot_disk": {"type": "NETWORK_SSD"}}},
    )

    notices = materialization.soperator_regenerated_node_group_notices(
        _payload(
            {
                "worker": {
                    "node_count": 1,
                    "preset": "1gpu",
                    "boot_disk": {"type": "NETWORK_SSD", "size_gibibytes": 512},
                }
            }
        )
    )

    assert len(notices) == 2
    assert "node group 'worker': boot_disk" in notices[0]
    assert "node_count 1 is replaced by 2" in notices[1]
    assert "soperator.worker_gpu_total_nodes" in notices[1]


def test_fields_the_profile_keeps_or_extends_are_quiet(monkeypatch):
    _profile(
        monkeypatch,
        {"worker": {"node_count": 2, "boot_disk": {"type": "NETWORK_SSD", "size_gibibytes": 93}}},
    )

    assert (
        materialization.soperator_regenerated_node_group_notices(
            _payload({"worker": {"node_count": 2, "boot_disk": {"type": "NETWORK_SSD"}}})
        )
        == []
    )


def test_projects_without_enabled_soperator_are_not_inspected(monkeypatch):
    _profile(monkeypatch, {"worker": {"node_count": 9}})
    payload = _payload({"worker": {"node_count": 1}})
    payload["apps"]["charts"][0]["enabled"] = False

    assert materialization.soperator_regenerated_node_group_notices(payload) == []
