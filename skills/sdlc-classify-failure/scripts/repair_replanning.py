"""Count plan failures after a sealed revision without inventing a live worker.

Reviewed helper drift permits diagnostic intake only. Normal replanning remains
the sole owner of the fresh basis and cannot reinterpret historical acceptance.
"""
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path
import re

import repair_recurrence as bounded

SCHEMA = "agentic-sdlc/replan-failure-proof-v1"
OBSERVATION = "agentic-sdlc/replan-failure-observation-v1"
REVIEW = "agentic-sdlc/replan-helper-review-v1"
KINDS = {"plan", "owner-gap", "draft-format"}
DRAFT = "agentic-sdlc/replan-draft-format-observation-v1"
DRAFT_VERIFICATION = "agentic-sdlc/replan-draft-format-verification-v1"
_READING = ContextVar("replan_failure_reads", default=())


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"kind", "sha256"}
            and value["kind"] in KINDS and re.fullmatch(r"[0-9a-f]{64}", str(value["sha256"])),
            "replan failure reference is invalid")
    return dict(value)


def _relative(owner, run, path, root):
    path = Path(path).absolute()
    require(owner, path.is_relative_to(run / root) and ".." not in path.parts,
            "replan evidence escaped its owner")
    return path.relative_to(run).as_posix()


def observation(owner, run, execution, path):
    from workflow_state import digest
    from workflow_validation_revision import _file
    name = _relative(owner, run, path, "context")
    value = bounded.private_json(owner, run, name, {"context"})
    owner._bounded_record(value)
    owner._reject_sensitive(value)
    import repair_resource_refusal as resource
    if value.get("schema") == DRAFT:
        return _draft_observation(owner, run, name, value)
    if value.get("schema") == resource.SCHEMA:
        return resource.observe(owner, run, execution, name, value)
    require(owner, set(value) == {"schema", "command", "exit_code", "result", "files"}
            and value["schema"] == OBSERVATION and type(value["exit_code"]) is int
            and value["exit_code"] == 1, "replan observation requires a failed invocation")
    require(owner, value["result"] == {"code": "TASK_ACCEPTANCE_INVALID", "status": "error",
            "message": "criterion IDs must be unique within the execution"},
            "replan observation is not the admitted criterion identity refusal")
    command = value["command"]
    checker = str(Path(__file__).resolve().parents[2] / "worktree/scripts/workflow_transition.py")
    require(owner, isinstance(command, list) and len(command) == 11
            and all(isinstance(x, str) and 0 < len(x) <= 4096 for x in command)
            and Path(command[0]).is_absolute() and ".." not in Path(command[0]).parts
            and command[1:8] == [checker, "replan-future", "--run-dir", str(run),
                                  "--execution", execution, "--plan"]
            and command[9] == "--capacity" and command[10].isdigit()
            and 1 <= int(command[10]) <= 64, "replan observation command changed")
    plan = _relative(owner, run, command[8], "plans")
    expected = {plan + suffix for suffix in ("", ".lock", ".acceptance.json", ".validation.json")}
    require(owner, isinstance(value["files"], dict) and set(value["files"]) == expected,
            "rejected plan evidence must bind its complete sidecars")
    for relative, sha in value["files"].items():
        require(owner, re.fullmatch(r"[0-9a-f]{64}", str(sha))
                and hashlib.sha256(_file(run / relative, maximum=4 * 1024 * 1024, capture=True)).hexdigest() == sha,
                "rejected plan bytes changed")
    from workflow_task_acceptance import validate
    from workflow_state import WorkflowError
    policy = bounded.private_json(owner, run, plan + ".acceptance.json", {"plans"})
    try:
        validate(policy, list(policy.get("tasks", {})))
    except WorkflowError as error:
        require(owner, error.code == value["result"]["code"] and str(error) == value["result"]["message"],
                "rejected policy does not reproduce the observed identity failure")
    else:
        require(owner, False, "rejected policy now passes its original validator")
    return {"reference": name, "sha256": digest(value), "plan_path": plan, "value": value}


def _operation(validation):
    import repair_resource_refusal as resource
    if validation["value"]["schema"] == DRAFT:
        return "markdownlint-plan-draft"
    return resource.OPERATION if validation["value"]["schema"] == resource.SCHEMA else "replan-future"


def _binding(owner, run, validation, context):
    if _operation(validation) == "markdownlint-plan-draft":
        _draft_binding(owner, run, validation, context)
    if _operation(validation) == "resource-scopes-verify":
        import repair_resource_refusal as resource
        resource.bind_context(owner, run, validation, context)


def _draft_artifact(owner, run, reference):
    from workflow_validation_revision import _file
    require(owner, isinstance(reference, dict) and set(reference) == {"reference", "sha256"}
            and re.fullmatch(r"[0-9a-f]{64}", str(reference["sha256"]))
            and _relative(owner, run, run / reference["reference"], "context") == reference["reference"],
            "draft artifact must be exact private context evidence")
    raw = _file(run / reference["reference"], maximum=4 * 1024 * 1024, capture=True)
    require(owner, hashlib.sha256(raw).hexdigest() == reference["sha256"], "draft artifact changed")
    return raw


