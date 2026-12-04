"""Accepted project backlog around the existing finite-run scheduling owner.

Only this owner admits batches. Native planning returns data, never workflow
authority. Each item retains one run and its cumulative attempts permanently.
"""

from __future__ import annotations

import concurrent.futures
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid

from . import capacity, hosts, runner, workspace
from .project_store import ProjectStore, ProjectStoreError
from .store import Store, StoreError, validate_plan, validate_write_path, paths_conflict


PLANNER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["planned", "blocked"]},
        "plan_json": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["status", "plan_json", "reason"],
}


def registry(state_root=None):
    root = (
        Path(state_root)
        if state_root is not None
        else Path(
            os.environ.get(
                "LOCAL_WORKFLOW_STATE_HOME",
                str(Path.home() / ".local/state/agent-workflows"),
            )
        )
    )
    if not root.is_absolute():
        raise runner.RunnerError("Project state home must be absolute")
    return root


def key(root):
    return hashlib.sha256(os.fsencode(str(Path(root).resolve(strict=True)))).hexdigest()


def discover(root, *, state_root=None):
    """Bounded ancestor lookup; never enumerate historical projects or runs."""
    location = Path(root).resolve(strict=True)
    for candidate in (location, *location.parents):
        pointer = registry(state_root) / "projects" / key(candidate) / "current.json"
        if not pointer.exists():
            continue
        value = runner.read_json(pointer)
        if not re.fullmatch(r"[a-f0-9]{64}", str(value.get("objective_id", ""))):
            raise runner.RunnerError("Invalid project registration identity")
        directory = pointer.parent / "objectives" / value["objective_id"]
        config = runner.read_json(directory / "project.json")
        if (
            config["project_root"] != str(candidate)
            or config["project_id"] != value["objective_id"]
        ):
            raise runner.RunnerError("Project registration does not match its root")
        return directory
    return None


def _within(path, scopes):
    return any(
        path == scope
        or path == scope.removesuffix("/**")
        or path.startswith(scope.removesuffix("/**") + "/")
        for scope in scopes
    )


def validate_item_plan(spec, plan, profile):
    plan = validate_plan(plan)
    if plan.get("schema") != "local-workflow/plan-v1" or plan.get("profile") != profile:
        raise runner.RunnerError(
            "Batch plan schema/profile differs from accepted scope"
        )
    if not plan["checks"] or (spec["checks"] and plan["checks"] != spec["checks"]):
        raise runner.RunnerError(
            "Batch plan must retain the accepted whole-change checks"
        )
    for task in plan["tasks"]:
        if not task["write_paths"] or any(
            not _within(p, spec["write_paths"]) for p in task["write_paths"]
        ):
            raise runner.RunnerError("Planned task exceeds the accepted write scope")
        if any(
            paths_conflict(path, forbidden)
            for path in task["write_paths"]
            for forbidden in spec.get("forbidden_write_paths", [])
        ):
            raise runner.RunnerError("Planned task overlaps an owner-protected path")
        if task["max_attempts"] > spec["max_attempts"]:
            raise runner.RunnerError("Planned task exceeds the accepted attempt limit")
        procedures = task.get("procedures", ["sdlc-implement-plan"])
        if (
            type(procedures) is not list
            or not procedures
            or any(
                type(name) is not str or name not in runner.PROCEDURES
                for name in procedures
            )
            or len(set(procedures)) != len(procedures)
        ):
            raise runner.RunnerError("Planned procedure is unsupported")
        if profile == "sdlc" and (
            not task.get("requirements")
            or not set(task["requirements"]) <= set(spec["requirements"])
            or task.get("milestone")
            != spec.get("task_milestones", {}).get(task["id"], spec["milestone"])
        ):
            raise runner.RunnerError("Planned task lost accepted lifecycle mappings")
    if profile == "sdlc" and {
        r for t in plan["tasks"] for r in t["requirements"]
    } != set(spec["requirements"]):
        raise runner.RunnerError("Planned tasks omit accepted requirements")
    if spec.get("task_budgets"):
        retained, fresh = set(spec["task_budgets"]), set(spec.get("new_task_ids", []))
        if retained & fresh or retained | fresh != {t["id"] for t in plan["tasks"]}:
            raise runner.RunnerError(
                "Retained and new task budget identities must remain exact"
            )
        if any(t["max_attempts"] > 3 for t in plan["tasks"] if t["id"] in fresh):
            raise runner.RunnerError(
                "New tasks cannot use an unrelated retained repair budget"
            )
    if runner.contains_sensitive(json.dumps(plan)):
        raise runner.RunnerError("Plan contains sensitive material")
    return plan


