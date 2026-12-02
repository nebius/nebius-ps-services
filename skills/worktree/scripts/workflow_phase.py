"""Execution-scoped SDLC phase journals; never select a slice by global pointer."""
from __future__ import annotations

from pathlib import Path
import re
import sys

if __name__ == "__main__":
    from workflow_runtime import dispatch
    dispatch(__file__)

from workflow_security import contains_sensitive
from workflow_state import WorkflowError, digest, lock, read, stable, write

SCHEMA = "workflow/phase-index-v1"
STATE_SCHEMA = "workflow/execution-phase-v1"
ID = re.compile(r"(?:FEAT|SLICE)-[0-9]{3,}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
CHECKPOINT = re.compile(r"checkpoint-[0-9]{4,8}\Z")
LIMIT = 4096


def reject(message):
    raise WorkflowError("PHASE_STATE_INVALID", message)


def root(run_dir: Path, execution_id: str | None = None) -> Path:
    if execution_id is None:
        return run_dir
    if not isinstance(execution_id, str) or ID.fullmatch(execution_id) is None:
        reject("an explicit execution identity is required")
    return run_dir / "phase" / execution_id


def _bounded(value):
    raw = stable(value)
    if len(raw) > 4 * 1024 * 1024 or contains_sensitive(raw.decode()):
        reject("phase record is oversized or contains sensitive content")


def _immutable(path, value):
    _bounded(value)
    if path.exists():
        if read(path) != value:
            reject("immutable phase history changed")
    else:
        write(path, value, exclusive=True)


def index(run_dir, *, read_record=None):
    read_record = read if read_record is None else read_record
    value = read_record(run_dir / "phase/index.json")
    if (set(value) != {"schema", "run_id", "executions"} or value["schema"] != SCHEMA
            or value["run_id"] != run_dir.name or not isinstance(value["executions"], dict)
            or len(value["executions"]) > LIMIT):
        reject("execution phase index is invalid")
    for execution, row in value["executions"].items():
        root(run_dir, execution)
        if not isinstance(row, dict) or set(row) != {"sha256", "registration"}:
            reject("execution phase index row is invalid")
        fingerprint, registration = row["sha256"], row["registration"]
        if (not isinstance(fingerprint, str) or SHA.fullmatch(fingerprint) is None
                or not isinstance(registration, dict) or digest(registration) != fingerprint
                or set(registration) != {"schema", "run_id", "execution_id", "objective_sha256", "initial"}
                or registration["schema"] != "workflow/phase-registration-v1"
                or registration["execution_id"] != execution or registration["run_id"] != run_dir.name):
            reject("execution phase registration changed")
    return value


def _pristine(run_dir):
    if (run_dir / "phase-upgrade-intent.json").exists():
        reject("finish the exact pending phase upgrade before registering executions")
    selected = run_dir / "phase"
    if selected.exists() and any(selected.iterdir()):
        reject("execution index is missing but phase history remains")


def _validate_state(run_dir, execution, value, *, read_record=None):
    read_record = read if read_record is None else read_record
    run = read_record(run_dir / "run.json")
    if (value.get("schema") != STATE_SCHEMA or value.get("state_version") != 3
            or value.get("run_id") != run_dir.name or value.get("project_id") != run["project_id"]
            or value.get("current_execution") != execution
            or not isinstance(value.get("checkpoint_id"), str)
            or CHECKPOINT.fullmatch(value["checkpoint_id"]) is None
            or type(value.get("iteration")) is not int or value["iteration"] < 0
            or not isinstance(value.get("current_phase"), str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,68}", value["current_phase"])
            or value.get("status") not in {"running", "blocked", "paused", "complete"}
            or type(value.get("needs_human")) is not bool):
        reject("phase state belongs to a foreign execution or has invalid fields")
    _bounded(value)


def current(run_dir, execution_id=None):
    """Global intake is distinct; an execution never falls back to global state."""
    if execution_id is None:
        return read(run_dir / "current-state.json")
    selected = root(run_dir, execution_id)
    rows = index(run_dir)["executions"]
    if execution_id not in rows:
        reject("execution has no registered phase state")
    registration = rows[execution_id]
    upgrade = registration["registration"]["initial"].get("phase_upgrade_sha256")
    if upgrade is not None:
        from workflow_phase_upgrade import verify
        verify(run_dir, execution_id, upgrade)
    if (read(selected / "registration.json") != registration["registration"]
            or read(selected / "registered.json") != {"sha256": registration["sha256"]}):
        reject("phase registration is incomplete or changed")
    value = read(selected / "current-state.json")
    _validate_state(run_dir, execution_id, value)
    pointer = read(selected / "checkpoints/latest.json")
    relative = f"phase/{execution_id}/checkpoints/{value['checkpoint_id']}.json"
    if (set(pointer) != {"checkpoint_id", "path", "sha256"}
            or pointer["checkpoint_id"] != value["checkpoint_id"] or pointer["path"] != relative):
        reject("execution checkpoint pointer is foreign")
    checkpoint = read(run_dir / relative)
    if (digest(checkpoint) != pointer["sha256"] or checkpoint.get("state") != value
            or checkpoint.get("fingerprints") != read(selected / "fingerprints.json")):
        reject("execution checkpoint publication is incomplete or changed")
    # One current intent binds immutable history without rescanning all earlier
    # checkpoints on every heartbeat or phase read.
    journal = selected / "publication.json"
    if journal.exists():
        recorded = read(journal)
        identity = recorded.get("sha256")
        if set(recorded) != {"sha256"} or not isinstance(identity, str) or SHA.fullmatch(identity) is None:
            reject("phase publication pointer is invalid")
        record = read(selected / "publications" / (identity + ".json"))
        if (set(record) != {"before", "checkpoint"} or digest(record) != identity
                or record["checkpoint"] != checkpoint):
            reject("complete the pending execution checkpoint publication")
    elif (value != registration["registration"]["initial"]
          or any((selected / "publications").glob("*.json"))):
        reject("progressed phase state has lost its publication history")
    return value


def _project(selected, checkpoint):
    value = checkpoint["state"]
    path = selected / "checkpoints" / (value["checkpoint_id"] + ".json")
    _immutable(path, checkpoint)
    write(selected / "fingerprints.json", checkpoint["fingerprints"])
    write(selected / "current-state.json", value)
    write(selected / "checkpoints/latest.json", {
        "checkpoint_id": value["checkpoint_id"],
        "path": f"phase/{value['current_execution']}/checkpoints/{path.name}",
        "sha256": digest(checkpoint),
    })


def register(run_dir, execution_id, *, objective_sha256, session):
    """Register a future slice; this does not prepare a basis or authorize work."""
    from workflow_objectives import authorize_coordinator
    selected = root(run_dir, execution_id)
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "plan", execution_id)
        run, objective = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        if ((run_dir / "phase-upgrade-intent.json").exists()
                and not (run_dir / "phase/upgrade-complete.json").exists()):
            reject("finish the pending phase upgrade before registering executions")
        if objective["revisions"][-1]["sha256"] != objective_sha256:
            reject("phase registration requires the current accepted objective")
        path = run_dir / "phase/index.json"
        if not path.exists():
            _pristine(run_dir)
        value = index(run_dir) if path.exists() else {"schema": SCHEMA, "run_id": run_dir.name, "executions": {}}
        if execution_id in value["executions"]:
            row = value["executions"][execution_id]
            if not (selected / "registered.json").exists():
                if (row["registration"]["objective_sha256"] != objective_sha256
                        or (selected / "publication.json").exists()
                        or any((selected / "publications").glob("*.json"))):
                    reject("partial registration has foreign or progressed history")
                _immutable(selected / "registration.json", row["registration"])
                _project(selected, {"state": row["registration"]["initial"], "fingerprints": {}})
                _immutable(selected / "registered.json", {"sha256": row["sha256"]})
            return current(run_dir, execution_id)
        if len(value["executions"]) >= LIMIT:
            reject("execution index exceeds its bound")
        if ((run_dir / "execution" / execution_id).exists()
                or (run_dir / "delivery" / execution_id).exists()
                or (run_dir / "resource-reservations").exists()
                and any((run_dir / "resource-reservations").glob(execution_id + "-*.json"))):
            reject("historical or reserved execution cannot be registered as future work")
        # Historical state is retained. Converting a still-active old execution
        # is not an implicit upgrade and cannot manufacture a new phase owner.
        for coordinator_path in (run_dir / "execution").glob("*/coordinator.json"):
            prior = read(coordinator_path)
            if coordinator_path.parent.name not in value["executions"] and prior.get("status") not in {"done", "deferred"}:
                reject("unregistered prior execution must reach its guarded upgrade boundary")
        if execution_id.startswith("SLICE-"):
            from workflow_program import claim_slice
            claim_slice(run_dir, Path(run["project_root"]), execution_id)
        initial = {
            "schema": STATE_SCHEMA, "state_version": 3, "run_id": run_dir.name,
            "project_id": run["project_id"], "current_execution": execution_id,
            "checkpoint_id": "checkpoint-0001", "iteration": 0,
            "current_phase": "sdlc-auto-steering", "status": "running",
            "needs_human": False, "blocked_reason": None, "repair": None,
            "next_recommended_skill": "sdlc-auto-steering", "last_successful_phase": None,
        }
        registration = {"schema": "workflow/phase-registration-v1", "run_id": run_dir.name,
                        "execution_id": execution_id, "objective_sha256": objective_sha256,
                        "initial": initial}
        value["executions"][execution_id] = {"sha256": digest(registration), "registration": registration}
        _bounded(value)
        # The complete immutable registration payload is selected atomically
        # first, so a crash can finish exactly this registration without guessing
        # missing siblings or rebuilding a deleted index.
        write(path, value)
        _immutable(selected / "registration.json", registration)
        _project(selected, {"state": initial, "fingerprints": {}})
        _immutable(selected / "registered.json", {"sha256": digest(registration)})
        return current(run_dir, execution_id)