def _task_tail(owner, raw):
    marker = b"## Task Graph\n"
    require(owner, raw.count(marker) == 1, "draft requires one exact task graph boundary")
    prefix, tail = raw.split(marker, 1)
    require(owner, re.search(rb"^### TASK-[0-9]+\b", tail, re.M), "draft has no retained task definitions")
    return prefix, marker + tail


def _draft_observation(owner, run, name, value):
    from workflow_state import digest
    require(owner, set(value) == {"schema", "draft_path", "preimage", "config", "command_evidence", "line",
                                  "output_provenance"}
            and value["output_provenance"] == "retained-combined-diagnostic"
            and type(value["line"]) is int and value["line"] >= 3,
            "draft format observation schema changed")
    plan = _relative(owner, run, run / value["draft_path"], "plans")
    require(owner, plan == value["draft_path"] and plan.endswith(".md"), "draft path is not canonical Markdown")
    raw = _draft_artifact(owner, run, value["preimage"])
    config = json.loads(_draft_artifact(owner, run, value["config"]))
    require(owner, isinstance(config, dict) and config.get("default") is True
            and all(type(k) is str and type(v) is bool for k, v in config.items())
            and config.get("MD012", True) and config.get("no-multiple-blanks", True),
            "draft lint config does not retain the default multiple-blank rule")
    command = json.loads(_draft_artifact(owner, run, value["command_evidence"]))
    argv = command.get("argv")
    require(owner, isinstance(argv, list) and len(argv) == 4
            and all(isinstance(x, str) and 0 < len(x) <= 4096 for x in argv)
            and Path(argv[0]).is_absolute() and Path(argv[0]).name == "markdownlint"
            and argv[1] == "--config" and Path(argv[2]).is_absolute()
            and all(".." not in Path(x).parts for x in (argv[0], argv[2]))
            and argv[3] == str(run / plan) and isinstance(command.get("cwd"), str)
            and Path(command["cwd"]).is_absolute() and ".." not in Path(command["cwd"]).parts
            and type(command.get("exit_code")) is int and command["exit_code"] == 1,
            "draft lint command differs from its exact failed invocation")
    # These retained fields describe a combined observed diagnostic. They do
    # not establish independently captured original streams or launch timing.
    expected = (f"{run / plan}:{value['line']} error MD012/no-multiple-blanks "
                "Multiple consecutive blank lines [Expected: 1; Actual: 2]\n")
    require(owner, isinstance(command.get("stdout"), str) and isinstance(command.get("stderr"), str)
            and command["stdout"] + command["stderr"] == expected,
            "only the single original MD012 diagnostic is admitted")
    prefix, _tail = _task_tail(owner, raw)
    lines, index = raw.splitlines(keepends=True), value["line"] - 1
    require(owner, index + 1 < len(lines) and lines[index - 1] == lines[index] == b"\n"
            and lines[index - 2].strip() and lines[index + 1].strip()
            and sum(a == b == b"\n" for a, b in zip(lines, lines[1:])) == 1
            and sum(len(row) for row in lines[:index + 1]) <= len(prefix)
            and not any(row.lstrip().startswith((b"```", b"~~~")) for row in lines[:index]),
            "draft correction is not one extra blank in non-task prose")
    corrected = b"".join(lines[:index] + lines[index + 1:])
    return {"reference": name, "sha256": digest(value), "plan_path": plan, "value": value,
            "corrected_sha256": hashlib.sha256(corrected).hexdigest(), "command": command}


