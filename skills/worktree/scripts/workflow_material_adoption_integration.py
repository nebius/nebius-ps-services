"""Typed material adoption: original provenance and fresh owner CAS stay distinct.

Only this source-owned driver selects stages. No command callback, stopped flag,
legacy author ABI or accepted-result carry is exposed to coordinator JSON.
"""

if __name__ == "__main__":
    from workflow_runtime import dispatch
    dispatch(__file__)
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from workflow_material_adoption import PARTICIPANTS, SCHEMA, STAGES, require, pristine_records
from workflow_state import digest, read, write

SHA = re.compile(r"[0-9a-f]{64}\Z")
LIMIT = 4096
MAX_INVENTORY_ENTRIES = 20000


def _file(run, reference):
    from workflow_material_adoption_git import relative, _read_regular
    require(type(reference) is dict and set(reference) == {"reference", "sha256"}
            and SHA.fullmatch(str(reference["sha256"])), "invalid immutable material artifact reference")
    name = relative(reference["reference"])
    require(name.startswith(("context/", "evidence/")), "material artifact must be owner-private")
    raw, _ = _read_regular(run / name, root=run, limit=4 * 1024 * 1024)
    require(hashlib.sha256(raw).hexdigest() == reference["sha256"], "material artifact bytes changed")
    return raw


def _json_file(run, reference):
    raw = _file(run, reference)
    from workflow_author_native import _json
    value = _json(raw)
    require(type(value) is dict, "material artifact must be a JSON object")
    return value


def _native_rows(review):
    from workflow_author_native import _record_rows
    requested = review["records"]
    require(type(requested) is list and 1 <= len(requested) <= 256,
            "historical native inventory is empty or excessive")
    require(all(type(row) is dict and set(row) == {"line", "sha256", "type", "call_id"}
                and type(row["line"]) is int and row["line"] > 1
                and SHA.fullmatch(str(row["sha256"])) for row in requested), "invalid historical record identity")
    require([row["line"] for row in requested] == sorted({row["line"] for row in requested}),
            "historical record inventory is duplicated or unordered")
    actual = _record_rows({"archive": review["archive"], "call_id": requested[0]["call_id"]},
                          review["native_session"], {row["line"] for row in requested})
    rows = {}
    for row in requested:
        require(row["line"] in actual, "historical native record is missing")
        sha, payload = actual[row["line"]]
        require(sha == row["sha256"] and payload.get("type") == row["type"]
                and payload.get("call_id") == row["call_id"], "historical original native evidence changed")
        rows[row["line"]] = payload
    return rows


def _terminal_chain(rows, chain, used, *, exit_code):
    """Authenticate reviewed nested output selection without executing old JS.

    The separately bound coordinator review owns the mapping from an opaque old
    wrapper to its nested command and polls. Host records own the actual selected
    session/terminal facts. Neither an outer marker nor a sibling exit is used.
    """
    require(type(chain) is list and 1 <= len(chain) <= 128, "historical exec chain is absent or excessive")
    current_session = None
    last_line = 0
    observations = []
    for index, item in enumerate(chain):
        require(type(item) is dict and set(item) == {"call", "output", "output_index", "input_sha256", "chunk_id", "poll_session_id"}
                and all(type(item[key]) is int for key in ("call", "output", "output_index"))
                and item["call"] > last_line and item["output"] > item["call"] and item["output_index"] > 0,
                "historical nested invocation mapping is invalid")
        require(item["call"] in rows and item["output"] in rows, "historical chain omits original records")
        call, output = rows[item["call"]], rows[item["output"]]
        require(call.get("type") == "custom_tool_call" and call.get("name") == "exec"
                and type(call.get("input")) is str
                and hashlib.sha256(call["input"].encode()).hexdigest() == item["input_sha256"]
                and output.get("type") == "custom_tool_call_output"
                and output.get("call_id") == call.get("call_id"), "historical call/result pairing differs")
        blocks = output.get("output")
        require(type(blocks) is list and len(blocks) > item["output_index"]
                and type(blocks[0]) is dict and blocks[0].get("type") == "input_text"
                and re.fullmatch(r"Script completed\nWall time [0-9.]+ seconds\nOutput:\n", blocks[0].get("text", "")),
                "historical outer wrapper is incomplete")
        selected = blocks[item["output_index"]]
        require(type(selected) is dict and set(selected) == {"type", "text"}
                and selected["type"] == "input_text" and type(selected["text"]) is str,
                "historical nested output is missing")
        from workflow_author_native import _json
        result = _json(selected["text"])
        allowed = {"chunk_id", "wall_time_seconds", "exit_code", "original_token_count", "output", "session_id"}
        require(type(result) is dict and set(result) <= allowed
                and {"chunk_id", "wall_time_seconds", "output"} <= set(result)
                and result["chunk_id"] == item["chunk_id"] and type(result["output"]) is str,
                "historical selected exec envelope is invalid")
        require(item["poll_session_id"] == current_session, "historical poll selects another original exec session")
        if index + 1 == len(chain):
            require(type(result.get("exit_code")) is int and result["exit_code"] == exit_code
                    and "session_id" not in result, "historical original exec is not terminal as reviewed")
        else:
            require("exit_code" not in result and type(result.get("session_id")) is int
                    and result["session_id"] > 0
                    and current_session in (None, result["session_id"]), "historical original exec session changed")
            current_session = result["session_id"]
        used.update((item["call"], item["output"]))
        last_line = item["output"]
        observations.append({"call": item["call"], "output": item["output"],
                             "output_index": item["output_index"], "result_sha256": digest(result)})
    return observations


def _review(value, payload):
    from workflow_security import contains_sensitive
    require(type(value) is dict and set(value) == {"subject_sha256", "rationale", "limits"}
            and value["subject_sha256"] == digest(payload)
            and type(value["rationale"]) is str and 40 <= len(value["rationale"]) <= 8192
            and value["limits"] == ["no-retrospective-birth-identity", "no-product-acceptance", "no-new-repair-authority", "no-host-wide-process-absence"]
            and not contains_sensitive(value["rationale"]), "historical semantic review is incomplete or changed")


def verify_prior_writers(run, execution, reference, current_files):
    """Adoption-only reviewed history, not the typed native author ABI."""
    value = _json_file(run, reference)
    fields = {"schema", "run_id", "execution_id", "native_session", "archive", "records", "batches",
              "successors", "scope_observers", "runtime_cleanup", "current_files_sha256", "review"}
    require(set(value) == fields and value["schema"] == "workflow/material-prior-writer-review-v1"
            and value["run_id"] == run.name and value["execution_id"] == execution,
            "historical material review is foreign")
    _review(value["review"], {key: item for key, item in value.items() if key != "review"})
    rows, used = _native_rows(value), set()
    require(type(value["batches"]) is list and 1 <= len(value["batches"]) <= 64
            and type(value["scope_observers"]) is list and len(value["scope_observers"]) <= 64
            and type(value["successors"]) is list and len(value["successors"]) <= 64,
            "historical writer membership is invalid")
    files, observers = {}, {}
    for observer in value["scope_observers"]:
        require(type(observer) is dict and set(observer) == {"id", "chain", "sources", "basis", "bounded_semantics"}
                and type(observer["id"]) is str and observer["id"] not in observers
                and type(observer["sources"]) is list and 1 <= len(observer["sources"]) <= 128
                and type(observer["bounded_semantics"]) is str and 40 <= len(observer["bounded_semantics"]) <= 8192,
                "historical scope observer closure is incomplete")
        basis = _json_file(run, observer["basis"])
        identities = basis.get("identities")
        require(type(identities) is dict, "historical observer basis has no source identities")
        for source in observer["sources"]:
            require(type(source) is dict and set(source) == {"identity", "artifact"}
                    and identities.get(source["identity"]) == source["artifact"]["sha256"],
                    "historical observer source is not its original basis")
            _file(run, source["artifact"])
        observers[observer["id"]] = _terminal_chain(rows, observer["chain"], used, exit_code=0)
    referenced_observers = set()
    for batch in value["batches"]:
        require(type(batch) is dict and set(batch) == {"shape", "script", "manifest", "files", "chain", "scope_observer"}
                and batch["shape"] in {"data-only", "data-and-synchronous-observer"},
                "historical data batch shape is unsupported")
        _file(run, batch["script"])
        manifest = _json_file(run, batch["manifest"])
        require(type(batch["files"]) is dict and batch["files"] and len(batch["files"]) <= 256,
                "historical batch file partition is missing")
        # Review binds the original manifest's exact bytes and its normalized
        # file rows; it does not execute or reinterpret the old data script.
        require(type(manifest) is dict, "historical materialization manifest is invalid")
        if batch["shape"] == "data-and-synchronous-observer":
            require(batch["scope_observer"] in observers, "synchronous observer proof is missing")
            referenced_observers.add(batch["scope_observer"])
        else:
            require(batch["scope_observer"] is None, "pure data batch has a child exception")
        _terminal_chain(rows, batch["chain"], used, exit_code=0)
        for name, record in batch["files"].items():
            from workflow_material_adoption_git import relative
            relative(name)
            require(name not in files and type(record) is dict and set(record) == {"sha256", "mode", "bytes"}
                    and SHA.fullmatch(str(record["sha256"])) and record["mode"] in {0o600, 0o644, 0o700, 0o755}
                    and type(record["bytes"]) is int and record["bytes"] >= 0, "historical data partition overlaps or is invalid")
            files[name] = record
    # Separately launched scope observers are explicit members of the complete
    # reviewed operation inventory even when they are not inside a data script.
    require(referenced_observers <= set(observers), "historical observer mapping changed")
    for successor in value["successors"]:
        require(type(successor) is dict and set(successor) == {"path", "before", "after", "script", "manifest", "chain", "authority"}
                and successor["path"] in files and successor["before"] == files[successor["path"]],
                "historical successor is missing, branching or out of order")
        _file(run, successor["script"])
        _json_file(run, successor["manifest"])
        _terminal_chain(rows, successor["chain"], used, exit_code=0)
        _successor_authority(run, execution, successor["authority"])
        after = successor["after"]
        require(type(after) is dict and set(after) == {"sha256", "mode", "bytes"}
                and SHA.fullmatch(str(after["sha256"])) and type(after["bytes"]) is int and after["bytes"] >= 0
                and after["mode"] == successor["before"]["mode"] and after != successor["before"],
                "historical successor must preserve mode and change exactly its reviewed bytes")
        files[successor["path"]] = after
    runtime = value["runtime_cleanup"]
    require(type(runtime) is list and len(runtime) <= 128, "historical runtime inventory is missing")
    for operation in runtime:
        require(type(operation) is dict and set(operation) == {"operation_id", "exit_code", "chain", "evidence", "closure"}
                and type(operation["operation_id"]) is str and operation["operation_id"]
                and type(operation["exit_code"]) is int and type(operation["evidence"]) is list
                and operation["evidence"] and type(operation["closure"]) is str and len(operation["closure"]) >= 40,
                "historical runtime cleanup is incomplete")
        _terminal_chain(rows, operation["chain"], used, exit_code=operation["exit_code"])
        for evidence in operation["evidence"]:
            # Original cleanup may include a bounded JSONL owner-event stream.
            # The complete raw artifact is part of the reviewed historical
            # semantics; it is not reinterpreted as current host-wide absence.
            _file(run, evidence)
    require(used == set(rows), "historical native inventory has omitted or unrelated records")
    actual = {name: {key: record[key] for key in ("sha256", "mode", "bytes")} for name, record in current_files.items()}
    require(files == actual and value["current_files_sha256"] == digest(actual),
            "current files differ from original or authorized successor materialization")
    return {"review_sha256": digest(value), "artifact": reference, "files_sha256": digest(actual),
            "native_records": value["records"], "runtime_dispositions": [row["operation_id"] for row in runtime]}