def publish(run_dir, execution_id, payload, fingerprints, *, expected_sha256, session):
    """CAS a local checkpoint; never mutate a sibling or the global phase."""
    from workflow_objectives import authorize_coordinator
    selected = root(run_dir, execution_id)
    with lock(run_dir.parent), lock(selected):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "plan", execution_id)
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        if execution_id not in index(run_dir)["executions"]:
            reject("phase publication requires a registered execution")
        if not isinstance(fingerprints, dict) or not isinstance(payload, dict):
            reject("phase publication requires bounded records")
        _validate_state(run_dir, execution_id, payload)
        _require_prerequisite_phase(run_dir, execution_id, payload)
        checkpoint = {"state": payload, "fingerprints": fingerprints}
        intent = {"before": expected_sha256, "checkpoint": checkpoint}
        _bounded(intent)
        path = selected / "publications" / (digest(intent) + ".json")
        raw = read(selected / "current-state.json")
        latest = selected / "publication.json"
        resuming = latest.exists() and read(latest) == {"sha256": digest(intent)}
        if resuming:
            if (path.exists() and read(path) != intent) or digest(raw) not in {expected_sha256, digest(payload)}:
                reject("phase replay would replace a later checkpoint")
        else:
            if path.exists():
                reject("phase replay does not own the current publication")
            old = current(run_dir, execution_id)
            if (digest(old) != expected_sha256
                    or int(payload["checkpoint_id"].removeprefix("checkpoint-"))
                    != int(old["checkpoint_id"].removeprefix("checkpoint-")) + 1
                    or payload["iteration"] < old["iteration"]):
                reject("phase publication predecessor changed")
            if payload["status"] == "complete":
                from workflow_delivery import verify_completion
                verify_completion(run_dir, read(run_dir / "delivery" / execution_id / "completion.json"))
        write(selected / "publication.json", {"sha256": digest(intent)})
        _immutable(path, intent)
        _project(selected, checkpoint)
        return current(run_dir, execution_id)


