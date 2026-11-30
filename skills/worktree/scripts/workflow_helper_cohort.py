"""Adopt a reviewed helper basis for an entirely stopped, unchanged task cohort.

Publication fences dispatch before touching any task projection. Only this
producer replays an incomplete intent; ordinary readers never waive that fence.
No worker launch, recovery authorization, attempt, result or repair is produced.
"""
from contextlib import ExitStack
from pathlib import Path

from workflow_state import try_lock, WorkflowError, digest, lock, read, stable, write
from workflow_impact import canonical_digest as basis_digest
import workflow_support_revision as support

MANIFEST = "workflow/stopped-helper-cohort-v1"
INTENT = "workflow/stopped-helper-cohort-intent-v1"
CURRENT = "workflow/stopped-helper-cohort-current-v1"
PUBLISHED = "workflow/stopped-helper-cohort-published-v1"
MEMBER = "workflow/stopped-helper-cohort-member-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("HELPER_COHORT_INVALID", message)


def _root(run):
    return run / "helper-cohorts"


def _exists(path):
    return path.exists() or path.is_symlink()


def _hash(value):
    return isinstance(value, str) and support.HASH.fullmatch(value) is not None


def _path(run, value, parent, *, direct=False):
    require(isinstance(value, (str, Path)), "cohort evidence path is invalid")
    path = Path(value)
    require(path.is_absolute() and ".." not in path.parts and str(path) == str(value)
            and path.suffix == ".json" and path.is_relative_to(parent)
            and (not direct or path.parent == parent), "cohort evidence escaped its owner")
    require(path.is_relative_to(run), "cohort evidence belongs to another run")
    return path


def _manifest(run, path):
    import workflow_execution as e
    path = _path(run, path, run / "context")
    value = read(path)
    require(set(value) == {"schema", "executions", "terminations"} and value["schema"] == MANIFEST,
            "stopped cohort manifest schema is invalid")
    rows, stops = value["executions"], value["terminations"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 32
            and isinstance(stops, list) and 1 <= len(stops) <= 64, "stopped cohort exceeds its bounds")
    executions, members = set(), set()
    for row in rows:
        require(isinstance(row, dict) and set(row) == {
            "execution_id", "wave_id", "classification_id", "dispatch_id", "review_path"},
            "cohort execution entry is invalid")
        execution, wave = row["execution_id"], row["wave_id"]
        e._require_id(execution, e.EXECUTION_ID_RE, "execution ID")
        e._require_id(wave, e.WAVE_ID_RE, "wave ID")
        require(execution not in executions and _hash(row["classification_id"]) and _hash(row["dispatch_id"]),
                "cohort execution or authority identity is duplicated or invalid")
        executions.add(execution)
        _path(run, row["review_path"], run / "context")
    waves = {(row["execution_id"], row["wave_id"]) for row in rows}
    for row in stops:
        require(isinstance(row, dict) and set(row) == {
            "execution_id", "wave_id", "task_id", "termination_path"}, "cohort termination entry is invalid")
        key = row["execution_id"], row["wave_id"], row["task_id"]
        require(key[:2] in waves and key not in members, "cohort termination is foreign or duplicated")
        e._require_id(key[2], e.TASK_ID_RE, "task ID")
        members.add(key)
        _path(run, row["termination_path"], e.execution_dir(run, key[0]) / "terminations", direct=True)
    require({key[0] for key in members} == executions, "cohort execution has no stopped members")
    return value


def _basis_pointer(execution, sha):
    return {"schema": "workflow/execution-basis-pointer-v2", "path": f"bases/{execution}/{sha}.json", "sha256": sha}


def _member_id(intent, member):
    return digest({"cohort_id": intent["cohort_id"], "member": member["key"]})


def _current(intent):
    return {"schema": CURRENT, "cohort_id": intent["cohort_id"], "intent_sha256": digest(intent)}


def _published(intent):
    return {"schema": PUBLISHED, "cohort_id": intent["cohort_id"], "intent_sha256": digest(intent)}