def _successor_authority(run, execution, value):
    """Authenticate the original counted draft repair without granting another."""
    require(type(value) is dict and set(value) == {"classification_id", "dispatch_id", "phase", "before", "after"}
            and all(SHA.fullmatch(str(value[key])) for key in ("classification_id", "dispatch_id")),
            "historical successor has no exact counted authority")
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import repair_control as repair
    classification = repair._load_classification(run, execution, value["classification_id"])
    event = repair._load_event(run, execution, classification["event_id"])
    require(classification["classification"] == "VALIDATION_DEFECT" and classification["status"] == "routed"
            and classification["corrective_mode"] == "initial_tdd_draft_repair"
            and classification["next_recommended_skill"] == "sdlc-tdd"
            and event["execution_lifecycle"] == "prepared" and event["phase"] == "sdlc-tdd",
            "historical successor is not an initial-TDD draft repair")
    dispatch = repair._read_json(repair._repair_root(run, execution) / "dispatches" / (value["dispatch_id"] + ".json"))
    identity = {key: dispatch.get(key) for key in ("blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    require(repair._digest(identity) == value["dispatch_id"]
            and dispatch["classification_id"] == value["classification_id"]
            and dispatch["event_id"] == event["event_id"] and dispatch["remedy_scale"] == "localized"
            and any(row["dispatch_id"] == value["dispatch_id"] for row in
                    repair._issue_attempts(run, execution, event["blocker_key"])),
            "historical successor charge is absent or changed")
    phase = _json_file(run, value["phase"])
    before, after = (_json_file(run, value[key]) for key in ("before", "after"))
    require(phase.get("current_execution") == execution and phase.get("current_phase") == "sdlc-tdd"
            and phase.get("repair", {}).get("classification") == f"repairs/{execution}/classifications/{value['classification_id']}.json"
            and phase.get("repair", {}).get("failure_event") == f"repairs/{execution}/events/{event['event_id']}.json"
            and phase.get("repair", {}).get("diagnosis") == f"repairs/{execution}/diagnoses/{classification['diagnosis_id']}.json", "historical successor phase authority differs")
    ignored = {"observed_at", "peer_writers"}
    require(before.get("schema") == "workflow/initial-tdd-authoring-observation-v1"
            and before.get("run_id") == run.name and before.get("execution_id") == execution
            and {key: item for key, item in before.items() if key not in ignored}
                == {key: item for key, item in after.items() if key not in ignored}
            and before.get("runtime_effects_authorized") is False,
            "historical successor did not retain its original normal authoring scope")


def _records(root, *, excluded=()):
    """Complete bounded private tree identity; no missing/unknown entry is empty."""
    from workflow_material_adoption_git import _read_regular
    import stat
    if not root.exists() and not root.is_symlink():
        return {}
    require(root == root.resolve() and root.is_dir(), "unsafe material proof inventory")
    from workflow_state import directory
    result, total, visited, pending = {}, 0, 0, [root]
    while pending:
        parent = pending.pop()
        with directory(parent) as descriptor, os.scandir(descriptor) as entries:
            for entry in entries:
                visited += 1
                require(visited <= MAX_INVENTORY_ENTRIES, "material proof inventory exceeds entry bound")
                path = parent / entry.name
                metadata = entry.stat(follow_symlinks=False)
                name = path.relative_to(root).as_posix()
                require(stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode),
                        "material proof inventory has a linked or unsupported entry")
                if stat.S_ISDIR(metadata.st_mode):
                    pending.append(path)
                    continue
                if name in excluded or path.name in {"transition.lock", "custody.lock"}:
                    continue
                raw, mode = _read_regular(path, root=root, limit=8 * 1024 * 1024)
                total += len(raw)
                require(total <= 128 * 1024 * 1024, "material proof inventory exceeds byte bound")
                result[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "mode": mode, "bytes": len(raw)}
    return dict(sorted(result.items()))


def _prepared(run, execution, coordinator):
    import workflow_execution as e
    from workflow_capacity import policy
    plan = Path(coordinator["plan_path"])
    require(plan.parent == run / "plans" and hashlib.sha256(plan.read_bytes()).hexdigest() == coordinator["plan_digest"],
            "material survivor plan changed")
    tasks = e.parse_locked_plan(plan.read_text())
    limits = policy(run, execution_id=execution)
    graph = e.build_dependency_waves(tasks, wave_limit=limits["wave_task_limit"])
    waves, states = {}, {}
    nulls = "assignment_digest result_digest commit worker_session_hash dispatched_at worker_started_at last_heartbeat_at dispatched_clock worker_started_clock last_heartbeat_clock heartbeat_phase finish_intent".split()
    for index, members in enumerate(graph, 1):
        wave = f"WAVE-{index:03d}"
        ids = [task.task_id for task in members]
        waves[wave] = {"schema": e.WAVE_SCHEMA, "wave_id": wave, "execution_id": execution,
            "status": "planned", "task_ids": ids, "ready_task_ids": ids,
            "active_task_ids": [], "admitted_task_ids": [], "capacity": coordinator["capacity"],
            "base_head": None, "integrated_task_ids": [], "integration_head": None, "cleanup_retained": []}
        for task in members:
            states[(wave, task.task_id)] = {**dict.fromkeys(nulls), "schema": e.TASK_SCHEMA, "wave_id": wave,
                "status": "planned", "task": e._task_json(task), "task_definition_digest": e._task_definition_digest(task),
                "attempt": 0, "heartbeat_sequence": 0, "worker_session_hash_history": []}
    observed_waves = {path.stem: read(path) for path in (e.execution_dir(run, execution) / "waves").glob("*.json")}
    observed_tasks = {(path.parent.name, path.stem): read(path)
                      for path in (e.execution_dir(run, execution) / "tasks").glob("*/*.json")}
    require(coordinator["wave_ids"] == list(waves) and coordinator["task_waves"] == e._wave_index(graph),
            "material survivor graph membership changed")
    return waves, states, observed_waves, observed_tasks