def _draft_context(owner, run, execution, validation, helper_review):
    import workflow_execution as engine
    import workflow_completed_test_revision as completed
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_publication import _basis
    from workflow_revision import _checkout
    from workflow_support_revision import _basis as current_basis, _helper_delta
    from workflow_validation_revision import _file
    from workflow_state import read
    run_record, _ = authorize_coordinator(run, native_session_id(), owner="agentic-sdlc")
    check_dispatch(run)
    c = engine._load_coordinator(run, execution)
    require(owner, c["status"] == "integrated" and c.get("active_wave") is None,
            "draft format requires an integrated completed-test candidate")
    completed._no_foreign_pending(c)
    completed._quiescent(run, execution)
    _checkout(run, execution, c)
    integration = Path(c["integration_worktree"])
    require(owner, engine.clean(integration) and engine.head(integration) == c["integration_head"],
            "draft format sealed candidate changed")
    records = completed._completed(run, execution, c)
    require(owner, bool(records), "draft format requires completed-test sealed history")
    prepared, sealed = records[-1]
    require(owner, sealed["head"] == c["integration_head"]
            and c.get("factory_replan_from") == c["plan_digest"] == prepared["coordinator"]["plan_digest"]
            and c["plan_path"] == prepared["coordinator"]["plan_path"],
            "draft format candidate already replanned or belongs to another seal")
    basis_sha = _basis(run, execution)
    basis = read(run / "bases" / execution / (basis_sha + ".json"))
    require(owner, engine.canonical_digest(basis) == basis_sha and basis["execution_id"] == execution
            and basis["plan_digest"] == c["plan_digest"], "draft format selected basis changed")
    proposed = current_basis(run, execution, c, basis)
    delta = _helper_delta(basis, proposed)
    review = _helper_review(owner, run, execution, helper_review, basis_sha, sealed["sha256"], delta)
    if not delta:
        require(owner, engine._verify_execution_objective_impact(run, execution, c) == basis,
                "draft format current basis changed")
    state, fingerprints = owner._phase_state(run, execution), owner._current_fingerprints(run, execution)
    require(owner, state.get("current_execution") == execution and state.get("current_phase") == "sdlc-create-plan"
            and state.get("status") == "running" and not state.get("needs_human")
            and fingerprints.get("basis") == "sha256:" + basis_sha
            and fingerprints.get("plan") == "sha256:" + c["plan_digest"],
            "draft format checkpoint is not the exact current planning phase")
    plan = Path(c["plan_path"])
    previous = {}
    for suffix in ("", ".lock", ".acceptance.json", ".validation.json"):
        path = Path(str(plan) + suffix)
        name = _relative(owner, run, path, "plans")
        previous[name] = hashlib.sha256(_file(path, maximum=4 * 1024 * 1024, capture=True)).hexdigest()
    require(owner, previous[str(plan.relative_to(run))] == c["plan_digest"], "admitted previous plan changed")
    command = validation["command"]
    require(owner, command["cwd"] == run_record["logical_project_root"],
            "draft lint ran outside its canonical logical project")
    checker = Path(command["argv"][0]).resolve(strict=True)
    checker_sha = hashlib.sha256(_file(checker, maximum=4 * 1024 * 1024, capture=True)).hexdigest()
    config_sha = hashlib.sha256(_file(Path(command["argv"][2]), maximum=4 * 1024 * 1024, capture=True)).hexdigest()
    require(owner, config_sha == validation["value"]["config"]["sha256"], "current lint config changed")
    return {"execution_id": execution, "integration_commit": sealed["head"], "fingerprints": fingerprints,
            "prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"],
            "revision_id": prepared["revision_id"], "authority": prepared["authority"],
            "coordinator": completed._coordinator_identity(c), "phase": state,
            "history": completed._history_snapshot(run, execution, c), "previous": previous,
            "basis": basis, "logical_project_root": run_record["logical_project_root"],
            "checker": {"path": str(checker), "sha256": checker_sha},
            "helper_delta": delta, "helper_review": review}


def _draft_binding(owner, run, validation, context, *, corrected=False, historical=False):
    from workflow_validation_revision import _file
    c = context["coordinator"]
    old_plan = Path(c["plan_path"])
    def no_optional_sidecars(plan):
        for suffix in (".resource-scopes.json", ".candidate-preservation.json"):
            path = Path(str(plan) + suffix)
            require(owner, not path.exists() and not path.is_symlink(),
                    "draft format does not support optional plan policy sidecars")
    no_optional_sidecars(old_plan)
    for name, sha in context["previous"].items():
        require(owner, hashlib.sha256(_file(run / name, maximum=4 * 1024 * 1024, capture=True)).hexdigest() == sha,
                "admitted plan or sidecars changed")
    old = _file(old_plan, maximum=4 * 1024 * 1024, capture=True)
    rejected = _draft_artifact(owner, run, validation["value"]["preimage"])
    old_prefix, old_tail = _task_tail(owner, old)
    new_prefix, new_tail = _task_tail(owner, rejected)
    require(owner, old_tail == new_tail and old_prefix != new_prefix,
            "draft changes retained task definitions or lacks new prose")
    if historical:
        return
    plan = run / validation["plan_path"]
    no_optional_sidecars(plan)
    require(owner, plan != old_plan and not Path(str(plan) + ".lock").exists()
            and not Path(str(plan) + ".lock").is_symlink(), "draft is locked or is the admitted plan")
    expected = validation["corrected_sha256"] if corrected else validation["value"]["preimage"]["sha256"]
    require(owner, hashlib.sha256(_file(plan, maximum=4 * 1024 * 1024, capture=True)).hexdigest() == expected,
            "draft differs from the exact reviewed prose correction")
    for suffix in (".acceptance.json", ".validation.json"):
        require(owner, _file(Path(str(plan) + suffix), maximum=4 * 1024 * 1024, capture=True)
                == _file(Path(str(old_plan) + suffix), maximum=4 * 1024 * 1024, capture=True),
                "draft sidecars changed original acceptance or validation")