def normalize_backlog(backlog, profile):
    value = json.loads(json.dumps(backlog, allow_nan=False))
    if value.get("schema") != "local-workflow/backlog-v1" or not value.get("objective"):
        raise runner.RunnerError(
            "Expected an accepted local-workflow/backlog-v1 objective"
        )
    if profile not in {"implement", "sdlc"} or value.get("profile") != profile:
        raise runner.RunnerError("Backlog profile does not match entry")
    if not isinstance(value.get("items"), list) or not value["items"]:
        raise runner.RunnerError("Accepted backlog needs at least one item")
    for spec in value["items"]:
        spec.setdefault("dependencies", [])
        spec.setdefault("requirements", [])
        spec.setdefault("milestone", "implementation")
        spec.setdefault("max_attempts", 3)
        spec.setdefault("task_budgets", {})
        resources = spec.get("exclusive_resources", [])
        if (
            type(resources) is not list
            or any(
                type(name) is not str or not name.strip() or "\0" in name
                for name in resources
            )
            or len(resources) != len(set(resources))
        ):
            raise runner.RunnerError(
                "Exclusive resources must be distinct nonempty strings"
            )
        spec.setdefault("checks", spec.get("plan", {}).get("checks", []))
        if (
            not spec.get("goal")
            or not spec.get("write_paths")
            or not (spec["checks"] or spec.get("acceptance"))
        ):
            raise runner.RunnerError(
                "Each backlog item needs goal, write scope and checks or accepted criteria"
            )
        if type(spec["max_attempts"]) is not int or spec["max_attempts"] < 1:
            raise runner.RunnerError("Invalid backlog attempt ceiling")
        for path in spec["write_paths"]:
            validate_write_path(path)
        for path in spec.get("forbidden_write_paths", []):
            validate_write_path(path)
        # Reuse the normal command grammar, even before native planning.
        validate_plan(
            {
                "tasks": [
                    {
                        "id": "check-scope",
                        "goal": spec["goal"],
                        "checks": spec["checks"],
                    }
                ]
            }
        )
        if spec.get("plan") is not None:
            spec["plan"] = validate_item_plan(spec, spec["plan"], profile)
        elif spec["task_budgets"]:
            raise runner.RunnerError(
                "Retained task budgets require their explicit frozen plan"
            )
        if profile == "sdlc" and not spec["requirements"]:
            raise runner.RunnerError("SDLC backlog needs accepted requirement mappings")
    if runner.contains_sensitive(json.dumps(value)):
        raise runner.RunnerError("Backlog contains sensitive material")
    return value


def from_plan(plan, *, migration_receipt=None, task_budget_map=None):
    plan = validate_plan(plan)
    tasks = plan["tasks"]
    item = {
        "id": "batch-1",
        "goal": plan["objective"],
        "dependencies": [],
        "write_paths": sorted({p for t in tasks for p in t["write_paths"]}),
        "requirements": sorted({r for t in tasks for r in t.get("requirements", [])}),
        "milestone": tasks[0].get("milestone", "implementation"),
        "max_attempts": max(t["max_attempts"] for t in tasks),
        "checks": plan["checks"],
        "plan": plan,
        "task_budgets": task_budget_map or {},
        "task_milestones": {
            t["id"]: t.get("milestone", "implementation") for t in tasks
        },
    }
    if migration_receipt is not None:
        item["migration_receipt"] = str(Path(migration_receipt).resolve(strict=True))
    return {
        "schema": "local-workflow/backlog-v1",
        "objective": plan["objective"],
        "profile": plan["profile"],
        "items": [item],
    }


