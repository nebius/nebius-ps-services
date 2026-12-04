"""Retain sanitized projections of current shared-runner SQLite evidence."""
from __future__ import annotations

from pathlib import Path
import json
import re

import implement_observation as observation


class StatisticsError(RuntimeError):
    """Observed runner state does not substantiate completion."""


def reports(run_dir: Path, *, complete=False):
    try:
        observed = observation.completed(run_dir) if complete else observation.snapshot(run_dir, history=True)
        run = observed["run"]
        counts = {}
        for task in observed["tasks"]:
            counts[task["status"]] = counts.get(task["status"], 0) + 1
        report = {
            "schema": "implement-test/local-run-report-v1",
            "run_id": run["run_id"], "profile": run["profile"], "state": run["state"],
            "plan_sha256": observed["plan_sha256"],
            "authority_sha256": observed["authority_sha256"],
            "release_sha256": observed["config"]["release"]["digest"],
            "task_counts": counts, "attempts": len(observed["attempts"]),
            "event_count": len(observed["events"]),
            "pending_effects": sum(row["state"] != "completed" for row in observed["operations"]),
            "native_activity": observation.activity(observed),
            "live_application": "not_established_by_runner_reporting",
        }
        if complete and not {"run_created", "task_launched", "task_completed"}.issubset(
                {event["kind"] for event in observed["events"]}):
            raise ValueError("required runner execution history is missing")
        from workflow_security import contains_sensitive
        encoded = json.dumps(report)
        if contains_sensitive(encoded) or re.search(r"https?://|/(?:Users|home|private|tmp)/", encoded):
            raise ValueError("unsafe report content")
        return {"current.json": report}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise StatisticsError("Shared runner reporting is missing, changed or incomplete.") from error


def require_complete(run_dir: Path):
    report = reports(run_dir, complete=True)["current.json"]
    return {"status": "PASS", "reports": 1,
            "terminal_sha256": observation.digest(report)}


def archive(home: Path, destination: Path):
    """Archive metadata projections only; retain each distinct version unchanged."""
    manifest = {"schema": "implement-test/statistics-retention-v2", "reports": [], "gaps": []}
    for run_dir in sorted((home / "local-workflows/runs").glob("*")):
        if not run_dir.is_dir() or run_dir.is_symlink():
            raise StatisticsError("Registered runner directory is unsafe.")
        for report in reports(run_dir).values():
            target = destination / run_dir.name / (observation.digest(report) + ".json")
            if target.exists():
                if observation.read(target) != report:
                    raise StatisticsError("Retained report changed.")
            else:
                observation.write(target, report, exclusive=True)
            manifest["reports"].append(target.relative_to(destination).as_posix())
    if not manifest["reports"]:
        manifest["gaps"].append("No shared-runner execution was recorded.")
    observation.write(destination / "retention.json", manifest)
    return manifest
