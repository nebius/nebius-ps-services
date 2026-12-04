#!/usr/bin/env python3
"""Validate live evidence against Git and canonical Implement state."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Any


TOP_KEYS = {
    "schema",
    "generation_id",
    "status",
    "project_head",
    "orchestration",
    "application",
    "artifacts",
}
ORCHESTRATION_KEYS = {
    "dependency_graph",
    "worker_isolation",
    "reviewed_commits",
    "checked_integration",
    "local_delivery",
    "direct_intake",
    "pinned_runner",
    "slot_refill",
    "native_overlap",
    "final_alignment",
    "completed_continuation",
}
APPLICATION_KEYS = {
    "frontend",
    "api_crud",
    "database_correlation",
    "restart_persistence",
    "loopback_only",
    "database_private",
}
ARTIFACT_KEYS = {"application", "browser"}
APPLICATION_EVIDENCE_KEYS = {
    "schema",
    "generation_id",
    "services",
    "web_port",
    "frontend_body_sha256",
    "created_task",
    "database_task",
    "persisted_after_restart",
}
def _dependency_contract_errors(tasks: Any) -> list[str]:
    if not isinstance(tasks, list) or not all(isinstance(task, dict) for task in tasks):
        return ["runner tasks are missing"]
    scripts = str(Path(__file__).resolve().parents[2] / "worktree/scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from local_workflow.store import paths_conflict
    first = [task for task in tasks if not task.get("depends_on")]
    errors = []
    for index, left in enumerate(first):
        for right in first[index + 1:]:
            if any(paths_conflict(a, b) for a in left["write_paths"] for b in right["write_paths"]):
                errors.append("independent tier write paths overlap")
    owners = set()
    for tier in ("app/frontend", "app/api", "app/database"):
        selected = [task["id"] for task in first if tier + "/**" in task["write_paths"]]
        if len(selected) != 1:
            errors.append("each tier requires one independent owner")
        owners.update(selected)
    if len(owners) != 3:
        errors.append("three distinct tier owners are required")
    integration = [task for task in tasks if "compose.yaml" in task["write_paths"]]
    if len(integration) != 1 or not owners.issubset(set(integration[0]["depends_on"])):
        errors.append("compose integration must depend on all tier owners")
    return errors


def _project_tasks(observed):
    """Namespace finite graphs and retain the project's serial batch boundary."""
    tasks, previous = [], []
    for batch in observed["runs"]:
        prefix = batch["run"]["run_id"] + ":"
        current = []
        for task in batch["run"]["plan"]["tasks"]:
            identity = prefix + task["id"]
            tasks.append({**task, "id": identity,
                          "depends_on": previous + [prefix + item for item in task["depends_on"]]})
            current.append(identity)
        previous = previous + current
    return tasks