def _draft_history(owner, run, event, proof):
    import workflow_completed_test_revision as completed
    from workflow_impact import canonical_digest
    from workflow_state import digest, read
    context = proof["context"]
    basis_sha = context["fingerprints"]["basis"].removeprefix("sha256:")
    require(owner, canonical_digest(context["basis"]) == basis_sha
            and read(run / "bases" / event["execution_id"] / (basis_sha + ".json")) == context["basis"],
            "retained selected basis changed")
    review = context["helper_review"]
    require(owner, _helper_review(owner, run, event["execution_id"], run / review["reference"] if review else None,
            basis_sha, context["sealed_sha256"], context["helper_delta"]) == review,
            "retained draft helper review changed")
    records = completed._completed(run, event["execution_id"], context["coordinator"], historical=True)
    prepared, sealed = records[-1]
    require(owner, prepared["revision_id"] == context["revision_id"]
            and prepared["sha256"] == context["prepare_sha256"] and prepared["authority"] == context["authority"]
            and sealed["sha256"] == context["sealed_sha256"] and sealed["head"] == context["integration_commit"]
            and completed._history_snapshot(run, event["execution_id"], context["coordinator"]) == context["history"]
            and event["integration_commit"] == context["integration_commit"]
            and event["fingerprints"] == context["fingerprints"]
            and event["evidence_digests"]["replan_context"] == "sha256:" + digest(context)
            and event["evidence_digests"]["replan_observation"] == "sha256:" + proof["validation"]["sha256"],
            "completed-test draft provenance changed")
    require(owner, observation(owner, run, event["execution_id"], run / proof["validation"]["reference"])
            == proof["validation"], "retained rejected draft evidence changed")
    _draft_binding(owner, run, proof["validation"], context, historical=True)


def verify_draft_completion(owner, run, event, verification_reference, *, current=True):
    """Require the exact one-blank postimage and original successful lint receipt."""
    from workflow_state import digest
    proof = historical(owner, run, event)
    if proof["kind"] != "draft-format":
        return
    value = bounded.private_json(owner, run, verification_reference, {"context"})
    require(owner, set(value) == {"schema", "observation_sha256", "corrected", "command_evidence"}
            and value["schema"] == DRAFT_VERIFICATION
            and value["observation_sha256"] == proof["validation"]["sha256"]
            and Path(verification_reference).name == digest(value) + ".json",
            "draft verification does not bind the original observed failure")
    raw = _draft_artifact(owner, run, value["corrected"])
    require(owner, hashlib.sha256(raw).hexdigest() == proof["validation"]["corrected_sha256"],
            "draft verification changed more than the extra blank")
    command = json.loads(_draft_artifact(owner, run, value["command_evidence"]))
    old = proof["validation"]["command"]
    require(owner, command.get("argv") == old["argv"] and command.get("cwd") == old["cwd"]
            and type(command.get("exit_code")) is int and command["exit_code"] == 0
            and command.get("stdout") == command.get("stderr") == "",
            "draft verification is not the same successful full lint invocation")
    if current:
        review = proof["context"]["helper_review"]
        require(owner, _draft_context(owner, run, event["execution_id"], proof["validation"],
                run / review["reference"] if review else None) == proof["context"],
                "draft completion current context changed")
        _draft_binding(owner, run, proof["validation"], proof["context"], corrected=True)
        _pending_revision(owner, run, event["execution_id"], proof["context"])
    return {"reference": verification_reference, "sha256": digest(value)}


def _helper_review(owner, run, execution, path, basis_sha, sealed_sha, delta):
    """The existing exact helper review grants diagnostic intake, never adoption."""
    from workflow_state import digest
    if not delta:
        require(owner, path is None, "unchanged helpers cannot reuse a review")
        return None
    name = _relative(owner, run, path, "context") if path else None
    require(owner, name is not None, "replan helper drift requires exact review")
    value = bounded.private_json(owner, run, name, {"context"})
    owner._bounded_record(value)
    owner._reject_sensitive(value)
    require(owner, set(value) == {"schema", "execution_id", "basis_sha256", "sealed_sha256", "files",
                                 "code_review", "security_review", "checks"}
            and value["schema"] == REVIEW and value["execution_id"] == execution
            and value["basis_sha256"] == basis_sha and value["sealed_sha256"] == sealed_sha
            and value["files"] == delta and value["code_review"] == value["security_review"] == "passed"
            and isinstance(value["checks"], list) and 1 <= len(value["checks"]) <= 64
            and all(isinstance(row, dict) and set(row) == {"command", "outcome"}
                    and isinstance(row["command"], str) and 0 < len(row["command"]) <= 2048
                    and row["outcome"] == "passed" for row in value["checks"]),
            "replan helper review lacks exact passing evidence")
    return {"reference": name, "sha256": digest(value)}