def _load_intent(run, identity):
    require(_hash(identity), "cohort identity is invalid")
    value = read(_root(run) / identity / "intent.json")
    require(set(value) == {"schema", "cohort_id", "run_dir", "manifest_path", "manifest", "manifest_sha256",
                           "coordinator_session_sha256", "snapshot"}
            and value["schema"] == INTENT and value["run_dir"] == str(run)
            and value["cohort_id"] == identity
            and digest({k: v for k, v in value.items() if k != "cohort_id"}) == identity
            and digest(value["manifest"]) == value["manifest_sha256"], "immutable cohort intent changed")
    snapshot = value["snapshot"]
    require(isinstance(snapshot, dict) and set(snapshot) == {
        "run_sha256", "objective_sha256", "inventory", "active", "reserved", "executions", "members",
        "current_pointer"}
        and isinstance(snapshot["executions"], list) and 1 <= len(snapshot["executions"]) <= 32
        and isinstance(snapshot["members"], list) and 1 <= len(snapshot["members"]) <= 64,
        "immutable cohort snapshot is invalid")
    require(len(stable(value)) <= 4 * 1024 * 1024, "cohort intent exceeds its private state bound")
    return value


def require_ready(run):
    """Fail closed at every ordinary dispatch while any cohort intent is pending."""
    run = Path(run).absolute()
    root = _root(run)
    for path in root.glob("*/intent.json"):
        intent = _load_intent(run, path.parent.name)
        marker = path.parent / "published.json"
        require(_exists(marker) and read(marker) == _published(intent),
                "stopped helper cohort publication is incomplete; replay its exact adoption")
    pointer = root / "current.json"
    if _exists(pointer):
        selected = read(pointer)
        intent = _load_intent(run, selected.get("cohort_id"))
        require(selected == _current(intent)
                and read(root / intent["cohort_id"] / "published.json") == _published(intent),
                "current stopped helper cohort is not completely published")


def _inventory_snapshot(run):
    """Freeze the global allocation and native ownership records, not projections."""
    patterns = ("execution/*/coordinator.json", "execution/*/waves/*.json",
                "resource-reservations/*.json", "execution/*/sessions/*.json",
                "factory/sessions/*.json", "factory/native-launches/*.json")
    records = {str(path.relative_to(run)): digest(read(path))
               for pattern in patterns for path in sorted(run.glob(pattern))}
    from workflow_objectives import validate_run
    if validate_run(run)[0].get("shared_admission"):
        from workflow_projects import _capacity
        row = _capacity(run.parent.parent.parent)[1]["runs"].get(str(run))
        require(row is not None and row.get("admitted"), "cohort shared allocation owner is absent")
        require(not any(key.startswith("diagnostic/") for key in row["workers"]),
                "cohort cannot omit a diagnostic allocation")
        records["shared_allocation"] = {"workers": row["workers"], "worktrees": row["worktrees"]}
    return records


def _owner(run, session):
    from workflow_objectives import authorize_coordinator, TERMINAL
    owner, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
    require(owner.get("fence") is None and owner["status"] not in TERMINAL,
            "stopped cohort requires the current unfenced run")
    if owner.get("shared_admission"):
        from workflow_projects import get
        entry = get(run)
        require(entry is not None and entry["state"] == "allocated", "cohort project allocation is fenced")
    return owner, objective


def _quiescent(run):
    from workflow_resources import active_leases
    from workflow_validation import require_quiescent
    require_quiescent(run)
    require(not active_leases(run), "stopped cohort requires all runtime leases released")


def _candidate(run, coordinator, assignment):
    import workflow_execution as e
    from workflow_resources import require_released
    integration, worker = Path(coordinator["integration_worktree"]), Path(assignment["worktree"])
    for path, head, branch, common in (
        (integration, coordinator["integration_head"], coordinator["integration_branch"], coordinator["git_common_dir"]),
        (worker, assignment["base_head"], assignment["branch"], assignment["git_common_dir"]),
    ):
        require(e.head(path) == head and e.branch(path) == branch and str(e.git_common_dir(path)) == common,
                "cohort Git identity changed")
    require(e.clean(integration), "cohort integration worktree is dirty")
    e._verify_worker_paths(worker, e._working_paths(worker),
                           tuple(e.WriteClaim(**row) for row in assignment["write_claims"]),
                           assignment["project_scope"], run)
    require_released(run, assignment)
    return support._candidate(coordinator, assignment)