def _boolean_map(value: Any, keys: set[str], label: str, errors: list[str]) -> None:
    if not isinstance(value, dict) or set(value) != keys:
        errors.append(f"{label} must contain exactly the required keys")
        return
    for key in sorted(keys):
        if not isinstance(value[key], bool):
            errors.append(f"{label}.{key} must be boolean")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact(
    artifacts: Any, evidence_root: Path, errors: list[str]
) -> tuple[dict[str, Any], str] | None:
    if not isinstance(artifacts, dict) or set(artifacts) != ARTIFACT_KEYS:
        errors.append("artifacts must contain exactly application and browser")
        return None
    item = artifacts["application"]
    if not isinstance(item, dict) or set(item) != {"path", "sha256"}:
        errors.append("application artifact must contain path and sha256")
        return None
    relative = item.get("path")
    digest = item.get("sha256")
    if not isinstance(relative, str) or relative != "evidence/application.json":
        errors.append("application artifact path must be evidence/application.json")
        return None
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        errors.append("application artifact path is unsafe")
        return None
    candidate = evidence_root.parent / Path(*pure.parts)
    root = evidence_root.resolve()
    if candidate.is_symlink() or not candidate.is_file():
        errors.append("application artifact is missing or symlinked")
        return None
    resolved = candidate.resolve()
    if os.path.commonpath((str(root), str(resolved))) != str(root):
        errors.append("application artifact escapes evidence root")
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        errors.append("application artifact digest is invalid")
        return None
    if _sha256(candidate) != digest:
        errors.append("application artifact digest does not match")
        return None
    value = json.loads(candidate.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != APPLICATION_EVIDENCE_KEYS:
        errors.append("application evidence has an invalid shape")
        return None
    return value, digest


def _validate_application(
    value: dict[str, Any], generation: Any, lifecycle: dict[str, Any] | None = None
) -> list[str]:
    errors: list[str] = []
    if value.get("schema") != "implement-test/application-evidence-v1":
        errors.append("application evidence schema is invalid")
    if value.get("generation_id") != generation:
        errors.append("application evidence generation does not match")
    if value.get("services") != ["api", "db", "frontend"]:
        errors.append("application evidence must prove exactly three live services")
    port = value.get("web_port")
    if type(port) is not int or not 1 <= port <= 65535:
        errors.append("application evidence has an invalid loopback port")
    if not re.fullmatch(r"[0-9a-f]{64}", str(value.get("frontend_body_sha256", ""))):
        errors.append("application evidence lacks frontend content proof")
    created = value.get("created_task")
    database = value.get("database_task")
    if (
        not isinstance(created, dict)
        or set(created) != {"id", "title", "completed"}
        or type(created.get("id")) is not int
        or created.get("title") != "Verifier task"
        or created.get("completed") is not True
    ):
        errors.append("application evidence does not prove API create/update")
    if database != created:
        errors.append("database evidence does not correlate to the API task")
    if value.get("persisted_after_restart") is not True:
        errors.append("application evidence does not prove restart persistence")
    if lifecycle is not None:
        if lifecycle.get("owner") != "implement-test":
            errors.append("application evidence lifecycle owner does not match")
        if lifecycle.get("generation_id") != generation:
            errors.append("application evidence lifecycle generation does not match")
        if lifecycle.get("live_started") is not True:
            errors.append("application evidence lifecycle was not live")
        if lifecycle.get("web_port") != port:
            errors.append("application evidence port does not match lifecycle state")
    return errors


def _git(project: Path, *arguments: str) -> str:
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    completed = subprocess.run(
        ["git", *arguments],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise ValueError((completed.stderr or completed.stdout or "git failed")[:300])
    return completed.stdout.strip()


def _validate_orchestration(project, run_dir, scripts, invocation_receipt, expected_head):
    expected_scripts = Path(__file__).resolve().parents[2] / "worktree/scripts"
    try:
        if scripts != expected_scripts or any(path.is_symlink() for path in (project, run_dir, scripts, invocation_receipt)):
            raise ValueError("validation requires canonical helpers and owned evidence")
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import implement_observation as observation
        from public_workflow_trial import validate_receipt, validate_projects
        from local_workflow import workspace
        receipt = observation.read(invocation_receipt)
        observed = observation.project_completed(Path(receipt["project_dir"]))
        if (observed["config"]["project_root"] != str(project / "project-a")
                or observed["run_dirs"][0] != run_dir):
            raise ValueError("runner completed a different project")
        failures = _dependency_contract_errors(_project_tasks(observed))
        if failures:
            raise ValueError("; ".join(failures))
        if (observed["config"]["max_workers"] != 2
                or any(batch["run"]["max_workers"] != 2 for batch in observed["runs"])):
            raise ValueError("fixture did not preserve its two-worker contract")
        delivery = sorted((row for row in observed["runs"][-1]["operations"] if row["kind"] == "delivery"),
                          key=lambda row: row["created_at"])[-1]
        manifest = workspace._source_scan(project / "project-a")[0]
        if manifest != delivery["payload"]["prepared"]["candidate_manifest"]:
            raise ValueError("delivered project differs from the checked candidate")
        validate_receipt(invocation_receipt, run_dir, observed["runs"][0]["plan_sha256"])
        validate_projects(invocation_receipt.parent, project, run_dir.parent.parent.parent)
        if _git(project, "rev-parse", "HEAD") != expected_head or _git(project, "status", "--porcelain"):
            raise ValueError("aggregate Git identity changed")
        origin = project.parent / "origin.git"
        if (origin.is_symlink() or not origin.is_dir()
                or Path(_git(project, "remote", "get-url", "origin")).resolve() != origin.resolve()):
            raise ValueError("owned local origin identity changed")
        return []
    except (AttributeError, ImportError, OSError, TypeError, ValueError, RuntimeError, KeyError):
        return ["shared-runner delivery, task or public invocation evidence failed"]


def validate_results(
    data: Any,
    evidence_root: Path,
    expected_generation: str | None = None,
    *,
    project_root: Path | None = None,
    run_dir: Path | None = None,
    workflow_scripts: Path | None = None,
    invocation_receipt: Path | None = None,
    lifecycle_state: Path | None = None,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict) or set(data) != TOP_KEYS:
        return ["manifest must contain exactly the required top-level keys"]
    if data["schema"] != "implement-test/live-results-v3":
        errors.append("unsupported schema")
    generation = data["generation_id"]
    if not isinstance(generation, str):
        errors.append("generation_id must be a UUID string")
    else:
        try:
            if str(uuid.UUID(generation)) != generation:
                raise ValueError
        except ValueError:
            errors.append("generation_id must be a canonical UUID string")
    if expected_generation is not None and generation != expected_generation:
        errors.append("generation_id does not match the active lifecycle")
    if data["status"] not in {"PASS", "PARTIAL", "FAIL"}:
        errors.append("status must be PASS, PARTIAL, or FAIL")
    head = data["project_head"]
    if (
        not isinstance(head, str)
        or len(head) not in {40, 64}
        or any(c not in "0123456789abcdef" for c in head)
    ):
        errors.append("project_head must be a lowercase Git object ID")
    _boolean_map(data["orchestration"], ORCHESTRATION_KEYS, "orchestration", errors)
    _boolean_map(data["application"], APPLICATION_KEYS, "application", errors)
    application = _artifact(data["artifacts"], evidence_root, errors)
    lifecycle: dict[str, Any] | None = None
    if lifecycle_state is not None:
        if lifecycle_state.is_symlink() or not lifecycle_state.is_file():
            errors.append("lifecycle state is missing or symlinked")
        else:
            lifecycle = json.loads(lifecycle_state.read_text(encoding="utf-8"))
    if application is not None:
        application_value, application_digest = application
        errors.extend(_validate_application(application_value, generation, lifecycle))
        if (
            lifecycle is not None
            and lifecycle.get("application_evidence_sha256") != application_digest
        ):
            errors.append(
                "application evidence was not recorded by the lifecycle helper"
            )
    if data["status"] == "PASS":
        try:
            import implement_browser
            import implement_catalog
            if lifecycle is None or lifecycle_state is None:
                raise ValueError("browser evidence requires lifecycle ownership")
            run_path = lifecycle_state.parent
            implement_catalog.validate(lifecycle, run_path)
            browser = data["artifacts"].get("browser")
            if (not isinstance(browser, dict) or set(browser) != {"path", "sha256"}
                    or browser["path"] != "evidence/browser.json"
                    or browser["sha256"] != lifecycle.get("browser_evidence_sha256")):
                raise ValueError("browser artifact is missing or changed")
            implement_browser.validate(lifecycle, run_path)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            errors.append("browser/catalog evidence is incomplete: " + str(error)[:150])
        for group in (data["orchestration"], data["application"]):
            if isinstance(group, dict) and any(
                value is not True for value in group.values()
            ):
                errors.append("PASS requires every semantic capability to be true")
                break
        if None in {
            project_root,
            run_dir,
            workflow_scripts,
            invocation_receipt,
            lifecycle_state,
        }:
            errors.append(
                "PASS requires direct project and orchestration state validation"
            )
        else:
            errors.extend(
                _validate_orchestration(
                    project_root.resolve(),
                    run_dir.resolve(),
                    workflow_scripts.resolve(),
                    invocation_receipt.resolve(),
                    head,
                )
            )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--expected-generation")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--workflow-scripts", type=Path)
    parser.add_argument("--invocation-receipt", type=Path)
    parser.add_argument("--lifecycle-state", type=Path)
    args = parser.parse_args()
    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    errors = validate_results(
        data,
        args.evidence_root,
        args.expected_generation,
        project_root=args.project_root,
        run_dir=args.run_dir,
        workflow_scripts=args.workflow_scripts,
        invocation_receipt=args.invocation_receipt,
        lifecycle_state=args.lifecycle_state,
    )
    print(json.dumps({"valid": not errors, "errors": errors}, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
