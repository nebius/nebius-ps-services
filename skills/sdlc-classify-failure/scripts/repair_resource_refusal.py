"""Frozen evidence for a pure resource-review refusal, never caller execution."""
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re

SCHEMA = "agentic-sdlc/resource-review-refusal-observation-v1"
OPERATION = "resource-scopes-verify"
MESSAGE = "resource review identity or scoped task coverage changed"
RESULT = {"code": "RESOURCE_SCOPE_INVALID", "status": "error", "message": MESSAGE}
SHA = re.compile(r"[0-9a-f]{64}\Z")


def _require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def _path(owner, run, name, root):
    _require(owner, isinstance(name, str) and 0 < len(name) <= 4096 and "\\" not in name,
             "resource refusal path is invalid")
    pure = PurePosixPath(name)
    _require(owner, bool(pure.parts) and not pure.is_absolute() and ".." not in pure.parts and str(pure) == name
             and pure.parts[0] == root, "resource refusal escaped its evidence owner")
    return run / name


def observe(owner, run, execution, name, value):
    """Observe an exact bounded closure and reproduce only its canonical verifier."""
    import workflow_execution as engine
    import workflow_resource_scopes as scopes
    from workflow_state import digest
    _require(owner, isinstance(value, dict) and set(value) == {
        "schema", "boundary", "wrapper", "plan_path", "previous_plan_path", "result", "files"}
        and value["schema"] == SCHEMA and value["boundary"] == "workflow_resource_scopes.verify"
        and value["result"] == RESULT, "resource refusal boundary or result changed")
    files = value["files"]
    _require(owner, isinstance(files, dict) and 1 <= len(files) <= 128
             and all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in files.values()),
             "resource refusal inventory is missing or unbounded")
    observed, identities, total = {}, {}, 0

    def identity(path):
        value = path.lstat()
        return (value.st_dev, value.st_ino, value.st_uid, value.st_mode, value.st_nlink,
                value.st_size, value.st_mtime_ns, value.st_ctime_ns)

    def raw(relative, root):
        nonlocal total
        if relative in observed:
            return observed[relative]
        _require(owner, relative in files, "resource refusal inventory omits a required input")
        path = _path(owner, run, relative, root)
        before = identity(path)
        data = scopes._raw(path, private=root == "evidence" or path.suffix == ".json")
        total += len(data)
        _require(owner, total <= 8 * 1024 * 1024
                 and hashlib.sha256(data).hexdigest() == files[relative] and identity(path) == before,
                 "resource refusal input changed or exceeded its bound")
        observed[relative] = data
        identities[relative] = before
        return data

    def record(relative, root):
        result = json.loads(raw(relative, root))
        _require(owner, isinstance(result, dict), "resource refusal JSON must be an object")
        owner._reject_sensitive(result)
        return result

    wrapper_ref = value["wrapper"]
    _require(owner, isinstance(wrapper_ref, dict) and set(wrapper_ref) == {"path", "sha256"}
             and files.get(wrapper_ref.get("path")) == wrapper_ref.get("sha256"),
             "resource refusal wrapper identity changed")
    wrapper = record(wrapper_ref["path"], "evidence")
    _require(owner, set(wrapper) == {"argv", "started_at", "ended_at", "elapsed_seconds",
                                   "exit_code", "stdout", "stderr"}
             and type(wrapper["exit_code"]) is int and wrapper["exit_code"] == 1
             and wrapper["stdout"] == "" and isinstance(wrapper["stderr"], str)
             and isinstance(wrapper["argv"], list) and 1 <= len(wrapper["argv"]) <= 64
             and all(isinstance(item, str) and 0 < len(item) <= 65536 for item in wrapper["argv"])
             and isinstance(wrapper["started_at"], str) and isinstance(wrapper["ended_at"], str)
             and type(wrapper["elapsed_seconds"]) in {int, float}
             and math.isfinite(wrapper["elapsed_seconds"]) and wrapper["elapsed_seconds"] >= 0,
             "resource refusal wrapper is not a complete failed observation")
    # Arguments are inert provenance. In particular, no retained -c text is
    # parsed, evaluated, imported, or used to select a validator.
    module = re.escape(str(Path(scopes.__file__).resolve()))
    _require(owner, wrapper["stderr"].startswith("Traceback (most recent call last):\n")
             and re.search(r'  File "' + module + r'", line [0-9]+, in verify\n', wrapper["stderr"])
             and re.search(r'  File "' + module + r'", line [0-9]+, in _verify\n', wrapper["stderr"])
             and wrapper["stderr"].endswith("workflow_execution.ExecutionError: " + MESSAGE + "\n"),
             "resource refusal lacks the original canonical terminal boundary")
    plan = _path(owner, run, value["plan_path"], "plans")
    previous = _path(owner, run, value["previous_plan_path"], "plans")
    _require(owner, plan != previous, "resource refusal predecessor equals the rejected plan")
    reviews = []
    parsed = {}
    for path in (previous, plan):
        relative = str(path.relative_to(run))
        data = raw(relative, "plans")
        _require(owner, re.search(rf"(?m)^# {re.escape(execution)} Plan v[0-9]+\s*$", data.decode()),
                 "resource refusal plan belongs to another execution")
        parsed[path] = engine.parse_locked_plan(data.decode())
        _require(owner, raw(relative + ".lock", "plans").decode().strip() == hashlib.sha256(data).hexdigest(),
                 "resource refusal plan lock changed")
        record(relative + ".acceptance.json", "plans")
        record(relative + ".validation.json", "plans")
        review_name = str(scopes.review_path(path).relative_to(run))
        if any(domain.startswith("resource:") for task in parsed[path] for domain in task.conflict_domains):
            reviews.append(record(review_name, "plans"))
        else:
            _require(owner, not scopes.review_path(path).exists(), "resource-free predecessor has stray review")
    for review in reviews:
        tasks = review.get("tasks")
        _require(owner, isinstance(tasks, dict) and 1 <= len(tasks) <= 256,
                 "resource refusal scoped task inventory is malformed")
        for task in tasks.values():
            refs = task.get("evidence") if isinstance(task, dict) else None
            _require(owner, isinstance(refs, list) and 1 <= len(refs) <= 8,
                     "resource refusal isolation inventory is malformed")
            for ref in refs:
                _require(owner, isinstance(ref, dict) and set(ref) == {"path", "sha256"}
                         and isinstance(ref["sha256"], str) and SHA.fullmatch(ref["sha256"]),
                         "resource refusal isolation reference is malformed")
                evidence = record(ref["path"], "evidence")
                sources = evidence.get("source_files")
                _require(owner, isinstance(sources, dict) and 1 <= len(sources) <= 256,
                         "resource refusal source inventory is missing")
                for source_name, source in sources.items():
                    pure = PurePosixPath(source_name)
                    _require(owner, source_name and not pure.is_absolute() and ".." not in pure.parts
                             and ".git" not in pure.parts and "\\" not in source_name
                             and str(pure) == source_name and isinstance(source, dict)
                             and set(source) == {"path", "sha256"}
                             and isinstance(source["sha256"], str) and SHA.fullmatch(source["sha256"]),
                             "resource refusal source reference is malformed")
                    _require(owner, hashlib.sha256(raw(source["path"], "evidence")).hexdigest() == source["sha256"],
                             "resource refusal retained source changed")
    _require(owner, set(files) == set(observed), "resource refusal inventory contains unrelated inputs")
    try:
        scopes.verify(run, execution, plan, parsed[plan], previous_plan=previous)
    except engine.ExecutionError as error:
        _require(owner, error.code == RESULT["code"] and str(error) == MESSAGE,
                 "resource refusal no longer reproduces its original validator result")
    else:
        _require(owner, False, "resource refusal now passes its original validator")
    # The canonical owner reopened the inputs. Bind its observation to the same
    # closure, including same-byte file replacement, before any intake write.
    for relative, data in observed.items():
        path = run / relative
        _require(owner, identity(path) == identities[relative]
                 and scopes._raw(path, private=relative.startswith("evidence/") or path.suffix == ".json") == data
                 and identity(path) == identities[relative], "resource refusal input changed during canonical verification")
    return {"reference": name, "sha256": digest(value), "plan_path": value["plan_path"], "value": value}


def bind_context(owner, run, validation, context):
    import workflow_execution as engine
    from workflow_state import read
    value = validation["value"]
    identity = context["fingerprints"]["basis"].removeprefix("sha256:")
    basis = read(run / "bases" / context["execution_id"] / (identity + ".json"))
    _require(owner, engine.canonical_digest(basis) == identity
             and Path(basis["plan_path"]) == run / value["previous_plan_path"]
             and context["fingerprints"]["plan"] == "sha256:" + value["files"][value["previous_plan_path"]],
             "resource refusal predecessor is not the sealed selected plan")