def _native_inventory(run, execution, coordinators):
    """Every retained launch is claimed by completed history or truly retired."""
    import workflow_execution as e
    from workflow_validation_revision import _test_native_inventory
    _test_native_inventory(run)
    result = {}
    for folder in ("factory/native-launches", "factory/sessions"):
        for path in sorted((run / folder).glob("*.json")):
            value = read(path)
            if path.name.endswith(".retired.json"):
                continue  # The original native owner above verifies this proof.
            owner = value.get("execution_id")
            require(owner in coordinators and owner != execution and coordinators[owner]["status"] == "done",
                    "unallocated survivor or unknown execution retains native history")
            key = (owner, value["wave_id"], value["task_id"])
            state = read(e.task_path(run, *key))
            require(state["status"] in {"finished", "superseded"}, "retained native task is not terminal")
        result[folder] = _records(run / folder)
    return result


def _inventory(run, execution, coordinator):
    import workflow_execution as e
    from workflow_factory import _quiescent
    from workflow_validation import require_quiescent
    from workflow_task_claims import inventory
    from workflow_resources import active_leases
    _quiescent(run)
    require_quiescent(run)
    writers, active, reserved, _ = inventory(run)
    require(not writers and not active and not reserved and not active_leases(run),
            "material adoption requires all original writers/resources quiescent")
    from workflow_projects import _capacity
    shared = _capacity(run.parent.parent.parent)[1]["runs"].get(str(run))
    require(shared is not None and shared["admitted"] and not shared["workers"]
            and not shared["active_waves"] and not shared["waiting_waves"],
            "material adoption retains a worker, diagnostic or pending wave reservation")
    coordinators = {path.parent.name: e._load_coordinator(run, path.parent.name)
                    for path in sorted((run / "execution").glob("*/coordinator.json"))}
    require(execution in coordinators and coordinators[execution] == coordinator,
            "material survivor is not the selected coordinator")
    from workflow_delivery import verify_completion_with_admission
    completed = {}
    for name, peer in coordinators.items():
        if name == execution:
            continue
        require(peer["status"] == "done", "every allocated peer must finish its normal delivery before adoption")
        proof = read(run / "delivery" / name / "completion.json")
        completion, admission = verify_completion_with_admission(run, proof)
        completed[name] = {"coordinator": peer, "completion": digest(completion), "admission": digest(admission),
                           "records": _records(run / "execution" / name), "repair": _records(run / "repairs" / name)}
    native = _native_inventory(run, execution, coordinators)
    directory = e.execution_dir(run, execution)
    forbidden = {key: [] for key in ("assignments selected_assignments results admissions native_launches sessions worker_paths worker_branches worker_registrations allocation_journals worker_slots diagnostic_slots evaluators runtime_leases recovery_history revision_history").split()}
    roots = {"assignments": "assignments", "selected_assignments": "current-assignments", "results": "results",
             "admissions": "admissions", "sessions": "sessions", "allocation_journals": "allocation",
             "recovery_history": "recovery", "revision_history": "test-revisions"}
    for key, folder in roots.items():
        forbidden[key] = list(_records(directory / folder))
    for folder in ("helper-revisions", "baseline-revisions", "design-revisions", "validation-revisions", "source-revisions", "terminations"):
        forbidden["revision_history"].extend(folder + "/" + path for path in _records(directory / folder))
    registered = e.worktrees(Path(coordinator["project_root"]))
    worker_root = run / "worktrees" / execution / "waves"
    forbidden["worker_paths"] = [str(path) for path in worker_root.rglob("*")] if worker_root.exists() else []
    forbidden["worker_registrations"] = [str(path) for path in registered if path.is_relative_to(worker_root)]
    prefix = f"codex/{coordinator['owner']}/{e._safe_id(run.name)}/{e._safe_id(execution)}/wave-"
    forbidden["worker_branches"] = [name for name in e.git(Path(coordinator["project_root"]),
        ["for-each-ref", "--format=%(refname:short)", "refs/heads/"], "verify material branches").splitlines()
        if name.startswith(prefix)]
    for path in (run / "resource-reservations").glob("*.json"):
        if read(path).get("execution_id") == execution:
            forbidden["allocation_journals"].append(str(path.relative_to(run)))
    expected_waves, expected_tasks, waves, tasks = _prepared(run, execution, coordinator)
    pristine_records(coordinator, waves, {"/".join(k): v for k, v in tasks.items()}, expected_waves,
                     {"/".join(k): v for k, v in expected_tasks.items()}, forbidden)
    return {"completed": completed, "native": native, "waves": waves,
            "tasks": {"/".join(k): v for k, v in tasks.items()}, "forbidden": forbidden,
            "capacity": shared,
            "survivor_repair": _records(run / "repairs" / execution)}


def _proposal(run, execution, reference):
    value = _json_file(run, reference)
    require(set(value) == {"schema", "run_id", "execution_id", "expected_epoch", "expected_objective",
                           "expected_basis", "author_operation", "prior_writers", "files", "objective",
                           "program", "impact_claim", "publication_operation", "commit_message", "review"}
            and value["schema"] == "workflow/material-adoption-proposal-v1"
            and value["run_id"] == run.name and value["execution_id"] == execution,
            "material proposal is malformed or foreign")
    for key in ("expected_epoch", "expected_objective", "expected_basis", "author_operation"):
        require(SHA.fullmatch(str(value[key])), "material proposal lacks an exact authority identity")
    require(type(value["files"]) is dict and 3 <= len(value["files"]) <= 256
            and {"docs/requirements.md", "docs/design.md"} <= set(value["files"]), "material publication file set is incomplete")
    require(type(value["commit_message"]) is str and 1 <= len(value["commit_message"]) <= 256
            and "\n" not in value["commit_message"] and "\0" not in value["commit_message"], "material commit message is invalid")
    _review(value["review"], {key: item for key, item in value.items() if key != "review"})
    return value


@contextmanager
def _inspection(run, execution, session):
    from workflow_objectives import _authorize_preflight_custody
    from workflow_author_native import self_process_identity
    from workflow_author_operations import _preflight, _finish_inspection
    identity = digest({"material_execution": execution, "nonce": uuid.uuid4().hex})
    authority = _authorize_preflight_custody(run, session, identity)
    prefix = {"schema": "workflow/material-inspection-v1", "operation_id": identity,
              "execution_id": execution, "session": session, "owner": self_process_identity()}
    with _preflight(authority, prefix) as recorder:
        try:
            yield
            _finish_inspection(recorder)
        except BaseException as error:
            if not (authority.root / "outcome.json").exists():
                authority.record("outcome.json", {"status": "failed", "error_type": type(error).__name__}, exclusive=True)
            raise


def _source_files(run, proposal, project):
    from workflow_material_adoption_git import relative, _read_regular
    from workflow_objectives import normalize
    objective = _json_file(run, proposal["objective"])
    require(normalize(objective) == objective and objective["inputs"] is not None,
            "material objective is not a complete normalized document objective")
    manifest_name = relative(objective["inputs"]["manifest"])
    require(manifest_name in proposal["files"] and manifest_name.startswith("docs/"),
            "material publication omits its accepted manifest")
    manifest = _json_file(run, proposal["files"][manifest_name])
    require(type(manifest.get("sources")) is list and 1 <= len(manifest["sources"]) <= 256,
            "material source manifest is incomplete")
    names = {relative(row["path"]) for row in manifest["sources"]}
    require(all(name.startswith(("docs/contracts/", "docs/reports/")) for name in names)
            and set(proposal["files"]) <= names | {manifest_name, "docs/requirements.md", "docs/design.md"},
            "material overlay contains a noncanonical source path")
    result = {}
    for name, artifact in sorted(proposal["files"].items()):
        relative(name)
        raw = _file(run, artifact)
        path = project / name
        require(path.parent == path.parent.resolve() and path.parent.is_dir(),
                "material overlay cannot create or follow an unreviewed parent")
        before = None
        if path.exists() or path.is_symlink():
            data, mode = _read_regular(path, root=project, limit=4 * 1024 * 1024)
            require(mode in {0o600, 0o644}, "canonical source mode is unsupported")
            before = {"sha256": hashlib.sha256(data).hexdigest(), "mode": mode, "bytes": len(data)}
        result[name] = {"before": before, "after": {"sha256": hashlib.sha256(raw).hexdigest(),
                        "mode": 0o644 if before is None else before["mode"], "bytes": len(raw)}, "artifact": artifact}
    require(hashlib.sha256(_file(run, proposal["files"][manifest_name])).hexdigest()
            == objective["inputs"]["manifest_sha256"], "proposed objective does not bind the source manifest")
    from project_specs_lib.contracts import inspect_pair_bytes
    inspect_pair_bytes(*[_file(run, proposal["files"]["docs/" + name + ".md"])
                        for name in ("requirements", "design")])
    program = _json_file(run, proposal["program"])
    require(digest(program) == objective["inputs"]["program_sha256"], "proposed objective does not bind its program")
    return result, objective, program


def _current_files(checkout, files):
    from workflow_material_adoption_git import _read_regular
    result = {}
    for name in files:
        path = checkout / name
        if not path.exists() and not path.is_symlink():
            result[name] = None
        else:
            raw, mode = _read_regular(path, root=checkout, limit=4 * 1024 * 1024)
            result[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "mode": mode, "bytes": len(raw)}
    return result


