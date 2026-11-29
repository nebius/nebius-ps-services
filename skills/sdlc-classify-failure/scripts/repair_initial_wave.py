"""Evidence-only admission for a sealed, entirely unallocated first wave.

The existing prepare owner adopts a reviewed helper basis after a counted
dispatch. This guard never changes a basis, TDD seal, assignment or wave.
"""
from pathlib import Path
import re

REVIEW = "agentic-sdlc/initial-wave-helper-review-v1"
FAILURE = "agentic-sdlc/initial-wave-operation-failure-v1"
HASH = re.compile(r"[0-9a-f]{64}\Z")


def selected(event):
    return (event.get("execution_lifecycle") == "prepared"
            and event.get("phase") == "sdlc-implement-plan"
            and event.get("operation") == "wave-prepare")


def validate(owner, run, event, evidence_reference):
    """Called under project -> execution -> repair locks before any charge."""
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_state import WorkflowError, digest, read
    from workflow_impact import ObjectiveImpactError, canonical_digest
    from workflow_support_revision import _basis, _helper_delta
    from workflow_task_claims import _wave, _task
    from repair_recurrence import private_json
    engine = owner._workflow_engine()

    def require(condition, message):
        if not condition:
            raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)

    def evidence(reference):
        require(isinstance(reference, dict) and set(reference) == {"reference", "sha256"}
                and HASH.fullmatch(str(reference["sha256"])), "initial wave evidence reference is invalid")
        value = private_json(owner, run, reference["reference"], {"context", "evidence"})
        require(digest(value) == reference["sha256"], "initial wave evidence changed")
        return value

    try:
        execution = event["execution_id"]
        authorize_coordinator(run, native_session_id(), owner="agentic-sdlc")
        require(selected(event) and event.get("cause_status") == "proven"
                and event.get("proposed_classification") == "VALIDATION_DEFECT"
                and not owner._worker_bound(event), "initial wave helper cause is not proven")
        coordinator = engine._load_coordinator(run, execution)
        engine._factory_admission(run, coordinator)
        require(coordinator.get("status") == "tdd_sealed" and coordinator.get("active_wave") is None,
                "initial wave repair requires a sealed unallocated execution")
        _writers_quiescent(run)
        require_released(run)
        require_quiescent(run, execution)
        integration = Path(coordinator["integration_worktree"])
        registrations = engine.worktrees(Path(coordinator["git_root"]))
        registration = registrations.get(integration.resolve())
        require(registration is not None
                and registration.get("branch") == "refs/heads/" + coordinator["integration_branch"]
                and engine.git_common_dir(integration) == Path(coordinator["git_common_dir"])
                and engine.branch(integration) == coordinator["integration_branch"]
                and engine.clean(integration)
                and owner._current_integration_head(run, coordinator) == coordinator["integration_head"]
                and event["integration_commit"] == coordinator["integration_head"],
                "initial wave integration identity changed")
        review = private_json(owner, run, evidence_reference, {"context"})
        fields = {"schema", "execution_id", "wave_id", "integration_commit", "coordinator_sha256",
                  "basis_sha256", "plan_sha256", "files", "failed_operation", "checks"}
        require(set(review) == fields and review["schema"] == REVIEW
                and review["execution_id"] == execution
                and review["integration_commit"] == coordinator["integration_head"]
                and review["coordinator_sha256"] == digest(coordinator)
                and review["plan_sha256"] == coordinator["plan_digest"]
                and HASH.fullmatch(str(review["basis_sha256"])), "initial wave helper review target changed")
        require(event["evidence_digests"].get("initial_wave_review") == "sha256:" + digest(review),
                "initial wave event does not bind its review")
        wave_id = review["wave_id"]
        require(coordinator["wave_ids"] and coordinator["wave_ids"][0] == wave_id,
                "initial wave review must name the first planned wave")
        pointer = read(run / "objective-impact/execution" / (execution + ".json"))
        require(pointer == {"schema": "workflow/execution-basis-pointer-v2",
                            "path": f"bases/{execution}/{review['basis_sha256']}.json",
                            "sha256": review["basis_sha256"]}, "initial wave selected basis changed")
        old = read(run / pointer["path"])
        require(canonical_digest(old) == review["basis_sha256"], "initial wave immutable basis changed")
        state = owner._phase_state(run, execution)
        fingerprints = owner._current_fingerprints(run, execution)
        require(state.get("current_execution") == execution and event["fingerprints"] == fingerprints
                and fingerprints.get("basis") == "sha256:" + review["basis_sha256"]
                and fingerprints.get("plan") == "sha256:" + coordinator["plan_digest"],
                "initial wave checkpoint changed")
        changed = _helper_delta(old, _basis(run, execution, coordinator, old))
        require(changed and review["files"] == changed, "initial wave helper delta is not exactly reviewed")
        root = engine.execution_dir(run, execution)
        expected_tasks = set()
        task_waves = {}
        for name in coordinator["wave_ids"]:
            wave, _ = _wave(run, execution, name, coordinator)
            worker_root = run / "worktrees" / execution / "waves" / name
            journal = engine.journal_path(run, execution, name)
            require(wave.get("status") == "planned"
                    and wave.get("ready_task_ids") == wave["task_ids"]
                    and not any(wave.get(key) for key in (
                        "active_task_ids", "admitted_task_ids", "integrated_task_ids", "cleanup_retained"))
                    and wave.get("base_head") is None
                    and wave.get("integration_head") is None and wave.get("combined_evidence") is None
                    and not worker_root.exists() and not worker_root.is_symlink()
                    and not any(path.is_relative_to(worker_root) for path in registrations)
                    and not journal.exists() and not journal.is_symlink(),
                    "initial wave already has allocation or history")
            for task in wave["task_ids"]:
                task_path = engine.task_path(run, execution, name, task)
                expected_tasks.add(task_path)
                require(task not in task_waves, "initial wave task occurs in multiple waves")
                task_waves[task] = name
                _, row = _task(run, (execution, name, task), wave, coordinator)
                branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run.name)}/"
                          f"{engine._safe_id(execution)}/{engine._safe_id(name)}/{engine._safe_id(task)}")
                require(row.get("status") == "planned" and type(row.get("attempt")) is int
                        and row["attempt"] == 0 and not row.get("assignment_digest")
                        and not row.get("worker_session_hash_history")
                        and all(row.get(key) is None for key in (
                            "dispatched_at", "dispatched_clock", "reserved_native_session_sha256",
                            "worker_session_hash", "worker_started_at", "worker_started_clock",
                            "last_heartbeat_at", "last_heartbeat_clock", "heartbeat_phase",
                            "finish_intent", "result_digest", "commit"))
                        and not row.get("heartbeat_sequence")
                        and not engine.local_branch_exists(Path(coordinator["git_root"]), branch),
                        "initial wave task has execution history")
        require(task_waves == coordinator["task_waves"]
                and set(root.glob("waves/*.json")) == {
                    engine.wave_path(run, execution, name) for name in coordinator["wave_ids"]}
                and set(root.glob("tasks/*/*.json")) == expected_tasks,
                "initial wave inventory differs from its coordinator")
        for folder in ("assignments", "results", "worker-results", "admissions", "sessions",
                       "recoveries", "terminations", "current-assignments", "helper-revisions"):
            require(not any((root / folder).rglob("*.json")), "initial wave retains an allocated worker record")
        for folder in ("native-launches", "sessions"):
            for path in (run / "factory" / folder).glob("*.json"):
                require(read(path).get("execution_id") != execution, "initial wave retains native launch history")
        require(not any((run / "resource-reservations").glob(execution + "-*.json")),
                "initial wave retains a resource reservation")
        from workflow_deferred_writers import _shared
        shared = _shared(run)
        if shared is not None:
            require(not any(value.startswith(execution + "/") for key in (
                "workers", "active_waves", "waiting_waves") for value in shared[key]),
                "initial wave retains shared allocations")
        operation = evidence(review["failed_operation"])
        require(event["evidence_digests"].get("failed_operation") == "sha256:" + digest(operation),
                "initial wave event does not bind the failed operation")
        require(set(operation) == {"schema", "execution_id", "wave_id", "argv", "exit_code", "result"}
                and operation["schema"] == FAILURE and operation["execution_id"] == execution
                and operation["wave_id"] == wave_id and type(operation["exit_code"]) is int
                and operation["exit_code"] == 1,
                "initial wave failure record is invalid")
        argv = operation["argv"]
        suffix = ["wave-prepare", "--run-dir", str(run), "--execution", execution, "--wave", wave_id]
        require(isinstance(argv, list) and len(argv) in {9, 10} and all(isinstance(v, str) for v in argv)
                and argv[-7:] == suffix
                and argv[-8] == str(Path(engine.__file__).resolve().with_name("workflow_transition.py"))
                and (len(argv) == 9 or argv[1] == "-B"), "initial wave failed command changed")
        result = evidence(operation["result"])
        require(set(result) == {"status", "code", "message"} and result["status"] == "error"
                and result["code"] == "REPLAN_REQUIRED" and isinstance(result["message"], str)
                and "execution basis is stale" in result["message"], "initial wave failure is not the retained basis refusal")
        checks = review["checks"]
        names = {"counterfactual", "regression", "code_review", "security_review", "alignment"}
        require(isinstance(checks, dict) and set(checks) == names, "initial wave qualification is incomplete")
        for check in checks.values():
            observed = evidence(check)
            require(observed.get("outcome") == "passed", "initial wave qualification did not pass")
        owner._reject_sensitive(review)
    except (OSError, WorkflowError, engine.ExecutionError, ObjectiveImpactError) as error:
        raise owner.RepairControlError(getattr(error, "code", "REPAIR_NOT_AUTHORIZED"), str(error)) from error
    except (KeyError, TypeError, ValueError) as error:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "initial wave evidence is malformed") from error
