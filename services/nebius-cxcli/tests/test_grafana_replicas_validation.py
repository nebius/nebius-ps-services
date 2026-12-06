from __future__ import annotations

import pytest

from nebius_cxcli import runtime_component_validation as validation


def payload(*, replicas: int, postgres: bool, postgres_target: str = "mk8s", values=None):
    charts = [
        {
            "id": "grafana",
            "instance_id": "mk8s",
            "enabled": True,
            "values": {"replicas": replicas, **(values or {})},
        }
    ]
    if postgres:
        charts.append({"id": "grafana-postgresql", "instance_id": postgres_target, "enabled": True})
    return {
        "infra": {"components": [{"id": "mk8s", "instance_id": "mk8s", "enabled": True}]},
        "apps": {"charts": charts},
    }


def test_managed_postgresql_on_the_same_target_allows_grafana_replicas(monkeypatch):
    monkeypatch.setattr(
        "nebius_cxcli.grafana_database.database_component_id", lambda: "grafana-postgresql"
    )

    validation._validate_grafana_replicas(payload(replicas=2, postgres=True), {"grafana"})

    with pytest.raises(ValueError, match="requires a shared Grafana database"):
        validation._validate_grafana_replicas(payload(replicas=2, postgres=False), {"grafana"})
    with pytest.raises(ValueError, match="requires a shared Grafana database"):
        validation._validate_grafana_replicas(
            payload(replicas=2, postgres=True, postgres_target="other"), {"grafana"}
        )


def test_single_replica_and_explicit_database_remain_valid(monkeypatch):
    monkeypatch.setattr("nebius_cxcli.grafana_database.database_component_id", lambda: "")

    validation._validate_grafana_replicas(payload(replicas=1, postgres=False), {"grafana"})
    validation._validate_grafana_replicas(
        payload(
            replicas=3,
            postgres=False,
            values={"grafana.ini": {"database": {"type": "postgres"}}},
        ),
        {"grafana"},
    )