@dataclass(frozen=True)
class _Adapter:
    run: Path
    execution: str
    reference: dict
    session: str
    proposal: dict
    participants = PARTICIPANTS

    def process_identity(self, pid):
        from workflow_author_native import observe_owned_process
        return observe_owned_process(pid)

    def custody_check(self, run, intent, state):
        # Existing full authorization runs before every stage. Child bookkeeping
        # must stay pure while the same stage changes the accepted objective.
        from workflow_objectives import _current_run, session_hash
        current = _current_run(run, owner="agentic-sdlc")
        require(run == self.run and intent["execution_id"] == self.execution
                and current["coordinator_session_sha256"] == session_hash(self.session)
                and current["project_root"] == intent["project"]
                and current["git_root"] == intent["aggregate"], "material child lost current coordinator ownership")
        from workflow_material_adoption import selection
        require(selection(run) == (intent, state), "material child lost its exact selected stage")

    def command_allowed(self, run, intent, state, argv, cwd):
        self.custody_check(run, intent, state)
        require(argv and argv[0] == "git", "material stages invoke only canonical Git children")
        position, location = 1, cwd
        while position < len(argv):
            if argv[position] in {"-C", "-c"}:
                require(position + 1 < len(argv), "truncated canonical Git option")
                if argv[position] == "-C":
                    location = (location / argv[position + 1]).absolute()
                position += 2
            elif argv[position] in {"--no-pager", "--no-replace-objects", "--no-optional-locks"}:
                position += 1
            else:
                break
        require(position < len(argv) and location == location.resolve(), "canonical Git location is invalid")
        scopes = {Path(intent["aggregate"]), Path(intent["project"]), Path(intent["coordinator"]["integration_worktree"])}
        scopes.update(Path(row["coordinator"]["integration_worktree"]) for row in intent["inventory"]["completed"].values())
        scopes.add(Path(intent["coordinator"]["git_common_dir"]).parent)
        require(any(location == root or location.is_relative_to(root) for root in scopes),
                "canonical Git command escaped the frozen project checkouts")
        command, arguments = argv[position], argv[position + 1:]
        reads = {"rev-parse", "rev-list", "ls-tree", "ls-files", "diff", "status", "show", "cat-file",
                 "log", "for-each-ref", "check-ignore", "check-attr", "verify-pack", "fsck"}
        allowed = command in reads and not any(a in {"--lost-found", "--output", "--batch-command"}
                                               or a.startswith("--output=") for a in arguments)
        allowed |= command == "branch" and arguments and arguments[0] in {"--show-current", "--list"}
        allowed |= command == "worktree" and arguments and arguments[0] == "list"
        allowed |= command == "symbolic-ref" and arguments in [
            ["HEAD"], ["--short", "HEAD"], ["refs/remotes/origin/HEAD"]]
        allowed |= command == "merge-base" and len(arguments) == 3 and arguments[0] == "--is-ancestor" \
            and all(re.fullmatch(r"[0-9a-f]{40}", item) for item in arguments[1:])
        stage = state["stage"]
        accepted_exits = [0]
        from workflow_author_operations import _managed_config_read
        if _managed_config_read(intent["coordinator"], location, command, arguments):
            allowed = True
            accepted_exits = [0, 1]
        if stage == "adopted_awaiting_replan" and command == "show-ref":
            import workflow_execution as e
            prefix = (f"refs/heads/codex/{intent['coordinator']['owner']}/{e._safe_id(run.name)}/"
                      f"{e._safe_id(intent['execution_id'])}/wave-")
            branch_probe = (len(arguments) == 3 and arguments[:2] == ["--verify", "--quiet"]
                            and arguments[2].startswith(prefix)
                            and re.fullmatch(r"[0-9]+/task-[0-9]+", arguments[2][len(prefix):]))
            if branch_probe:
                allowed = True
                accepted_exits = [0, 1]
        if stage == "canonical_published" and location == Path(intent["aggregate"]):
            allowed |= (command, arguments) in [("add", ["-A"]), ("write-tree", []),
                                                ("commit", ["-m", self.proposal["commit_message"]])]
        if stage == "epoch_advanced" and location == Path(intent["coordinator"]["integration_worktree"]):
            incoming = _stage_result(run, intent, "canonical_published")["head"]
            allowed |= command == "merge-tree" and arguments == ["--write-tree", intent["candidate"]["head"], incoming]
            allowed |= command == "merge" and arguments == ["--no-ff", "--no-edit", incoming]
        require(allowed, "material stage attempted an unbound Git effect")
        return accepted_exits

    def freeze(self, run, execution, proposal):
        import workflow_execution as e
        import workflow_factory as factory
        from workflow_objectives import authorize_coordinator
        from workflow_author_operations import verify_closed, _preflight_inputs, _batch
        from workflow_impact import _basis_path, _identity_files
        from workflow_material_adoption import selection
        require(proposal == self.reference and _proposal(run, execution, proposal) == self.proposal,
                "material proposal changed before authority freeze")
        prior = selection(run)
        if prior is not None and prior[1]["status"] != "complete":
            intent = prior[0]
            require(intent["proposal"] == self.reference and intent["execution_id"] == execution
                    and intent["session"] == self.session, "another material operation owns the project")
            return intent
        registered, objective = authorize_coordinator(run, self.session, owner="agentic-sdlc")
        require(registered["fence"] is None, "initial material adoption cannot consume an existing steering fence")
        coordinator = e._load_coordinator(run, execution)
        selected = factory.admission(run)
        binding = factory.binding(run, execution)
        require(digest(selected) == self.proposal["expected_epoch"]
                and objective["revisions"][-1]["sha256"] == self.proposal["expected_objective"]
                and read(_basis_path(run, execution))["sha256"] == self.proposal["expected_basis"],
                "material proposal authority is stale")
        author = verify_closed(run, execution, self.proposal["author_operation"])
        require(author["body_outcome"] == "captured" and not author.get("failed_terminal"),
                "material adoption requires a successful unchanged author capture")
        author_root = run / "author-operations" / self.proposal["author_operation"]
        author_intent, body = read(author_root / "intent.json"), read(author_root / "body.json")
        batch = _batch(run, author_intent["batch_path"], author_intent["batch_sha256"])
        require(batch["action"] == "capture", "author proof is not an unchanged baseline capture")
        current = _preflight_inputs(run, execution, batch, self.session)
        require(body["candidate"] == current["candidate"] and len(body["candidate"]["files"]) == 59,
                "material candidate differs from its complete captured baseline")
        provenance = verify_prior_writers(run, execution, self.proposal["prior_writers"], body["candidate"]["files"])
        inventory = _inventory(run, execution, coordinator)
        repo, project = Path(coordinator["project_root"]), Path(coordinator["selected_project_root"])
        require(str(project) == registered["project_root"] and str(repo) == registered["git_root"]
                and e.clean(repo) and e.branch(repo) == coordinator["base_branch"], "aggregate checkout is not its clean canonical owner")
        files, new_objective, program = _source_files(run, self.proposal, project)
        require(program == read(run / "program" / (read(run / objective["revisions"][-1]["snapshot"])["inputs"]["program_sha256"] + ".json")),
                "first material adoption preserves the accepted program definition")
        return {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "session": self.session,
            "proposal": self.reference, "proposal_sha256": digest(self.proposal), "coordinator": coordinator,
            "aggregate": str(repo), "project": str(project), "aggregate_head": e.head(repo),
            "objective": objective, "objective_after": new_objective, "epoch": selected, "binding": binding,
            "basis_pointer": read(_basis_path(run, execution)), "helpers": _identity_files(project, owner="agentic-sdlc"),
            "inventory": inventory, "author": author, "candidate": body["candidate"],
            "claims": current["observation"]["write_claims"], "prior_writers": provenance, "files": files}

    def revalidate(self, run, intent, state):
        from workflow_process import _author_custody
        if _author_custody.get() is None:
            with _inspection(run, self.execution, self.session):
                return self._revalidate(run, intent, state)
        return self._revalidate(run, intent, state)

    def _revalidate(self, run, intent, state, *, completed_effect=None):
        import workflow_execution as e
        from workflow_objectives import authorize_coordinator
        from workflow_impact import _identity_files
        from workflow_author_operations import verify_closed, _git_reader
        from workflow_material_adoption_git import snapshot
        require(intent["proposal"] == self.reference and intent["proposal_sha256"] == digest(self.proposal)
                and _proposal(run, self.execution, self.reference) == self.proposal,
                "material frozen proposal changed")
        registered, _ = authorize_coordinator(run, self.session, owner="agentic-sdlc")
        require(registered["project_root"] == intent["project"] and registered["git_root"] == intent["aggregate"]
                and _identity_files(Path(intent["project"]), owner="agentic-sdlc") == intent["helpers"],
                "material source closure or project changed")
        require(verify_closed(run, self.execution, self.proposal["author_operation"]) == intent["author"]
                and verify_prior_writers(run, self.execution, self.proposal["prior_writers"], intent["candidate"]["files"])
                    == intent["prior_writers"], "material original author provenance changed")
        coordinator = e._load_coordinator(run, self.execution)
        observed = _inventory(run, self.execution, coordinator)
        require(observed["completed"] == intent["inventory"]["completed"]
                and observed["native"] == intent["inventory"]["native"]
                and observed["survivor_repair"] == intent["inventory"]["survivor_repair"],
                "completed cohort or original repair history changed")
        candidate = snapshot(Path(coordinator["integration_worktree"]), sorted(intent["candidate"]["files"]),
                             intent["claims"], _git_reader(Path(coordinator["integration_worktree"])))
        require(candidate["files"] == intent["candidate"]["files"], "material adoption changed authored bytes/modes/classifications")
        _stage_authority(run, intent, state, coordinator, candidate, completed_effect=completed_effect)