def _require_prerequisite_phase(run_dir, execution_id, payload):
    """A generic checkpoint cannot grant pending-revalidation work authority."""
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import repair_control
    from repair_prerequisite_work import require_phase
    try:
        require_phase(run_dir, execution_id, payload)
    except repair_control.RepairControlError as error:
        raise WorkflowError(error.code, str(error)) from error


def inventory(run_dir):
    """Read every indexed candidate without selecting one as the run phase."""
    if not (run_dir / "phase/index.json").exists():
        _pristine(run_dir)
        return {}
    return {execution: current(run_dir, execution) for execution in index(run_dir)["executions"]}


def checkout_execution(run_dir, project):
    """Select a registered candidate by exact checkout, never by activity order."""
    matches = []
    for path in (run_dir / "execution").glob("*/coordinator.json"):
        value = read(path)
        if Path(value["integration_worktree"]) / value["project_scope"] == project:
            matches.append(path.parent.name)
    if len(matches) > 1:
        reject("checkout belongs to multiple executions")
    return matches[0] if matches else None


def main():
    """Read-only hook adapter. Mutation remains in workflow_transition."""
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-dir", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--execution")
    selection.add_argument("--inventory", action="store_true")
    parser.add_argument("--prerequisite", action="store_true")
    args = parser.parse_args()
    try:
        if args.prerequisite:
            scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
            sys.path.insert(0, str(scripts))
            from repair_prerequisite_work import observe
            from workflow_dispatch_status import Snapshot
            snapshot = Snapshot()
            result = observe(args.run_dir, args.execution, read_record=snapshot.get)
            snapshot.verify()
        else:
            result = inventory(args.run_dir) if args.inventory else current(args.run_dir, args.execution)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (WorkflowError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"error": "PHASE_STATE_INVALID"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