def _authority_records(run, execution, authority):
    rc = support._repair_owner()
    root = rc._repair_root(run, execution)
    paths = [rc._event_path(run, execution, authority["event_id"]),
             rc._classification_path(run, execution, authority["classification_id"]),
             root / "dispatches" / (authority["dispatch_id"] + ".json")]
    if authority.get("diagnosis_id"):
        paths.append(rc._diagnosis_path(run, execution, authority["diagnosis_id"]))
    return {str(path.relative_to(run)): digest(read(path)) for path in paths}


def _new_snapshot(run, manifest, owner, objective):
    import workflow_execution as e
    from workflow_task_claims import inventory
    from workflow_reconcile import observe_termination
    from workflow_worker_results import read_receipt
    _tasks, active, reserved, waves = inventory(run)
    keys = {(row["execution_id"], row["wave_id"], row["task_id"]) for row in manifest["terminations"]}
    require(active == keys and reserved <= active and 1 <= len(active) <= 64,
            "manifest must include every active and reserved writer, with no unstarted reservation")
    snapshot = {"run_sha256": digest(owner), "objective_sha256": digest(objective),
                "inventory": _inventory_snapshot(run), "active": sorted(map(list, active)),
                "reserved": sorted(map(list, reserved)), "executions": [], "members": [],
                "current_pointer": read(_root(run) / "current.json")
                if _exists(_root(run) / "current.json") else None}
    terminations = {(row["execution_id"], row["wave_id"], row["task_id"]): row["termination_path"]
                    for row in manifest["terminations"]}
    for entry in sorted(manifest["executions"], key=lambda row: row["execution_id"]):
        execution, wave = entry["execution_id"], entry["wave_id"]
        record, coordinator = waves[(execution, wave)]
        require(coordinator.get("active_wave") == wave and coordinator.get("status") == "waves_running"
                and not record.get("admitted_task_ids") and not record.get("integrated_task_ids")
                and record.get("status") not in {"integrating", "integrated", "done", "superseded"},
                "cohort cannot adopt an integrated or admitted partial wave")
        authority = support._repair_owner().prepared_validation_authority(
            run, execution, entry["classification_id"], entry["dispatch_id"])
        require(authority["integration_commit"] == coordinator["integration_head"],
                "cohort anchor names another integration candidate")
        members, old_basis = [], None
        anchor = None
        for key in sorted(key for key in active if key[0] == execution):
            path = e.assignment_path(run, *key)
            assignment, state, termination = observe_termination(run, *key, Path(terminations[key]))
            e._validate_assignment_record(assignment)
            e._validate_task_liveness(state)
            require(state["status"] == "running" and state["finish_intent"] is None,
                    "a new cohort requires running unfinished attempts, never an existing pending revision")
            blocked_path, blocked = read_receipt(assignment, state)
            require(blocked["worker_result"]["status"] == "blocked"
                    and blocked["coordinator_session_hash"] == owner["coordinator_session_sha256"]
                    and blocked["termination_path"] == terminations[key]
                    and blocked["termination_sha256"] == digest(termination),
                    "cohort member lacks its current coordinator-observed canonical blocked result")
            basis = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
            require(basis_digest(basis) == assignment["basis_sha256"]
                    and (old_basis is None or old_basis == basis), "cohort member has a foreign or changed basis")
            old_basis = basis
            pointer = support._pointer(run, *key)
            member = {"key": list(key), "old_assignment_path": str(path),
                      "old_assignment_sha256": digest(assignment), "prior_state": state,
                      "old_pointer": read(pointer) if _exists(pointer) else None,
                      "termination_path": terminations[key], "termination_sha256": digest(termination),
                      "blocked_path": str(blocked_path), "blocked_sha256": digest(blocked),
                      "blocked_receipt_sha256": blocked["receipt_sha256"],
                      "candidate": _candidate(run, coordinator, assignment)}
            members.append(member)
            if blocked["receipt_sha256"] == authority["worker_result_receipt_sha256"]:
                require(anchor is None, "cohort authority has multiple anchor members")
                anchor = member, assignment, blocked
        require(anchor is not None and old_basis is not None, "cohort authority does not name a stopped member")
        old_sha = basis_digest(old_basis)
        pointer_path = run / "objective-impact/execution" / (execution + ".json")
        require(read(pointer_path) == _basis_pointer(execution, old_sha)
                and authority["fingerprints"].get("basis") == "sha256:" + old_sha,
                "cohort anchor does not bind the currently selected old basis")
        new_basis = support._basis(run, execution, coordinator, old_basis)
        review = support._review(run, Path(entry["review_path"]), old_basis, new_basis,
                                 anchor[1], anchor[2], anchor[0]["candidate"])
        snapshot["executions"].append({"execution_id": execution, "wave_id": wave,
            "coordinator": coordinator, "wave": record, "old_basis_sha256": old_sha,
            "new_basis_sha256": basis_digest(new_basis), "review": review,
            "review_path": entry["review_path"], "adoption_authority": authority,
            "authority_records": _authority_records(run, execution, authority), "anchor_key": anchor[0]["key"]})
        snapshot["members"].extend(members)
    return snapshot


