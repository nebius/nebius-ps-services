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