def _stage_result(run, intent, stage):
    from workflow_material_adoption import _root
    sequence = [name for name, _ in STAGES].index(stage)
    value = read(_root(run) / digest(intent) / f"stage-{sequence:04d}.json")
    require(value.get("intent_sha256") == digest(intent) and value.get("stage") == stage
            and value.get("sequence") == sequence, "material stage result is foreign")
    return value["result"]


def authorize(run, execution, proposal, *, session):
    """Pure custody bootstrap only; freeze/revalidate own full authorization."""
    from workflow_objectives import _authorize_preflight_custody
    from workflow_material_adoption import EXECUTION
    require(run == run.resolve() and EXECUTION.fullmatch(execution), "invalid material execution identity")
    value = _proposal(run, execution, proposal)
    _authorize_preflight_custody(run, session, digest({"run": str(run), "execution": execution, "proposal": proposal}))
    return _Adapter(run, execution, proposal, session, value)


def _directory(run, intent):
    from workflow_material_adoption import _root
    return _root(run) / digest(intent)


def _effect_path(run, intent, sequence):
    return _directory(run, intent) / f"effect-{sequence:04d}.json"


def _effect(run, intent, sequence):
    value = read(_effect_path(run, intent, sequence))
    require(set(value) == {"intent_sha256", "sequence", "result"}
            and value["intent_sha256"] == digest(intent) and value["sequence"] == sequence,
            "material effect receipt is foreign")
    return value["result"]


def _publication(run, intent):
    from project_specs_lib.transaction import read_spec_publication
    proposal = _proposal(run, intent["execution_id"], intent["proposal"])
    result = read_spec_publication(Path(intent["project"]), proposal["publication_operation"])
    require(result["git_head"] == intent["aggregate_head"]
            and result["workflow_identity"] == {"objective_sha256": proposal["expected_objective"], "basis_sha256": None}
            and result["before"] == {name: intent["files"]["docs/" + name + ".md"]["before"]["sha256"] for name in ("requirements", "design")}
            and result["after"] == {name: intent["files"]["docs/" + name + ".md"]["after"]["sha256"] for name in ("requirements", "design")},
            "normal paired publication differs from the frozen material change")
    return result


def _verify_commit(run, intent):
    import workflow_execution as e
    from workflow_author_operations import _git_reader
    journal = read(_directory(run, intent) / "commit.json")
    proposal = _proposal(run, intent["execution_id"], intent["proposal"])
    repo = Path(intent["aggregate"])
    command = _git_reader(repo)
    current = e.head(repo)
    require(set(journal) == {"intent_sha256", "parent", "tree", "message", "publication_sha256"}
            and journal["intent_sha256"] == digest(intent) and journal["parent"] == intent["aggregate_head"]
            and journal["message"] == proposal["commit_message"] and journal["publication_sha256"] == digest(_publication(run, intent))
            and command(["rev-list", "--parents", "-n", "1", current]).decode().split() == [current, journal["parent"]]
            and command(["rev-parse", current + "^{tree}"]).decode().strip() == journal["tree"]
            and command(["show", "-s", "--format=%s", current]).decode().strip() == journal["message"]
            and e.clean(repo), "material aggregate commit differs from its journal")
    from workflow_source_revision import _reviewed_git_files
    files = {name: {"after": {"sha256": row["after"]["sha256"], "mode": "100644"}} for name, row in intent["files"].items()}
    _reviewed_git_files(repo, intent["coordinator"]["project_scope"], files, tree=current)
    from workflow_interop import load, _inspect_managed
    lease = load(run)
    if lease is not None and lease["mode"] == "managed":
        observed = _inspect_managed(run, Path(intent["project"]), lease)
        require(observed["promoted_head"] == current and lease["promoted_head"] == current,
                "material aggregate has no ordinary managed promotion receipt")
    return {"head": current, "tree": journal["tree"], "journal_sha256": digest(journal)}


def _verify_merge(run, intent):
    import workflow_execution as e
    import workflow_factory as factory
    from workflow_author_operations import _git_reader
    from workflow_material_adoption_git import snapshot
    prepared = read(_directory(run, intent) / "merge.json")
    coordinator = e._load_coordinator(run, intent["execution_id"])
    checkout = Path(coordinator["integration_worktree"])
    command = _git_reader(checkout)
    after = snapshot(checkout, sorted(intent["candidate"]["files"]), intent["claims"], command)
    require(prepared["before"] == {key: intent["candidate"][key] for key in prepared["before"]}
            and prepared["incoming"] == _verify_commit(run, intent)["head"]
            and command(["show", "-s", "--format=%P", "HEAD"]).decode().split()
                == [prepared["before"]["head"], prepared["incoming"]]
            and command(["rev-parse", "HEAD^{tree}"]).decode().strip() == prepared["tree"]
            and after["index_entries"] == prepared["expected_entries"]
            and after["files"] == prepared["before"]["files"]
            and after["index_mode"] == prepared["before"]["index_mode"],
            "material candidate merge differs from its exact preservation journal")
    transition = {"schema": "workflow/candidate-material-transition-v1", "execution_id": intent["execution_id"],
                  "material_intent_sha256": digest(intent), "before": intent["binding"],
                  "epoch_sha256": digest(factory.epoch(run)), "candidate_head": after["head"],
                  "aggregate_head": prepared["incoming"], "merge_sha256": digest(prepared)}
    old = intent["binding"]
    binding = {"schema": "workflow/epoch-binding-v2", "execution_id": intent["execution_id"],
               "epoch_sha256": transition["epoch_sha256"], "generation": old["generation"] + 1,
               "parent": digest(old), "transition": digest(transition)}
    require(factory.binding(run, intent["execution_id"]) == binding and coordinator["factory_epoch"] == binding
            and coordinator["integration_head"] == after["head"], "material candidate binding lacks its normal append-only transition")
    return {"head": after["head"], "tree": prepared["tree"], "binding": binding,
            "before_index_sha256": prepared["before"]["index_sha256"], "after_index_sha256": after["index_sha256"]}


def _verify_effect(run, intent, sequence):
    import workflow_factory as factory
    from workflow_objectives import validate_run
    proposal = _proposal(run, intent["execution_id"], intent["proposal"])
    registered, objective = validate_run(run, owner="agentic-sdlc")
    if sequence == 0:
        from project_specs_lib.source_bundle import validate_bundle
        inputs = intent["objective_after"]["inputs"]
        bundle = validate_bundle(Path(intent["project"]), inputs["manifest"], inputs["manifest_sha256"])
        publication = _publication(run, intent)
        request = {"schema": "workflow/input-change-v1", "run_id": run.name,
                   "before": proposal["expected_epoch"], "proposal": {
                       "reference": intent["proposal"]["reference"], "sha256": intent["proposal_sha256"],
                       "reason": "Adopt reviewed canonical material inputs while preserving pristine authoring"}, "scope": "entire-epoch"}
        require(read(run / "factory/changes" / (digest(request) + ".json")) == request,
                "material publication lost its exact normal factory request")
        return {"publication_sha256": digest(publication), "bundle_sha256": digest(bundle), "request_sha256": digest(request)}
    if sequence == 1:
        return _verify_commit(run, intent)
    if sequence == 2:
        revisions = objective["revisions"]
        require(objective["objective_id"] == intent["objective"]["objective_id"]
                and revisions[:-1] == intent["objective"]["revisions"]
                and read(run / revisions[-1]["snapshot"]) == intent["objective_after"],
                "material objective acceptance differs from its complete reviewed revision")
        return {"objective_sha256": revisions[-1]["sha256"], "revision": revisions[-1]["revision"]}
    if sequence == 3:
        from workflow_impact import verify_current
        from workflow_program import verify_inputs
        from workflow_refinement import refinement
        basis = verify_inputs(run, Path(intent["project"]))
        require(basis["definition"] == _json_file(run, proposal["program"]), "material program admission changed")
        receipt, identity = verify_current(run, Path(intent["project"]))
        require(read(run / "requirements-refinement.json") == refinement(run), "material refinement is not the normal current result")
        return {"impact_sha256": identity, "revision": receipt["revision"], "program_sha256": digest(basis["definition"])}
    if sequence == 4:
        selected = factory.epoch(run)
        require(selected["parent"] == digest(intent["epoch"]) and selected["inputs"] == factory.inputs(run)
                and selected["change"] == _verify_effect(run, intent, 0)["request_sha256"],
                "material epoch was not advanced from its exact normal request")
        return {"epoch_sha256": digest(selected)}
    if sequence == 5:
        return _verify_merge(run, intent)
    if sequence == 6:
        import workflow_execution as e
        from workflow_impact import verify_execution, _basis_path
        coordinator = e._load_coordinator(run, intent["execution_id"])
        require(coordinator["plan_digest"] != intent["coordinator"]["plan_digest"]
                and not coordinator.get("factory_replan_from"), "material change still needs a distinct locked plan")
        verify_execution(run, intent["execution_id"], coordinator["plan_digest"], Path(intent["project"]), allow_fenced=True)
        from workflow_tdd_authoring import claims
        owned = claims(Path(coordinator["plan_path"]).read_text(), coordinator["project_scope"])
        require(all(e._path_allowed(name, owned) for name in intent["candidate"]["files"]),
                "new plan omits retained initial authoring claims")
        return {"plan_sha256": coordinator["plan_digest"], "basis": read(_basis_path(run, intent["execution_id"])),
                "coordinator_sha256": digest(coordinator)}
    require(sequence == 7 and registered["status"] == "accepted" and registered["fence"] is None,
            "material steering has not passed normal strict resume")
    return {"status": "REPLANNED", "run_id": run.name}