def _execution(intent, execution):
    rows = [row for row in intent["snapshot"]["executions"] if row["execution_id"] == execution]
    require(len(rows) == 1, "cohort member execution is missing or duplicated")
    return rows[0]


def _records(run, intent, member):
    import workflow_execution as e
    key = member["key"]
    execution = _execution(intent, key[0])
    old = read(Path(member["old_assignment_path"]))
    require(digest(old) == member["old_assignment_sha256"], "cohort original assignment changed")
    new = {**old, "basis_sha256": execution["new_basis_sha256"]}
    new["assignment_digest"] = e.sha256_json({k: v for k, v in new.items() if k != "assignment_digest"})
    identity = _member_id(intent, member)
    member_intent = {"schema": MEMBER, "cohort_id": intent["cohort_id"],
                     "cohort_intent_sha256": digest(intent), "member_id": identity, "key": key}
    receipt = {"schema": support.SCHEMA, "kind": "stopped-cohort", "revision_id": identity,
               "cohort_id": intent["cohort_id"], "member_id": identity,
               "cohort_intent_sha256": digest(intent), "run_dir": str(run),
               "execution_id": key[0], "wave_id": key[1], "task_id": key[2],
               "old_assignment_path": member["old_assignment_path"],
               "old_assignment_sha256": member["old_assignment_sha256"], "new_assignment_sha256": digest(new),
               "old_basis_sha256": execution["old_basis_sha256"], "new_basis_sha256": execution["new_basis_sha256"],
               "prior_state": member["prior_state"], "termination_path": member["termination_path"],
               "termination_sha256": member["termination_sha256"],
               "blocked_receipt_sha256": member["blocked_receipt_sha256"],
               "coordinator_session_hash": intent["coordinator_session_sha256"],
               "candidate": member["candidate"], "review": execution["review"],
               "adoption_authority": execution["adoption_authority"]}
    receipt["receipt_sha256"] = digest(receipt)
    return old, new, member_intent, receipt


def _selected(receipt):
    return {"schema": support.POINTER, "revision_id": receipt["revision_id"],
            "receipt_sha256": receipt["receipt_sha256"]}


def _immutable_member(run, intent, member, *, staged=True):
    """Verify retained sources directly; never recurse through assignment selection."""
    import workflow_execution as e
    from workflow_worker_results import read_receipt
    execution = _execution(intent, member["key"][0])
    old, new, _member_intent, receipt = _records(run, intent, member)
    key = tuple(member["key"])
    original = e.execution_dir(run, key[0]) / "assignments" / key[1] / (key[2] + ".json")
    path = Path(member["old_assignment_path"])
    require(path == original or (path == support._root(run, key[0]) / path.parent.name / "assignment.json"
                                and _hash(path.parent.name)), "cohort prior assignment escaped its owner")
    e._validate_assignment_record(old)
    if staged:
        # The successor is derived exactly from the validated old assignment.
        # Its normal validator reads the new immutable basis, so invoke it only
        # after staging, before any selected assignment or task projection.
        e._validate_assignment_record(new)
    e._validate_task_liveness(member["prior_state"])
    require(member["prior_state"]["status"] == "running" and member["prior_state"]["finish_intent"] is None
            and old["run_dir"] == str(run)
            and tuple(old[name] for name in ("execution_id", "wave_id", "task_id")) == key
            and old["basis_sha256"] == execution["old_basis_sha256"], "cohort frozen task ownership changed")
    blocked_path, blocked = read_receipt(old, member["prior_state"])
    require(str(blocked_path) == member["blocked_path"] and digest(blocked) == member["blocked_sha256"]
            and blocked["receipt_sha256"] == member["blocked_receipt_sha256"]
            and blocked["worker_result"]["status"] == "blocked"
            and blocked["termination_path"] == member["termination_path"]
            and blocked["termination_sha256"] == member["termination_sha256"]
            and blocked["coordinator_session_hash"] == intent["coordinator_session_sha256"],
            "cohort immutable stopped evidence changed")
    old_basis = read(run / "bases" / key[0] / (execution["old_basis_sha256"] + ".json"))
    require(basis_digest(old_basis) == execution["old_basis_sha256"], "cohort old basis changed")
    return old, new, receipt, blocked


