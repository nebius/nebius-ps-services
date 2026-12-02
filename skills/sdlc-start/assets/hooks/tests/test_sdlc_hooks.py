#!/usr/bin/env python3
"""Unit tests for local Agentic SDLC Codex hooks."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path


HOOK_DIR = Path(__file__).resolve().parents[1]
PRE_TOOL = HOOK_DIR / "pre_tool_use_sdlc_policy.py"
STOP = HOOK_DIR / "stop_sdlc_continue.py"


def run_hook(script: Path, payload: dict, codex_home: Path) -> dict:
    payload = {"session_id": "hook-test-worker" if "/TASK-" in str(payload.get("cwd", "")) else "hook-test-session", **payload}
    env = os.environ.copy()
    env["CODEX_HOME"] = str(codex_home)
    env["CODEX_THREAD_ID"] = payload["session_id"]
    result = subprocess.run(
        ["python3", str(script)],
        input=json.dumps(payload),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
        timeout=10,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    if not result.stdout.strip():
        return {}
    return json.loads(result.stdout)


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    path.chmod(0o600)


def git(project: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(project),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout.strip()


class HookTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.codex_home = self.root / "codex"
        self.origin = self.root / "origin.git"
        git(self.root, "init", "--bare", "-q", str(self.origin))
        self.project = self.root / "project"
        self.project.mkdir()
        try:
            git(self.project, "init", "-b", "main")
        except subprocess.CalledProcessError:
            git(self.project, "init")
            git(self.project, "branch", "-m", "main")
        git(self.project, "config", "user.email", "test@example.com")
        git(self.project, "config", "user.name", "Test User")
        (self.project / "src").mkdir()
        (self.project / "src" / "module.py").write_text(
            "print('hello')\n", encoding="utf-8"
        )
        (self.project / "docs").mkdir()
        (self.project / "docs" / "design.md").write_text(
            "# Design\n\nFEAT-001\n", encoding="utf-8"
        )
        git(self.project, "add", ".")
        git(self.project, "commit", "-m", "initial")
        git(self.project, "remote", "add", "origin", str(self.origin))
        git(self.project, "push", "-u", "origin", "main")
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        git(
            self.project,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/main",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def switch_feature(self) -> None:
        git(self.project, "switch", "-c", "agent/test")

    def active_run(
        self,
        *,
        status: str = "running",
        phase: str = "implementation",
        next_skill: str = "sdlc-validate-codes",
        uat: dict | None = None,
    ) -> Path:
        run_dir = self.codex_home / "sdlc-runs" / "test-project" / "run-1"
        sys.path.insert(0, str(HOOK_DIR.parents[2] / 'worktree/scripts'))
        from test_workflow_fixture import seed
        seed(run_dir, self.project, 'test-project', 'hook-test-session', status=status, uat=uat)
        write_json(
            run_dir / "current-state.json",
            {
                "project_id": "test-project",
                "run_id": "run-1",
                "status": status,
                "current_execution": "FEAT-001",
                "current_phase": phase,
                "next_recommended_skill": next_skill,
                "retry_counts": {phase: 0},
                "iteration_count": 1,
                "checkpoint_interval_iterations": 200,
                "needs_human": False,
            },
        )
        write_json(
            run_dir / "feature-queue.json",
            {"features": [{"id": "FEAT-001", "status": phase}]},
        )
        write_json(run_dir / "fingerprints.json", {})
        (run_dir / "history").mkdir(parents=True, exist_ok=True)
        (run_dir / "evidence" / "FEAT-001").mkdir(parents=True, exist_ok=True)
        return run_dir

    def write_repair_state(
        self,
        run_dir: Path,
        *,
        status: str,
        next_skill: str,
        with_diagnosis: bool = False,
        classification_route: str | None = None,
    ) -> None:
        event_id = "a" * 64
        diagnosis_id = "b" * 64 if with_diagnosis else None
        blocker_key = "component|operation|error-class|source-boundary"
        classification_record = (
            {
                "schema": "agentic-sdlc/failure-classification-v2",
                "execution_id": "FEAT-001",
                "event_id": event_id,
                "blocker_key": blocker_key,
                "next_recommended_skill": classification_route,
                "invalidates": [],
                "inherited_invalidations": [],
            }
            if classification_route
            else None
        )
        classification_id = (
            hashlib.sha256(
                json.dumps(
                    classification_record,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                ).encode("utf-8")
            ).hexdigest()
            if classification_record
            else None
        )
        event_path = run_dir / "repairs" / "FEAT-001" / "events" / f"{event_id}.json"
        control_path = run_dir / "repairs" / "FEAT-001" / "repair-control.json"
        write_json(
            event_path,
            {
                "schema": "agentic-sdlc/failure-event-v2",
                "execution_id": "FEAT-001",
                "event_id": event_id,
                "blocker_key": blocker_key,
            },
        )
        write_json(
            control_path,
            {
                "schema": "agentic-sdlc/repair-control-v3",
                "suspended_repairs": [],
                "resumptions": {},
                "execution_id": "FEAT-001",
                "current_event_id": event_id,
                "current_diagnosis_id": diagnosis_id,
                "current_classification_id": classification_id,
                "status": status,
                "feature_dispatches": 0,
                "feature_dispatch_limit": None,
                "repair_policy": "repair-policy/issue-v1",
                "route_history": (
                    [
                        {
                            "classification_id": classification_id,
                            "next_recommended_skill": classification_route,
                        }
                    ]
                    if classification_id
                    else []
                ),
                "active_blocker": {
                    "blocker_key": blocker_key,
                    "active_seconds": 0,
                    "time_limit_seconds": None,
                    "total_attempts": 0,
                },
            },
        )
        pointer = {
            "schema": "agentic-sdlc/repair-state-pointer-v1",
            "failure_event": str(event_path.relative_to(run_dir)),
            "diagnosis": None,
            "control": str(control_path.relative_to(run_dir)),
        }
        if with_diagnosis:
            diagnosis_path = (
                run_dir / "repairs" / "FEAT-001" / "diagnoses" / f"{diagnosis_id}.json"
            )
            write_json(
                diagnosis_path,
                {
                    "schema": "agentic-sdlc/diagnosis-v3",
                    "execution_id": "FEAT-001",
                    "event_id": event_id,
                    "diagnosis_id": diagnosis_id,
                    "blocker_key": blocker_key,
                },
            )
            pointer["diagnosis"] = str(diagnosis_path.relative_to(run_dir))
        if classification_id:
            classification_path = (
                run_dir
                / "repairs"
                / "FEAT-001"
                / "classifications"
                / f"{classification_id}.json"
            )
            assert classification_record is not None
            classification_record["classification_id"] = classification_id
            write_json(classification_path, classification_record)
        state_path = run_dir / "current-state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["next_recommended_skill"] = next_skill
        state["repair"] = pointer
        write_json(state_path, state)

    def authorize(self, run_dir: Path, name: str, **overrides: object) -> None:
        if name == "pr-authorization.json":
            self.register_runtime(run_dir)
            # Synthetic completed execution for authorization-unit tests. This
            # is fixture setup, not product runtime or live qualification proof.
            from workflow_task_acceptance import digest
            policy = {"schema": "workflow/task-acceptance-policy-v3", "tasks": {}}
            basis = {"owner": "agentic-sdlc", "execution_id": "FEAT-001",
                     "task_acceptance_policy": policy, "task_acceptance_policy_sha256": digest(policy),
                     "plan_digest": "f" * 64}
            relative = "bases/FEAT-001/" + digest(basis) + ".json"
            write_json(run_dir / relative, basis)
            write_json(run_dir / "execution/FEAT-001/coordinator.json", {"status": "done"})
            journal = run_dir / "execution/FEAT-001/journals/coordinator.jsonl"
            journal.parent.mkdir(parents=True, exist_ok=True)
            journal.write_text('{"event": "prepared"}\n')
            write_json(run_dir / "objective-impact/execution/FEAT-001.json",
                       {"schema": "workflow/execution-basis-pointer-v2", "path": relative, "sha256": digest(basis)})
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        authorization = {
            "allowed": True,
            "branch": "agent/test",
            "base_branch": "main",
            "base_head": git(self.project, "rev-parse", "origin/main"),
            "phase": name.removesuffix("-authorization.json"),
            "expires_at": expires.isoformat().replace("+00:00", "Z"),
        }
        if name == "pr-authorization.json":
            from workflow_uat import normalize
            from workflow_state import digest as uat_digest
            authorization["uat_policy_sha256"] = uat_digest(normalize())
        authorization.update(overrides)
        write_json(
            run_dir / "permissions" / name,
            authorization,
        )

    def write_revalidation_cursor(
        self,
        run_dir: Path,
        *,
        complete: bool,
        inherited: list[dict[str, str]] | None = None,
    ) -> None:
        control_path = run_dir / "repairs" / "FEAT-001" / "repair-control.json"
        control = json.loads(control_path.read_text(encoding="utf-8"))
        blocker_key = control["active_blocker"]["blocker_key"]
        surface = "commit" if complete else "validation"
        owner_skill = "sdlc-commit" if complete else "sdlc-validate-codes"
        classification = {
            "schema": "agentic-sdlc/failure-classification-v2",
            "execution_id": "FEAT-001",
            "event_id": control["current_event_id"],
            "blocker_key": blocker_key,
            "invalidates": [surface],
            "inherited_invalidations": inherited or [],
        }
        classification_id = hashlib.sha256(
            json.dumps(
                classification,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        classification["classification_id"] = classification_id
        write_json(
            run_dir
            / "repairs"
            / "FEAT-001"
            / "classifications"
            / f"{classification_id}.json",
            classification,
        )
        required = [
            {
                "surface": surface,
                "next_recommended_skill": owner_skill,
            }
        ]
        cursor_projection = {
            "schema": "agentic-sdlc/revalidation-cursor-v2",
            "classification_id": classification_id,
            "repair_dispatch_id": "dispatch-1",
            "required": required,
        }
        cursor_id = hashlib.sha256(
            json.dumps(
                cursor_projection,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        completed_ids: list[str] = []
        fingerprints = {
            "requirements": "1" * 64,
            "design": "2" * 64,
            "plan": "3" * 64,
        }
        integration_head = None
        if complete:
            integration = run_dir / "worktrees" / "FEAT-001" / "integration"
            branch_name = "codex/test/revalidation"
            git(self.project, "branch", branch_name, "HEAD")
            integration.parent.mkdir(parents=True, exist_ok=True)
            git(self.project, "worktree", "add", str(integration), branch_name)
            integration_head = git(integration, "rev-parse", "HEAD")
            gate = {
                "schema": "agentic-sdlc/gate-evidence-v2",
                "execution_id": "FEAT-001",
                "surface": surface,
                "owner_skill": owner_skill,
                "status": "passed",
                "integration_commit": integration_head,
                "fingerprints": fingerprints,
                "evidence": ["promotion and cleanup passed"],
            }
            content = (json.dumps(gate, sort_keys=True, indent=2) + "\n").encode(
                "utf-8"
            )
            source = run_dir / "evidence" / "FEAT-001" / "commit.json"
            source.write_bytes(content)
            git(self.project, "worktree", "remove", str(integration))
            git(self.project, "branch", "-d", branch_name)
            write_json(
                run_dir / "execution" / "FEAT-001" / "coordinator.json",
                {
                    "schema": "workflow/execution-coordinator-v3",
                "owner": "agentic-sdlc",
                    "status": "done",
                    "base_branch": "main",
                    "project_root": str(self.project),
                    "selected_project_root": str(self.project),
                    "integration_branch": branch_name,
                    "integration_worktree": str(integration),
                    "integration_head": integration_head,
                    "promoted_head": integration_head,
                    "cleanup_retained": [],
                },
            )
            evidence = {
                "schema": "agentic-sdlc/revalidation-evidence-v2",
                "execution_id": "FEAT-001",
                "event_id": control["current_event_id"],
                "classification_id": classification_id,
                "repair_dispatch_id": "dispatch-1",
                "cursor_id": cursor_id,
                "blocker_key": blocker_key,
                "surface": surface,
                "next_recommended_skill": owner_skill,
                "integration_commit": integration_head,
                "fingerprints": fingerprints,
                "evidence_reference": "evidence/FEAT-001/commit.json",
                "evidence_digest": hashlib.sha256(content).hexdigest(),
                "recorded_at": "2026-07-28T10:20:00Z",
            }
            revalidation_id = hashlib.sha256(
                json.dumps(
                    evidence,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                ).encode("utf-8")
            ).hexdigest()
            evidence["revalidation_id"] = revalidation_id
            write_json(
                run_dir
                / "repairs"
                / "FEAT-001"
                / "revalidations"
                / f"{revalidation_id}.json",
                evidence,
            )
            completed_ids.append(revalidation_id)
        control["current_classification_id"] = classification_id
        control["active_blocker"]["attempts"] = [
            {
                "dispatch_id": "dispatch-1",
                "classification_id": classification_id,
                "status": "completed",
                "result": "succeeded",
            }
        ]
        control["invalidations"] = [
            {
                "event_id": control["current_event_id"],
                "classification_id": classification_id,
                "surface": surface,
            }
        ]
        control["revalidation"] = {
            "schema": "agentic-sdlc/revalidation-cursor-v2",
            "classification_id": classification_id,
            "repair_dispatch_id": "dispatch-1",
            "cursor_id": cursor_id,
            "status": "complete" if complete else "pending",
            "cursor": 1 if complete else 0,
            "required": required,
            "completed_revalidation_ids": completed_ids,
            "integration_commit": integration_head,
        }
        write_json(control_path, control)
        state_path = run_dir / "current-state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["fingerprint_ids"] = [
            f"{name}:{value}" for name, value in fingerprints.items()
        ]
        write_json(state_path, state)

    def registered_integration(self) -> tuple[Path, Path]:
        run_dir = self.active_run(phase="execution_prepared", next_skill="sdlc-tdd")
        self.register_phase(run_dir, "FEAT-001")
        integration = run_dir / "worktrees" / "FEAT-001" / "integration"
        branch_name = "codex/agentic-sdlc/run-1/feat-001/integration"
        git(self.project, "branch", branch_name, "HEAD")
        integration.parent.mkdir(parents=True)
        git(self.project, "worktree", "add", str(integration), branch_name)
        common_raw = git(integration, "rev-parse", "--git-common-dir")
        common = Path(common_raw)
        if not common.is_absolute():
            common = (integration / common).resolve()
        write_json(
            run_dir / "execution" / "FEAT-001" / "coordinator.json",
            {
                "schema": "workflow/execution-coordinator-v3",
                "owner": "agentic-sdlc",
                "execution_id": "FEAT-001",
                "project_root": str(self.project),
                "git_common_dir": str(common),
                "integration_worktree": str(integration),
                "integration_branch": branch_name,
                "integration_head": git(integration, "rev-parse", "HEAD"),
            },
        )
        return run_dir, integration

    def register_runtime(self, run_dir):
        import workflow_projects as projects
        import workflow_runtime as runtime
        # Hook owner reads execute the registered run's immutable runtime.
        # Build that real fixture ownership instead of bypassing its dispatcher.
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.codex_home)}):
            if projects.get(run_dir) is None:
                record = json.loads((run_dir / "run.json").read_text())
                projects.reserve(run_dir, record, self.codex_home, record["coordinator_session_sha256"])
            runtime.pin(run_dir)

    def register_phase(self, run_dir, execution):
        from workflow_phase import register
        self.register_runtime(run_dir)
        objective = json.loads((run_dir / "objective.json").read_text())
        return register(run_dir, execution, objective_sha256=objective["revisions"][-1]["sha256"],
                        session="hook-test-session")

    def test_execution_phase_isolation_and_aggregate_stop(self):
        run_dir, integration = self.registered_integration()
        from workflow_phase import publish
        from workflow_state import digest
        other = self.register_phase(run_dir, "FEAT-002")
        publish(run_dir, "FEAT-002", {**other, "checkpoint_id": "checkpoint-0002", "status": "blocked",
                "blocked_reason": "sibling-only failure"}, {}, expected_sha256=digest(other), session="hook-test-session")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Coordinate indexed executions", result.get("reason", ""))
        self.assertNotIn("sibling-only failure", result.get("reason", ""))
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertIn(str(run_dir / "phase/FEAT-001/current-state.json"), result.get("reason", ""))
        self.assertNotIn("FEAT-002", result.get("reason", ""))

    def test_selected_phase_never_falls_back_to_global(self):
        run_dir, integration = self.registered_integration()
        (run_dir / "phase/FEAT-001/current-state.json").unlink()
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", "git status", cwd=integration), self.codex_home)
        self.assert_denied(result, "state is corrupt")

    def test_root_internal_candidate_skill_requires_explicit_selection(self):
        run_dir = self.active_run()
        self.register_phase(run_dir, "FEAT-001")
        payload = {**self.pre_payload("Skill", ""), "tool_input": {"skill": "sdlc-create-plan"}}
        self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "Select --execution")
        payload["tool_input"]["args"] = "--execution FEAT-999"
        self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "state is corrupt")

    def authorize_execution(
        self, run_dir: Path, worktree: Path, action: str, command: str
    ) -> None:
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        common_raw = git(worktree, "rev-parse", "--git-common-dir")
        common = Path(common_raw)
        if not common.is_absolute():
            common = (worktree / common).resolve()
        write_json(
            run_dir / "permissions" / "execution" / f"{action}.json",
            {
                "allowed": True,
                "action": action,
                "worktree": str(worktree),
                "branch": git(worktree, "branch", "--show-current"),
                "expected_head": git(worktree, "rev-parse", "HEAD"),
                "git_common_dir": str(common),
                "exact_command": command,
                "expires_at": expires.isoformat().replace("+00:00", "Z"),
            },
        )

    def registered_worker(self) -> tuple[Path, Path]:
        run_dir, integration = self.registered_integration()
        worker = run_dir / "worktrees" / "FEAT-001" / "waves" / "WAVE-001" / "TASK-001"
        branch_name = "codex/agentic-sdlc/run-1/feat-001/wave-001/task-001"
        git(integration, "branch", branch_name, "HEAD")
        worker.parent.mkdir(parents=True)
        git(integration, "worktree", "add", str(worker), branch_name)
        common_raw = git(worker, "rev-parse", "--git-common-dir")
        common = Path(common_raw)
        if not common.is_absolute():
            common = (worker / common).resolve()
        write_json(
            run_dir
            / "execution"
            / "FEAT-001"
            / "assignments"
            / "WAVE-001"
            / "TASK-001.json",
            {
                "schema": "workflow/worker-assignment-v4",
                "execution_id": "FEAT-001",
                "wave_id": "WAVE-001",
                "task_id": "TASK-001",
                "worktree": str(worker),
                "branch": branch_name,
                "base_head": git(worker, "rev-parse", "HEAD"),
                "git_common_dir": str(common),
            },
        )
        assignment_path = run_dir / 'execution/FEAT-001/assignments/WAVE-001/TASK-001.json'
        assignment = json.loads(assignment_path.read_text())
        assignment['owner'] = 'agentic-sdlc'
        assignment['assignment_digest'] = hashlib.sha256(json.dumps(assignment,sort_keys=True,separators=(',', ':'),ensure_ascii=False).encode()).hexdigest()
        write_json(assignment_path, assignment)
        write_json(run_dir / 'execution/FEAT-001/tasks/WAVE-001/TASK-001.json', {
            'assignment_digest': assignment['assignment_digest'],
            'worker_session_hash': hashlib.sha256(b'hook-test-worker').hexdigest()})
        return run_dir, worker

    def pre_payload(
        self,
        tool_name: str,
        command: str | None = None,
        tool_input: dict | None = None,
        cwd: Path | None = None,
    ) -> dict:
        return {
            "hook_event_name": "PreToolUse",
            "cwd": str(cwd or self.project),
            "turn_id": "turn-test",
            "tool_name": tool_name,
            "tool_use_id": "tool-test",
            "tool_input": tool_input
            if tool_input is not None
            else {"command": command or ""},
        }

    def stop_payload(self, *, active: bool = False) -> dict:
        return {
            "hook_event_name": "Stop",
            "cwd": str(self.project),
            "turn_id": "turn-test",
            "stop_hook_active": active,
            "last_assistant_message": "done",
        }

    def assert_denied(self, result: dict, text: str) -> None:
        output = result.get("hookSpecificOutput", {})
        self.assertEqual(output.get("permissionDecision"), "deny")
        self.assertIn(text, output.get("permissionDecisionReason", ""))

    def test_pretool_registration_omits_static_status_message(self) -> None:
        registration_path = HOOK_DIR.parent / "hooks.json.template"
        if not registration_path.is_file():
            registration_path = HOOK_DIR.parent / "hooks.json"
        registration = json.loads(registration_path.read_text(encoding="utf-8"))
        matches = [
            (group.get("matcher"), hook)
            for group in registration["hooks"]["PreToolUse"]
            for hook in group.get("hooks", [])
            if "pre_tool_use_sdlc_policy.py" in hook.get("command", "")
        ]

        self.assertEqual(len(matches), 1)
        matcher, hook = matches[0]
        self.assertEqual(matcher, "Bash|apply_patch|Edit|Write|mcp__.*|Skill")
        self.assertNotIn("statusMessage", hook)

    def test_pretool_allows_git_status(self) -> None:
        self.active_run()
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git status --short"), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_skips_sdlc_policy_without_active_run(self) -> None:
        private_key_marker = "-----BEGIN " + "PRIVATE KEY-----"
        private_key_end = "-----END " + "PRIVATE KEY-----"
        cases = (
            ("Bash", {"command": "git commit -m ordinary-task"}),
            ("Bash", {"command": "rm -rf /"}),
            (
                "apply_patch",
                {
                    "command": (
                        "*** Begin Patch\n"
                        "*** Add File: src/secret.txt\n"
                        f"+{private_key_marker}\n"
                        "+abc\n"
                        f"+{private_key_end}\n"
                        "*** End Patch\n"
                    )
                },
            ),
            (
                "mcp__slack__send_message",
                {"channel": "example", "message": "ordinary task"},
            ),
        )

        for tool_name, tool_input in cases:
            with self.subTest(tool_name=tool_name):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload(tool_name, tool_input=tool_input),
                    self.codex_home,
                )
                self.assertEqual(result, {})

    def test_pretool_skips_sdlc_policy_for_unrelated_active_run(self) -> None:
        run_dir = self.active_run()
        unrelated_project = self.root / "unrelated-project"
        unrelated_project.mkdir()
        lock_path = run_dir.parent / "active.lock"
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        lock["project_root"] = str(unrelated_project)
        write_json(lock_path, lock)

        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "rm -rf /"),
            self.codex_home,
        )

        self.assertEqual(result, {})

    def test_pretool_allows_public_nebius_metadata_assignments(self) -> None:
        self.active_run()
        prefix = "NEBIUS" + "_"
        commands = (
            prefix
            + "PROFILE="
            + "codex-agent-project-1234567890 nebius iam project get",
            prefix + "PROJECT_ID=" + "project-1234567890 command true",
            prefix
            + "AUTH_CREDENTIALS_FILE="
            + "/tmp/codex-agent-authkey.project-1234567890.json command true",
        )

        for command in commands:
            with self.subTest(variable=command.split("=", 1)[0]):
                result = run_hook(
                    PRE_TOOL, self.pre_payload("Bash", command), self.codex_home
                )
                self.assertEqual(result, {})

    def test_pretool_nebius_metadata_cannot_mask_secret_assignment(self) -> None:
        self.active_run()
        prefix = "NEBIUS" + "_"
        command = (
            prefix
            + "PROFILE=codex-agent-project-1234567890 "
            + prefix
            + "IAM_"
            + "TOKEN="
            + "x" * 32
            + " command true"
        )

        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)

        self.assert_denied(result, "secret")

    def test_secret_denial_audit_has_coordinates_without_values(self) -> None:
        run = self.active_run()
        canary = "z" * 32
        content = "print('safe')\n" + "password" + "=" + canary
        variants = (
            ("Bash", {"command": content}, "shell-command"),
            ("Write", {"file_path": str(self.project / "src/new.py"), "content": content}, "write-content"),
            ("Edit", {"file_path": str(self.project / "src/new.py"), "new_string": content}, "edit-content"),
            ("apply_patch", {"command": "*** Begin Patch\n*** Add File: src/new.py\n+" + content.replace("\n", "\n+") + "\n*** End Patch\n"}, "patch-text"),
        )
        for tool, tool_input, representation in variants:
            with self.subTest(tool=tool):
                payload = self.pre_payload(tool, "")
                payload.update(tool_input=tool_input, tool_use_id="synthetic-correlation")
                self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "secret")
                rows = [json.loads(line) for line in (run / "history/hook-events.jsonl").read_text().splitlines()]
                row = rows[-1]
                self.assertEqual(row["tool_use_id"], "synthetic-correlation")
                self.assertEqual(row["screening"]["rule"], "generic-assignment")
                self.assertEqual(row["screening"]["representation"], representation)
                self.assertEqual(set(row["screening"]), {
                    "detector", "source_sha256", "rule", "line", "column", "representation"})
                self.assertEqual(row["screening"]["source_sha256"], hashlib.sha256(
                    (HOOK_DIR / "lib/sdlc_policy.py").read_bytes()).hexdigest())
                self.assertGreaterEqual(row["screening"]["line"], 1)
                self.assertGreaterEqual(row["screening"]["column"], 1)
                self.assertNotIn(canary, json.dumps(row))
                self.assertNotIn("print('safe')", json.dumps(row))

    def test_pretool_denies_unknown_nebius_assignment(self) -> None:
        self.active_run()
        prefix = "NEBIUS" + "_"
        command = prefix + "RUNTIME_VALUE=" + "x" * 32 + " command true"

        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)

        self.assert_denied(result, "secret")

    def test_pretool_allows_project_patch(self) -> None:
        self.active_run()
        patch = (
            "*** Begin Patch\n*** Add File: src/new.py\n+print('ok')\n*** End Patch\n"
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_native_write_and_edit_preserve_secret_guard(self) -> None:
        self.active_run()
        for tool, field in (("Write", "content"), ("Edit", "new_string")):
            for content, denied in (("print('ok')", False), ("-----BEGIN PRIVATE KEY-----\nfixture\n-----END PRIVATE KEY-----", True)):
                with self.subTest(tool=tool, denied=denied):
                    payload = self.pre_payload(tool, "")
                    payload["tool_input"] = {"file_path": str(self.project / "src/new.py"), field: content}
                    result = run_hook(PRE_TOOL, payload, self.codex_home)
                    if denied:
                        self.assert_denied(result, "secret")
                    else:
                        self.assertEqual(result, {})

    def test_standard_field_prose_through_native_write_tools(self) -> None:
        self.active_run()
        field_name = "client_secret"
        prose = "Secret: " + field_name + " plus future declared_expires_at, described fields."
        for source in (prose, json.dumps({"description": prose}), "/** " + prose + " */"):
            for tool in ("Bash", "apply_patch", "Write", "Edit"):
                with self.subTest(tool=tool, container=source[:8]):
                    text = "*** Begin Patch\n*** Add File: src/fields.txt\n+" + source + "\n*** End Patch\n"
                    if tool == "Bash":
                        text = "cat > src/fields.txt <<'TEXT'\n" + source + "\nTEXT"
                    payload = self.pre_payload(tool, text)
                    if tool in {"Write", "Edit"}:
                        field = "content" if tool == "Write" else "new_string"
                        payload["tool_input"] = {"file_path": str(self.project / "src/fields.txt"), field: source}
                    self.assertEqual(run_hook(PRE_TOOL, payload, self.codex_home), {})

    def test_standard_field_prose_does_not_mask_assignments(self) -> None:
        self.active_run()
        field_name = "client_secret"
        suffix = " plus expires_at, described fields."
        cases = [
            "Secret: " + field_name,
            "Secret=" + field_name + suffix,
            "Secret: '" + field_name + "'" + suffix,
            'Secret: "' + field_name + '"' + suffix,
            "Token: " + field_name + suffix,
            "Password: " + field_name + suffix,
        ]
        for value in (field_name.upper(), "x" + field_name, field_name + "_x", "custom_secret", "z" * 24):
            cases.append("Secret: " + value + suffix)
        for label in ("token", "GITHUB_TOKEN", "NEBIUS_API_KEY", "YC_TOKEN"):
            cases.append("Secret: " + field_name + suffix + " " + label + "=" + "z" * 24)
        for index, source in enumerate(cases):
            with self.subTest(case=index):
                payload = self.pre_payload("Write", "")
                payload["tool_input"] = {"file_path": str(self.project / "src/fields.txt"), "content": source}
                self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "secret")

    def test_dynamic_csrf_lookup_is_allowed_through_each_write_tool(self) -> None:
        self.active_run()
        source = "const token = form.querySelector('[name=csrfmiddlewaretoken]').value;"
        for tool in ("Bash", "apply_patch", "Write", "Edit"):
            with self.subTest(tool=tool):
                if tool == "Bash":
                    text = "cat > src/board.html <<'HTML'\n" + source + "\nHTML"
                else:
                    text = "*** Begin Patch\n*** Add File: src/board.html\n+" + source + "\n*** End Patch\n"
                payload = self.pre_payload(tool, text)
                if tool in {"Write", "Edit"}:
                    field = "content" if tool == "Write" else "new_string"
                    payload["tool_input"] = {"file_path": str(self.project / "src/board.html"), field: source}
                self.assertEqual(run_hook(PRE_TOOL, payload, self.codex_home), {})

    def test_dynamic_lookup_does_not_mask_literals_or_ambiguous_payloads(self) -> None:
        self.active_run()
        literal = "z" * 24
        for source in (
            'token = "form.querySelector[csrfmiddlewaretoken]"',
            "token = form.querySelector(",
            "token = form.querySelector('csrf').value; token = " + literal,
            "token = form.querySelector('csrf').value;\nsecret = " + literal,
            "token = " + literal + " # placeholder",
            "token = form.querySelector('csrf').value; GITHUB_TOKEN=" + literal,
            "token = form.querySelector('csrf').value; -----BEGIN PRIVATE KEY-----",
            "token = " + "form." * 1000 + "get('csrf');",
        ):
            with self.subTest(source=source[:80]):
                payload = self.pre_payload("Write", "")
                payload["tool_input"] = {"file_path": str(self.project / "src/board.html"), "content": source}
                self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "secret")

    def test_internal_skill_requires_active_coordinator_context(self) -> None:
        payload = self.pre_payload("Skill", "")
        payload["tool_input"] = {"skill": "skills:sdlc-commit"}
        self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "workflow context")
        self.active_run()
        payload["is_subagent"] = True
        self.assert_denied(run_hook(PRE_TOOL, payload, self.codex_home), "coordinator")

    def test_internal_skill_allows_initial_project_coordinator(self) -> None:
        self.active_run(phase="requirements", next_skill="sdlc-create-requirements")
        payload = self.pre_payload("Skill", "")
        payload["tool_input"] = {"skill": "skills:sdlc-create-requirements"}
        self.assertEqual(run_hook(PRE_TOOL, payload, self.codex_home), {})

    def test_pretool_allows_patch_containing_dockerfile_ownership_text(self) -> None:
        self.active_run()
        ownership_command = "cho" + "wn " + "-R app:app /app"
        patch = (
            "*** Begin Patch\n"
            "*** Add File: Dockerfile\n"
            "+FROM example/app:1.2.3\n"
            f"+RUN {ownership_command}\n"
            "*** End Patch\n"
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_initial_sdlc_state_patch(self) -> None:
        state_path = (
            self.codex_home
            / "sdlc-runs"
            / "test-project"
            / "run-1"
            / "current-state.json"
        )
        patch = f"*** Begin Patch\n*** Add File: {state_path}\n+{{}}\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_global_task_state_patch(self) -> None:
        self.active_run()
        state_path = (
            self.codex_home
            / "task-state"
            / "workspace-abc"
            / "session-1"
            / "current.md"
        )
        patch = f"*** Begin Patch\n*** Add File: {state_path}\n+# Current Codex task state\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_outside_project_patch(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "note.md"
        patch = f"*** Begin Patch\n*** Add File: {outside_path}\n+external note\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_outside_project_delete_patch(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "old-note.md"
        patch = f"*** Begin Patch\n*** Delete File: {outside_path}\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_outside_project_bash_write(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "note.md"
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", f"tee {outside_path}"), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_outside_project_bash_delete(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "old-note.md"
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", f"rm {outside_path}"), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_mcp_outside_project_write(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "note.md"
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__filesystem__write_file",
                tool_input={"path": str(outside_path), "content": "external note\n"},
            ),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_mcp_outside_project_delete(self) -> None:
        self.active_run()
        outside_path = self.root / "outside-project" / "old-note.md"
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__filesystem__delete_file", tool_input={"path": str(outside_path)}
            ),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_global_agents_apply_patch(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        agents_path = codex_home / "AGENTS.md"
        patch = f"*** Begin Patch\n*** Add File: {agents_path}\n+# Global AGENTS.md\n*** End Patch\n"
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_global_agents_delete_patch(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        agents_path = codex_home / "AGENTS.md"
        patch = f"*** Begin Patch\n*** Delete File: {agents_path}\n*** End Patch\n"
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_move_from_global_agents(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        agents_path = codex_home / "AGENTS.md"
        patch = (
            "*** Begin Patch\n"
            f"*** Update File: {agents_path}\n"
            "*** Move to: docs/moved-agents.md\n"
            "@@\n"
            "-# Global AGENTS.md\n"
            "+# Moved\n"
            "*** End Patch\n"
        )
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_move_to_global_agents(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        agents_path = codex_home / "AGENTS.md"
        patch = (
            "*** Begin Patch\n"
            "*** Update File: src/module.py\n"
            f"*** Move to: {agents_path}\n"
            "@@\n"
            "-print('hello')\n"
            "+# Global AGENTS.md\n"
            "*** End Patch\n"
        )
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_global_hooks_apply_patch(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        hook_path = codex_home / "hooks" / "user_prompt_context.py"
        patch = f"*** Begin Patch\n*** Add File: {hook_path}\n+print('blocked')\n*** End Patch\n"
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_global_config_apply_patch(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        config_path = codex_home / "config.toml"
        patch = f"*** Begin Patch\n*** Add File: {config_path}\n+[features]\n*** End Patch\n"
        result = run_hook(PRE_TOOL, self.pre_payload("apply_patch", patch), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_bash_global_agents_write(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", f"tee {codex_home / 'AGENTS.md'}"),
            codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_non_obvious_bash_global_agents_write(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        command = f"python3 -c \"open('{codex_home / 'AGENTS.md'}','w').write('x')\""
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_bash_global_agents_read_only_inspection(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", f"cat {codex_home / 'AGENTS.md'}"),
            codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_mcp_global_agents_write(self) -> None:
        self.active_run()
        codex_home = self.codex_home
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__filesystem__write_file",
                tool_input={
                    "path": str(codex_home / "AGENTS.md"),
                    "content": "# Global AGENTS.md\n",
                },
            ),
            codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_mcp_read(self) -> None:
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__filesystem__read_file",
                tool_input={"path": str(self.project / "src" / "module.py")},
            ),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_credential_patch(self) -> None:
        self.active_run()
        patch = "*** Begin Patch\n*** Add File: ~/.ssh/config\n+Host example\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_locked_plan_patch(self) -> None:
        run_dir = self.active_run()
        plan = run_dir / "plans" / "FEAT-001.plan.v1.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("# Plan\n", encoding="utf-8")
        plan.with_suffix(plan.suffix + ".lock").write_text("locked\n", encoding="utf-8")
        patch = f"*** Begin Patch\n*** Update File: {plan}\n@@\n-# Plan\n+# Changed\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_private_state_copy_command(self) -> None:
        self.active_run()
        command = "cp -R ~/." + "codex/sdlc-runs/demo ."
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_private_state_stage_command(self) -> None:
        self.active_run()
        command = "git " + "add ~/." + "codex/sdlc-runs/demo"
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assertEqual(result, {})

    def test_pretool_allows_external_network_curl(self) -> None:
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "curl -I https://example.com"),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_external_network_ssh(self) -> None:
        self.active_run()
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "ssh example.com true"), self.codex_home
        )
        self.assertEqual(result, {})

    def test_pretool_allows_external_network_scp(self) -> None:
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "scp local.txt example.com:/tmp/local.txt"),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_denies_commit_on_main(self) -> None:
        self.active_run()
        (self.project / "src" / "main_change.py").write_text(
            "print('x')\n", encoding="utf-8"
        )
        git(self.project, "add", ".")
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git commit -m test"), self.codex_home
        )
        self.assert_denied(result, "protected branch")

    def test_pretool_denies_commit_without_authorization(self) -> None:
        self.switch_feature()
        self.active_run()
        (self.project / "src" / "feature.py").write_text(
            "print('feature')\n", encoding="utf-8"
        )
        git(self.project, "add", ".")
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git commit -m feature"), self.codex_home
        )
        self.assert_denied(result, "commit authorization")

    def test_pretool_denies_direct_commit_transaction_during_active_sdlc(self) -> None:
        self.switch_feature()
        self.active_run()
        for action in ("begin", "prepare", "execute", "review", "sync", "validate-order", "finish",
                       "checkout-target", "complete-checkout", "publish-target",
                       "begin-review", "begin-isolated", "open-review", "review-context", "cleanup-review"):
            command = (
                "python3 /Users/example/.agents/skills/commit/scripts/"
                f"commit_transaction.py {action} --private canonical"
            )
            with self.subTest(action=action):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload("Bash", command),
                    self.codex_home,
                )
                self.assert_denied(result, "use sdlc-commit")

    def test_pretool_detects_registered_integration_outside_project(self) -> None:
        _run_dir, integration = self.registered_integration()
        (integration / "feature.py").write_text("value = 1\n", encoding="utf-8")
        git(integration, "add", "feature.py")
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git commit -m feature", cwd=integration),
            self.codex_home,
        )
        self.assert_denied(result, "commit authorization")

    def test_pretool_denies_unregistered_private_worktree(self) -> None:
        run_dir, integration = self.registered_integration()
        coordinator = run_dir / "execution" / "FEAT-001" / "coordinator.json"
        coordinator.unlink()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git commit -m feature", cwd=integration),
            self.codex_home,
        )
        self.assert_denied(result, "worktree identity changed")

    def test_pretool_allows_registered_integration_merge_with_exact_authorization(
        self,
    ) -> None:
        run_dir, integration = self.registered_integration()
        command = "git merge --no-ff --no-edit worker/test"
        self.authorize_execution(run_dir, integration, "integration-merge", command)
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command, cwd=integration),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_denies_execution_authorization_without_exact_scope(self) -> None:
        run_dir, integration = self.registered_integration()
        command = "git merge --no-ff --no-edit worker/test"
        self.authorize_execution(run_dir, integration, "integration-merge", command)
        auth_path = run_dir / "permissions" / "execution" / "integration-merge.json"
        auth = json.loads(auth_path.read_text(encoding="utf-8"))
        auth.pop("exact_command")
        write_json(auth_path, auth)
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command, cwd=integration),
            self.codex_home,
        )
        self.assert_denied(result, "execution authorization")

    def test_pretool_allows_registered_worker_commit_with_exact_authorization(
        self,
    ) -> None:
        run_dir, worker = self.registered_worker()
        (worker / "worker.py").write_text("value = 1\n", encoding="utf-8")
        git(worker, "add", "worker.py")
        command = "git commit -m worker"
        self.authorize_execution(run_dir, worker, "worker-commit", command)
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command, cwd=worker),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_denies_registered_integration_head_drift(self) -> None:
        run_dir, integration = self.registered_integration()
        self.authorize(run_dir, "commit-authorization.json")
        (integration / "drift.py").write_text("drift = True\n", encoding="utf-8")
        git(integration, "add", "drift.py")
        git(integration, "commit", "-m", "unrecorded drift")
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git commit -m next", cwd=integration),
            self.codex_home,
        )
        self.assert_denied(result, "worktree identity changed")

    def test_pretool_denies_force_worktree_removal(self) -> None:
        run_dir, integration = self.registered_integration()
        command = f"git worktree remove --force {integration}"
        self.authorize_execution(run_dir, self.project, "resource-cleanup", command)
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command),
            self.codex_home,
        )
        self.assert_denied(result, "force worktree removal")

    def test_pretool_denies_staged_private_evidence(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(run_dir, "commit-authorization.json")
        (self.project / "evidence").mkdir()
        (self.project / "evidence" / "note.md").write_text(
            "private\n", encoding="utf-8"
        )
        git(self.project, "add", ".")
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git commit -m feature"), self.codex_home
        )
        self.assert_denied(result, "private SDLC state")

    def test_pretool_denies_staged_private_key(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(run_dir, "commit-authorization.json")
        (self.project / "src" / "secret.txt").write_text(
            "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
            encoding="utf-8",
        )
        git(self.project, "add", ".")
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git commit -m feature"), self.codex_home
        )
        self.assert_denied(result, "secret")

    def test_pretool_denies_real_secret_even_with_example_line(self) -> None:
        self.active_run()
        patch = (
            "*** Begin Patch\n"
            "*** Add File: src/secret.txt\n"
            "+example placeholder line\n"
            "+-----BEGIN PRIVATE KEY-----\n"
            "+abc\n"
            "+-----END PRIVATE KEY-----\n"
            "*** End Patch\n"
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assert_denied(result, "secret")

    def test_pretool_denies_push_without_pr_authorization(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD"), self.codex_home
        )
        self.assert_denied(result, "PR authorization")

    def test_pretool_allows_push_with_exact_create_pr_authorization(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push origin HEAD:agent/test"),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_allows_requested_pending_uat_without_environment(self) -> None:
        sys.path.insert(0, str(HOOK_DIR.parents[2] / "worktree/scripts"))
        from workflow_uat import normalize
        from workflow_state import digest
        self.switch_feature()
        policy = normalize({"requested": True, "backend": "existing",
                            "scope": {"kind": "objective", "executions": []}, "criteria": []})
        run_dir = self.active_run(uat=policy)
        self.authorize(run_dir, "pr-authorization.json", phase="create-pr",
                       expected_head=git(self.project, "rev-parse", "HEAD"),
                       uat_status="pending", uat_policy_sha256=digest(policy))
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD:agent/test"), self.codex_home)
        self.assertEqual(result, {})

    def test_pretool_preserves_and_rejects_unsupported_bound_run(self) -> None:
        run_dir = self.active_run()
        run_path = run_dir / "run.json"
        value = json.loads(run_path.read_text())
        value["schema"] = "workflow/run-v3"
        write_json(run_path, value)
        before = run_path.read_bytes()
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD"), self.codex_home)
        self.assert_denied(result, "state")
        self.assertEqual(run_path.read_bytes(), before)

    def test_pretool_rejects_stale_uat_policy_digest(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(run_dir, "pr-authorization.json", phase="create-pr",
                       expected_head=git(self.project, "rev-parse", "HEAD"),
                       uat_status="not_requested", uat_policy_sha256="0" * 64)
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD:agent/test"), self.codex_home)
        self.assert_denied(result, "policy")

    def test_pretool_denies_publication_when_acceptance_basis_is_missing(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(run_dir, "pr-authorization.json", phase="create-pr",
                       expected_head=git(self.project, "rev-parse", "HEAD"), uat_status="not_requested")
        for path in (run_dir / "bases/FEAT-001").glob("*.json"):
            path.unlink()
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD:agent/test"), self.codex_home)
        self.assert_denied(result, "implementation acceptance")

    def test_pretool_denies_push_when_authorized_head_is_stale(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head="0" * 40,
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD"), self.codex_home
        )
        self.assert_denied(result, "expected HEAD")

    def test_pretool_denies_push_when_remote_default_head_advanced(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
            base_head="0" * 40,
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push origin HEAD:agent/test"),
            self.codex_home,
        )
        self.assert_denied(result, "base HEAD")

    def test_pretool_denies_push_without_passing_uat_authorization(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", "git push origin HEAD"), self.codex_home
        )
        self.assert_denied(result, "UAT status")

    def test_pretool_denies_push_with_wrong_authorization_phase(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="review-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push origin HEAD:agent/test"),
            self.codex_home,
        )
        self.assert_denied(result, "not create-pr")

    def test_pretool_denies_push_without_expiring_authorization(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
            expires_at=None,
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push origin HEAD:agent/test"),
            self.codex_home,
        )
        self.assert_denied(result, "missing expires_at")

    def test_pretool_denies_authorized_push_to_a_different_ref(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push origin HEAD:main"),
            self.codex_home,
        )
        self.assert_denied(result, "exact HEAD:agent/test refspec")

    def test_pretool_denies_authorized_push_with_extra_refs_or_tags(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        commands = (
            "git push origin HEAD:agent/test other:other",
            "git push origin HEAD:agent/test --tags",
        )
        for command in commands:
            with self.subTest(command=command):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload("Bash", command),
                    self.codex_home,
                )
                self.assert_denied(result, "exact HEAD:agent/test refspec")

    def test_pretool_denies_wrapped_authorized_push(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        command = "env git push origin HEAD:agent/test"
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command),
            self.codex_home,
        )
        self.assert_denied(result, "without a wrapper or prepended command")

    def test_pretool_denies_gh_pr_create_without_authorization(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "gh pr create --fill"),
            self.codex_home,
        )
        self.assert_denied(result, "PR authorization")

    def test_pretool_allows_gh_pr_create_with_exact_authorization(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "Bash", "gh pr create --base main --head agent/test --fill"
            ),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_denies_gh_pr_create_without_explicit_head(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "gh pr create --fill"),
            self.codex_home,
        )
        self.assert_denied(result, "head must match")

    def test_pretool_denies_gh_pr_create_without_exact_base(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        commands = (
            "gh pr create --head agent/test --fill",
            "gh pr create --base other --head agent/test --fill",
            "gh pr create -Bother -Hagent/test --fill",
            "gh pr create -B -Hagent/test --fill",
        )
        for command in commands:
            with self.subTest(command=command):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload("Bash", command),
                    self.codex_home,
                )
                self.assert_denied(result, "base must match")

    def test_pretool_denies_gh_pr_create_when_remote_default_head_advanced(
        self,
    ) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
            base_head="0" * 40,
        )
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "Bash", "gh pr create --base main --head agent/test --fill"
            ),
            self.codex_home,
        )
        self.assert_denied(result, "base HEAD")

    def test_pretool_denies_compound_gh_pr_create(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        command = "gh pr create --head agent/test --fill && git status"
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", command),
            self.codex_home,
        )
        self.assert_denied(result, "one direct shell action")

    def test_pretool_denies_gh_pr_create_for_a_different_head(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        commands = (
            "gh pr create --head other --fill",
            "gh pr create -H other --fill",
            "gh pr create -Hother --fill",
            "gh pr create -H",
        )
        for command in commands:
            with self.subTest(command=command):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload("Bash", command),
                    self.codex_home,
                )
                self.assert_denied(result, "head must match")

    def test_pretool_allows_github_pr_read_without_authorization(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__github__pull_request_read",
                tool_input={"owner": "example", "repo": "demo", "pullNumber": 1},
            ),
            self.codex_home,
        )
        self.assertEqual(result, {})

    def test_pretool_guards_only_github_pr_creation_writes(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        payload = self.pre_payload(
            "mcp__github__create_pull_request",
            tool_input={
                "owner": "example",
                "repo": "demo",
                "base": "main",
                "head": "agent/test",
            },
        )
        denied = run_hook(PRE_TOOL, payload, self.codex_home)
        self.assert_denied(denied, "PR authorization")

        self.authorize(
            run_dir,
            "pr-authorization.json",
            phase="create-pr",
            expected_head=git(self.project, "rev-parse", "HEAD"),
            uat_status="not_requested",
        )
        allowed = run_hook(PRE_TOOL, payload, self.codex_home)
        self.assertEqual(allowed, {})

        wrong_head = self.pre_payload(
            "mcp__github__create_pull_request",
            tool_input={
                "owner": "example",
                "repo": "demo",
                "base": "main",
                "head": "other",
            },
        )
        denied = run_hook(PRE_TOOL, wrong_head, self.codex_home)
        self.assert_denied(denied, "head must match")

        wrong_base = self.pre_payload(
            "mcp__github__create_pull_request",
            tool_input={
                "owner": "example",
                "repo": "demo",
                "base": "other",
                "head": "agent/test",
            },
        )
        denied = run_hook(PRE_TOOL, wrong_base, self.codex_home)
        self.assert_denied(denied, "base must match")

    def test_pretool_denies_gh_pr_merge_without_authorization(self) -> None:
        self.switch_feature()
        self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head}"
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_wrapped_or_prepended_gh_pr_merge(self) -> None:
        self.switch_feature()
        self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        commands = (
            f"command gh pr merge 42 --squash --match-head-commit {head}",
            f"env gh pr merge 42 --squash --match-head-commit {head}",
            f"/opt/example/bin/gh pr merge 42 --squash --match-head-commit {head}",
            f"true && gh pr merge 42 --squash --match-head-commit {head}",
        )
        for command in commands:
            with self.subTest(command=command):
                result = run_hook(
                    PRE_TOOL,
                    self.pre_payload("Bash", command),
                    self.codex_home,
                )
                self.assert_denied(result, "protected delivery adapter")

    def test_pretool_denies_nested_shell_gh_pr_merge(self) -> None:
        self.switch_feature()
        self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        nested = f"gh pr merge 42 --squash --match-head-commit {head}"
        command = f"bash -lc {shlex.quote(nested)}"
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "must not run through a nested shell")

    def test_pretool_allows_quoted_gh_pr_merge_documentation_search(self) -> None:
        self.switch_feature()
        self.active_run()
        command = "rg 'gh pr merge' docs"
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assertEqual(result, {})

    def test_pretool_denies_label_authorized_gh_pr_merge(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_when_remote_default_head_advanced(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
            base_head="0" * 40,
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_label_authorized_merge_queue_command(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_label_authorized_pr_url_merge(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        pr_url = "https://github.example/example/demo/pull/42"
        command = f"gh pr merge {pr_url} --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr=pr_url,
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_without_exact_head_guard(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = "gh pr merge 42 --squash"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_command_outside_exact_authorization(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        authorized = f"gh pr merge 42 --squash --match-head-commit {head}"
        attempted = f"gh pr merge 43 --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=authorized,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(
            PRE_TOOL, self.pre_payload("Bash", attempted), self.codex_home
        )
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_without_explicit_pr_target(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_admin_bypass(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --admin --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_branch_deletion(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --delete-branch --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_compound_merge_command(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head} && git status"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_pr_scope_mismatch(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="43",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="passed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_merge_without_passing_readiness(self) -> None:
        self.switch_feature()
        run_dir = self.active_run()
        head = git(self.project, "rev-parse", "HEAD")
        command = f"gh pr merge 42 --squash --match-head-commit {head}"
        self.authorize(
            run_dir,
            "merge-authorization.json",
            phase="sdlc-merge-pr",
            pr="42",
            expected_head=head,
            exact_command=command,
            explicit_user_request=True,
            checks_status="failed",
            review_status="passed",
            uat_status="not_requested",
        )
        result = run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home)
        self.assert_denied(result, "delivery")

    def test_pretool_denies_github_merge_mcp_in_active_sdlc(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload(
                "mcp__github__merge_pull_request",
                tool_input={"owner": "example", "repo": "demo", "pullNumber": 42},
            ),
            self.codex_home,
        )
        self.assert_denied(result, "delivery")

    def test_pretool_denies_force_push(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", "git push --force origin HEAD"),
            self.codex_home,
        )
        self.assert_denied(result, "force push")

    def test_protected_delivery_rejects_raw_dispatch_approval_and_api_aliases(self):
        self.switch_feature()
        self.active_run()
        for command in (
            "gh workflow run skills-merge-pr.yml", "command gh workflow run skills-merge-pr.yml",
            "gh --repo owner/repo workflow run skills-merge-pr.yml", "gh pr review 42 -a",
            "gh api repos/owner/repo/actions/workflows/merge.yml/dispatches -f ref=main",
            "gh api graphql -f 'query=mutation { addPullRequestReview(input: {event: APPROVE}) { id } }'",
            "gh api repos/owner/repo/pulls/42/merge-async --method PUT",
        ):
            with self.subTest(command=command):
                self.assert_denied(run_hook(PRE_TOOL, self.pre_payload("Bash", command), self.codex_home), "delivery adapter")
        for name, payload in (
            ("mcp__github__workflow_dispatch", {"workflow": "merge.yml"}),
            ("mcp__github__pull_request_review_write", {"event": "APPROVE"}),
        ):
            self.assert_denied(run_hook(PRE_TOOL, self.pre_payload(name, tool_input=payload), self.codex_home), "delivery adapter")
        self.assertEqual(run_hook(PRE_TOOL, self.pre_payload("Bash", "gh api repos/owner/repo/contents/.github/merge-policy.json"), self.codex_home), {})

    def test_pretool_denies_dangerous_rm(self) -> None:
        self.active_run()
        for command, reason in (
            ("rm -rf /", "recursive removal"),
            ("find / -depth -delete", "filesystem root"),
            ("find /./ -depth -delete", "filesystem root"),
            ("find /tmp/.. -depth -delete", "filesystem root"),
            ('find "/" -depth -delete', "filesystem root"),
            ("find // -depth -delete", "filesystem root"),
            ("find / -depth -{delete,print}", "filesystem root"),
            ("find / -depth -{d{elete,ummy},print}", "filesystem root"),
            ("find / -depth -{de,xx}{lete,yy}", "filesystem root"),
            ("find / -depth {-,x}delete", "filesystem root"),
            ("find / -depth -del*", "filesystem root"),
        ):
            with self.subTest(command=command):
                result = run_hook(
                    PRE_TOOL, self.pre_payload("Bash", command), self.codex_home
                )
                self.assert_denied(result, reason)

    def test_pretool_denies_recursive_ownership_shell_command(self) -> None:
        self.active_run()
        ownership_command = "cho" + "wn " + "-R app:app /app"
        result = run_hook(
            PRE_TOOL,
            self.pre_payload("Bash", ownership_command),
            self.codex_home,
        )
        self.assert_denied(result, "recursive chown")

    def test_pretool_warns_design_edit_outside_design_phase(self) -> None:
        self.active_run(phase="implementation")
        patch = "*** Begin Patch\n*** Update File: docs/design.md\n@@\n # Design\n+More\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertIn("additionalContext", result.get("hookSpecificOutput", {}))

    def test_pretool_warns_spec_id_delete_without_blocking(self) -> None:
        self.active_run(phase="design_update")
        patch = "*** Begin Patch\n*** Update File: docs/design.md\n@@\n-FEAT-001\n+Removed\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertIn("additionalContext", result.get("hookSpecificOutput", {}))
        self.assertNotEqual(
            result.get("hookSpecificOutput", {}).get("permissionDecision"), "deny"
        )

    def test_pretool_allows_design_edit_in_design_phase(self) -> None:
        self.active_run(phase="design_update")
        patch = "*** Begin Patch\n*** Update File: docs/design.md\n@@\n # Design\n+More\n*** End Patch\n"
        result = run_hook(
            PRE_TOOL, self.pre_payload("apply_patch", patch), self.codex_home
        )
        self.assertEqual(result, {})

    def managed_outer_run(self) -> tuple[Path, Path]:
        """Synthetic bound original/outer layout, with real Git common identity."""
        run_dir = self.active_run()
        self.register_phase(run_dir, "FEAT-001")
        outer = self.root / "managed-outer"
        git(self.project, "worktree", "add", "-b", "agent/outer", str(outer))
        binding = (self.codex_home / "sdlc-runs/bindings" /
                   (hashlib.sha256(b"hook-test-session").hexdigest() + ".json"))
        for path in (run_dir / "run.json", run_dir.parent / "project.json",
                     run_dir.parent / "active.lock", binding):
            state = json.loads(path.read_text())
            state["project_root"] = str(outer)
            if path.name in {"run.json", "project.json"}:
                state.update(logical_project_root=str(self.project), git_root=str(outer))
            write_json(path, state)
        return run_dir, outer

    def selected_phase(self, run_dir, **changes):
        from workflow_phase import current, publish
        from workflow_state import digest
        previous = current(run_dir, "FEAT-001")
        value = {**previous, **changes, "checkpoint_id": "checkpoint-0002"}
        # Completion is synthetic fixture setup, not evidence of product delivery.
        # The Stop oracle checks the resulting phase via the real phase reader.
        with mock.patch("workflow_delivery.verify_completion"):
            if value["status"] == "complete":
                write_json(run_dir / "delivery/FEAT-001/completion.json", {})
            publish(run_dir, "FEAT-001", value, {}, expected_sha256=digest(previous),
                    session="hook-test-session")

    def test_stop_continues_original_checkout_with_managed_outer(self):
        run_dir, outer = self.managed_outer_run()
        for cwd in (self.project, outer):
            with self.subTest(cwd=cwd.name):
                result = run_hook(STOP, {**self.stop_payload(), "cwd": str(cwd)}, self.codex_home)
                self.assertEqual(result.get("decision"), "block")
                self.assertIn("Coordinate indexed executions", result.get("reason", ""))
                self.assertIn(str(self.project), result["reason"])
                self.assertIn(str(run_dir / "current-state.json"), result["reason"])
        self.assertEqual(run_hook(STOP, {**self.stop_payload(), "session_id": "foreign"},
                                  self.codex_home), {"continue": True})
        foreign = self.root / "foreign"
        foreign.mkdir()
        git(foreign, "init", "-q")
        self.assertEqual(run_hook(STOP, {**self.stop_payload(), "cwd": str(foreign)},
                                  self.codex_home), {"continue": True})

    def test_stop_selected_complete_returns_to_indexed_coordinator(self):
        run_dir, integration = self.registered_integration()
        self.selected_phase(run_dir, status="complete", current_phase="local_delivery_complete")
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Coordinate indexed executions", result.get("reason", ""))
        self.assertIn(str(run_dir / "current-state.json"), result["reason"])
        self.assertNotIn("SDLC run complete", result["reason"])

    def test_stop_selected_blocked_returns_to_indexed_coordinator(self):
        run_dir, integration = self.registered_integration()
        self.selected_phase(run_dir, status="blocked", blocked_reason="slice-only blocker",
                            repair={"malformed": "retained, not repaired by the hook"})
        before = (run_dir / "phase/FEAT-001/current-state.json").read_bytes()
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("preserve per-execution repair ownership", result.get("reason", ""))
        self.assertEqual(before, (run_dir / "phase/FEAT-001/current-state.json").read_bytes())

    def test_stop_selected_human_wait_does_not_stop_independent_program(self):
        run_dir, integration = self.registered_integration()
        self.selected_phase(run_dir, needs_human=True, blocked_reason="slice-only input")
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Coordinate indexed executions", result.get("reason", ""))

    def test_stop_selected_execution_respects_global_controls(self):
        run_dir, integration = self.registered_integration()
        path = run_dir / "current-state.json"
        previous = json.loads(path.read_text())
        for changes, reason in (({"status": "paused"}, "paused"),
                                ({"status": "blocked", "blocked_reason": "whole run"}, "whole run"),
                                ({"status": "complete"}, "complete"),
                                ({"needs_human": True}, "Human input required"),
                                ({"current_phase": "outer-integration-pending"}, "fresh explicit")):
            with self.subTest(changes=changes):
                write_json(path, {**previous, **changes})
                result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
                self.assertFalse(result.get("continue", True))
                self.assertIn(reason, result.get("stopReason", ""))
        write_json(path, previous)
        run_path = run_dir / "run.json"
        prior_run = json.loads(run_path.read_text())
        for status, reason in (("done", "complete"), ("cancelled", "cancelled")):
            with self.subTest(status=status):
                write_json(run_path, {**prior_run, "status": status})
                result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
                self.assertFalse(result.get("continue", True))
                self.assertIn(reason, result.get("stopReason", ""))

    def test_stop_indexed_preserves_external_integration_gate(self):
        run_dir = self.active_run(phase="outer-integration-pending", next_skill="worktree")
        self.register_phase(run_dir, "FEAT-001")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result.get("continue", True))
        self.assertIn("fresh explicit user invocation", result.get("stopReason", ""))

    def test_stop_indexed_no_progress_requests_bounded_dispatch_observation(self):
        run_dir = self.active_run()
        self.register_phase(run_dir, "FEAT-001")
        for _ in range(3):
            result = run_hook(STOP, self.stop_payload(active=True), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Observation checkpoint", result.get("reason", ""))
        self.assertIn("dispatch-status", result["reason"])
        self.assertIn("30 seconds", result["reason"])

    def test_stop_running_selected_repair_checks_remain_enforced(self):
        run_dir, integration = self.registered_integration()
        self.selected_phase(run_dir, repair={"malformed": True})
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertFalse(result.get("continue", True))
        self.assertIn("repair pointer is malformed", result.get("stopReason", ""))

    def test_stop_selected_execution_requires_global_controls(self):
        run_dir, integration = self.registered_integration()
        (run_dir / "current-state.json").unlink()
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(integration)}, self.codex_home)
        self.assertFalse(result.get("continue", True))
        self.assertIn("global state is missing", result.get("stopReason", ""))

    def test_stop_worker_never_acquires_coordinator_continuation(self):
        run_dir, worker = self.registered_worker()
        result = run_hook(STOP, {**self.stop_payload(), "cwd": str(worker)}, self.codex_home)
        self.assertEqual(result, {"continue": True})
        self.assertFalse((run_dir / "history/continuation-state.json").exists())

    def test_stop_allows_no_active_run(self) -> None:
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result, {"continue": True})

    def test_stop_stops_complete_run(self) -> None:
        self.active_run(status="complete")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("complete", result["stopReason"])

    def test_stop_continues_running_next_skill(self) -> None:
        self.active_run(next_skill="sdlc-validate-codes")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn(
            "Continue the bound coordinator process",
            result.get("reason", ""),
        )
        self.assertNotIn("Use $sdlc-start.", result.get("reason", ""))
        self.assertNotIn("Project ID:", result.get("reason", ""))
        self.assertNotIn("Run ID:", result.get("reason", ""))
        self.assertIn("sdlc-validate-codes", result.get("reason", ""))

    def test_stop_retains_recovery_or_later_hq_pause(self):
        run_dir = self.active_run(next_skill="sdlc-validate-codes")
        for mode, requested in (("recovering", True), ("ready", False)):
            write_json(run_dir / "continuation/current.json", {"mode": mode, "continue_requested": requested})
            result = run_hook(STOP, self.stop_payload(), self.codex_home)
            self.assertFalse(result["continue"])
            self.assertIn("recovery", result["stopReason"])

    def test_stop_normalizes_short_next_skill_alias(self) -> None:
        cases = {
            "validate-codes": "sdlc-validate-codes",
            "auto-steering": "sdlc-auto-steering",
            "update-documents": "sdlc-update-documents",
        }
        for short_name, canonical_name in cases.items():
            with self.subTest(short_name=short_name):
                self.active_run(next_skill=short_name)
                result = run_hook(STOP, self.stop_payload(), self.codex_home)
                reason = result.get("reason", "")
                self.assertEqual(result.get("decision"), "block")
                self.assertIn(
                    "Continue the bound coordinator process", reason
                )
                self.assertIn(canonical_name, reason)
                self.assertNotIn(f"Next recommended skill: {short_name}", reason)

    def test_stop_allows_one_conditional_troubleshooting_route(self) -> None:
        run_dir = self.active_run(next_skill="troubleshoot")
        self.write_repair_state(
            run_dir,
            status="diagnosis_required",
            next_skill="troubleshoot",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Next recommended skill: troubleshoot", result.get("reason", ""))

    def test_stop_rejects_diagnosis_required_route_that_bypasses_troubleshoot(
        self,
    ) -> None:
        run_dir = self.active_run(next_skill="sdlc-implement-plan")
        self.write_repair_state(
            run_dir,
            status="diagnosis_required",
            next_skill="sdlc-implement-plan",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("must route to troubleshoot", result["stopReason"])

    def test_stop_requires_every_diagnosis_to_return_through_classifier(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-implement-plan")
        self.write_repair_state(
            run_dir,
            status="diagnosed",
            next_skill="sdlc-implement-plan",
            with_diagnosis=True,
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("return through sdlc-classify-failure", result["stopReason"])

        self.write_repair_state(
            run_dir,
            status="diagnosed",
            next_skill="sdlc-classify-failure",
            with_diagnosis=True,
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-classify-failure", result.get("reason", ""))

    def test_stop_rejects_retired_active_diagnosis_schema(self) -> None:
        for status, next_skill in (
            ("diagnosed", "sdlc-classify-failure"),
            ("routed", "sdlc-create-plan"),
        ):
            with self.subTest(status=status):
                run_dir = self.active_run(next_skill=next_skill)
                self.write_repair_state(
                    run_dir, status=status, next_skill=next_skill, with_diagnosis=True,
                    classification_route=next_skill if status == "routed" else None,
                )
                current = run_hook(STOP, self.stop_payload(), self.codex_home)
                self.assertEqual(current.get("decision"), "block")
                self.assertIn(next_skill, current.get("reason", ""))
                state = json.loads((run_dir / "current-state.json").read_text())
                path = run_dir / state["repair"]["diagnosis"]
                diagnosis = json.loads(path.read_text())
                diagnosis["schema"] = "agentic-sdlc/diagnosis-v2"
                write_json(path, diagnosis)
                result = run_hook(STOP, self.stop_payload(), self.codex_home)
                self.assertFalse(result.get("continue", True))
                self.assertIn("diagnosis identity is inconsistent", result["stopReason"])

    def test_stop_routes_exhausted_issue_to_coordinator_deferral(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-classify-failure")
        self.write_repair_state(
            run_dir,
            status="exhausted",
            next_skill="sdlc-classify-failure",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("queue exhausted issues", result["reason"])

    def test_stop_rejects_missing_or_unresolved_repair_continuation(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-classify-failure")
        for mode in ("missing", "dangling", "resolved", "legacy"):
            with self.subTest(mode=mode):
                self.write_repair_state(run_dir, status="remediating", next_skill="sdlc-classify-failure")
                path = run_dir / "repairs/FEAT-001/repair-control.json"
                value = json.loads(path.read_text())
                if mode == "missing":
                    value.pop("suspended_repairs")
                elif mode == "legacy":
                    value["schema"] = "agentic-sdlc/repair-control-v2"
                else:
                    value["suspended_repairs"] = ["a" * 64]
                    if mode == "resolved":
                        value["status"] = "resolved"
                write_json(path, value)
                result = run_hook(STOP, self.stop_payload(), self.codex_home)
                self.assertFalse(result.get("continue", True))
                self.assertIn("repair", result["stopReason"])

    def test_stop_accepts_owner_resumed_repair_with_current_pointers(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-create-plan")
        sys.path.insert(0, str(HOOK_DIR.parents[2] / "sdlc-classify-failure/scripts"))
        from test_repair_control import RepairControlTests, repair_control
        case = RepairControlTests()
        case.run_dir = run_dir
        parent, _first, _child, second = case.interposed_repair()
        control = repair_control.complete_remediation(run_dir, "FEAT-001", second["attempt"]["dispatch_id"],
            "succeeded", "evidence/fresh-worker-oracle.json")["control"]
        self.assertEqual(control["route_history"][-1]["classification_id"], parent["classification_id"])
        state_path = run_dir / "current-state.json"
        state = json.loads(state_path.read_text())
        state["repair"] = {
            "schema": "agentic-sdlc/repair-state-pointer-v1",
            "control": "repairs/FEAT-001/repair-control.json",
            "failure_event": f"repairs/FEAT-001/events/{control['current_event_id']}.json",
            "diagnosis": f"repairs/FEAT-001/diagnoses/{control['current_diagnosis_id']}.json",
        }
        write_json(state_path, state)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block", result)
        self.assertIn("sdlc-create-plan", result.get("reason", ""))

    def test_stop_rejects_routed_owner_mismatch(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-create-design")
        self.write_repair_state(
            run_dir,
            status="routed",
            next_skill="sdlc-create-design",
            classification_route="sdlc-implement-plan",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("authoritative owner", result["stopReason"])

        self.write_repair_state(
            run_dir,
            status="routed",
            next_skill="sdlc-implement-plan",
            classification_route="sdlc-implement-plan",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-implement-plan", result.get("reason", ""))

    def test_final_dispatch_can_revalidate_but_cannot_exceed_ceiling(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-validate-codes")
        self.write_repair_state(
            run_dir, status="revalidation_required", next_skill="sdlc-validate-codes",
        )
        self.write_revalidation_cursor(run_dir, complete=False)
        path = run_dir / "repairs/FEAT-001/repair-control.json"
        control = json.loads(path.read_text())
        control["feature_dispatches"] = 35
        control["active_blocker"]["total_attempts"] = 10
        write_json(path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-validate-codes", result.get("reason", ""))
        control["active_blocker"]["total_attempts"] += 1
        write_json(path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("issue attempt history", result["stopReason"])

    def test_stop_verifies_inherited_obligations_against_original_classification(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-validate-codes")
        self.write_repair_state(
            run_dir, status="revalidation_required", next_skill="sdlc-validate-codes",
        )
        source = {
            "schema": "agentic-sdlc/failure-classification-v2",
            "execution_id": "FEAT-001", "event_id": "c" * 64,
            "blocker_key": "prior|implementation|failure|boundary",
            "invalidates": ["validation"], "inherited_invalidations": [],
        }
        identity = hashlib.sha256(json.dumps(
            source, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()).hexdigest()
        source["classification_id"] = identity
        path = run_dir / "repairs/FEAT-001/classifications" / f"{identity}.json"
        write_json(path, source)
        reference = {"event_id": source["event_id"], "classification_id": identity,
                     "surface": "validation"}
        self.write_revalidation_cursor(run_dir, complete=False, inherited=[reference])
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-validate-codes", result.get("reason", ""))
        for field, value in (("event_id", "d" * 64), ("surface", "requirements"),
                             ("classification_id", "../outside")):
            with self.subTest(field=field):
                self.write_revalidation_cursor(
                    run_dir, complete=False, inherited=[{**reference, field: value}]
                )
                result = run_hook(STOP, self.stop_payload(), self.codex_home)
                self.assertFalse(result["continue"])
                self.assertIn("inherited invalidation", result["stopReason"])
        self.write_revalidation_cursor(run_dir, complete=False, inherited=[reference])
        path.unlink()
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("inherited invalidation", result["stopReason"])

    def test_final_admitted_dispatch_requires_active_matching_authority(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-implement-plan")
        self.write_repair_state(
            run_dir, status="remediating", next_skill="sdlc-implement-plan",
            classification_route="sdlc-implement-plan",
        )
        path = run_dir / "repairs/FEAT-001/repair-control.json"
        control = json.loads(path.read_text())
        control["feature_dispatches"] = 35
        control["active_blocker"]["total_attempts"] = 10
        control["active_blocker"]["attempts"] = [{
            "classification_id": control["current_classification_id"],
            "event_id": control["current_event_id"], "status": "dispatched", "result": None,
        }]
        write_json(path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        control["active_blocker"]["attempts"][0]["event_id"] = "foreign"
        write_json(path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("no active repair authority", result["stopReason"])

    def test_stop_blocks_publication_until_invalidations_are_revalidated(
        self,
    ) -> None:
        run_dir = self.active_run(next_skill="create-pr")
        self.write_repair_state(
            run_dir,
            status="revalidation_required",
            next_skill="create-pr",
        )
        self.write_revalidation_cursor(run_dir, complete=False)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("authoritative gate", result["stopReason"])

        state_path = run_dir / "current-state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["next_recommended_skill"] = "sdlc-validate-codes"
        write_json(state_path, state)
        control_path = run_dir / "repairs" / "FEAT-001" / "repair-control.json"
        control = json.loads(control_path.read_text(encoding="utf-8"))
        control["revalidation"]["repair_dispatch_id"] = "foreign-dispatch"
        projection = {
            "schema": "agentic-sdlc/revalidation-cursor-v2",
            "classification_id": control["revalidation"]["classification_id"],
            "repair_dispatch_id": "foreign-dispatch",
            "required": control["revalidation"]["required"],
        }
        control["revalidation"]["cursor_id"] = hashlib.sha256(
            json.dumps(
                projection,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        write_json(control_path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("not repair-authorized", result["stopReason"])

        self.write_revalidation_cursor(run_dir, complete=False)
        control = json.loads(control_path.read_text(encoding="utf-8"))
        control["revalidation"]["required"] = []
        write_json(control_path, control)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("cursor is inconsistent", result["stopReason"])

        self.write_revalidation_cursor(run_dir, complete=False)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-validate-codes", result.get("reason", ""))

        control = json.loads(control_path.read_text(encoding="utf-8"))
        control["status"] = "resolved"
        write_json(control_path, control)
        state["next_recommended_skill"] = "create-pr"
        write_json(state_path, state)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("still has invalidated evidence", result["stopReason"])

        self.write_revalidation_cursor(run_dir, complete=True)
        self.assertFalse((run_dir / "worktrees" / "FEAT-001" / "integration").exists())
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        control = json.loads(control_path.read_text(encoding="utf-8"))
        control["status"] = "resolved"
        write_json(control_path, control)
        state["next_recommended_skill"] = "sdlc-uat-tests"
        write_json(state_path, state)
        git(self.project, "checkout", "--detach", "HEAD")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("revalidation evidence is stale", result["stopReason"])
        git(self.project, "switch", "main")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-uat-tests", result.get("reason", ""))

    def test_prerequisite_route_uses_owner_projection_after_cursor_validation(self) -> None:
        import importlib.util
        from types import SimpleNamespace
        run_dir = self.active_run(next_skill="sdlc-implement-plan")
        self.write_repair_state(run_dir, status="revalidation_required", next_skill="sdlc-implement-plan")
        self.write_revalidation_cursor(run_dir, complete=False)
        state = json.loads((run_dir / "current-state.json").read_text())
        spec = importlib.util.spec_from_file_location("_sdlc_prerequisite_stop_test", STOP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        active = SimpleNamespace(run_dir=run_dir)
        self.assertIn("authoritative gate", module._repair_stop_reason(active, state))
        pointer = run_dir / "repairs/FEAT-001/prerequisite-work/current.json"
        write_json(pointer, {"schema": "agentic-sdlc/prerequisite-work-pointer-v1", "receipt_sha256": "d" * 64})
        # Only the adapter decision is synthetic; canonical receipt and real task
        # lifecycle proof are exercised by the prerequisite owner's fixtures.
        projected = {"status": "active", "next_recommended_skill": "sdlc-implement-plan",
                     "phase_skills": ["sdlc-auto-steering", "sdlc-implement-plan"]}
        before = {p: p.read_bytes() for p in run_dir.rglob("*.json")}
        with mock.patch.object(module, "_prerequisite_observation", return_value=projected) as observe:
            self.assertIsNone(module._repair_stop_reason(active, state))
            observe.assert_called_once_with(active, "FEAT-001")
        # The recommendation is advisory: explicit readiness refresh remains
        # available even when the bounded projection recommends implementation.
        for route in ("sdlc-auto-steering", "sdlc-implement-plan"):
            with self.subTest(route=route), mock.patch.object(
                    module, "_prerequisite_observation", return_value=projected):
                self.assertIsNone(module._repair_stop_reason(active, {**state, "next_recommended_skill": route}))
        finished = {**projected, "next_recommended_skill": "sdlc-classify-failure",
                    "phase_skills": ["sdlc-classify-failure"]}
        with mock.patch.object(module, "_prerequisite_observation", return_value=finished):
            self.assertIsNone(module._repair_stop_reason(active, {**state, "next_recommended_skill": "sdlc-classify-failure"}))
            self.assertIn("authoritative gate", module._repair_stop_reason(
                active, {**state, "next_recommended_skill": "sdlc-auto-steering"}))
        for route in ("create-pr", "sdlc-create-plan", "sdlc-tdd", "sdlc-classify-failure"):
            with self.subTest(route=route), mock.patch.object(module, "_prerequisite_observation", return_value=projected):
                self.assertIn("authoritative gate", module._repair_stop_reason(active, {**state, "next_recommended_skill": route}))
        for projection in (None, {**projected, "status": "completed", "phase_skills": []},
                           finished):
            with self.subTest(projection=projection), \
                    mock.patch.object(module, "_prerequisite_observation", return_value=projection):
                self.assertIn("authoritative gate", module._repair_stop_reason(active, state))
        missing_phase_skills = {key: value for key, value in projected.items() if key != "phase_skills"}
        with mock.patch.object(module, "_prerequisite_observation", return_value=missing_phase_skills):
            self.assertIn("prerequisite work proof", module._repair_stop_reason(active, state))
        with mock.patch.object(module, "_prerequisite_observation", side_effect=ValueError("changed proof")):
            self.assertIn("prerequisite work proof", module._repair_stop_reason(active, state))
        self.assertEqual(before, {p: p.read_bytes() for p in run_dir.rglob("*.json")})
        pointer.unlink()
        write_json(pointer.parent / "prepare.json", {"schema": "incomplete"})
        with mock.patch.object(module.subprocess, "run", return_value=SimpleNamespace(
                returncode=1, stdout=b"")) as project:
            self.assertIn("prerequisite work proof", module._repair_stop_reason(active, state))
            project.assert_called_once_with(
                [sys.executable, "-B", str(HOOK_DIR.parents[2] / "worktree/scripts/workflow_phase.py"),
                 "--run-dir", str(run_dir), "--execution", "FEAT-001", "--prerequisite"],
                capture_output=True, timeout=30,
            )
        control_path = run_dir / "repairs/FEAT-001/repair-control.json"
        control = json.loads(control_path.read_text())
        control["revalidation"]["cursor_id"] = "f" * 64
        write_json(control_path, control)
        with mock.patch.object(module, "_prerequisite_observation", return_value=projected) as observe:
            self.assertIn("not repair-authorized", module._repair_stop_reason(active, state))
            observe.assert_not_called()

    def test_completed_features_do_not_override_coordinator_slice_route(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-create-plan")
        write_json(run_dir / "feature-queue.json", {
            "features": [{"id": "FEAT-001", "status": "committed"}],
        })
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("sdlc-create-plan", result.get("reason", ""))
        self.assertNotIn("sdlc-uat-tests", result.get("reason", ""))

    def test_stop_continues_for_pause_steering(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-validate-codes")
        (run_dir / "STEERING.md").write_text(
            "Pause after the current feature. Do not create a PR.\n", encoding="utf-8"
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn(
            "Continue the bound coordinator process",
            result.get("reason", ""),
        )
        self.assertIn("STEERING.md", result.get("reason", ""))
        self.assertIn("pause or PR-control", result.get("reason", ""))

    def test_stop_unchanged_state_requests_diagnosis_without_stopping(self) -> None:
        self.active_run(next_skill="sdlc-validate-codes")
        run_hook(STOP, self.stop_payload(active=True), self.codex_home)
        run_hook(STOP, self.stop_payload(active=True), self.codex_home)
        result = run_hook(STOP, self.stop_payload(active=True), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("Observation checkpoint", result.get("reason", ""))

    def test_stop_rejects_missing_objective_in_still_bound_run(self):
        run_dir = self.active_run()
        (run_dir / 'objective.json').unlink()
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result['continue'])
        self.assertIn('state', result['stopReason'])

    def test_stop_ignores_mismatched_session_binding(self):
        self.active_run()
        binding = self.codex_home / 'sdlc-runs/bindings' / (hashlib.sha256(b'hook-test-session').hexdigest()+'.json')
        data = json.loads(binding.read_text())
        write_json(binding, {**data, 'objective_id': 'foreign'})
        self.assertEqual(run_hook(STOP, self.stop_payload(), self.codex_home), {'continue': True})

    def test_stop_reconstructs_explicit_project_continuation(self) -> None:
        self.switch_feature()
        self.active_run()
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get('decision'), 'block')
        reason = result.get('reason', '')
        self.assertIn('Continue the bound coordinator process in $sdlc-start', reason)
        self.assertIn('remain in the existing private coordinator role', reason)
        self.assertNotIn('$sdlc-start continue', reason)
        self.assertIn(str(self.project), reason)

    def test_stop_does_not_continue_merge_pr(self) -> None:
        self.active_run(next_skill="sdlc-merge-pr")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("explicit user request", result["stopReason"])

    def test_stop_continues_only_slice_in_accepted_merge_scope(self) -> None:
        run_dir = self.active_run(next_skill="sdlc-merge-pr")
        from workflow_objectives import _revision
        objective = json.loads((run_dir / "objective.json").read_text())
        snapshot = json.loads((run_dir / objective["revisions"][-1]["snapshot"]).read_text())
        snapshot["completion"] = {"boundary": "merge-verified", "repository": "example/repository", "base": "main",
                                  "method": "squash", "delivery_scope": ["SLICE-001"], "live_operations": [],
                                  "merge_effects": ["ci.yml"], "allow_nonruntime_na": True}
        _revision(run_dir, objective, snapshot)
        state = json.loads((run_dir / "current-state.json").read_text())
        state["current_execution"] = "SLICE-001"
        write_json(run_dir / "current-state.json", state)
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertEqual(result.get("decision"), "block")
        state["current_execution"] = "SLICE-002"
        write_json(run_dir / "current-state.json", state)
        self.assertFalse(run_hook(STOP, self.stop_payload(), self.codex_home)["continue"])

    def test_stop_does_not_continue_worktree_integration(self) -> None:
        self.active_run(
            phase="outer-integration-pending",
            next_skill="sdlc-start",
        )
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("fresh explicit user invocation", result["stopReason"])
        self.assertIn("recorded primary checkout", result["stopReason"])

    def test_stop_does_not_continue_worktree_next_skill(self) -> None:
        self.active_run(next_skill="worktree")
        result = run_hook(STOP, self.stop_payload(), self.codex_home)
        self.assertFalse(result["continue"])
        self.assertIn("fresh explicit user invocation", result["stopReason"])
        self.assertIn("recorded primary checkout", result["stopReason"])


if __name__ == "__main__":
    unittest.main()
