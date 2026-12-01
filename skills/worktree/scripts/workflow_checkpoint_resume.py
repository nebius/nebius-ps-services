"""Journal the global paused-to-running projection for authorized SDLC resume."""
from datetime import datetime, timezone
import re

from workflow_state import WorkflowError, atomic_bytes, digest, read, write


def require(ok, message):
    if not ok:
        raise WorkflowError("CONTINUATION_BLOCKED", message)


def immutable(path, value):
    if path.exists():
        require(read(path) == value, "resume history changed")
    else:
        write(path, value, exclusive=True)


def validate(run, record, intent):
    require(set(intent) == {"schema", "run_id", "before", "pointer", "checkpoint", "after",
                            "hq_generation", "coordinator_generation"}
            and intent["schema"] == "workflow/checkpoint-resume-v1" and intent["run_id"] == run.name,
            "invalid checkpoint resume journal")
    before, after = intent["before"], intent["after"]
    identity = before.get("checkpoint_id", "")
    require(before.get("state_version") == 2 and before.get("run_id") == run.name
            and before.get("project_id") == record["project_id"] and before.get("status") == "paused"
            and before.get("needs_human") is False
            and isinstance(identity, str) and re.fullmatch(r"checkpoint-[0-9]{4,8}", identity),
            "resume requires an exact paused global checkpoint without another human gate")
    number = int(identity.removeprefix("checkpoint-")) + 1
    require(number <= 99999999 and isinstance(after.get("updated_at"), str)
            and after == {**before, "checkpoint_id": f"checkpoint-{number:04}", "status": "running",
                          "blocked_reason": None, "updated_at": after["updated_at"]},
            "resume journal changes more than lifecycle projection")
    pointer, checkpoint = intent["pointer"], intent["checkpoint"]
    require(pointer.get("checkpoint_id") == identity and pointer.get("path") == f"checkpoints/{identity}.json"
            and all(checkpoint.get(key) == value for key, value in before.items())
            and ("sha256" not in pointer or pointer["sha256"] == digest(checkpoint)),
            "paused checkpoint and current state disagree")
    require(read(run / pointer["path"]) == checkpoint, "original paused checkpoint changed")
    return digest(before)


def projections(intent):
    after = intent["after"]
    checkpoint = {**intent["checkpoint"], **after}
    if "created_at" in checkpoint:
        checkpoint["created_at"] = after["updated_at"]
    pointer = {**intent["pointer"], "checkpoint_id": after["checkpoint_id"],
               "path": f"checkpoints/{after['checkpoint_id']}.json", "sha256": digest(checkpoint)}
    if "created_at" in pointer:
        pointer["created_at"] = after["updated_at"]
    return checkpoint, pointer


def preflight(run, intent):
    checkpoint, pointer = projections(intent)
    require(read(run / "current-state.json") in (intent["before"], intent["after"])
            and read(run / "checkpoints/latest.json") in (intent["pointer"], pointer),
            "resume cannot replace a later or inconsistent checkpoint")
    target = run / pointer["path"]
    if target.exists():
        require(read(target) == checkpoint, "next checkpoint already belongs to another publication")
    return intent


def prepare(run, record, continuation):
    """Read-only preflight under the caller's project lock and role checks."""
    pending = run / "continuation/resume.json"
    if pending.exists():
        pointer = read(pending)
        key = pointer.get("before_sha256", "")
        require(set(pointer) == {"before_sha256", "intent_sha256"}
                and isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key), "invalid resume pointer")
        intent = read(run / "continuation/resumes" / (key + ".json"))
        require(digest(intent) == pointer["intent_sha256"] and validate(run, record, intent) == key,
                "resume intent identity changed")
        completed = run / "continuation/resumed" / (key + ".json")
        if not completed.exists():
            require(continuation.get("resume_checkpoint") in {key, digest(intent["after"])},
                    "a later checkpoint supersedes pending resume")
            return preflight(run, intent)
        require(read(completed) == pointer, "resume completion changed")
    current = run / "current-state.json"
    if not current.exists():
        return None
    before = read(current)
    if before.get("status") != "paused":
        return None
    key = digest(before)
    require(key == continuation.get("resume_checkpoint"), "a later pause supersedes continuation")
    journal = run / "continuation/resumes" / (key + ".json")
    if journal.exists():
        intent = read(journal)
    else:
        identity = before.get("checkpoint_id", "")
        require(isinstance(identity, str) and re.fullmatch(r"checkpoint-[0-9]{4,8}", identity),
                "invalid paused checkpoint identity")
        pointer = read(run / "checkpoints/latest.json")
        intent = {"schema": "workflow/checkpoint-resume-v1", "run_id": run.name,
                  "before": before, "pointer": pointer,
                  "checkpoint": read(run / "checkpoints" / (identity + ".json")),
                  "after": {**before, "checkpoint_id": f"checkpoint-{int(identity[11:]) + 1:04}",
                            "status": "running", "blocked_reason": None,
                            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                  "hq_generation": continuation["hq_generation"],
                  "coordinator_generation": continuation["coordinator_generation"]}
    require(validate(run, record, intent) == key, "resume predecessor changed")
    require(not (run / "continuation/resumed" / (key + ".json")).exists(),
            "completed resume cannot restore an earlier paused checkpoint")
    return preflight(run, intent)


def publish(run, record, intent):
    """Finish one exact publication after successful ordinary continuation."""
    if intent is None:
        return
    key = validate(run, record, intent)
    checkpoint, latest = projections(intent)
    preflight(run, intent)
    pointer = {"before_sha256": key, "intent_sha256": digest(intent)}
    immutable(run / "continuation/resumes" / (key + ".json"), intent)
    write(run / "continuation/resume.json", pointer)
    immutable(run / latest["path"], checkpoint)
    write(run / "checkpoints/latest.json", latest)
    write(run / "current-state.json", intent["after"])
    history = run / "history" / ("iteration-" + intent["after"]["checkpoint_id"][11:] + ".md")
    data = ("# Authorized continuation\n\n"
            f"Checkpoint: {intent['after']['checkpoint_id']}\n\n"
            f"Resume journal SHA-256: {digest(intent)}\n").encode()
    if history.exists():
        from workflow_runtime import contents
        require(contents(history) == data, "resume history entry changed")
    else:
        atomic_bytes(history, data, exclusive=True)
    immutable(run / "continuation/resumed" / (key + ".json"), pointer)