def historical_member(run, receipt, old, new):
    """Authenticate immutable published membership after arbitrary later recovery."""
    run = Path(run).absolute()
    require(receipt.get("kind") == "stopped-cohort", "receipt is not a stopped cohort revision")
    intent = _load_intent(run, receipt.get("cohort_id"))
    require(read(_root(run) / intent["cohort_id"] / "published.json") == _published(intent),
            "cohort publication is incomplete")
    members = [row for row in intent["snapshot"]["members"] if _member_id(intent, row) == receipt.get("revision_id")]
    require(len(members) == 1, "cohort receipt lacks an exact unique member")
    member = members[0]
    expected_old, expected_new, expected_receipt, _ = _immutable_member(run, intent, member)
    require(old == expected_old and new == expected_new and receipt == expected_receipt,
            "cohort member differs from its immutable intent")
    execution = _execution(intent, receipt["execution_id"])
    old_basis = read(run / "bases" / receipt["execution_id"] / (receipt["old_basis_sha256"] + ".json"))
    new_basis = read(run / "bases" / receipt["execution_id"] / (receipt["new_basis_sha256"] + ".json"))
    require(basis_digest(new_basis) == receipt["new_basis_sha256"]
            and support._helper_delta(old_basis, new_basis) == execution["review"]["files"],
            "cohort immutable reviewed helper delta changed")
    anchor = next((row for row in intent["snapshot"]["members"] if row["key"] == execution["anchor_key"]), None)
    require(anchor is not None, "cohort anchor is absent")
    anchor_old, _, _, anchor_blocked = _immutable_member(run, intent, anchor)
    require(support._review(run, Path(execution["review_path"]), old_basis, new_basis,
                            anchor_old, anchor_blocked, anchor["candidate"]) == execution["review"],
            "cohort anchor review changed")
    require(_authority_records(run, receipt["execution_id"], execution["adoption_authority"])
            == execution["authority_records"], "cohort immutable counted authority changed")
    root = support._root(run, receipt["execution_id"]) / receipt["revision_id"]
    require(read(root / "intent.json") == _records(run, intent, member)[2]
            and read(root / "assignment.json") == new and read(root / "receipt.json") == receipt
            and read(root / "published.json") == {"receipt_sha256": receipt["receipt_sha256"]},
            "cohort member publication changed")
    return member


def pending_context(run, new_assignment, state):
    """Return old stopped evidence only for the exact published pending member."""
    import workflow_execution as e
    from workflow_objectives import validate_run, TERMINAL
    from workflow_validation import require_quiescent
    run = Path(run).absolute()
    require_ready(run)
    owner, _ = validate_run(run, owner="agentic-sdlc")
    require(owner.get("fence") is None and owner["status"] not in TERMINAL,
            "cohort pending context requires the current unfenced run")
    key = tuple(new_assignment[name] for name in ("execution_id", "wave_id", "task_id"))
    selected = read(support._pointer(run, *key))
    root = support._root(run, key[0]) / selected["revision_id"]
    receipt = read(root / "receipt.json")
    old = read(Path(receipt["old_assignment_path"]))
    member = historical_member(run, receipt, old, new_assignment)
    require(selected == _selected(receipt)
            and state == {**member["prior_state"], "status": support.PENDING}
            and read(e.task_path(run, *key)) == state
            and owner["coordinator_session_sha256"] == receipt["coordinator_session_hash"]
            and read(run / "objective-impact/execution" / (key[0] + ".json"))
                == _basis_pointer(key[0], new_assignment["basis_sha256"]),
            "cohort pending ownership or selected basis changed")
    coordinator = e._load_coordinator(run, key[0])
    require_quiescent(run, key[0], wave_id=key[1], task_id=key[2])
    require(_candidate(run, coordinator, old) == member["candidate"], "cohort pending candidate changed")
    basis = read(run / "bases" / key[0] / (new_assignment["basis_sha256"] + ".json"))
    require(support._basis(run, key[0], coordinator, basis) == basis,
            "cohort pending execution basis is no longer current")
    from workflow_worker_results import read_receipt
    _, blocked = read_receipt(old, member["prior_state"])
    return {"old_assignment": old, "prior_state": member["prior_state"], "blocked": blocked,
            "termination": read(Path(member["termination_path"])), "receipt": receipt,
            "cohort_id": receipt["cohort_id"]}


