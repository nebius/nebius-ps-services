"""Validation of the Grafana dashboard files a project declares for import."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .runtime_config import to_plain_data


def _dashboard_import_file_issues(config: Any, paths: Any) -> list[str]:
    """Check every dashboard file that render will read, so validate fails first."""
    from .grafana_dashboards import content_digest, read_dashboard
    from .project_bundle_transaction import normalize_project_bundle_target

    issues: list[str] = []
    payload = to_plain_data(config)
    apps = payload.get("apps") if isinstance(payload, Mapping) else None
    rows = apps.get("charts") if isinstance(apps, Mapping) else None
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping) or not row.get("enabled", False):
            continue
        for declaration in row.get("dashboard_imports") or []:
            if not isinstance(declaration, Mapping) or not declaration.get("replay", True):
                continue
            json_file = str(declaration.get("json_file") or "")
            try:
                project_dir = Path(paths.project_dir)
                dashboard = read_dashboard(
                    normalize_project_bundle_target(project_dir, project_dir / json_file)
                )
                if dashboard["uid"] != declaration.get("uid"):
                    raise ValueError("its UID differs from the declared uid")
                if content_digest(
                    dashboard, str(declaration.get("folder_uid") or "")
                ) != declaration.get("sha256"):
                    raise ValueError(
                        "its content changed since it was declared; run grafana import --overwrite"
                    )
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                issues.append(f"Grafana dashboard import {json_file!r} is not usable: {exc}")
    return issues