def _stage_authority(run, intent, state, coordinator, candidate, *, completed_effect=None):
    import workflow_execution as e
    import workflow_factory as factory
    from workflow_objectives import validate_run
    from workflow_impact import _basis_path
    registered, objective = validate_run(run, owner="agentic-sdlc")
    sequence = 0 if state is None else state["sequence"]
    completed = sequence - 1
    effect = _effect_path(run, intent, sequence)
    if completed_effect is not None:
        require(state is not None and state["status"] in {"running", "interrupted"}
                and completed_effect == _verify_effect(run, intent, sequence),
                "interrupted material effect is not the exact completed owner output")
        completed = sequence
    if state is not None and state["status"] == "running" and effect.exists():
        require(_effect(run, intent, sequence) == _verify_effect(run, intent, sequence), "current material effect proof changed")
        completed = sequence
    for number in range(sequence):
        require(_stage_result(run, intent, STAGES[number][0]) == _verify_effect(run, intent, number),
                "completed material stage lost its canonical owner proof")
    if completed < 0:
        require(_current_files(Path(intent["project"]), intent["files"]) ==
                {name: row["before"] for name, row in intent["files"].items()}, "material source predecessor changed")
    else:
        require(_current_files(Path(intent["project"]), intent["files"]) ==
                {name: row["after"] for name, row in intent["files"].items()}, "published material bytes changed")
    if completed < 1:
        require(e.head(Path(intent["aggregate"])) == intent["aggregate_head"], "aggregate moved before the journaled commit")
    if completed < 2:
        require(objective == intent["objective"] and registered["fence"] is None,
                "material objective predecessor changed")
    else:
        _verify_effect(run, intent, 2)
        require(registered["fence"] == (None if completed >= 7 else "steering"), "material steering fence changed")
    if completed < 4:
        require(factory.epoch(run) == intent["epoch"], "material epoch advanced out of order")
    if completed < 5:
        require(candidate == {key: intent["candidate"][key] for key in candidate}
                and coordinator == intent["coordinator"]
                and factory.binding(run, intent["execution_id"], current=False) == intent["binding"],
                "unadopted material survivor changed")
    elif completed < 6:
        allowed = {"updated_at", "integration_head", "factory_epoch", "factory_replan_from"}
        require({k: v for k, v in coordinator.items() if k not in allowed}
                == {k: v for k, v in intent["coordinator"].items() if k not in allowed}
                and coordinator["factory_replan_from"] == intent["coordinator"]["plan_digest"],
                "adopted survivor changed before normal replan")
    if completed < 6:
        require(read(_basis_path(run, intent["execution_id"])) == intent["basis_pointer"],
                "material adoption may not fabricate a fresh execution basis")
    if sequence >= 6:
        from workflow_material_adoption import _PLANNING
        missing = False
        for name in _PLANNING:
            path = _directory(run, intent) / f"planning-{name}.json"
            if not path.exists():
                missing = True
                continue
            require(not missing and _planning_record(run, intent, name) == _verify_planning(run, intent, name),
                    "fixed planning history is incomplete or changed")
        require(completed < 6 or not missing, "material replan omitted its normal planning owners")


def _publish_source(operation):
    from workflow_factory import queue_change
    from workflow_author_operations import _publish_data
    from project_specs_lib.transaction import publish_spec_pair
    import base64
    run, intent, adapter = operation.run, operation.intent, operation.adapter
    proposal = adapter.proposal
    queue_change(run, {"reference": intent["proposal"]["reference"], "sha256": intent["proposal_sha256"],
                       "reason": "Adopt reviewed canonical material inputs while preserving pristine authoring"},
                 expected_epoch=proposal["expected_epoch"], session=adapter.session)
    project = Path(intent["project"])
    for name, row in intent["files"].items():
        if name in {"docs/requirements.md", "docs/design.md"}:
            continue
        raw = _file(run, row["artifact"])
        _publish_data(project, name, row["before"], {"base64": base64.b64encode(raw).decode(),
                       "sha256": row["after"]["sha256"], "mode": row["after"]["mode"]})
    publish_spec_pair(project, requirements_candidate=_file(run, proposal["files"]["docs/requirements.md"]),
        design_candidate=_file(run, proposal["files"]["docs/design.md"]), expected_git_head=intent["aggregate_head"],
        expected_requirements_sha256=intent["files"]["docs/requirements.md"]["before"]["sha256"],
        expected_design_sha256=intent["files"]["docs/design.md"]["before"]["sha256"],
        operation_id=proposal["publication_operation"], expected_objective_sha256=proposal["expected_objective"],
        expected_basis_sha256=None)


def _stage_git(operation, checkout):
    """Stage effects use original material custody and full workspace guards."""
    from workflow_author_operations import _git_reader
    from workflow_process import _is_git_inspection
    from workflow_state import git_environment
    inspect = _git_reader(checkout)
    def command(arguments):
        if _is_git_inspection(["git", *arguments]):
            return inspect(arguments)
        return operation.child(["git", *arguments], cwd=checkout,
                               env=git_environment(checkout))
    return command


def _commit_source(operation):
    import workflow_execution as e
    from workflow_factory import immutable
    from workflow_revision import _changed_paths
    from workflow_source_revision import _index_flags, _reviewed_git_files
    from workflow_interop import load, validate_contract_lease, record_promotion
    run, intent = operation.run, operation.intent
    repo, project = Path(intent["aggregate"]), Path(intent["project"])
    command = _stage_git(operation, repo)
    require(e.head(repo) == intent["aggregate_head"] and e.branch(repo) == intent["coordinator"]["base_branch"],
            "aggregate source predecessor changed before commit")
    _index_flags(repo)
    lease = load(run)
    if lease is not None and lease["mode"] == "managed":
        validate_contract_lease(run, project, intent["aggregate_head"])
    allowed = {(Path(intent["coordinator"]["project_scope"]) / name).as_posix() for name in intent["files"]}
    require(_changed_paths(repo, intent["aggregate_head"]) <= allowed, "material aggregate has unrelated changes")
    command(["add", "-A"])
    staged = set(filter(None, command(["diff", "--cached", "--name-only", "--no-renames", "-z"]).decode().split("\0")))
    require(staged and staged <= allowed, "material aggregate staging escaped canonical sources")
    files = {name: {"after": {"sha256": row["after"]["sha256"], "mode": "100644"}} for name, row in intent["files"].items()}
    _reviewed_git_files(repo, intent["coordinator"]["project_scope"], files)
    journal = {"intent_sha256": operation.identity, "parent": intent["aggregate_head"],
               "tree": command(["write-tree"]).decode().strip(), "message": operation.adapter.proposal["commit_message"],
               "publication_sha256": digest(_publication(run, intent))}
    immutable(operation.directory / "commit.json", journal)
    command(["commit", "-m", journal["message"]])
    # The normal managed owner records this actual canonical commit. It never
    # receives a fabricated counted SPEC-revision capability.
    record_promotion(run, project, e.head(repo))