def admit(root, host, profile, backlog, *, max_workers=8, state_root=None):
    root = Path(root).resolve(strict=True)
    backlog = normalize_backlog(backlog, profile)
    if (
        host not in {"codex", "claude"}
        or type(max_workers) is not int
        or not 1 <= max_workers <= 8
    ):
        raise runner.RunnerError("Invalid native host or worker ceiling")
    location = runner.private_directory(registry(state_root) / "projects" / key(root))
    identity = runner.digest(
        {"root": str(root), "backlog": backlog, "max_workers": max_workers}
    )
    with runner.file_lock(location / "entry.lock"):
        pointer = location / "current.json"
        if pointer.exists():
            old = runner.read_json(pointer)
            old_dir = location / "objectives" / old["objective_id"]
            prior = Project(old_dir).status()
            if old["objective_id"] == identity:
                return {**prior, "project_dir": str(old_dir), "status": "existing"}
            if prior["state"] not in {"completed", "cancelled"}:
                raise runner.RunnerError(
                    "An accepted project objective already exists; use status or continue"
                )
        directory = runner.private_directory(location / "objectives" / identity)
        config_file = directory / "project.json"
        if config_file.exists():
            config = runner.read_json(config_file)
        else:
            release = runner.pin_release(
                directory, {"tasks": [{"procedures": sorted(runner.PROCEDURES)}]}
            )
            config = {
                "schema": "local-workflow/project-v1",
                "project_id": identity,
                "project_root": str(root),
                "host": host,
                "profile": profile,
                "objective": backlog["objective"],
                "max_workers": max_workers,
                "database": str(directory / "project.sqlite"),
                "release": release,
                "run_state_root": str(runner.home(host)),
                "backlog_digest": runner.digest(backlog),
            }
            runner.write_json(config_file, config)
        store = ProjectStore(config["database"])
        store.admit(config, backlog["items"])
        for spec in backlog["items"]:
            if spec.get("hold_reason"):
                store.finish_item(spec["id"], "blocked", reason=spec["hold_reason"])
        runner.write_json(pointer, {"objective_id": identity})
    return {
        **Project(directory).status(),
        "status": "created",
        "project_dir": str(directory),
    }