def _recheck(run, intent, owner, objective, *, staged=True):
    """Exact producer replay accepts only original or this intent's projections."""
    import workflow_execution as e
    snapshot = intent["snapshot"]
    require(digest(owner) == snapshot["run_sha256"] and digest(objective) == snapshot["objective_sha256"]
            and owner["coordinator_session_sha256"] == intent["coordinator_session_sha256"]
            and _inventory_snapshot(run) == snapshot["inventory"], "cohort global ownership or allocation changed")
    _quiescent(run)
    bases = {}
    for execution in snapshot["executions"]:
        key = execution["execution_id"]
        from workflow_unresolved_recovery import require_execution_open
        require_execution_open(run, key)
        require(e._load_coordinator(run, key) == execution["coordinator"]
                and read(e.wave_path(run, key, execution["wave_id"])) == execution["wave"],
                "cohort wave or coordinator changed")
        authority = execution["adoption_authority"]
        require(support._repair_owner().prepared_validation_authority(
            run, key, authority["classification_id"], authority["dispatch_id"]) == authority
            and _authority_records(run, key, authority) == execution["authority_records"],
            "cohort current counted authority changed")
        old = read(run / "bases" / key / (execution["old_basis_sha256"] + ".json"))
        require(basis_digest(old) == execution["old_basis_sha256"], "cohort original basis changed")
        new = support._basis(run, key, execution["coordinator"], old)
        require(basis_digest(new) == execution["new_basis_sha256"]
                and support._helper_delta(old, new) == execution["review"]["files"],
                "cohort helper or product contract drifted")
        require(read(run / "objective-impact/execution" / (key + ".json")) in (
            _basis_pointer(key, execution["old_basis_sha256"]), _basis_pointer(key, execution["new_basis_sha256"])),
            "cohort execution basis has a foreign projection")
        bases[key] = new
    for member in snapshot["members"]:
        key = tuple(member["key"])
        old, _new, receipt, blocked = _immutable_member(run, intent, member, staged=staged)
        execution = _execution(intent, key[0])
        state = read(e.task_path(run, *key))
        require(state in (member["prior_state"], {**member["prior_state"], "status": support.PENDING}),
                "cohort worker state drifted")
        pointer = support._pointer(run, *key)
        selected = read(pointer) if _exists(pointer) else None
        require(selected in (member["old_pointer"], _selected(receipt)), "cohort assignment pointer is foreign")
        require(_candidate(run, execution["coordinator"], old) == member["candidate"],
                "cohort worker candidate or claims changed")
        if member["key"] == execution["anchor_key"]:
            old_basis = read(run / "bases" / key[0] / (execution["old_basis_sha256"] + ".json"))
            require(support._review(run, Path(execution["review_path"]), old_basis, bases[key[0]],
                                    old, blocked, member["candidate"]) == execution["review"],
                    "cohort reviewed anchor changed")
    return bases


def _summary(run, intent, status):
    members = []
    for member in intent["snapshot"]["members"]:
        _, new, _, receipt = _records(run, intent, member)
        members.append({"execution_id": receipt["execution_id"], "wave_id": receipt["wave_id"],
                        "task_id": receipt["task_id"], "revision_id": receipt["revision_id"],
                        "assignment_digest": new["assignment_digest"], "basis_sha256": new["basis_sha256"]})
    return {"status": status, "cohort_id": intent["cohort_id"],
            "execution_ids": [row["execution_id"] for row in intent["snapshot"]["executions"]], "members": members}