def _adopt_candidate(operation):
    import workflow_execution as e
    import workflow_factory as factory
    from workflow_material_adoption_git import prepare_merge, apply_merge
    run, intent = operation.run, operation.intent
    coordinator = e._load_coordinator(run, intent["execution_id"])
    checkout = Path(coordinator["integration_worktree"])
    command = _stage_git(operation, checkout)
    incoming = _verify_commit(run, intent)["head"]
    paths = sorted(intent["candidate"]["files"])
    prepared = prepare_merge(checkout, incoming, paths, intent["claims"], command)
    factory.immutable(operation.directory / "merge.json", prepared)
    merged = apply_merge(checkout, prepared, paths, intent["claims"], command)
    transition = {"schema": "workflow/candidate-material-transition-v1", "execution_id": intent["execution_id"],
                  "material_intent_sha256": operation.identity, "before": intent["binding"],
                  "epoch_sha256": digest(factory.epoch(run)), "candidate_head": merged["head"],
                  "aggregate_head": incoming, "merge_sha256": digest(prepared)}
    coordinator["factory_epoch"] = factory.advance_binding(run, intent["execution_id"], transition)
    coordinator["integration_head"] = merged["head"]
    coordinator["factory_replan_from"] = intent["coordinator"]["plan_digest"]
    e._save_coordinator(run, intent["execution_id"], coordinator)


def _execute_stage(operation, arguments):
    from workflow_material_adoption import selection
    run, intent, adapter = operation.run, operation.intent, operation.adapter
    state = selection(run)[1]
    stage = state["stage"]
    require(arguments == {} or stage == "adopted_awaiting_replan", "material stage does not accept caller-selected effects")
    if stage == "admitted":
        _publish_source(operation)
    elif stage == "canonical_published":
        _commit_source(operation)
    elif stage == "aggregate_committed":
        from workflow_objectives import accept
        accept(Path(intent["project"]), run.parent.parent.parent, "agentic-sdlc", adapter.session,
               intent["objective_after"], revise=True)
    elif stage == "objective_accepted":
        from workflow_program import admit
        from workflow_refinement import settle
        admit(run, _json_file(run, adapter.proposal["program"]))
        settle(run, _json_file(run, adapter.proposal["impact_claim"]))
    elif stage == "impact_settled":
        from workflow_factory import advance
        advance(run, expected_epoch=adapter.proposal["expected_epoch"], session=adapter.session)
    elif stage == "epoch_advanced":
        _adopt_candidate(operation)
    elif stage == "adopted_awaiting_replan":
        import workflow_execution as e
        require(set(arguments) == {"plan", "plan_sha256", "capacity"}, "normal material replan input is incomplete")
        from workflow_material_adoption import _PLANNING
        for name in _PLANNING:
            require(_planning_record(run, intent, name) == _verify_planning(run, intent, name),
                    "normal material planning owner proof changed")
        published = _planning_record(run, intent, "artifacts")
        require(arguments["plan"] == published["plan"] and arguments["plan_sha256"] == published["plan_sha256"]
                and type(arguments["capacity"]) is int and arguments["capacity"] > 0,
                "material replan does not select its exact published plan")
        plan = run / arguments["plan"]
        require(plan.parent == run / "plans" and plan.name.startswith(intent["execution_id"] + ".plan.v")
                and hashlib.sha256(plan.read_bytes()).hexdigest() == arguments["plan_sha256"],
                "normal material replan changed its immutable reviewed plan")
        e.replan_future(run, intent["execution_id"], plan, arguments["capacity"])
    else:
        require(stage == "replanned", "material operation is already complete")
        from workflow_reconcile import resume_replanned
        resume_replanned(run, adapter.session)
    result = _verify_effect(run, intent, state["sequence"])
    from workflow_factory import immutable
    immutable(_effect_path(run, intent, state["sequence"]),
              {"intent_sha256": operation.identity, "sequence": state["sequence"], "result": result})
    return result


def advance(run, execution, proposal, *, session, stage, arguments=None):
    """Source-fixed normal-owner route. JSON never selects a command/callback."""
    from workflow_material_adoption import open_adoption
    with open_adoption(run, execution, proposal, session=session) as operation:
        return operation.stage(stage, lambda owned: _execute_stage(owned, {} if arguments is None else arguments))


def _planning_input(run, intent, substep, reference):
    value = _json_file(run, reference)
    require(value.get("schema") == "workflow/material-planning-" + substep + "-v1"
            and value.get("intent_sha256") == digest(intent), "planning input belongs to another material intent")
    return value


def _planning_artifacts(run, intent, value):
    """Only ordinary private planning outputs; no candidate or state paths."""
    from workflow_material_adoption_git import relative
    from workflow_security import contains_sensitive
    require(set(value) == {"schema", "intent_sha256", "plan", "files"}
            and type(value["files"]) is dict and 5 <= len(value["files"]) <= 128,
            "planning artifact inventory is incomplete or excessive")
    plan = relative(value["plan"])
    require(re.fullmatch(r"plans/" + re.escape(intent["execution_id"]) + r"\.plan\.v[1-9][0-9]*\.md", plan)
            and str(run / plan) != intent["coordinator"]["plan_path"], "planning must publish one distinct locked plan")
    suffixes = ("", ".lock", ".validation.json", ".acceptance.json", ".resource-scopes.json", ".candidate-preservation.json")
    plan_files = {plan + suffix for suffix in suffixes}
    definition = _json_file(run, _proposal(run, intent["execution_id"], intent["proposal"])["program"])
    selected = next(row for row in definition["slices"] if row["id"] == intent["execution_id"])
    contexts = {"context/" + feature + ".context.md" for feature in selected["feature_ids"]}
    steering = {f"phase/{intent['execution_id']}/STEERING.md",
                f"phase/{intent['execution_id']}/steering/auto-steering.json"}
    require({plan, plan + ".lock", plan + ".validation.json", plan + ".acceptance.json"} | steering <= set(value["files"])
            and set(value["files"]) <= plan_files | contexts | steering,
            "planning artifacts escape the exact selected plan/context/steering paths")
    files, total = {}, 0
    for name, row in value["files"].items():
        relative(name)
        require(type(row) is dict and set(row) == {"before", "after"}, "planning CAS record is invalid")
        before = row["before"]
        require(before is None or type(before) is dict and set(before) == {"sha256", "mode", "bytes"}
                and SHA.fullmatch(str(before["sha256"])) and before["mode"] == 0o600
                and type(before["bytes"]) is int and 0 <= before["bytes"] <= 4 * 1024 * 1024,
                "planning predecessor is unsafe")
        require(name not in plan_files or before is None, "normal locked planning artifacts are immutable")
        raw = _file(run, row["after"])
        total += len(raw)
        require(total <= 16 * 1024 * 1024 and not contains_sensitive(raw.decode("utf-8")),
                "planning inputs are excessive or contain sensitive material")
        files[name] = {"before": before, "after": {"sha256": hashlib.sha256(raw).hexdigest(),
                                                   "bytes": len(raw), "mode": 0o600}, "artifact": row["after"]}
    machine = f"phase/{intent['execution_id']}/steering/auto-steering.json"
    next_steering = _json_file(run, files[machine]["artifact"])
    prior_path = run / machine
    if files[machine]["before"] is not None:
        # Current old bytes are checked before any effect; the old entry set is
        # retained in the immutable publication intent for later verification.
        old = read(prior_path)
        old_ids = {digest(entry) for entry in old.get("entries", [])}
        require(old_ids <= {digest(entry) for entry in next_steering.get("entries", [])},
                "material steering cannot discard historical dispositions")
    return plan, files


def _planning_record(run, intent, substep):
    path = _directory(run, intent) / f"planning-{substep}.json"
    value = read(path)
    require(set(value) == {"intent_sha256", "stage", "sequence", "result", "substep"}
            and value["intent_sha256"] == digest(intent) and value["stage"] == "adopted_awaiting_replan"
            and value["sequence"] == 6 and value["substep"] == substep, "planning receipt is foreign")
    return value["result"]


def _verify_planning(run, intent, substep):
    """Verify the exact original owner output; never rerun its effects."""
    saved = read(_directory(run, intent) / f"planning-intent-{substep}.json")
    require(set(saved) == {"intent_sha256", "substep", "reference", "input", "derived"}
            and saved["intent_sha256"] == digest(intent) and saved["substep"] == substep
            and _planning_input(run, intent, substep, saved["reference"]) == saved["input"],
            "planning original input changed")
    value = saved["input"]
    if substep == "artifacts":
        plan, files = saved["derived"]["plan"], saved["derived"]["files"]
        require(_current_files(run, files) == {name: row["after"] for name, row in files.items()},
                "planning publication is incomplete or changed")
        return {"plan": plan, "plan_sha256": files[plan]["after"]["sha256"], "files_sha256": digest(files)}
    if substep == "phase":
        from workflow_phase import current, root
        require(current(run, intent["execution_id"]) == value["state"]
                and read(root(run, intent["execution_id"]) / "fingerprints.json") == value["fingerprints"],
                "normal planning checkpoint is incomplete or changed")
        return {"state_sha256": digest(value["state"]), "fingerprints_sha256": digest(value["fingerprints"])}
    require(substep == "readiness", "unknown fixed planning proof")
    from workflow_readiness import require as require_readiness, _receipt
    plan = _planning_record(run, intent, "artifacts")["plan"]
    result = require_readiness(run, intent["execution_id"], run / plan)
    receipt = _receipt(run / "steering/readiness" / intent["execution_id"])
    require(receipt["inputs_sha256"] == value["reviewed_inputs"], "planning readiness reviewed another input set")
    return result