class Project:
    def __init__(
        self,
        directory,
        *,
        controller=runner.Controller,
        native=hosts.execute,
        observe_resources=runner.resource_observation,
        wait_seconds=60,
    ):
        self.directory = Path(directory).resolve(strict=True)
        self.config = runner.read_json(self.directory / "project.json")
        if (
            self.config.get("schema") != "local-workflow/project-v1"
            or Path(self.config["database"]) != self.directory / "project.sqlite"
        ):
            raise runner.RunnerError("Project database binding is invalid")
        self.store = ProjectStore(self.config["database"], create=False)
        self.controller, self.native = controller, native
        self.observe_resources, self.wait_seconds = observe_resources, wait_seconds

    def status(self):
        from .watcher import observation
        value = self.store.status()
        active = []
        for item in self.store.items():
            if item["run_dir"] and item["state"] != "delivered":
                active.append(self.controller(item["run_dir"]).status())
        pool_path = capacity.default_path()
        occupancy = (
            capacity.Capacity(create=False).active() if pool_path.exists() else []
        )
        return {
            **value,
            "project_dir": str(self.directory),
            "active_runs": active,
            "active_claims": sum(r.get("active_tasks", 0) for r in active),
            "native_liveness": "unobserved",
            "watcher": observation(self.directory),
            "managed_native_slots": len(occupancy),
            "project_native_slots": sum(
                lease["owner"].get("project_id") == self.config["project_id"]
                for lease in occupancy
            ),
        }

    def control(self, action):
        if action not in {"pause", "cancel", "continue"}:
            raise runner.RunnerError("Unsupported project control")
        state = {"pause": "paused", "cancel": "cancelling", "continue": "active"}[
            action
        ]
        current = self.store.project()["state"]
        if current in {"completed", "cancelled"}:
            return self.status()
        if current == "cancelling":
            state, action = "cancelling", "cancel"
        self.store.set_state(state)
        for item in self.store.items():
            if not item["run_dir"] or item["state"] == "delivered":
                continue
            run = self.controller(item["run_dir"])
            if action == "cancel":
                run.store.cancel_run(run.id)
            elif action == "pause":
                run.store.set_run_state(run.id, "paused")
            elif item["state"] in {"blocked", "unknown"}:
                # Same run, same attempt accounting; execute determines retry eligibility.
                self.store.finish_item(item["id"], "running", reason=None)
        return self.status()

    def _stopped(self, stop_requested):
        return stop_requested() or self.store.project()["state"] in {
            "paused",
            "cancelling",
            "cancelled",
        }

    def _wait(self, reason, stop_requested):
        self.store.record_wait(reason, time.time() + self.wait_seconds)
        deadline = time.monotonic() + self.wait_seconds
        while time.monotonic() < deadline and not self._stopped(stop_requested):
            time.sleep(min(0.2, max(0, deadline - time.monotonic())))

    def _plan(self, item, stop_requested):
        reservation = self._reserve_planning(item)
        if reservation is not None:
            self._run_planning(item, stop_requested, reservation)

    def _reserve_planning(self, item):
        self.store.require_ready()
        if item["planning_attempts"] >= 3:
            self.store.finish_item(
                item["id"], "blocked", reason="planning_budget_exhausted"
            )
            return
        pool = self._planning_capacity()
        attempt = item["planning_attempts"] + 1
        artifacts = self.directory / "planning" / item["id"] / str(attempt)
        owner = {
            "project_id": self.config["project_id"],
            "host": self.config["host"],
            "role": "planning",
            "project_dir": str(self.directory),
            "item_id": item["id"],
            "planning_attempt": attempt,
            "artifacts": str(artifacts),
            "reservation_nonce": uuid.uuid4().hex,
        }
        if any(
            slot["owner"].get("item_id") == item["id"]
            for slot in pool.active()
            if slot["owner"].get("project_dir") == str(self.directory)
            and slot["owner"].get("role") == "planning"
        ):
            raise runner.RunnerError("Prior planning reservation needs reconciliation")
        reservation_id = runner.digest(owner)
        reservation = pool.reserve(reservation_id, owner, limit=8)
        if reservation is None:
            self.store.record_wait(
                "shared_native_capacity", time.time() + self.wait_seconds
            )
            return
        if reservation["state"] != "reserved":
            raise runner.RunnerError("Planning reservation needs reconciliation")
        return pool, reservation_id, owner

    def _run_planning(self, item, stop_requested, reservation):
        pool, reservation_id, owner = reservation
        observations = []

        def invoke(*args, **kwargs):
            observations.append(False)
            outcome = self.native(*args, **kwargs)
            observations[-1] = outcome.get("quiescent") is True
            return outcome

        try:
            self._plan_reserved(item, stop_requested, invoke)
        finally:
            pool.finish(
                reservation_id,
                owner,
                {
                    "quiescent": all(observations),
                    "reason": "planning_pipeline_returned"
                    if all(observations)
                    else "planning_pipeline_unresolved",
                },
            )

    def _planning_capacity(self):
        # Legacy occupancy cannot silently vanish when switching to the shared
        # cross-host pool. Its owning upgrade/reconciliation must settle it.
        old_database = Path(self.config["run_state_root"]) / "state.sqlite"
        if old_database.exists() and Store(old_database, create=False).native_slots(
            active_only=True
        ):
            raise runner.RunnerError(
                "Legacy native reservations require explicit reconciliation"
            )
        return capacity.Capacity()

    def _reconcile_planning_slots(self):
        pool = self._planning_capacity()
        for slot in pool.active():
            owner = slot["owner"]
            if (
                owner.get("project_dir") != str(self.directory)
                or owner.get("role") != "planning"
            ):
                continue
            expected = (
                self.directory
                / "planning"
                / owner["item_id"]
                / str(owner["planning_attempt"])
            )
            if (
                owner["project_dir"] != str(self.directory)
                or owner["artifacts"] != str(expected)
                or slot["lease_id"] != runner.digest(owner)
                or owner.get("project_id") != self.config["project_id"]
            ):
                raise runner.RunnerError("Planning capacity identity differs")
            pool.finish(
                slot["lease_id"],
                owner,
                {
                    "quiescent": self._planning_quiescent(expected),
                    "reason": "exact_planning_invocations_reconciled",
                },
            )

    def _plan_reserved(self, item, stop_requested, invoke):
        claimed = self.store.claim_item(item["id"])
        if claimed is None:
            return
        artifacts = (
            self.directory / "planning" / item["id"] / str(claimed["planning_attempts"])
        )
        runner.private_directory(artifacts)
        runner.write_json(
            artifacts / "intent.json", {"item_id": item["id"], "state": "planned"}
        )
        # A private captured tree prevents a read-only planning invocation from
        # touching user files even on hosts with advisory tool restrictions.
        capture = workspace.capture(
            Path(self.config["project_root"]), artifacts / "inputs"
        )
        cwd = Path(capture["integration_path"])
        before = workspace.fingerprint(cwd)
        prompt = (
            "Prepare a compact local-workflow/plan-v1 JSON plan for exactly the accepted backlog item. "
            "Read relevant existing code, AGENTS.md and design. Do not edit, execute checks, spawn, "
            "commit, install, or change workflow state. Return plan_json only; report blocked if required "
            "inputs or acceptance are ambiguous. Keep any supplied whole-change checks byte-for-byte; "
            "when checks are absent, derive nonempty verification argv covering the accepted criteria "
            "and include test-first tasks where tests are missing. These checks freeze at admission. "
            "tasks must fit write_paths, requirement mappings and max_attempts. Each task needs id, goal, "
            "write_paths, depends_on, checks (argv arrays), max_attempts, timeout_seconds, procedures; "
            "SDLC tasks also need requirements and milestone. Independent tasks should be separate. "
            "Never weaken acceptance or create authority outside this item.\n"
            + json.dumps(
                {
                    "profile": self.config["profile"],
                    "objective": self.config["objective"],
                    "accepted_item": item["spec"],
                },
                sort_keys=True,
            )
        )
        outcome = invoke(
            self.config["host"],
            cwd,
            prompt,
            artifacts / "native",
            schema=PLANNER_SCHEMA,
            readonly=True,
            timeout_seconds=900,
            cancelled=lambda: self._stopped(stop_requested),
        )
        runner.write_json(
            artifacts / "outcome.json",
            {
                "status": outcome.get("status"),
                "quiescent": outcome.get("quiescent"),
                "reason": runner.safe_text(outcome.get("reason", "")),
            },
        )
        if not outcome.get("quiescent"):
            self.store.finish_item(
                item["id"], "unknown", reason="planner_effects_unresolved"
            )
            return
        if workspace.fingerprint(cwd) != before:
            self.store.finish_item(
                item["id"], "blocked", reason="planner_modified_inputs"
            )
            return
        if self._stopped(stop_requested):
            self.store.finish_item(item["id"], "pending", reason="planning_interrupted")
            return
        result = outcome.get("result") or {}
        if outcome.get("status") != "succeeded" or result.get("status") != "planned":
            self.store.finish_item(
                item["id"], "blocked", reason="planning_requires_attention"
            )
            return
        try:
            plan = validate_item_plan(
                item["spec"], json.loads(result["plan_json"]), self.config["profile"]
            )
        except (ValueError, KeyError, TypeError, runner.RunnerError) as exc:
            self.store.finish_item(item["id"], "blocked", reason=runner.safe_text(exc))
            return
        review = invoke(
            self.config["host"],
            cwd,
            "Independently review this proposed plan against the accepted item and existing "
            "design/source. Read only; do not execute checks, edit, spawn or change workflow state. "
            "Reject omitted criteria, vacuous checks, expanded scope, changed frozen checks, "
            "missing verification inputs or renewed budgets. Pass only when the complete accepted "
            "behavior is covered.\n"
            + json.dumps(
                {"accepted_item": item["spec"], "proposed_plan": plan}, sort_keys=True
            ),
            artifacts / "review",
            schema=runner.REVIEW_SCHEMA,
            readonly=True,
            timeout_seconds=900,
            cancelled=lambda: self._stopped(stop_requested),
        )
        if not review.get("quiescent"):
            self.store.finish_item(
                item["id"], "unknown", reason="plan_review_effects_unresolved"
            )
            return
        if self._stopped(stop_requested):
            self.store.finish_item(item["id"], "pending", reason="planning_interrupted")
            return
        try:
            reviewed = runner.schema_result(review.get("result"), review=True)
        except runner.RunnerError:
            self.store.finish_item(item["id"], "blocked", reason="plan_review_invalid")
            return
        if (
            workspace.fingerprint(cwd) != before
            or review.get("status") != "succeeded"
            or not reviewed
            or reviewed.get("status") != "passed"
            or reviewed.get("findings")
        ):
            self.store.finish_item(
                item["id"], "blocked", reason="plan_review_not_passed"
            )
            return
        self.store.set_plan(item["id"], plan)

    @staticmethod
    def _planning_quiescent(artifacts):
        return all(
            hosts.inspect_invocation(artifacts / role).get("quiescent")
            for role in ("native", "review")
            if (artifacts / role / "launch.json").exists()
        )

    @staticmethod
    def _resources(item):
        plan = item.get("plan") or {}
        return (
            set(item["spec"].get("exclusive_resources", []))
            | set(plan.get("exclusive_resources", []))
            | {
                resource
                for task in plan.get("tasks", [])
                for resource in task.get("exclusive_resources", [])
            }
        )

    def _independent(self, item, items, in_flight=()):
        for prior in items:
            if prior["id"] == item["id"] or prior["state"] in {
                "delivered",
                "cancelled",
            }:
                continue
            if prior["state"] == "unknown":
                return False
            if (
                prior["state"] not in {"blocked", "planning", "running"}
                and prior["id"] not in in_flight
            ):
                continue
            if not prior["run_dir"] and prior["planning_attempts"] == 0:
                # A future declarative hold owns no workspace or native effects.
                # Its own dependency edges stay closed; it is not a path claim.
                if prior["state"] == "blocked" and prior["id"] not in in_flight:
                    continue
            if any(
                paths_conflict(a, b)
                or a.removesuffix("/**").startswith(b.removesuffix("/**") + "/")
                or b.removesuffix("/**").startswith(a.removesuffix("/**") + "/")
                for a in prior["spec"]["write_paths"]
                for b in item["spec"]["write_paths"]
            ) or self._resources(prior) & self._resources(item):
                return False
            if prior["run_dir"] and prior["state"] == "blocked":
                control = self.controller(prior["run_dir"])
                if (
                    control.store.operations(control.id, pending_only=True)
                    or control.status()["active_tasks"]
                ):
                    return False
                control.capture = runner.read_json(
                    control.store.get_run(control.id)["metadata"]["capture_path"]
                )
                control._quiescence()
        return True

    def _reconcile_planners(self):
        self._reconcile_planning_slots()
        for item in self.store.items():
            if item["state"] not in {"planning", "unknown"} or item["run_dir"]:
                continue
            artifacts = (
                self.directory
                / "planning"
                / item["id"]
                / str(item["planning_attempts"])
            )
            if not (artifacts / "native/launch.json").exists():
                self.store.finish_item(
                    item["id"], "pending", reason="planning_before_launch"
                )
            elif self._planning_quiescent(artifacts):
                self.store.finish_item(
                    item["id"], "pending", reason="interrupted_planning_reconciled"
                )
            else:
                self.store.finish_item(
                    item["id"], "unknown", reason="planner_effects_unresolved"
                )

    @staticmethod
    def _delivered(control, result):
        if result.get("status") == "delivered":
            return True
        if result.get("state") != "completed":
            return False
        # A crash after destination delivery but before project publication may
        # return the finite run projection. Reuse its exact operation outcome.
        return any(
            operation["kind"] == "delivery"
            and (operation.get("result") or {}).get("status") == "delivered"
            for operation in control.store.operations(control.id)
        )

    def _finish_cancellation(self):
        """Cancellation is terminal only after exact owned effects have stopped."""
        self._reconcile_planning_slots()
        for item in self.store.items():
            if item["run_dir"]:
                control = self.controller(item["run_dir"])
                if item["state"] != "delivered":
                    control.store.cancel_run(control.id)
                try:
                    control.execute(retry_blocked=False)
                    control.capture = runner.read_json(
                        control.store.get_run(control.id)["metadata"]["capture_path"]
                    )
                    control._quiescence()
                except (runner.RunnerError, OSError):
                    self.store.record_wait("cancellation_effects_unresolved", None)
                    return False
            elif item["planning_attempts"]:
                artifacts = (
                    self.directory
                    / "planning"
                    / item["id"]
                    / str(item["planning_attempts"])
                )
                if not self._planning_quiescent(artifacts):
                    self.store.record_wait("cancellation_effects_unresolved", None)
                    return False
        self.store.set_state("cancelled")
        return True

    def execute(self, *, stop_requested=lambda: False):
        with runner.file_lock(self.directory / "project.execute.lock"):
            # Recovery uses this same lock. Validate both the captured config and
            # the executing catalog before any planning, reservation or state write.
            if runner.read_json(self.directory / "project.json") != self.config:
                raise runner.RunnerError("Project configuration changed; restart required")
            runner.verify_executing_release(self.config["release"])
            try:
                return self._execute_locked(stop_requested)
            except (
                runner.RunnerError,
                workspace.WorkspaceError,
                StoreError,
                ProjectStoreError,
                capacity.CapacityError,
                OSError,
            ) as exc:
                # Preserve item/run intents for explicit reconciliation. A real
                # preparation failure must not be auto-retried on every reconnect.
                state = self.store.project()["state"]
                if state == "cancelling":
                    self._finish_cancellation()
                elif state not in {"paused", "cancelled", "completed"}:
                    self.store.set_state(
                        "interrupted" if stop_requested() else "blocked"
                    )
                    self.store.record_wait(runner.safe_text(exc), None)
                return self.status()

    def _execute_locked(self, stop_requested):
        self.store.require_ready()
        runner.verify_release(self.config["release"])
        if self.store.project()["state"] in {
            "paused",
            "cancelled",
            "completed",
            "blocked",
        }:
            return self.status()
        if self.store.project()["state"] == "cancelling":
            self._finish_cancellation()
            return self.status()
        self.store.set_state("active")
        self._reconcile_planners()
        halted = threading.Event()

        def stopped():
            return halted.is_set() or self._stopped(stop_requested)

        # The project is the only scheduling owner. Controller ownership spans
        # task execution and delivery, but no Controller.execute loop competes
        # for capacity with another batch.
        with (
            ExitStack() as ownership,
            concurrent.futures.ThreadPoolExecutor(
                max_workers=self.config["max_workers"]
            ) as pool,
        ):
            controls, pending, delivery_waits = {}, {}, {}
            try:
                self._schedule(
                    pool, ownership, controls, pending, delivery_waits, stopped
                )
            finally:
                halted.set()
        if stop_requested() and self.store.project()["state"] == "active":
            self.store.set_state("interrupted")
        if self.store.project()["state"] == "cancelling":
            self._finish_cancellation()
        return self.status()

    def _ordered(self, items):
        cursor = self.store.scheduling_cursor()
        for index, item in enumerate(items):
            if item["id"] == cursor:
                return items[index + 1 :] + items[: index + 1]
        return items

    def _start_batch(self, item):
        spec = item["spec"]
        result = runner.start(
            self.config["project_root"],
            self.config["host"],
            self.config["profile"],
            item["plan"],
            max_workers=self.config["max_workers"],
            state_root=self.config["run_state_root"],
            migration_receipt=spec.get("migration_receipt"),
            task_budget_map=spec.get("task_budgets"),
            new_task_ids=spec.get("new_task_ids", []),
            admission_key=runner.digest(
                {"project": self.config["project_id"], "item": item["id"]}
            ),
            project_id=self.config["project_id"],
            allow_independent=True,
        )
        return self.store.bind_run(item["id"], result["run_dir"])

    def _run_release_matches(self, item):
        release = runner.read_json(Path(item["run_dir"]) / "run.json")["release"]
        runner.verify_release(release)
        actual = runner.read_json(Path(release["root"]) / "release.json")["files"]
        accepted = runner.read_json(
            Path(self.config["release"]["root"]) / "release.json"
        )["files"]
        # Runs pin their selected procedures; the project pins all procedures.
        # Distinct private roots/subsets must still contain identical bytes.
        return all(accepted.get(path) == digest for path, digest in actual.items())

    def _record_run_result(self, item_id, control, result, stopped):
        if self._delivered(control, result):
            self.store.finish_item(item_id, "delivered")
        elif not stopped():
            self.store.finish_item(
                item_id,
                "unknown" if control.status()["active_tasks"] else "blocked",
                reason=result.get("reason", result.get("status", "run_blocked")),
            )

    def _schedule(self, pool, ownership, controls, pending, delivery_waits, stopped):
        errors = (
            runner.RunnerError,
            workspace.WorkspaceError,
            StoreError,
            capacity.CapacityError,
            OSError,
        )
        while True:
            # Consume every completed operation before reserving new work. A
            # short batch can refill while an unrelated long task is still live.
            for future in list(pending):
                if not future.done():
                    continue
                item_id, kind, task = pending.pop(future)
                control = controls[item_id][0] if item_id in controls else None
                try:
                    if kind == "task":
                        control.consume(future, task, retry_blocked=True)
                    elif kind == "delivery":
                        result = future.result()
                        if result.get("status") == "waiting":
                            delivery_waits[item_id] = (
                                time.monotonic() + self.wait_seconds
                            )
                        else:
                            self._record_run_result(item_id, control, result, stopped)
                            controls.pop(item_id)[1].close()
                    else:
                        future.result()
                except errors as exc:
                    self.store.finish_item(
                        item_id, "unknown", reason=runner.safe_text(exc)
                    )
            if stopped():
                if pending:
                    concurrent.futures.wait(
                        pending,
                        timeout=0.2,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    continue
                for control, _ in controls.values():
                    control.finish_execution(deliver=False)
                return
            self.store.require_ready()
            items = self.store.items()
            if all(item["state"] == "delivered" for item in items):
                self.store.set_state("completed")
                return
            delivered = {item["id"] for item in items if item["state"] == "delivered"}
            waiting, progressed = None, False
            for item in self._ordered(items):
                if stopped() or any(future.done() for future in pending):
                    break
                if len(pending) >= self.config["max_workers"]:
                    break
                item_id = item["id"]
                if (
                    item["state"] not in {"pending", "ready", "running"}
                    or not set(item["spec"]["dependencies"]) <= delivered
                ):
                    continue
                kinds = [
                    kind
                    for identifier, kind, _ in pending.values()
                    if identifier == item_id
                ]
                if "planning" in kinds or "delivery" in kinds:
                    continue
                if delivery_waits.get(item_id, 0) > time.monotonic():
                    waiting = "destination_busy"
                    continue
                try:
                    if item_id not in controls:
                        if not self._independent(
                            item,
                            self.store.items(),
                            {value[0] for value in pending.values()},
                        ):
                            continue
                        admission = self.observe_resources()
                        if not admission["admit"]:
                            waiting = admission.get("reason", "resources_unavailable")
                            continue
                        self.store.require_ready()
                        if not item["plan"]:
                            reservation = self._reserve_planning(item)
                            if reservation is None:
                                waiting = "shared_native_capacity"
                                continue
                            future = pool.submit(
                                self._run_planning, item, stopped, reservation
                            )
                            pending[future] = item_id, "planning", None
                            self.store.advance_cursor(item_id)
                            progressed = True
                            continue
                        if not item["run_dir"]:
                            item = self._start_batch(item)
                        if not self._run_release_matches(item):
                            self.store.finish_item(
                                item_id,
                                "blocked",
                                reason="batch_runtime_amendment_required",
                            )
                            progressed = True
                            continue
                        control = self.controller(
                            item["run_dir"],
                            stop_requested=stopped,
                            wait_seconds=self.wait_seconds,
                        )
                        context = ownership.enter_context(ExitStack())
                        context.enter_context(control.ownership(retry_blocked=True))
                        controls[item_id] = control, context
                    control = controls[item_id][0]
                    assessment = control.assess_ready()
                    if assessment["status"] == "ready":
                        submitted = control.submit_one(pool)
                        if submitted is not None:
                            future, task = submitted
                            pending[future] = item_id, "task", task
                            self.store.advance_cursor(item_id)
                            progressed = True
                        else:
                            waiting = "shared_native_capacity"
                    elif assessment["status"] == "wait":
                        waiting = assessment["reason"]
                    elif not kinds:
                        result = control.finish_execution(deliver=False)
                        if control.delivery_ready():
                            future = pool.submit(control.deliver, locked=True)
                            pending[future] = item_id, "delivery", None
                            self.store.advance_cursor(item_id)
                        else:
                            self._record_run_result(item_id, control, result, stopped)
                            controls.pop(item_id)[1].close()
                        progressed = True
                except errors as exc:
                    self.store.finish_item(
                        item_id,
                        "unknown" if item["run_dir"] else "blocked",
                        reason=runner.safe_text(exc),
                    )
                    progressed = True
            if pending:
                if not progressed or len(pending) >= self.config["max_workers"]:
                    concurrent.futures.wait(
                        pending,
                        timeout=0.2,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                continue
            if progressed:
                self.store.clear_wait()
                continue
            if waiting:
                self._wait(waiting, stopped)
                continue
            self.store.set_state("blocked")
            self.store.record_wait("no_eligible_unblocked_backlog", None)
            return
