"""Private current issue projection. No recovery, reconciliation or dispatch."""

import hashlib
import json
from pathlib import Path
import re
import time

from . import runner
from .store import Store

_ACTIONS = {
    "declared_hold": "Resolve the recorded hold through its authorized owner.",
    "budget_exhausted": "Review the retained failures and remaining-scope decision; do not reset attempts.",
    "unknown_effects": "Reconcile the exact native invocation before any retry.",
    "check_failed": "Inspect the retained check result, fix its cause, then authorize recovery.",
    "review_failed": "Inspect the retained review and authorize a scoped correction.",
    "runtime_restart_required": "Use a stopped runtime update and verified restart.",
    "recovery_pending": "Finish or reconcile the existing recovery publication.",
    "resource_wait": "Inspect the current resource or claim wait; the coordinator rechecks admission.",
    "coordinator_wait": "Inspect the recorded coordinator wait and resolve its cause.",
    "observation_unavailable": "Restore access to current workflow state; missing evidence is not healthy state.",
    "coordinator_failed": "Inspect the private supervisor log and repair the cause before restart.",
    "blocked": "Inspect workflow status and the retained result; resolve the blocker through its owner.",
}
_REASONS = {
    "check_failed": "check_failed",
    "checks_failed": "check_failed",
    "changes_requested": "review_failed",
    "review_failed": "review_failed",
    "plan_review_invalid": "review_failed",
    "plan_review_not_passed": "review_failed",
    "planning_budget_exhausted": "budget_exhausted",
    "batch_runtime_amendment_required": "runtime_restart_required",
    "planner_effects_unresolved": "unknown_effects",
    "plan_review_effects_unresolved": "unknown_effects",
}


def _identifier(value):
    if (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value)
        and not runner.contains_sensitive(value)
    ):
        return value
    return "redacted"


def _issue(category, *, item=None, task=None, **details):
    value = {"category": category, "next_action": _ACTIONS[category], **details}
    if item is not None:
        value["item_id"] = _identifier(item)
    if task is not None:
        value["task_id"] = _identifier(task)
    value["id"] = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return value


def _run_snapshot(directory, project_id):
    directory = Path(directory)
    config = runner.read_json(directory / "run.json")
    if (
        Path(config["database"]) != directory.parent.parent / "state.sqlite"
        or config["run_id"] != directory.name
    ):
        raise ValueError("Run database binding differs")
    return Store(config["database"], create=False).watcher_snapshot(
        config["run_id"], project_id
    )


def build(snapshot, *, reason=None, read_run=_run_snapshot):
    """Report all current issues; raw hold/worker prose never leaves its owner."""
    issues, coverage, dependencies = [], [], []
    if snapshot.get("pending_amendments"):
        issues.append(_issue("recovery_pending"))
    if snapshot.get("wait_reason"):
        reason_code = snapshot["wait_reason"]
        category = (
            "blocked"
            if reason_code == "no_eligible_unblocked_backlog"
            else "unknown_effects"
            if reason_code == "cancellation_effects_unresolved"
            else "resource_wait"
            if reason_code
            in {"shared_native_capacity", "destination_busy", "resources_unavailable"}
            else "coordinator_wait"
        )
        issues.append(_issue(category, scope="project"))
    if reason == "coordinator_busy":
        issues.append(_issue("resource_wait", scope="coordinator"))
    elif reason in _ACTIONS:
        issues.append(_issue(reason, scope="watcher"))
    items = snapshot["items"]
    states = {item["id"]: item["state"] for item in items}
    for item in items:
        identifier, state = item["id"], item["state"]
        if state in {"blocked", "unknown"}:
            category = (
                "unknown_effects"
                if state == "unknown"
                else "declared_hold"
                if item.get("held")
                else _REASONS.get(item.get("reason"), "blocked")
            )
            issues.append(_issue(category, item=identifier))
        unmet = [
            key for key in item.get("depends_on", []) if states.get(key) != "delivered"
        ]
        if unmet and state not in {"delivered", "cancelled"}:
            dependencies.append(
                {
                    "item_id": _identifier(identifier),
                    "waiting_on": [_identifier(key) for key in unmet],
                }
            )
        if not item.get("run_dir") or state in {"delivered", "cancelled"}:
            continue
        try:
            current = read_run(item["run_dir"], snapshot["config"]["project_id"])
            coverage.append(
                {
                    "item_id": _identifier(identifier),
                    "status": "observed",
                    "observed_at": current["observed_at"],
                }
            )
            if current["pending_amendments"]:
                issues.append(_issue("recovery_pending", item=identifier))
            if current["wait"]:
                issues.append(_issue("resource_wait", item=identifier))
            for task in current["tasks"]:
                if task["status"] not in {"blocked", "unknown"}:
                    continue
                code = task["reason"] if type(task["reason"]) is str else "blocked"
                category = (
                    "unknown_effects"
                    if task["status"] == "unknown"
                    else "budget_exhausted"
                    if task["attempt"] >= task["max_attempts"]
                    else _REASONS.get(code, "blocked")
                )
                issues.append(
                    _issue(
                        category,
                        item=identifier,
                        task=task["task_id"],
                        attempt=task["attempt"],
                        max_attempts=task["max_attempts"],
                        remaining_attempts=max(
                            0, task["max_attempts"] - task["attempt"]
                        ),
                    )
                )
        except Exception:
            # Reporting is advisory: no raw exception strings or healthy-state inference.
            coverage.append(
                {"item_id": _identifier(identifier), "status": "unavailable"}
            )
            issues.append(_issue("observation_unavailable", item=identifier))
    if snapshot["state"] in {"blocked", "interrupted"} and not issues:
        issues.append(_issue("blocked", scope="project"))
    return {
        "issues": issues,
        "issue_count": len(issues),
        "dependencies": dependencies,
        "coverage": {
            "atomic_across_runs": False,
            "runs": coverage,
            "complete": reason != "observation_unavailable"
            and all(row["status"] == "observed" for row in coverage),
        },
        "observed_at": time.time(),
    }