def _execute_planning(operation, substep, reference):
    import base64
    from workflow_material_adoption import _immutable
    from workflow_author_operations import _publish_data
    from workflow_phase import current, publish
    run, intent = operation.run, operation.intent
    value = _planning_input(run, intent, substep, reference)
    derived = None
    if substep == "artifacts":
        plan, files = _planning_artifacts(run, intent, value)
        require(_current_files(run, files) == {name: row["before"] for name, row in files.items()},
                "planning artifact predecessor changed")
        derived = {"plan": plan, "files": files}
    elif substep == "phase":
        require(set(value) == {"schema", "intent_sha256", "before", "state", "fingerprints"}, "planning phase input is invalid")
        prior = current(run, intent["execution_id"])
        require(digest(prior) == value["before"] and value["state"].get("repair") == prior.get("repair")
                and value["state"].get("status") == "running"
                and value["state"].get("current_phase") == "sdlc-create-plan"
                and value["state"].get("last_successful_phase") == prior.get("last_successful_phase"),
                "planning checkpoint cannot grant phase completion or repair authority")
    else:
        require(substep == "readiness" and set(value) == {"schema", "intent_sha256", "reviewed_inputs"}
                and SHA.fullmatch(str(value["reviewed_inputs"])), "planning readiness input is invalid")
    _immutable(operation.directory / f"planning-intent-{substep}.json", {
        "intent_sha256": operation.identity, "substep": substep, "reference": reference,
        "input": value, "derived": derived})
    if substep == "artifacts":
        for name, row in files.items():
            raw = _file(run, row["artifact"])
            _publish_data(run, name, row["before"], {"base64": base64.b64encode(raw).decode(),
                          "sha256": row["after"]["sha256"], "mode": 0o600})
    elif substep == "phase":
        publish(run, intent["execution_id"], value["state"], value["fingerprints"],
                expected_sha256=value["before"], session=operation.adapter.session)
    else:
        from workflow_readiness import issue
        plan = _planning_record(run, intent, "artifacts")["plan"]
        issue(run, intent["execution_id"], value["reviewed_inputs"], operation.adapter.session, run / plan)
    return _verify_planning(run, intent, substep)


def planning(run, execution, proposal, *, session, substep, reference):
    from workflow_material_adoption import open_adoption, _PLANNING
    require(substep in _PLANNING, "unknown fixed planning operation")
    with open_adoption(run, execution, proposal, session=session) as operation:
        return operation.stage("adopted_awaiting_replan",
            lambda owned: _execute_planning(owned, substep, reference), _planning=substep)


def reconcile(run, execution, proposal, *, session):
    """Complete receipts only after proven original effects; never retry a body.

    A partial data/Git/normal-owner operation without its complete postcondition
    remains interrupted. A missing birth/termination record is not absence.
    """
    from workflow_material_adoption import _locks, _Operation, selection, _immutable, _PLANNING
    adapter = authorize(run, execution, proposal, session=session)
    identity = digest({"run": str(run), "execution": execution, "proposal": proposal})
    with _locks(run, execution, identity), _inspection(run, execution, session):
        selected = selection(run)
        require(selected is not None, "no interrupted material operation is selected")
        intent, before = selected
        require(intent["execution_id"] == execution and intent["proposal"] == proposal
                and intent["session"] == session and before["status"] in {"running", "interrupted"},
                "material reconciliation has no original interrupted authority")
        operation = _Operation(run, intent, adapter)
        require(not operation.unresolved_children(), "original material children are not proven terminal")
        require(all(command["result"]["exit_code"] in command["accepted_exits"]
                    and command["result"]["stop_reason"] == "exited"
                    and all(stream["complete"] for stream in command["result"]["streams"].values())
                    for row in operation.children() if row["sequence"] == before["sequence"]
                    for command in row["commands"]), "failed material child requires its own diagnosis")
        pending = [name for name in _PLANNING
                   if (operation.directory / f"planning-intent-{name}.json").exists()
                   and not (operation.directory / f"planning-{name}.json").exists()]
        if pending:
            require(before["stage"] == "adopted_awaiting_replan" and len(pending) == 1,
                    "interrupted planning has ambiguous original effects")
            substep = pending[0]
            position = _PLANNING.index(substep)
            require(all((operation.directory / f"planning-{name}.json").exists()
                        for name in _PLANNING[:position])
                    and not any((operation.directory / f"planning-intent-{name}.json").exists()
                                for name in _PLANNING[position + 1:]), "interrupted planning sequence changed")
            result = _verify_planning(run, intent, substep)
            adapter._revalidate(run, intent, before)
            require(selection(run) == selected, "material reconciliation CAS changed")
            receipt = {"intent_sha256": operation.identity, "stage": before["stage"],
                       "sequence": before["sequence"], "substep": substep, "result": result}
            _immutable(operation.directory / f"planning-{substep}.json", receipt)
            write(operation.directory / "state.json", {**before, "status": "ready"})
            return {"status": "reconciled", "substep": substep, "result": result}
        # A substep receipt can precede its ready-state projection. Reconcile
        # that cut only if no stage-6 replan effect has started/completed.
        if before["stage"] == "adopted_awaiting_replan" and not _effect_path(run, intent, 6).exists():
            current = __import__("workflow_execution")._load_coordinator(run, execution)
            if current["plan_digest"] == intent["coordinator"]["plan_digest"]:
                recorded = [name for name in _PLANNING if (operation.directory / f"planning-{name}.json").exists()]
                require(recorded, "no completed planning output to reconcile")
                for name in recorded:
                    require(_planning_record(run, intent, name) == _verify_planning(run, intent, name),
                            "planning output changed after its receipt")
                adapter._revalidate(run, intent, before)
                require(selection(run) == selected, "material reconciliation CAS changed")
                write(operation.directory / "state.json", {**before, "status": "ready"})
                return {"status": "reconciled", "substep": recorded[-1]}
        result = _verify_effect(run, intent, before["sequence"])
        adapter._revalidate(run, intent, before, completed_effect=result)
        require(selection(run) == selected, "material reconciliation CAS changed")
        _immutable(_effect_path(run, intent, before["sequence"]), {
            "intent_sha256": operation.identity, "sequence": before["sequence"], "result": result})
        receipt = {"intent_sha256": operation.identity, "stage": before["stage"],
                   "sequence": before["sequence"], "result": result}
        _immutable(operation.directory / f"stage-{before['sequence']:04d}.json", receipt)
        next_stage = STAGES[before["sequence"] + 1][0]
        write(operation.directory / "state.json", {
            "intent_sha256": operation.identity, "stage": next_stage, "sequence": before["sequence"] + 1,
            "status": "complete" if next_stage == "complete" else "ready", "last_receipt": digest(receipt)})
        return {"status": "reconciled", "stage": before["stage"], "result": result}


def main():
    import argparse
    from workflow_state import WorkflowError, _load_skill_support
    _load_skill_support("runtime", __file__, "worktree/scripts/workflow_material_adoption_integration.py")
    from agent_runtime import native_session_id
    parser = argparse.ArgumentParser(description="Coordinator-only material adoption through fixed normal owners", allow_abbrev=False)
    parser.add_argument("action", choices=("admit", "advance", "planning", "reconcile"))
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--execution", required=True)
    parser.add_argument("--proposal", type=Path, required=True, help="Protected proposal reference JSON")
    parser.add_argument("--stage", choices=[name for name, _ in STAGES[:-1]])
    parser.add_argument("--substep", choices=("artifacts", "phase", "readiness"))
    parser.add_argument("--input", type=Path, help="Protected exact stage arguments or planning reference JSON")
    args = parser.parse_args()
    try:
        session = native_session_id()
        require(session is not None, "native coordinator identity is unavailable")
        proposal = read(args.proposal)
        if args.action == "admit":
            require(args.stage is None and args.substep is None and args.input is None, "admission has no effect arguments")
            from workflow_material_adoption import open_adoption
            with open_adoption(args.run_dir, args.execution, proposal, session=session) as operation:
                result = {"status": "admitted", "intent_sha256": operation.identity}
        elif args.action == "advance":
            require(args.stage is not None and args.substep is None, "advance requires one exact stage")
            result = advance(args.run_dir, args.execution, proposal, session=session, stage=args.stage,
                             arguments=None if args.input is None else read(args.input))
        elif args.action == "planning":
            require(args.substep is not None and args.stage is None and args.input is not None,
                    "planning requires its exact substep and reference")
            result = planning(args.run_dir, args.execution, proposal, session=session, substep=args.substep, reference=read(args.input))
        else:
            require(args.stage is None and args.substep is None and args.input is None, "reconciliation cannot choose new effects")
            result = reconcile(args.run_dir, args.execution, proposal, session=session)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (WorkflowError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "blocked", "code": getattr(error, "code", "MATERIAL_ADOPTION_BLOCKED"),
                          "error": str(error)}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