def adopt(run, manifest_path, session):
    """Publish one immutable helper adoption, or replay precisely its stopped cut."""
    import workflow_execution as e
    run = Path(run).absolute()
    manifest_path = Path(manifest_path).absolute()
    with lock(run.parent), ExitStack() as stack:
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers")
        owner, objective = _owner(run, session)
        manifest = _manifest(run, manifest_path)
        for execution in sorted(row["execution_id"] for row in manifest["executions"]):
            stack.enter_context(try_lock(e.execution_dir(run, execution)))
            stack.enter_context(lock(support._repair_owner()._repair_root(run, execution)))
        candidates = []
        pending = []
        for path in _root(run).glob("*/intent.json"):
            existing = _load_intent(run, path.parent.name)
            if (existing["manifest_path"] == str(manifest_path) and existing["manifest"] == manifest
                    and existing["coordinator_session_sha256"] == owner["coordinator_session_sha256"]):
                candidates.append(existing)
            if not _exists(path.parent / "published.json"):
                pending.append(existing["cohort_id"])
        require(len(candidates) <= 1, "manifest ambiguously names multiple cohorts")
        intent = candidates[0] if candidates else None
        require(not pending or intent is not None and pending == [intent["cohort_id"]],
                "another stopped cohort owns an incomplete publication")
        if intent is not None and _exists(_root(run) / intent["cohort_id"] / "published.json"):
            for member in intent["snapshot"]["members"]:
                old, new, _, receipt = _records(run, intent, member)
                historical_member(run, receipt, old, new)
            return _summary(run, intent, "already_published")
        if intent is None:
            require_ready(run)
            _quiescent(run)
            snapshot = _new_snapshot(run, manifest, owner, objective)
            intent = {"schema": INTENT, "run_dir": str(run), "manifest_path": str(manifest_path),
                      "manifest": manifest, "manifest_sha256": digest(manifest),
                      "coordinator_session_sha256": owner["coordinator_session_sha256"], "snapshot": snapshot}
            intent["cohort_id"] = digest(intent)
        else:
            require(_manifest(run, manifest_path) == intent["manifest"], "cohort manifest changed")
        bases = _recheck(run, intent, owner, objective, staged=False)
        root = _root(run) / intent["cohort_id"]
        current_path = _root(run) / "current.json"
        selected = read(current_path) if _exists(current_path) else None
        require(selected in (intent["snapshot"]["current_pointer"], _current(intent)),
                "cohort current pointer is neither its original nor owned projection")
        artifacts = [(root / "intent.json", intent)]
        for execution, basis in bases.items():
            artifacts.append((run / "bases" / execution / (basis_digest(basis) + ".json"), basis))
        member_records = []
        for member in intent["snapshot"]["members"]:
            _, assignment, member_intent, receipt = _records(run, intent, member)
            target = support._root(run, receipt["execution_id"]) / receipt["revision_id"]
            artifacts.extend([(target / "intent.json", member_intent), (target / "assignment.json", assignment),
                              (target / "receipt.json", receipt)])
            member_records.append((member, receipt, target))
        for path, value in artifacts:
            support._check_existing(path, value)
        for _, receipt, target in member_records:
            support._check_existing(target / "published.json", {"receipt_sha256": receipt["receipt_sha256"]})
        support._check_existing(root / "published.json", _published(intent))
        require(_manifest(run, manifest_path) == manifest, "cohort manifest changed before publication")
        support._put(root / "intent.json", intent)
        write(current_path, _current(intent))
        # Dispatch is fenced from the intent onward. Stage every immutable member
        # before projecting any task or execution pointer.
        for path, value in artifacts[1:]:
            support._put(path, value)
        require(_recheck(run, intent, *_owner(run, session)) == bases,
                "stopped cohort changed while staging its immutable members")
        for member, _, _ in member_records:
            write(e.task_path(run, *member["key"]), {**member["prior_state"], "status": support.PENDING})
        for member, receipt, _ in member_records:
            write(support._pointer(run, *member["key"]), _selected(receipt))
        for execution, basis in bases.items():
            write(run / "objective-impact/execution" / (execution + ".json"),
                  _basis_pointer(execution, basis_digest(basis)))
        for _, receipt, target in member_records:
            support._put(target / "published.json", {"receipt_sha256": receipt["receipt_sha256"]})
        support._put(root / "published.json", _published(intent))
        return _summary(run, intent, "published")