def _future_snapshot(owner, run, execution, coordinator, *, admitted=None):
    """Freeze unallocated declarations; historical reads never reopen live rows."""
    import workflow_execution as engine
    from workflow_state import read
    from workflow_validation_revision import _file
    live = admitted is None
    if live:
        rows = []
        for wave_id in coordinator["wave_ids"]:
            wave = read(engine.wave_path(run, execution, wave_id))
            if wave["status"] == "planned":
                rows.append({"wave": wave, "tasks": [read(engine.task_path(run, execution, wave_id, task))
                                                      for task in wave["task_ids"]]})
        if not rows:
            return None
        value = {"schema": "agentic-sdlc/replan-future-declarations-v1", "plan_path": coordinator["plan_path"],
                 "plan_sha256": coordinator["plan_digest"], "waves": rows}
    else:
        value = admitted
    require(owner, isinstance(value, dict) and set(value) == {"schema", "plan_path", "plan_sha256", "waves"}
            and value["schema"] == "agentic-sdlc/replan-future-declarations-v1"
            and isinstance(value["waves"], list) and 1 <= len(value["waves"]) <= 256,
            "future replanning snapshot is malformed")
    plan = Path(value["plan_path"])
    _relative(owner, run, plan, "plans")
    raw = _file(plan, maximum=4 * 1024 * 1024, capture=True)
    require(owner, hashlib.sha256(raw).hexdigest() == value["plan_sha256"], "future declarations plan changed")
    tasks = {task.task_id: task for task in engine.parse_locked_plan(raw.decode())}
    seen_waves, seen_tasks = set(), set()
    registered = engine.worktrees(Path(coordinator["integration_worktree"])) if live else {}
    for row in value["waves"]:
        require(owner, isinstance(row, dict) and set(row) == {"wave", "tasks"}, "future declaration row changed")
        wave, states = row["wave"], row["tasks"]
        require(owner, isinstance(wave, dict) and isinstance(states, list), "future declaration lacks records")
        wave_id, ids = wave.get("wave_id"), wave.get("task_ids")
        require(owner, isinstance(wave_id, str) and engine.WAVE_ID_RE.fullmatch(wave_id)
                and wave_id not in seen_waves and isinstance(ids, list) and 1 <= len(ids) <= 256
                and all(isinstance(task, str) and task in tasks and task not in seen_tasks for task in ids)
                and len(ids) == len(set(ids)) and len(states) == len(ids), "future declaration membership changed")
        expected_wave = {"schema": engine.WAVE_SCHEMA, "wave_id": wave_id, "execution_id": execution,
                         "status": "planned", "task_ids": ids, "ready_task_ids": ids, "active_task_ids": [],
                         "admitted_task_ids": [], "capacity": wave.get("capacity"), "base_head": None,
                         "integrated_task_ids": [], "integration_head": None, "cleanup_retained": []}
        require(owner, type(wave.get("capacity")) is int and 1 <= wave["capacity"] <= 64
                and wave == expected_wave, "future replanning wave has allocation or effects")
        seen_waves.add(wave_id)
        for task_id, state in zip(ids, states):
            expected_state = {"schema": engine.TASK_SCHEMA, "wave_id": wave_id, "status": "planned",
                "task": engine._task_json(tasks[task_id]), "task_definition_digest": engine._task_definition_digest(tasks[task_id]),
                "assignment_digest": None, "result_digest": None, "commit": None, "attempt": 0,
                "worker_session_hash": None, "worker_session_hash_history": [], "dispatched_at": None,
                "worker_started_at": None, "last_heartbeat_at": None, "dispatched_clock": None,
                "worker_started_clock": None, "last_heartbeat_clock": None, "heartbeat_sequence": 0,
                "heartbeat_phase": None, "finish_intent": None}
            require(owner, isinstance(state, dict) and state == expected_state and type(state["attempt"]) is int
                    and type(state["heartbeat_sequence"]) is int, "future replanning task has started or changed")
            seen_tasks.add(task_id)
            if live:
                require(owner, coordinator["task_waves"].get(task_id) == wave_id,
                        "future replanning task is foreign to the selected coordinator")
                root = engine.execution_dir(run, execution)
                paths = [engine.assignment_path(run, execution, wave_id, task_id),
                         engine.result_path(run, execution, wave_id, task_id),
                         root / "admissions" / (task_id + ".json"),
                         run / "worktrees" / execution / "waves" / wave_id / task_id]
                for folder in ("assignments", "results", "worker-results", "incoming-handoffs"):
                    directory = root / folder / wave_id
                    require(owner, not directory.is_symlink()
                            and (not directory.exists() or not any(directory.iterdir())),
                            "future replanning declaration hides a worker artifact")
                for folder, pattern in (("terminations", wave_id + "-" + task_id + "-*"),
                                        ("recoveries", task_id + "-*")):
                    require(owner, not any((root / folder).glob(pattern)), "future replanning declaration hides recovery")
                branch = f"codex/{coordinator['owner']}/{engine._safe_id(run.name)}/{engine._safe_id(execution)}/{engine._safe_id(wave_id)}/{engine._safe_id(task_id)}"
                require(owner, all(not path.exists() and not path.is_symlink() for path in paths)
                        and paths[-1].resolve() not in registered
                        and not engine.local_branch_exists(Path(coordinator["integration_worktree"]), branch),
                        "future replanning declaration hides an allocated candidate")
    owner._bounded_record(value)
    if live:
        # Retired or helper-revised candidates cannot be hidden merely by
        # removing the ordinary assignment pointer of a planned declaration.
        root = engine.execution_dir(run, execution)
        originals = list((root / "assignments").glob("*/*.json"))
        revisions = list((root / "helper-revisions").glob("*/assignment.json"))
        archives = list((root / "retired-workers").iterdir()) if (root / "retired-workers").exists() else []
        require(owner, len(originals) + len(revisions) + len(archives) <= 4096,
                "future replanning candidate inventory is unbounded")
        identities = set()
        for path in [*originals, *revisions]:
            assignment = read(path)
            require(owner, assignment.get("execution_id") == execution
                    and assignment.get("wave_id") not in seen_waves and assignment.get("task_id") not in seen_tasks
                    and isinstance(assignment.get("assignment_digest"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", assignment["assignment_digest"]),
                    "future replanning declaration hides a revised assignment")
            identities.add(assignment["assignment_digest"])
        require(owner, all(not path.is_symlink() and path.is_dir() and path.name in identities for path in archives),
                "future replanning declaration has unbound retirement evidence")
        for wave_id in seen_waves:
            reservation = run / "resource-reservations" / f"{execution}-{wave_id}.json"
            require(owner, not reservation.exists() and not reservation.is_symlink(),
                    "future replanning declaration already reserved its wave")
        from workflow_projects import _capacity
        from workflow_objectives import validate_run
        from workflow_state import lock
        home = run.parent.parent.parent
        with lock(home / "workflow-capacity"):
            _path, capacity = _capacity(home)
            row = capacity["runs"].get(str(run))
            require(owner, not validate_run(run)[0].get("shared_admission") or row is not None and row["admitted"],
                    "future replanning shared capacity authority is missing")
            if row is not None:
                waves = {execution + "/" + wave for wave in seen_waves}
                require(owner, not waves & set(row["waiting_waves"] + row["active_waves"])
                        and not any(identity.startswith(wave + "/")
                                    for identity in row["workers"] + row["worktrees"] for wave in waves),
                        "future replanning declaration has shared capacity charges")
    return value


def _context(owner, run, execution, review_path):
    import workflow_execution as engine
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, check_dispatch, _writers_quiescent
    from workflow_publication import _basis
    from workflow_revision import _checkout
    from workflow_revision_retirement import _sealed_context
    from workflow_quiescent_source import _history
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_support_revision import _basis as current_basis, _helper_delta
    from workflow_state import read
    authorize_coordinator(run, native_session_id(), owner="agentic-sdlc")
    check_dispatch(run)
    c = engine._load_coordinator(run, execution)
    require(owner, c["status"] == "waves_running" and c.get("active_wave") is None,
            "revision replanning requires quiescent sealed history")
    _writers_quiescent(run)
    require_released(run)
    require_quiescent(run, execution)
    _checkout(run, execution, c)
    require(owner, engine.clean(Path(c["integration_worktree"])), "revision integration is dirty")
    future = _future_snapshot(owner, run, execution, c)
    planned = {row["wave"]["wave_id"] for row in future["waves"]} if future else set()
    history = _history(run, execution, {**c, "wave_ids": [wave for wave in c["wave_ids"] if wave not in planned]})
    last = history[-1]
    require(owner, bool(last["tasks"]), "revision history has no retained writer")
    _, wave, _, prepared, sealed = _sealed_context(run, execution, last["wave_id"], last["tasks"][0]["task_id"])
    require(owner, any(wave.get(kind + "_revision_id") for kind in ("test", "design", "validation"))
            and sealed["head"] == c["integration_head"] and prepared["plan_sha256"] == c["plan_digest"]
            and prepared["basis_sha256"] == _basis(run, execution),
            "revision replanning has advanced or belongs to another revision owner")
    old = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    require(owner, engine.canonical_digest(old) == prepared["basis_sha256"], "historical basis changed")
    new = current_basis(run, execution, c, old)
    delta = _helper_delta(old, new)
    review = _helper_review(owner, run, execution, review_path, prepared["basis_sha256"], sealed["sha256"], delta)
    state = owner._phase_state(run, execution)
    fingerprints = owner._current_fingerprints(run, execution)
    require(owner, state.get("current_execution") == execution
            and fingerprints.get("basis") == "sha256:" + prepared["basis_sha256"]
            and fingerprints.get("plan") == "sha256:" + c["plan_digest"]
            and all(fingerprints.get(k) == "sha256:" + v for k, v in prepared["before"].items()),
            "replan checkpoint binding changed")
    context = {"execution_id": execution, "integration_commit": sealed["head"], "fingerprints": fingerprints,
            "prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"],
            "revision_id": prepared["revision_id"], "authority": prepared["authority"], "history": history,
            "helper_delta": delta, "helper_review": review}
    if future:
        context["future_declarations"] = future
    return context


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "replan-failures" / (identity + ".json")


def historical(owner, run, event):
    from workflow_state import read, digest
    from workflow_revision_retirement import _sealed_context, _admitted_termination
    import workflow_execution as engine
    ref = reference(owner, event["replanning"])
    key = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8, "replan proof cycle")
    token = _READING.set((*stack, key))
    try:
        proof = read(_path(owner, run, event["execution_id"], ref["sha256"]))
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof["schema"] == SCHEMA
                and proof["kind"] == ref["kind"] and proof["run_dir"] == str(run)
                and proof["execution_id"] == event["execution_id"]
                and proof["observation"] == owner.build_failure_event({k: v for k, v in event.items() if k != "replanning"}),
                "replan immutable proof changed")
        context = proof["context"]
        require(owner, event["operation"] == _operation(proof["validation"]), "replan observation operation changed")
        require(owner, (proof["kind"] == "draft-format") == (proof["validation"]["value"]["schema"] == DRAFT),
                "draft format kind and observation disagree")
        if proof["kind"] == "draft-format":
            _draft_history(owner, run, event, proof)
            return proof
        _binding(owner, run, proof["validation"], context)
        if "future_declarations" in context:
            future = _future_snapshot(owner, run, event["execution_id"], None, admitted=context["future_declarations"])
            require(owner, "sha256:" + future["plan_sha256"] == context["fingerprints"]["plan"]
                    and not {row["wave"]["wave_id"] for row in future["waves"]}
                    & {row["wave_id"] for row in context["history"]}, "future declaration history overlaps or changed plan")
        review = context["helper_review"]
        if review:
            require(owner, digest(bounded.private_json(owner, run, review["reference"], {"context"})) == review["sha256"],
                    "retained helper review changed")
        require(owner, event["integration_commit"] == context["integration_commit"]
                and event["fingerprints"] == context["fingerprints"]
                and event["evidence_digests"]["replan_context"] == "sha256:" + digest(context)
                and event["evidence_digests"]["replan_observation"] == "sha256:" + proof["validation"]["sha256"],
                "replan event provenance changed")
        matched_revision = False
        for item in context["history"]:
            require(owner, digest(read(engine.wave_path(run, event["execution_id"], item["wave_id"]))) == item["wave_sha256"],
                    "replan historical wave changed")
            for row in item["tasks"]:
                _, wave, retained, prepared, _sealed = _sealed_context(run, event["execution_id"], item["wave_id"], row["task_id"])
                if prepared["revision_id"] == context["revision_id"]:
                    matched_revision = True
                    require(owner, prepared["sha256"] == context["prepare_sha256"]
                            and _sealed["sha256"] == context["sealed_sha256"]
                            and _sealed["head"] == context["integration_commit"]
                            and prepared["authority"] == context["authority"]
                            and context["fingerprints"]["basis"] == "sha256:" + prepared["basis_sha256"]
                            and context["fingerprints"]["plan"] == "sha256:" + prepared["plan_sha256"],
                            "replan sealed authority changed")
                assignment, state, terminated = _admitted_termination(run, event["execution_id"], wave, retained, prepared)
                require(owner, assignment["assignment_digest"] == row["assignment_digest"]
                        and digest(state) == row["state_sha256"] and digest(terminated) == row["termination_sha256"],
                        "replan historical termination changed")
        require(owner, matched_revision, "replan revision is missing from retained history")
        require(owner, observation(owner, run, event["execution_id"], run / proof["validation"]["reference"]) == proof["validation"],
                "replan rejected observation changed")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    review = proof["context"]["helper_review"]
    context = (_draft_context(owner, run, event["execution_id"], proof["validation"],
                              run / review["reference"] if review else None)
               if proof["kind"] == "draft-format" else
               _context(owner, run, event["execution_id"], run / review["reference"] if review else None))
    require(owner, context == proof["context"],
            "replan diagnostic context changed")
    require(owner, observation(owner, run, event["execution_id"], run / proof["validation"]["reference"]) == proof["validation"],
            "replan validation evidence changed")
    _binding(owner, run, proof["validation"], proof["context"])
    _pending_revision(owner, run, event["execution_id"], proof["context"])


