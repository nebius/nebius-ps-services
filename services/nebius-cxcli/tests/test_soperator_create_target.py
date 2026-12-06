from __future__ import annotations

from nebius_cxcli import cli
from nebius_cxcli.project_creation import soperator_row_target


def test_soperator_source_rows_resolve_their_target_from_instance_id():
    # soperator create works on source rows, which carry no target_ref yet.
    assert soperator_row_target({"id": "soperator", "instance_id": "mk8s"}) == "mk8s"
    assert (
        soperator_row_target({"id": "soperator", "instance_id": "mk8s", "target_ref": "other"})
        == "other"
    )


def test_install_progress_descriptions_drop_console_markup(monkeypatch):
    seen = []

    class Phase:
        def __enter__(self):
            return None

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(cli, "install_progress_active", lambda: True)
    monkeypatch.setattr(
        cli, "install_phase", lambda phase, description: seen.append(description) or Phase()
    )

    with cli._command_status("[cyan]Resolving app chart dependencies...[/cyan]"):
        pass

    assert seen == ["Resolving app chart dependencies..."]


def test_headless_soperator_creation_names_unnamed_clusters_from_their_instance_id():
    from nebius_cxcli.project_creation import seed_headless_cluster_names

    payload = {
        "infra": {
            "components": [
                {"id": "mk8s", "instance_id": "mk8s", "enabled": True, "inputs": {"cluster": {}}},
                {
                    "id": "mk8s",
                    "instance_id": "second",
                    "enabled": True,
                    "inputs": {"cluster": {"cluster_name": "chosen"}},
                },
                {"id": "mk8s", "instance_id": "off", "enabled": False, "inputs": {}},
                {"id": "sfs", "instance_id": "sfs", "enabled": True, "inputs": {}},
            ]
        }
    }

    seed_headless_cluster_names(payload)

    rows = payload["infra"]["components"]
    assert rows[0]["inputs"]["cluster"]["cluster_name"] == "mk8s"
    assert rows[1]["inputs"]["cluster"]["cluster_name"] == "chosen"
    assert rows[2]["inputs"] == {}
    assert rows[3]["inputs"] == {}


def test_cluster_name_option_is_normalised_and_rejects_names_that_cannot_be_an_instance_id():
    import pytest
    import typer

    assert cli._soperator_cluster_name_option(None) is None
    assert cli._soperator_cluster_name_option(" Sop_A ") == "sop-a"
    for bad in ("-lead", "has space", "x" * 64, ""):
        with pytest.raises(typer.BadParameter):
            cli._soperator_cluster_name_option(bad)


def test_named_soperator_cluster_keeps_instance_id_cluster_name_and_app_target_aligned():
    payload = {
        "infra": {
            "components": [
                {"id": "mk8s", "instance_id": "mk8s", "enabled": True, "inputs": {"cluster": {}}},
                {"id": "sfs", "instance_id": "sfs", "enabled": True, "inputs": {}},
            ]
        },
        "apps": {
            "charts": [
                {
                    "id": "soperator",
                    "instance_id": "mk8s",
                    "enabled": True,
                    "values": {"clusterName": "mk8s"},
                }
            ]
        },
    }

    cli._name_new_soperator_cluster(payload, "sop-a")

    cluster = payload["infra"]["components"][0]
    assert cluster["instance_id"] == "sop-a"
    assert cluster["inputs"]["cluster"]["cluster_name"] == "sop-a"
    soperator = payload["apps"]["charts"][0]
    assert soperator["instance_id"] == "sop-a"
    assert soperator["values"]["clusterName"] == "sop-a"
    assert cli._active_infra_resource_identity_issues(payload) == []
