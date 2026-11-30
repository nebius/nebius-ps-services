"""Explicit, single-successor SDLC context renewal at quiescent checkpoints.

The coordinator uses native host tools to launch; this owner never spawns a
process, fabricates a session identity or interprets conversation history.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import sys

from workflow_state import WorkflowError, _load_skill_support, digest, directory, lock, read, stable, write
import workflow_objectives as objectives

_load_skill_support('runtime', __file__, 'worktree/scripts/workflow_handoff.py')
from agent_runtime import agent_name  # noqa: E402

SCHEMA = "workflow/session-handoff-v1"
FENCE = "session-handoff"
SHA = re.compile(r"[0-9a-f]{64}\Z")
CONTROL_FILES = (
    "objective.json", "current-state.json", "checkpoints/latest.json",
    "fingerprints.json", "feature-queue.json", "STEERING.md",
    "steering/auto-steering.json", "requirements-refinement.json",
    "objective-impact/ledger.json", "execution/interop.json",
    "input-dependencies.json", "history/continuation-state.json",
    "phase/index.json",
)
CONTROL_GLOBS = (
    "plans/*", "program/*.json", "execution/*/coordinator.json",
    "repairs/*/repair-control.json", "delivery/*/completion.json",
    "phase/*/registration.json", "phase/*/registered.json", "phase/*/current-state.json",
    "phase/*/fingerprints.json", "phase/*/checkpoints/*.json", "phase/*/publications/*.json",
    "phase/*/publication.json", "phase/*/STEERING.md", "phase/*/steering/auto-steering.json",
)


def reject(message, code="HANDOFF_BLOCKED"):
    raise WorkflowError(code, message)


def _immutable(path, value):
    """Atomic no-clobber publication, including recovery after link-before-unlink."""
    data = stable(value)
    stage = path.with_name("." + path.name + "." + hashlib.sha256(data).hexdigest() + ".pending")
    with directory(path.parent, create=True) as parent:
        # A crash after linking leaves exactly these two names for one complete
        # receipt. Verify its identity and bytes before removing only our stage.
        try:
            left = os.stat(stage.name, dir_fd=parent, follow_symlinks=False)
            right = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            left = right = None
        if left is not None and (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino):
            if (not stat.S_ISREG(left.st_mode) or left.st_uid != os.getuid()
                    or left.st_mode & 0o077 or left.st_nlink != 2 or left.st_size != len(data)):
                reject("unsafe interrupted receipt publication")
            fd = os.open(stage.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                content = bytearray()
                while chunk := os.read(fd, min(65536, len(data) + 1 - len(content))):
                    content.extend(chunk)
                    if len(content) > len(data):
                        break
                observed = os.fstat(fd)
                bound = os.stat(stage.name, dir_fd=parent, follow_symlinks=False)
                def signature(item):
                    return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)
                if (bytes(content) != data or signature(observed) != signature(left)
                        or signature(bound) != signature(left)):
                    reject("interrupted receipt differs from the expected operation")
            finally:
                os.close(fd)
            os.unlink(stage.name, dir_fd=parent)
            os.fsync(parent)
        if path.exists() or path.is_symlink():
            if read(path) != value:
                reject("immutable handoff receipt changed")
            return
        if stage.exists() or stage.is_symlink():
            if read(stage) != value:
                reject("interrupted handoff candidate changed")
        else:
            write(stage, value)  # Complete and fsync privately before publishing.
        try:
            os.link(stage.name, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        except FileExistsError:
            if read(path) != value:
                reject("concurrent handoff receipt conflicts")
        os.unlink(stage.name, dir_fd=parent)
        os.fsync(parent)


def _bytes(root, relative):
    scripts = Path(__file__).resolve().parents[2] / "maintain-project-specs/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from project_specs_lib.source_bundle import read_source
    return read_source(root, relative)


def _facts(run_dir):
    paths = {name for name in CONTROL_FILES if (run_dir / name).exists()}
    for pattern in CONTROL_GLOBS:
        paths.update(str(path.relative_to(run_dir)) for path in run_dir.glob(pattern))
    paths.update(str(path.relative_to(run_dir)) for path in (run_dir / "unresolved-queue").rglob("*") if path.is_file())
    latest = read(run_dir / "checkpoints/latest.json")
    checkpoint = latest.get("path", "")
    if not re.fullmatch(r"checkpoints/checkpoint-[0-9]{4,8}\.json", checkpoint):
        reject("a complete owner checkpoint is required")
    paths.add(checkpoint)
    return {name: hashlib.sha256(_bytes(run_dir, name)).hexdigest() for name in sorted(paths)}


def _repair_facts(run_dir, current):
    """Retain resolved history; only the repair owner interprets its records."""
    pointer = current.get("repair")
    if pointer is None:
        return {}
    execution = current.get("current_execution")
    if (not isinstance(pointer, dict) or pointer.get("schema") != "agentic-sdlc/repair-state-pointer-v1"
            or not isinstance(execution, str) or not re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", execution)
            or pointer.get("control") != f"repairs/{execution}/repair-control.json"):
        reject("repair pointer is invalid")
    from workflow_task_acceptance import _repair_owner
    owner = _repair_owner()
    try:
        control = owner._load_control(run_dir, execution)
        event = owner._load_event(run_dir, execution, control["current_event_id"])
        if pointer.get("failure_event") != f"repairs/{execution}/events/{event['event_id']}.json":
            reject("repair event pointer changed")
        from workflow_unresolved_recovery import frozen, require_execution_open
        if frozen(run_dir, execution):
            from workflow_continuation import verify_deferred
            verify_deferred(run_dir, execution)
            paths = {str(path.relative_to(run_dir)) for path in (run_dir / "repairs" / execution).rglob("*.json")}
            return {name: hashlib.sha256(_bytes(run_dir, name)).hexdigest() for name in sorted(paths)}
        require_execution_open(run_dir, execution)
        event = owner._load_event(run_dir, execution, control["current_event_id"])
        classification = owner._load_classification(run_dir, execution, control["current_classification_id"])
        if (pointer.get("failure_event") != f"repairs/{execution}/events/{event['event_id']}.json"
                or classification["event_id"] != event["event_id"]
                or control["status"] != "resolved" or control["suspended_repairs"]
                or control["active_blocker"].get("status") != "resolved"
                or any(item.get("status") != "completed" or item.get("result") is None
                       for item in control["active_blocker"].get("attempts", []))):
            reject("renewal requires fully resolved repair history")
        cursor = control.get("revalidation")
        if cursor is not None:
            if (not isinstance(cursor, dict) or cursor.get("status") != "complete"
                    or not isinstance(cursor.get("required"), list)
                    or cursor.get("cursor") != len(cursor["required"])
                    or len(cursor.get("completed_revalidation_ids", [])) != len(cursor["required"])):
                reject("repair revalidation is unfinished")
            current_receipts = [("revalidations", identity, "revalidation_id",
                                 "agentic-sdlc/revalidation-evidence-v2")
                                for identity in cursor["completed_revalidation_ids"]]
        elif control.get("invalidations"):
            reject("repair has pending invalidations")
        elif classification.get("classification") == "ENVIRONMENT_DEFECT":
            current_receipts = [("environment-recoveries", control.get("environment_recovery_id"),
                                 "recovery_id", "agentic-sdlc/environment-recovery-v2")]
        else:
            current_receipts = []
        paths = {str(path.relative_to(run_dir))
                 for path in (run_dir / "repairs" / execution).rglob("*.json")}
        # Historical receipts retain their bytes. Gate paths may be reused by a
        # later repair, so verify only current authoritative source bindings.
        for folder, identity, key, schema in current_receipts:
            if not isinstance(identity, str) or SHA.fullmatch(identity) is None:
                reject("repair completion receipt identity is invalid")
            name = f"repairs/{execution}/{folder}/{identity}.json"
            record = owner._read_json(run_dir / name)
            if (record.get("schema") != schema or record.get(key) != identity
                    or owner._digest(owner._identity_payload(record, key)) != identity
                    or record.get("execution_id") != execution
                    or record.get("event_id") != event["event_id"]
                    or record.get("classification_id") != classification["classification_id"]):
                reject("repair completion receipt changed")
            owner._verify_revalidation_evidence_source(run_dir, record)
            paths.add(record["evidence_reference"])
        return {name: hashlib.sha256(_bytes(run_dir, name)).hexdigest() for name in sorted(paths)}
    except (owner.RepairControlError, KeyError, TypeError, ValueError) as error:
        reject(f"repair history is invalid: {type(error).__name__}")


def _boundary(run_dir, run):
    """A new coordinator is not recovery for an in-flight execution or repair."""
    objectives._writers_quiescent(run_dir)
    from workflow_resources import require_released
    require_released(run_dir)
    current = read(run_dir / "current-state.json")
    latest = read(run_dir / "checkpoints/latest.json")
    if not re.fullmatch(r"checkpoints/checkpoint-[0-9]{4,8}\.json", str(latest.get("path", ""))):
        reject("a complete owner checkpoint is required")
    checkpoint = read(run_dir / latest["path"])
    if (current.get("status") != "running" or current.get("needs_human")
            or current.get("blocked_reason")
            or current.get("run_id") != run["run_id"]
            or current.get("project_id") != run["project_id"]
            or latest.get("checkpoint_id") != current.get("checkpoint_id")
            or any(checkpoint.get(key) != value for key, value in current.items())):
        reject("renewal requires a reconciled running checkpoint without a human-input gate")
    repair_facts = _repair_facts(run_dir, current)
    from workflow_phase import inventory
    for candidate in inventory(run_dir).values():
        if candidate["status"] != "complete" or candidate["needs_human"] or candidate.get("blocked_reason"):
            reject("renew only after every indexed execution reaches verified completion")
        repair_facts.update(_repair_facts(run_dir, candidate))
    for path in (run_dir / "execution").glob("*/coordinator.json"):
        execution = read(path)
        if execution.get("status") == "deferred":
            from workflow_continuation import verify_deferred
            verify_deferred(run_dir, execution["execution_id"])
            continue
        if execution.get("status") != "done":
            reject("renew only between completed executions; preserve the active coordinator")
        if execution.get("integration_worktree") and Path(execution["integration_worktree"]).exists():
            reject("complete integration cleanup before renewal")
    project = Path(run["project_root"])
    if objectives._git(project, "status", "--porcelain=v1", "--untracked-files=all"):
        reject("renewal requires a clean execution checkout")
    return {
        "project_root": str(project),
        "head": objectives._git(project, "rev-parse", "HEAD"),
        "tree": objectives._git(project, "rev-parse", "HEAD^{tree}"),
        "facts": {**_facts(run_dir), **repair_facts},
    }


def _load(run_dir, run):
    pointer = run.get("session_handoff")
    if (not isinstance(pointer, dict) or set(pointer) != {"id", "sha256"}
            or not isinstance(pointer["id"], str)
            or not re.fullmatch(r"handoff-[0-9a-f]{64}", pointer["id"])):
        reject("the run has no valid session handoff")
    root = run_dir / "session-handoffs" / pointer["id"]
    request = read(root / "request.json")
    if (request.get("schema") != SCHEMA or digest(request) != pointer["sha256"]
            or request.get("run_id") != run_dir.name
            or request.get("host") != agent_name()):
        reject("handoff identity, host or immutable request changed")
    return root, request


def _source(request, session):
    if request["from_session_sha256"] != objectives.session_hash(session):
        reject("only the released predecessor may record its native launch", "OWNERSHIP_INVALID")


def _pending(run):
    return run.get("fence") == FENCE and run.get("coordinator_session_sha256") is None


def _release_lock(run_dir, run):
    write(run_dir.parent / "active.lock", {
        "schema": "workflow/coordinator-ownership-v1", "owner": run["owner"],
        "project_id": run["project_id"], "project_root": run["project_root"],
        "run_id": run_dir.name, "status": run["status"],
        "owner_session_hash": None, "updated_at": objectives.now(),
    })


def prepare(run_dir: Path, session: str, candidate: dict):
    """Release before launch. Explicit user permission is an admission precondition."""
    from workflow_security import contains_sensitive
    if (not isinstance(candidate, dict)
            or set(candidate) != {"authorization_sha256", "reason", "context"}
            or not isinstance(candidate["authorization_sha256"], str)
            or SHA.fullmatch(candidate["authorization_sha256"]) is None
            or not isinstance(candidate["reason"], str)
            or candidate["reason"] not in {"explicit-user-request", "delivery-checkpoint", "context-pressure"}
            or not isinstance(candidate["context"], str)
            or not 1 <= len(candidate["context"].encode()) <= 12288
            or contains_sensitive(candidate["context"])):
        reject("supply the accepted renewal authority and bounded sanitized continuation context")
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "handoff")
        run, objective = objectives.validate_run(run_dir, owner="agentic-sdlc")
        if _pending(run):
            root, request = _load(run_dir, run)
            _source(request, session)
            if any(request[key] != candidate[key] for key in candidate):
                reject("a different renewal is already pending")
            _release_lock(run_dir, run)  # Recover interrupted release publication.
            return {"status": "PREPARED", "handoff": str(root / "request.json")}
        objectives.authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        if run.get("fence") or run.get("status") in objectives.TERMINAL:
            reject("renewal cannot override a fence, pause, cancellation or completion")
        snapshot = _boundary(run_dir, run)
        payload = {"schema": SCHEMA, "host": agent_name(), "run_id": run_dir.name,
                   "project_id": run["project_id"], "from_session_sha256": objectives.session_hash(session),
                   "objective_sha256": objective["revisions"][-1]["sha256"],
                   "logical_project_root": run.get("logical_project_root", run["project_root"]),
                   "prior_status": run["status"], "snapshot": snapshot, **candidate}
        identity = "handoff-" + digest(payload)
        root = run_dir / "session-handoffs" / identity
        path = root / "request.json"
        _immutable(path, payload)
        run.update(session_handoff={"id": identity, "sha256": digest(payload)},
                   coordinator_session_sha256=None, fence=FENCE, status="handoff_pending")
        write(run_dir / "run.json", run)  # Linearization point: the predecessor loses authority.
        _release_lock(run_dir, run)
        return {"status": "PREPARED", "handoff": str(path)}


def arm(run_dir: Path, session: str, adapter: str):
    """Write once before native creation. Replays never authorize another spawn."""
    allowed = {"codex": {"codex-create-thread", "codex-thread-start"},
               "claude": {"claude-new-session"}}
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "handoff")
        run, _ = objectives.validate_run(run_dir, owner="agentic-sdlc")
        root, request = _load(run_dir, run)
        _source(request, session)
        if not _pending(run) or adapter not in allowed[request["host"]]:
            reject("a pending release and supported fresh-session adapter are required")
        path = root / "launch.json"
        already_published = path.exists() or path.is_symlink()
        _immutable(path, {"schema": "workflow/session-handoff-launch-v1", "adapter": adapter,
                          "request_sha256": digest(request)})
        if already_published:
            return {"status": "LAUNCH_UNCERTAIN", "handoff": str(root / "request.json"),
                    "message": "Observe the original native launch; do not launch a second successor."}
        return {"status": "LAUNCH_ONCE", "handoff": str(root / "request.json"),
                "project_root": request["logical_project_root"],
                "message": "Launch fresh with inherited model and current authority; do not resume or fork history."}


def bind(run_dir: Path, session: str, target_session: str):
    """Record the exact identity returned by the native creation observation."""
    if not isinstance(target_session, str) or not target_session.strip() or len(target_session) > 512:
        reject("native successor identity is unavailable")
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "handoff")
        run, _ = objectives.validate_run(run_dir, owner="agentic-sdlc")
        root, request = _load(run_dir, run)
        _source(request, session)
        target = objectives.session_hash(target_session)
        if target == request["from_session_sha256"]:
            reject("renewal requires a distinct native session")
        launch = read(root / "launch.json")
        if launch.get("request_sha256") != digest(request):
            reject("native launch intent does not match this handoff")
        value = {"schema": "workflow/session-handoff-target-v1",
                 "request_sha256": digest(request), "target_session_sha256": target}
        path = root / "target.json"
        if not _pending(run) and not path.exists():
            reject("handoff is no longer pending")
        _immutable(path, value)
        return {"status": "BOUND", "target_session_sha256": target}


def claim(run_dir: Path, run: dict, objective: dict, home: Path, session: str):
    """Called only by explicit continuation under the project transition lock."""
    from workflow_author_operations import guard_mutation
    guard_mutation(run_dir, "handoff")
    root, request = _load(run_dir, run)
    target_path = root / "target.json"
    if not target_path.exists():
        reject("wait for the predecessor to bind the observed native successor", "HANDOFF_NOT_BOUND")
    target = read(target_path)
    identity = objectives.session_hash(session)
    if (target.get("request_sha256") != digest(request)
            or target.get("target_session_sha256") != identity):
        reject("this session is not the bound successor", "OWNERSHIP_INVALID")
    if request["objective_sha256"] != objective["revisions"][-1]["sha256"]:
        reject("accepted objective changed during renewal")
    if _boundary(run_dir, run) != request["snapshot"]:
        reject("checkpoint, source or control evidence changed during renewal")
    completion = {"schema": "workflow/session-handoff-completion-v1",
                  "request_sha256": digest(request), "target_session_sha256": identity,
                  "objective_sha256": request["objective_sha256"],
                  "snapshot_sha256": digest(request["snapshot"])}
    path = root / "completion.json"
    _immutable(path, completion)
    history = {"session_sha256": request["from_session_sha256"],
               "handoff_sha256": digest(completion)}
    if history not in run.setdefault("coordinator_history", []):
        run["coordinator_history"].append(history)
    run.update(coordinator_session_sha256=identity, fence=None, status=request["prior_status"])
    write(run_dir / "run.json", run)
    objectives._bind(home, run["owner"], session, run_dir, run, objective)
    objectives._acquire_intake_lease(run_dir, run)
    return objectives.result(run_dir, run, objective, "CONTINUE")


def status(run_dir: Path):
    run, _ = objectives.validate_run(run_dir, owner="agentic-sdlc")
    root, request = _load(run_dir, run)
    result = {"status": "PREPARED", "handoff": str(root / "request.json"),
              "predecessor_released": _pending(run), "objective_sha256": request["objective_sha256"]}
    for name, state in (("launch.json", "LAUNCH_UNCERTAIN"), ("target.json", "BOUND"),
                        ("completion.json", "CLAIM_PENDING")):
        if (root / name).exists():
            value = read(root / name)
            if value.get("request_sha256") != digest(request):
                reject("handoff receipt does not match its request")
            result["status"] = state
            if "target_session_sha256" in value:
                result["target_session_sha256"] = value["target_session_sha256"]
    if result["status"] == "CLAIM_PENDING":
        ownership = read(run_dir.parent / "active.lock")
        target = result["target_session_sha256"]
        if (run.get("fence") is None and run.get("coordinator_session_sha256") == target
                and ownership.get("run_id") == run_dir.name
                and ownership.get("owner_session_hash") == target):
            result["status"] = "CLAIMED"
    return result