def _pending_revision(owner, run, execution, context):
    control = owner._load_control(run, execution)
    contexts = [control, *[owner._load_suspension(run, execution, key)["context"]
                          for key in control["suspended_repairs"]]]
    matching = [row for row in contexts if row["status"] == "remediating" and any(
        attempt["dispatch_id"] == context["revision_id"] and attempt.get("result") is None
        for attempt in row["active_blocker"]["attempts"])]
    require(owner, len(matching) == 1, "replan failure requires the pending sealed revision repair")
    classification, dispatch = owner._pending_repair(run, execution, matching[0])
    require(owner, classification["classification_id"] == context["authority"]["classification_id"]
            and dispatch["dispatch_id"] == context["authority"]["dispatch_id"],
            "replan pending authority differs from its sealed revision")


def resumption_bridge(owner, run, event, parent, interrupted, *, admitted=None, count=None):
    """Retain an uncharged rejected plan while restoring its revision parent."""
    proof = historical(owner, run, event)
    require(owner, proof["kind"] == "owner-gap" and proof["validation"]["value"]["schema"] == OBSERVATION
            and proof["context"]["revision_id"] == parent["dispatch_id"]
            and interrupted["proposed_classification"] == "PLAN_DEFECT"
            and interrupted["cause_status"] in {"proven", "high_confidence"}
            and interrupted["execution_lifecycle"] == "prepared"
            and interrupted["phase"] == "sdlc-create-plan"
            and interrupted["operation"] == "replan-future"
            and interrupted["observed"] == proof["validation"]["value"]["result"]["message"]
            and interrupted["integration_commit"] == event["integration_commit"]
            and interrupted["fingerprints"] == event["fingerprints"],
            "replan intake cannot bypass a counted or unrelated interruption")
    root = owner._repair_root(run, event["execution_id"]) / "dispatches"
    receipts = (admitted.get("dispatches") if isinstance(admitted, dict) else
                {p.stem: owner._digest(owner._read_json(p)) for p in sorted(root.glob("*.json"))})
    require(owner, isinstance(receipts, dict) and type(count) is int and len(receipts) == count,
            "replan restoration dispatch inventory changed")
    for identity, sha in receipts.items():
        require(owner, isinstance(identity, str) and re.fullmatch(r"[0-9a-f]{64}", identity),
                "replan restoration dispatch identity is invalid")
        receipt = owner._read_json(root / (identity + ".json"))
        require(owner, owner._digest(receipt) == sha and receipt.get("dispatch_id") == identity
                and receipt.get("blocker_key") != interrupted["blocker_key"],
                "replan restoration cannot bypass a counted interruption")
    classification, dispatch = owner._pending_repair(run, event["execution_id"], parent["context"])
    require(owner, classification["classification_id"] == proof["context"]["authority"]["classification_id"]
            and dispatch["dispatch_id"] == proof["context"]["authority"]["dispatch_id"],
            "replan restoration parent differs from the sealed authority")
    return {"interruption_event_id": interrupted["event_id"], "owner_gap_event_id": event["event_id"],
            "replanning_sha256": event["replanning"]["sha256"], "parent_dispatch_id": dispatch["dispatch_id"],
            "dispatches": receipts}


