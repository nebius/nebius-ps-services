"""`validate` must reject dashboard files that `render` would refuse to read."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from grafana_fakes import dashboard
from nebius_cxcli import cli
from nebius_cxcli.grafana_dashboards import content_digest, json_bytes


def _config(*declarations: dict, enabled: bool = True) -> dict:
    return {
        "apps": {
            "charts": [
                {"id": "grafana", "enabled": enabled, "dashboard_imports": list(declarations)}
            ]
        }
    }


def _declared(tmp_path: Path, name: str = "board") -> dict:
    value = dashboard(name)
    target = tmp_path / "grafana_dashboards" / f"{name}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(json_bytes(value))
    return {
        "uid": value["uid"],
        "json_file": f"grafana_dashboards/{name}.json",
        "sha256": content_digest(value),
    }


def test_present_and_unchanged_dashboard_file_has_no_issue(tmp_path: Path) -> None:
    assert (
        cli._dashboard_import_file_issues(
            _config(_declared(tmp_path)), SimpleNamespace(project_dir=tmp_path)
        )
        == []
    )


def test_missing_dashboard_file_is_reported_with_its_project_relative_path(
    tmp_path: Path,
) -> None:
    declaration = _declared(tmp_path)
    (tmp_path / declaration["json_file"]).unlink()

    issues = cli._dashboard_import_file_issues(
        _config(declaration), SimpleNamespace(project_dir=tmp_path)
    )

    assert len(issues) == 1
    assert "'grafana_dashboards/board.json'" in issues[0]
    assert "regular non-symlink file" in issues[0]
    assert str(tmp_path) not in issues[0]


def test_changed_content_and_wrong_uid_are_reported(tmp_path: Path) -> None:
    changed = {**_declared(tmp_path, "changed"), "sha256": "a" * 64}
    renamed = {**_declared(tmp_path, "renamed"), "uid": "another-uid"}

    issues = cli._dashboard_import_file_issues(
        _config(changed, renamed), SimpleNamespace(project_dir=tmp_path)
    )

    assert ["content changed" in issues[0], "UID differs" in issues[1]] == [True, True]


def test_files_render_never_reads_are_not_checked(tmp_path: Path) -> None:
    manual = {"uid": "manual", "json_file": "absent.json", "sha256": "a" * 64, "replay": False}
    missing = {"uid": "x", "json_file": "absent.json", "sha256": "a" * 64}

    assert (
        cli._dashboard_import_file_issues(_config(manual), SimpleNamespace(project_dir=tmp_path))
        == []
    )
    assert (
        cli._dashboard_import_file_issues(
            _config(missing, enabled=False), SimpleNamespace(project_dir=tmp_path)
        )
        == []
    )


def test_configs_without_dashboard_declarations_never_touch_the_project_directory() -> None:
    assert cli._dashboard_import_file_issues({"apps": {"charts": []}}, object()) == []
    assert cli._dashboard_import_file_issues("not-a-mapping", object()) == []