def capture(owner, run, execution, payload, observation_path, *, kind, helper_review=None):
    from workflow_state import digest
    run, execution = Path(run).absolute(), owner._feature_id(execution)
    bounded.validate_input(owner, payload)
    require(owner, kind in KINDS, "unknown replan failure kind")
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        validation = observation(owner, run, execution, observation_path)
        require(owner, (kind == "draft-format") == (validation["value"]["schema"] == DRAFT),
                "draft format kind and observation disagree")
        identity = owner._digest({"payload": payload, "validation": validation, "execution": execution,
                                  "kind": kind, "review": str(helper_review) if helper_review else None})
        publication = owner._repair_root(run, execution) / "replan-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            require(owner, historical(owner, run, event)["capture_sha256"] == identity, "replan replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        context = (_draft_context(owner, run, execution, validation, helper_review)
                   if kind == "draft-format" else _context(owner, run, execution, helper_review))
        _binding(owner, run, validation, context)
        control = owner._load_control(run, execution)
        # A counted revision can remain active or suspended while a separate
        # caller/plan failure is diagnosed. No parent is completed or relabeled.
        _pending_revision(owner, run, execution, context)
        candidate = dict(payload)
        binding = {"execution_id": execution, "execution_lifecycle": "revision_replanning",
                   "phase": "sdlc-create-plan", "operation": _operation(validation),
                   "integration_commit": context["integration_commit"], "fingerprints": context["fingerprints"]}
        for key, value in binding.items():
            require(owner, key not in candidate or candidate[key] == value, "replan binding alias denied")
            candidate[key] = value
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"replan_context", "replan_observation", "worker_result"} & evidence.keys(),
                "caller cannot supply derived replan evidence")
        evidence.update(replan_context="sha256:" + digest(context), replan_observation="sha256:" + validation["sha256"])
        candidate["evidence_digests"] = evidence
        observed = owner.build_failure_event(candidate)
        expected = "PLAN_DEFECT" if kind == "plan" else "VALIDATION_DEFECT"
        require(owner, observed["proposed_classification"] == expected
                and observed["cause_status"] in {"proven", "high_confidence"}
                and bool(observed["independent_blocker_evidence"]), "replan cause must be proven and independent")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "kind": kind,
                 "capture_sha256": identity, "observation": observed, "context": context, "validation": validation}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["replanning"] = {"kind": kind, "sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        owner._prepare_suspension(run, control, event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "replan failure")
        result = owner._record_failure_event_unlocked(run, event, replanning_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]}, "replan publication")
        return result
