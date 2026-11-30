"""Prospective admitted content, never transferred acceptance or arbitrary restore.

The TEST owner captures live proof before supersession. Readers subsequently use
only its immutable pack. Materialization and abort run synchronously under the
existing project/execution lock; no child writer may outlive that critical section.
"""
from dataclasses import fields
from pathlib import Path, PurePosixPath
import base64
import hashlib
import json
import os
import re
import stat
import tempfile

from workflow_state import WorkflowError, digest, read, stable, write


HEADER = "Candidate preservation SHA256"
SCHEMA = "workflow/admitted-candidate-v1"
PLAN = "workflow/candidate-preservation-plan-v1"
INTENT = "workflow/candidate-materialization-v1"
HASH = re.compile(r"[a-f0-9]{64}\Z")
MAX_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 10000


class Ineligible(Exception):
    """A valid donor can use ordinary fresh implementation without this optimization."""


def eligible(condition, message):
    if not condition:
        raise Ineligible(message)


def require(condition, message):
    if not condition:
        raise WorkflowError("CANDIDATE_PRESERVATION_INVALID", message)


def _engine():
    import workflow_execution
    return workflow_execution


def _raw(path, limit=4 * 1024 * 1024):
    from workflow_revision_retirement import _bytes
    _engine()._reject_symlink_components(path, "candidate preservation input")
    return _bytes(path, limit)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _screen(raw):
    from workflow_security import contains_sensitive
    eligible(not contains_sensitive(raw.decode("utf-8", errors="replace")),
             "donor contains sensitive content")


def _path(name):
    require(isinstance(name, str) and name and "\\" not in name, "invalid preserved path")
    value = PurePosixPath(name)
    require(value.parts and not value.is_absolute() and value.as_posix() == name
            and all(part not in {".", ".."} and part.casefold() != ".git" for part in value.parts),
            "preserved path escapes its owner")
    return value


def _root(run, execution):
    e = _engine()
    e._require_id(execution, e.EXECUTION_ID_RE, "execution")
    return e.execution_dir(run, execution) / "candidate-preservation"


def _save(path, value):
    if path.exists():
        require(read(path) == value, "immutable preservation record changed")
    else:
        write(path, value, exclusive=True)
    return value


def _binary(path, data, mode=0o600):
    """Publish bounded private bytes before any target mutation."""
    require(len(data) <= MAX_BYTES, "preserved object exceeds its bound")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        require(_raw(path, MAX_BYTES) == data, "preserved object changed")
        return
    descriptor, temporary = tempfile.mkstemp(prefix=".object-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        _engine()._fsync_directory(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _oid(kind, raw, algorithm):
    require(algorithm in {"sha1", "sha256"}, "unsupported Git object format")
    return hashlib.new(algorithm, kind.encode() + b" " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def _tree(raw, algorithm):
    width = 20 if algorithm == "sha1" else 32
    result, position = {}, 0
    while position < len(raw):
        space, end = raw.find(b" ", position), raw.find(b"\0", position)
        require(position < space < end and end + 1 + width <= len(raw), "malformed packed tree")
        try:
            mode, name = raw[position:space].decode(), raw[space + 1:end].decode("utf-8")
        except UnicodeError as error:
            raise WorkflowError("CANDIDATE_PRESERVATION_INVALID", "unsupported tree name") from error
        require("/" not in name and _path(name).name == name and name not in result,
                "invalid or duplicate packed tree entry")
        require(mode in {"40000", "100644", "100755", "120000", "160000"}, "unsupported tree mode")
        result[name] = {"mode": mode, "oid": raw[end + 1:end + 1 + width].hex()}
        position = end + 1 + width
    return result


def _leaves(tree, algorithm, object_reader, *, capturing=False):
    result, pending, count = {}, [("", tree)], 0
    bounded = eligible if capturing else require
    while pending:
        prefix, identity = pending.pop()
        count += 1
        bounded(count <= MAX_ENTRIES and len(PurePosixPath(prefix).parts) <= 64, "packed tree exceeds its bound")
        for name, row in _tree(object_reader(identity, "tree"), algorithm).items():
            path = prefix + name
            _path(path)
            if row["mode"] == "40000":
                pending.append((path + "/", row["oid"]))
            else:
                require(path not in result, "packed tree contains duplicate paths")
                bounded(len(result) < MAX_ENTRIES, "packed tree inventory exceeds its bound")
                result[path] = row
    return result


def _commit(raw):
    header, separator, _message = raw.partition(b"\n\n")
    require(separator, "packed commit lacks its header")
    trees = [line[5:].decode("ascii") for line in header.splitlines() if line.startswith(b"tree ")]
    parents = [line[7:].decode("ascii") for line in header.splitlines() if line.startswith(b"parent ")]
    require(len(trees) == 1, "packed commit tree is ambiguous")
    return trees[0], parents


def _objects(repo, base, head):
    from workflow_revision_retirement import _git_bytes
    algorithm = _engine().git(repo, ["rev-parse", "--show-object-format"], "read object format")
    values, total = {}, 0
    def get(identity, kind):
        nonlocal total
        require(re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", identity), "invalid object identity")
        if identity not in values:
            raw = _git_bytes(repo, "cat-file", kind, identity)
            total += len(raw)
            eligible(total <= MAX_BYTES and len(values) < MAX_ENTRIES, "donor object pack exceeds its bound")
            require(_oid(kind, raw, algorithm) == identity, "donor object identity changed")
            _screen(raw)
            values[identity] = (kind, raw)
        require(values[identity][0] == kind, "object type differs")
        return values[identity][1]
    before_tree, _ = _commit(get(base, "commit"))
    after_tree, parents = _commit(get(head, "commit"))
    require(parents == [base], "donor is not one direct-child commit")
    before = _leaves(before_tree, algorithm, get, capturing=True)
    after = _leaves(after_tree, algorithm, get, capturing=True)
    eligible(all(row["mode"] in {"100644", "100755"} for row in (*before.values(), *after.values())),
             "initial preservation requires regular-file candidates")
    delta = {name: {"before": before.get(name), "after": after.get(name)}
             for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)}
    require(delta, "donor has no committed implementation")
    eligible(all(not any(part.casefold() in {".codex", ".claude"} for part in PurePosixPath(name).parts)
                 for name in delta), "donor changes private agent metadata")
    for change in delta.values():
        for row in change.values():
            if row is not None:
                require(row["mode"] in {"100644", "100755"}, "donor delta is not regular-file content")
                get(row["oid"], "blob")
    return algorithm, values, delta


def _record(run, path, records):
    path = Path(path)
    relative = str(path.relative_to(run))
    _path(relative)
    raw = _raw(path)
    _screen(raw)
    records[relative] = {"sha256": _sha(raw), "data": base64.b64encode(raw).decode()}
    return relative


def capture(run, execution, revision, wave_id, test_files):
    """Called only by TEST prepare before its first reconciliation write."""
    e = _engine()
    from workflow_factory import active
    from workflow_task_claims import _assignment
    from workflow_task_acceptance import verify_task, policy_path, _task_key, _root as acceptance_root
    from workflow_validation import plan_path
    from workflow_worker_results import read_receipt
    from workflow_validation_revision import _stopped_test_member
    if not active(run):
        return {}
    wave = read(e.wave_path(run, execution, wave_id))
    donors, total = {}, 0
    for task in wave["admitted_task_ids"]:
        state = read(e.task_path(run, execution, wave_id, task))
        assignment = _assignment(run, (execution, wave_id, task), state)
        # Authenticate the current typed selector before considering eligibility.
        # Revised or recursively preserved donors need a different full proof
        # closure; ordinary fresh implementation remains available for them.
        selected = e.assignment_path(run, execution, wave_id, task)
        original = e.execution_dir(run, execution) / "assignments" / wave_id / (task + ".json")
        if selected != original or assignment.get("candidate_preservation") is not None:
            continue
        criteria = assignment["task_acceptance"]["criteria"]
        if (state["task"]["diagnosis_id"] is not None or state["task"]["regression_oracle"] is not None
                or not any(c["purpose"] == "implementation" and c["disposition"] == "check" for c in criteria)):
            continue
        _stopped_test_member(run, (execution, wave_id, task), state)
        result = read(e.result_path(run, execution, wave_id, task))
        if result["status"] != "implemented":
            continue
        native_path, native = read_receipt(assignment, state)
        from workflow_native_launch import _path as launch_path, claim
        reservation_path = launch_path(run, state["worker_session_hash"])
        reservation = read(reservation_path)
        claim(run, assignment, state, state["worker_session_hash"], recovery_attempt=reservation["recovery_attempt"])
        require(verify_task(assignment, state["attempt"], result["tree"]) == result["task_acceptance_receipt_sha256"],
                "donor lacks exact produced acceptance")
        from workflow_revision_retirement import ArchiveIneligible
        try:
            algorithm, objects, delta = _objects(Path(assignment["worktree"]), assignment["base_head"], result["head"])
        except (Ineligible, ArchiveIneligible):
            continue
        require(set(delta) == set(result["changed_paths"]), "donor delta differs from admitted result")
        claims = tuple(e.WriteClaim(**row) for row in assignment["write_claims"])
        e._verify_worker_paths(Path(assignment["worktree"]), list(delta), claims, assignment["project_scope"], run)
        if any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in delta for b in test_files):
            continue
        directory = _root(run, execution) / "donors" / revision / task
        records, roles = {}, {}
        basis = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
        plan = Path(basis["plan_path"])
        acceptance_index = acceptance_root(run) / "tasks" / (_task_key(assignment, state["attempt"]) + ".json")
        acceptance = Path(read(acceptance_index)["path"])
        accepted = read(acceptance)
        inputs = {
            "assignment": selected, "basis": run / "bases" / execution / (assignment["basis_sha256"] + ".json"),
            "result": e.result_path(run, execution, wave_id, task), "native": native_path,
            "native_reservation": reservation_path,
            "session_claim": run / "factory/sessions" / (state["worker_session_hash"] + ".json"),
            "termination": Path(native["termination_path"]),
            "admission": e.execution_dir(run, execution) / "admissions" / (task + ".json"),
            "acceptance_index": acceptance_index, "acceptance": acceptance,
            "produced": acceptance.with_suffix(".produced.json"),
            "operation": acceptance_root(run) / "operations" / (accepted["operation"] + ".json"),
            "plan": plan, "policy": policy_path(plan), "validation": plan_path(plan),
        }
        try:
            for role, path in inputs.items():
                roles[role] = _record(run, path, records)
        except Ineligible:
            continue
        inventory = {identity: {"kind": kind, "sha256": _sha(raw), "size": len(raw)}
                     for identity, (kind, raw) in objects.items()}
        value = {"schema": SCHEMA, "execution_id": execution, "wave_id": wave_id, "task_id": task,
                 "revision_id": revision, "state": state, "roles": roles, "records": records,
                 "lineage": [], "object_format": algorithm, "objects": inventory, "delta": delta}
        try:
            _screen(stable(value))
        except Ineligible:
            continue
        size = sum(len(raw) for _kind, raw in objects.values()) + len(stable(value))
        if total + size > MAX_BYTES or len(stable(value)) > 4 * 1024 * 1024:
            continue
        total += size
        for identity, (_kind, raw) in objects.items():
            _binary(directory / "objects" / identity, raw)
        _save(directory / "donor.json", value)
        donors[task] = {"path": str((directory / "donor.json").relative_to(run)), "sha256": digest(value)}
    return donors


def _unpack(run, reference):
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"}, "invalid donor reference")
    path = run / _path(reference["path"])
    value = read(path)
    require(value.get("schema") == SCHEMA and digest(value) == reference["sha256"]
            and path == _root(run, value["execution_id"]) / "donors" / value["revision_id"] / value["task_id"] / "donor.json"
            and HASH.fullmatch(value["revision_id"]), "donor escaped its prospective owner")
    require(len(value["records"]) <= 256 and len(value["objects"]) <= MAX_ENTRIES, "donor proof exceeds its bound")
    decoded, total = {}, 0
    for name, record in value["records"].items():
        raw = base64.b64decode(record["data"], validate=True)
        total += len(raw)
        require(total <= MAX_BYTES and _sha(raw) == record["sha256"]
                and _raw(run / _path(name)) == raw, "retained donor proof changed")
        decoded[name] = raw
    def record(role):
        return json.loads(decoded[value["roles"][role]])
    used = set()
    def object_reader(identity, kind):
        nonlocal total
        require(identity in value["objects"], "donor pack omitted an object")
        item = value["objects"][identity]
        require(item["kind"] == kind and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", identity), "packed object type changed")
        raw = _raw(path.parent / "objects" / identity, MAX_BYTES)
        if identity not in used:
            used.add(identity)
            total += len(raw)
        require(total <= MAX_BYTES and len(raw) == item["size"] and _sha(raw) == item["sha256"]
                and _oid(kind, raw, value["object_format"]) == identity, "packed object bytes changed")
        return raw
    e = _engine()
    a, result, state = record("assignment"), record("result"), value["state"]
    basis, native, terminated = record("basis"), record("native"), record("termination")
    original = e.execution_dir(run, value["execution_id"]) / "assignments" / value["wave_id"] / (value["task_id"] + ".json")
    require(value["lineage"] == [] and run / value["roles"]["assignment"] == original
            and state["assignment_digest"] == a["assignment_digest"]
            and a.get("candidate_preservation") is None, "donor is not a first-generation original assignment")
    require(a["assignment_digest"] == e.sha256_json({k: v for k, v in a.items() if k != "assignment_digest"})
            and result["result_digest"] == e.sha256_json({k: v for k, v in result.items() if k != "result_digest"})
            and e.canonical_digest(basis) == a["basis_sha256"] == result["basis_sha256"]
            and a["run_dir"] == str(run) and a["execution_id"] == value["execution_id"]
            and a["task_id"] == value["task_id"] and a["wave_id"] == value["wave_id"]
            and state["status"] == "finished" and state["result_digest"] == result["result_digest"]
            and state["task_definition_digest"] == e.sha256_json(state["task"])
            and state["attempt"] == result["attempt"] == native["attempt"]
            and state["worker_session_hash"] == result["worker_session_hash"] == native["worker_session_hash"]
            and result["assignment_digest"] == native["assignment_digest"] == a["assignment_digest"]
            and native["basis_sha256"] == a["basis_sha256"]
            and native["receipt_sha256"] == digest({k: v for k, v in native.items() if k != "receipt_sha256"})
            and result["worker_result_receipt_sha256"] == native["receipt_sha256"]
            and native["termination_sha256"] == digest(terminated)
            and terminated["assignment_digest"] == a["assignment_digest"]
            and terminated["worker_session_hash"] == state["worker_session_hash"]
            and terminated["observer_session_hash"] == native["coordinator_session_hash"]
            and terminated["status"] == "terminated" and terminated["native_handle"] and terminated["observation"],
            "packed donor owner identities changed")
    reservation = record("native_reservation")
    require(reservation["schema"] == "workflow/native-launch-v1" and reservation["run_id"] == run.name
            and all(reservation[k] == a[k] for k in ("execution_id", "wave_id", "task_id", "assignment_digest"))
            and reservation["native_session_sha256"] == state["worker_session_hash"]
            and reservation["coordinator_session_sha256"] == native["coordinator_session_hash"]
            and record("session_claim") == {**{k: a[k] for k in ("execution_id", "wave_id", "task_id")},
                                           "worker_session_hash": state["worker_session_hash"]},
            "packed donor native reservation changed")
    require(record("admission") == {"schema": "workflow/result-admission-v1", "task_id": a["task_id"],
            "assignment_digest": a["assignment_digest"], "result_digest": result["result_digest"],
            "termination_sha256": e.sha256_json(terminated), "termination_path": native["termination_path"],
            "basis_sha256": a["basis_sha256"]}, "packed donor admission changed")
    require(state["task"] == next((e._task_json(task) for task in e.parse_locked_plan(decoded[value["roles"]["plan"]].decode())
                                  if task.task_id == value["task_id"]), None), "packed donor task differs from its original plan")
    require(_sha(decoded[value["roles"]["plan"]]) == basis["plan_digest"]
            and e.canonical_digest(record("validation")) == basis["validation_plan_sha256"],
            "packed donor plan or validation changed")
    from workflow_task_acceptance import _passed, _task_key, digest as acceptance_digest, RECEIPT
    accepted, policy = record("acceptance"), a["task_acceptance"]
    criteria = [c for c in policy["criteria"] if c["purpose"] == "implementation" and c["disposition"] == "check"]
    require(criteria and record("policy") == basis["task_acceptance_policy"]
            and basis["task_acceptance_policy_sha256"] == acceptance_digest(record("policy"))
            and record("policy")["tasks"][a["task_id"]] == policy, "packed donor policy changed")
    require(record("produced") == {"sha256": acceptance_digest(accepted)}, "packed donor produced marker changed")
    operation = record("operation")
    # The acceptance owner merges verification into its original operation
    # intent; the authoritative fields are the verified subset.
    require(type(operation) is dict
            and all(operation.get(key) == expected for key, expected in (
                ("status", "verified"), ("target", accepted["target"]),
                ("receipt_sha256", acceptance_digest(accepted)))),
            "packed donor operation changed")
    require(record("acceptance_index") == {"path": str(run / value["roles"]["acceptance"]), "sha256": acceptance_digest(accepted)},
            "packed donor acceptance index changed")
    require(accepted["target"] == {"assignment_digest": a["assignment_digest"], "basis_sha256": a["basis_sha256"],
            "attempt": state["attempt"], "tree": result["tree"], "policy_sha256": acceptance_digest(policy),
            "key": _task_key(a, state["attempt"]), **{k: a[k] for k in ("execution_id", "wave_id", "task_id")}},
            "packed donor acceptance target changed")
    require(accepted["schema"] == RECEIPT and accepted["outcome"] == "passed" and _passed(criteria, accepted["observations"])
            and result["task_acceptance_receipt_sha256"] == acceptance_digest(accepted), "packed donor acceptance outcome changed")
    before_tree, _ = _commit(object_reader(a["base_head"], "commit"))
    tree, parents = _commit(object_reader(result["head"], "commit"))
    require(parents == [a["base_head"]] and tree == result["tree"] and result["status"] == "implemented",
            "packed donor commit changed")
    before = _leaves(before_tree, value["object_format"], object_reader)
    after = _leaves(tree, value["object_format"], object_reader)
    delta = {n: {"before": before.get(n), "after": after.get(n)} for n in sorted(before.keys() | after.keys())
             if before.get(n) != after.get(n)}
    require(delta and delta == value["delta"] and set(delta) == set(result["changed_paths"])
            and all(not any(part.casefold() in {".codex", ".claude"} for part in PurePosixPath(name).parts) for name in delta),
            "packed donor delta changed")
    for change in delta.values():
        for item in change.values():
            if item is not None:
                require(item["mode"] in {"100644", "100755"}, "unsupported donor delta")
                object_reader(item["oid"], "blob")
    require(used == set(value["objects"]), "donor pack contains unrelated objects")
    return value, record, object_reader


def history(run, reference, *, retired=False):
    """Pure historical proof; never reopens a donor checkout or Git object."""
    value, record, objects = _unpack(run, reference)
    execution, revision, task = value["execution_id"], value["revision_id"], value["task_id"]
    from workflow_revision import _read, _directory
    directory = _directory(run, execution, revision, "test")
    prepared = _read(directory / "prepare.json", "workflow/test-revision-prepare-v1")
    sealed = _read(directory / "sealed.json", "workflow/test-revision-sealed-v1")
    commit = _read(directory / "commit.json", "workflow/test-revision-commit-v1")
    a = record("assignment")
    writers = [row for row in prepared["writers"] if row["task_id"] == task]
    require(prepared.get("admitted_candidates", {}).get(task) == reference and len(writers) == 1
            and prepared["execution_id"] == execution and prepared["wave_id"] == value["wave_id"]
            and prepared["revision_id"] == revision and sealed["revision_id"] == revision
            and prepared["parent"] == a["base_head"] and prepared["basis_sha256"] == a["basis_sha256"]
            and prepared["plan_sha256"] == a["plan_digest"]
            and sealed["prepare_sha256"] == prepared["sha256"] and sealed["parent"] == prepared["parent"]
            and all(sealed[k] == commit[k] for k in ("parent", "tree", "message", "prepare_sha256", "review_sha256"))
            and writers[0]["proof"]["assignment_digest"] == a["assignment_digest"]
            and writers[0]["proof"]["prior_status"] == "finished"
            and writers[0]["proof"]["termination_sha256"] == digest(record("termination"))
            and run / _path(writers[0]["proof_path"]) == _engine().execution_dir(run, execution) / "reconciliations" / (value["wave_id"] + "-" + task + ".json")
            and read(run / writers[0]["proof_path"]) == writers[0]["proof"], "donor lacks its exact prospective TEST seal")
    retained = read(_engine().execution_dir(run, execution) / "retentions" / (value["wave_id"] + ".json"))
    retention = {"task_id": task, "assignment_digest": a["assignment_digest"], "disposition": "retained-recovery",
                 "proof_sha256": digest(writers[0]["proof"]), "proof_path": writers[0]["proof_path"]}
    require(retained["schema"] == "workflow/retained-wave-v1" and retained["wave_id"] == value["wave_id"]
            and [row for row in retained["assignments"] if row["task_id"] == task] == [retention],
            "donor retention proof changed")
    closure = {"prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"]}
    if retired:
        archive = _engine().execution_dir(run, execution) / "retired-workers" / a["assignment_digest"]
        published, terminal = read(archive / "archived.json"), read(archive / "retired.json")
        raw = _raw(archive / "snapshot.json", 192 * 1024 * 1024)
        snapshot = json.loads(raw)
        require(published["schema"] == "workflow/revision-candidate-archived-v1"
                and published["snapshot_sha256"] == _sha(raw) and snapshot["binding"] == published["binding"]
                and snapshot["schema"] == "workflow/revision-candidate-archive-v1"
                and published["binding"]["assignment_digest"] == a["assignment_digest"]
                and published["binding"]["head"] == record("result")["head"]
                and published["binding"]["sealed_revision_sha256"] == sealed["sha256"]
                and published["binding"]["termination_sha256"] == digest(record("termination"))
                and published["binding"]["worktree"] == a["worktree"]
                and published["binding"]["branch"] == a["branch"]
                and published["binding"]["git_common_dir"] == a["git_common_dir"]
                and published["binding"]["retention_sha256"] == digest(retention)
                and not (archive / "retained.json").exists()
                and terminal == {"schema": "workflow/revision-candidate-retired-v1", "archive_sha256": digest(published)},
                "donor archival retirement changed")
        closure["archive_sha256"] = digest(published)
    return value, record, objects, closure


def plan_path(plan):
    return plan.with_suffix(plan.suffix + ".candidate-preservation.json")


def compare_task(old, new, dependencies):
    expected_fields = {field.name for field in fields(_engine().TaskPlan)}
    require(set(old) == set(new) == expected_fields, "preservation omitted a TaskPlan field")
    require(old["diagnosis_id"] is new["diagnosis_id"] is None
            and old["regression_oracle"] is new["regression_oracle"] is None
            and old["ownership_complete"] is True and new["ownership_complete"] is True,
            "diagnosis-bound or incomplete tasks cannot donate")
    require(set(dependencies) == set(old["dependencies"]) and len(set(dependencies.values())) == len(dependencies)
            and new["dependencies"] == [dependencies[d] for d in old["dependencies"]], "dependency mapping changed")
    require(new["task_id"] != old["task_id"] and new["position"] > old["position"]
            and all(new[k] == old[k] for k in expected_fields - {"task_id", "position", "dependencies"}),
            "preservation changes the frozen task contract")


def verify_plan(run, execution, plan, tasks):
    """Digest-header convention: no new fields in historical TaskPlan or basis."""
    text = _raw(plan).decode()
    header = text.split("### TASK-", 1)[0]
    matches = re.findall(r"(?m)^- " + HEADER + r": ([a-f0-9]{64})\s*$", header)
    mentions = re.findall(r"(?m)^- " + HEADER + r":.*$", text)
    path = plan_path(plan)
    if not mentions:
        require(not path.exists(), "unbound preservation sidecar")
        return {}
    require(len(matches) == len(mentions) == 1 and plan.is_relative_to(run / "plans"), "invalid preservation plan header")
    sidecar = read(path)
    require(set(sidecar) == {"schema", "execution_id", "tasks", "acceptance_sha256", "validation_sha256"}
            and sidecar["schema"] == PLAN and sidecar["execution_id"] == execution
            and digest(sidecar) == matches[0] and isinstance(sidecar["tasks"], dict)
            and 0 < len(sidecar["tasks"]) <= 256, "preservation sidecar changed")
    e = _engine()
    from workflow_task_acceptance import policy_path, validate
    from workflow_validation import plan_path as validation_path
    policy, validation = read(policy_path(plan)), read(validation_path(plan))
    validate(policy, [t.task_id for t in tasks])
    require(digest(policy) == sidecar["acceptance_sha256"] and digest(validation) == sidecar["validation_sha256"],
            "preservation checks changed")
    by_id, donors = {t.task_id: e._task_json(t) for t in tasks}, set()
    bindings = {}
    for task, member in sidecar["tasks"].items():
        require(set(member) == {"donor", "task_definition_sha256", "criterion_map", "dependency_map"}
                and task in by_id and member["task_definition_sha256"] == e.sha256_json(by_id[task]), "invalid replacement definition")
        value, record, _objects, _closure = history(run, member["donor"])
        require(value["execution_id"] == execution and member["donor"]["sha256"] not in donors, "donor reused or foreign")
        donors.add(member["donor"]["sha256"])
        compare_task(value["state"]["task"], by_id[task], member["dependency_map"])
        old = record("assignment")["task_acceptance"]
        new = policy["tasks"][task]
        mapping = member["criterion_map"]
        require(set(mapping) == {c["id"] for c in old["criteria"]} | set(old["requires"])
                and len(set(mapping.values())) == len(mapping), "criterion map is incomplete")
        new_criteria = {c["id"]: c for c in new["criteria"]}
        require(all(new_criteria.get(mapping[c["id"]]) == {**c, "id": mapping[c["id"]]} for c in old["criteria"]),
                "original acceptance changed")
        old_policy = record("policy")["tasks"]
        old_ids = {c["id"] for entry in old_policy.values() for c in entry["criteria"]}
        require(not ({mapping[c["id"]] for c in old["criteria"]} & old_ids), "preserved criteria must have fresh identities")
        require(new["requires"] == [mapping[key] for key in old["requires"]], "acceptance prerequisites changed")
        for key in old["requires"]:
            producers = [(producer, c) for producer, entry in old_policy.items() for c in entry["criteria"] if c["id"] == key]
            require(len(producers) == 1 and producers[0][0] in member["dependency_map"], "prerequisite lacks its original producer")
            producer, criterion = producers[0]
            replacement = member["dependency_map"][producer]
            require(replacement in policy["tasks"] and {**criterion, "id": mapping[key]} in policy["tasks"][replacement]["criteria"]
                    and (replacement != producer or mapping[key] == key), "prerequisite producer contract changed")
        original_validation = record("validation")
        require(validation["task_checks"][task] == original_validation["task_checks"][value["task_id"]]
                and all(validation[k] == original_validation[k] for k in ("wave_checks", "final_checks")),
                "original validation changed")
        bindings[task] = {"sidecar_sha256": digest(sidecar), "member_sha256": digest(member), "donor": member["donor"]}
    return bindings


def assignment_binding(assignment):
    basis = read(Path(assignment["run_dir"]) / "bases" / assignment["execution_id"] / (assignment["basis_sha256"] + ".json"))
    plan = Path(basis["plan_path"])
    bindings = verify_plan(Path(assignment["run_dir"]), assignment["execution_id"], plan,
                           _engine().parse_locked_plan(_raw(plan).decode()))
    require(assignment.get("candidate_preservation") == bindings.get(assignment["task_id"]), "assignment preservation binding changed")
    return bindings.get(assignment["task_id"])


def _scan(root, algorithm):
    """No subprocess, index write, filter or symlink traversal in a transaction."""
    entries, directories, total = {}, [], 0
    pending = [root]
    while pending:
        directory = pending.pop()
        for path in sorted(directory.iterdir()):
            if path == root / ".git":
                continue
            name = str(path.relative_to(root))
            _path(name)
            metadata = path.lstat()
            require(len(entries) + len(directories) < MAX_ENTRIES, "candidate exceeds entry bound")
            if stat.S_ISDIR(metadata.st_mode):
                directories.append(name)
                pending.append(path)
            else:
                require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1, "candidate has unsafe file type")
                raw = _raw(path, MAX_BYTES)
                total += len(raw)
                require(total <= MAX_BYTES, "candidate exceeds byte bound")
                entries[name] = {"mode": "100755" if metadata.st_mode & 0o111 else "100644",
                                 "oid": _oid("blob", raw, algorithm)}
    return {"entries": entries, "directories": sorted(directories)}


def _operation(assignment, identity):
    require(HASH.fullmatch(str(identity)), "invalid materialization native identity")
    return _root(Path(assignment["run_dir"]), assignment["execution_id"]) / "materializations" / assignment["assignment_digest"] / identity


def _index(assignment):
    worker = Path(assignment["worktree"])
    raw = _engine().git(worker, ["rev-parse", "--path-format=absolute", "--git-path", "index"], "bind pristine index")
    return Path(raw)


def _ref_head(common, branch):
    """Read the exact branch without Git or index mutation, including packed refs."""
    name = "refs/heads/" + branch
    loose = common / name
    if os.path.lexists(loose):
        return _raw(loose).strip().decode("ascii")
    packed = _raw(common / "packed-refs", MAX_BYTES).decode("ascii")
    rows = [line.split(" ", 1)[0] for line in packed.splitlines()
            if not line.startswith(("#", "^")) and line.endswith(" " + name)]
    require(len(rows) == 1, "materialization branch reference is missing or ambiguous")
    return rows[0]


def _head_binding(assignment):
    e, worker = _engine(), Path(assignment["worktree"])
    require(e.head(worker) == assignment["base_head"], "materialization HEAD differs from its new baseline")
    head_file = Path(e.git(worker, ["rev-parse", "--path-format=absolute", "--git-path", "HEAD"], "bind worker HEAD"))
    require(_raw(head_file) == ("ref: refs/heads/" + assignment["branch"] + "\n").encode()
            and _ref_head(Path(assignment["git_common_dir"]), assignment["branch"]) == assignment["base_head"],
            "materialization branch identity changed")
    return {str(head_file): _sha(_raw(head_file))}


def _unchanged_metadata(intent):
    context = intent["context"]
    require(set(intent["head_files"]) == {str(Path(intent["index"]).parent / "HEAD")}
            and all(_sha(_raw(Path(path))) == identity for path, identity in intent["head_files"].items())
            and _ref_head(Path(context["git_common_dir"]), context["branch"]) == context["base_head"]
            and _sha(_raw(Path(intent["index"]), MAX_BYTES)) == intent["index_sha256"],
            "materialization HEAD or index changed")


def _context(assignment, state, identity, *, retiring=False):
    from workflow_native_launch import claim, _path as native_path
    run = Path(assignment["run_dir"])
    claim(run, assignment, state, identity, retiring=retiring)
    require(state["status"] == "assigned" and state["attempt"] == 0 and state["worker_session_hash"] is None
            and state["finish_intent"] is None
            and not state["worker_session_hash_history"] and state["dispatched_at"], "materialization requires unclaimed prestart state")
    from workflow_task_acceptance import require_quiescent, _root as acceptance_root, _task_key
    from workflow_resources import require_released
    require_quiescent(run, assignment["execution_id"], wave_id=assignment["wave_id"], task_id=assignment["task_id"])
    require_released(run, assignment)
    e = _engine()
    require(not os.path.lexists(e.result_path(run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
            and not os.path.lexists(acceptance_root(run) / "tasks" / (_task_key(assignment, 1) + ".json")),
            "prestart task already has result or acceptance evidence")
    for number, path in enumerate((acceptance_root(run) / "operations").glob("*.json")):
        require(number < MAX_ENTRIES, "acceptance operation inventory exceeds its bound")
        require(read(path).get("target", {}).get("assignment_digest") != assignment["assignment_digest"],
                "prestart task already has an acceptance operation")
    return {"assignment_digest": assignment["assignment_digest"], "basis_sha256": assignment["basis_sha256"],
            "native_session_sha256": identity, "reservation_sha256": digest(read(native_path(run, identity))),
            "state": state, "base_head": assignment["base_head"], "worktree": assignment["worktree"],
            "git_common_dir": assignment["git_common_dir"], "branch": assignment["branch"], "attempt": 1}


def require_fresh_start(assignment, state, identity):
    if assignment.get("candidate_preservation"):
        directory = _operation(assignment, identity)
        require(not (directory / "intent.json").exists(),
                "interrupted materialization requires exact native termination and prestart abort before requeue")


def materialize(assignment, state, identity):
    """Called after unchanged clean preflight, before session/running publication."""
    binding = assignment.get("candidate_preservation")
    if binding is None:
        return
    run, e = Path(assignment["run_dir"]), _engine()
    assignment_binding(assignment)
    value, record, objects, closure = history(run, binding["donor"], retired=True)
    context = _context(assignment, state, identity)
    worker, directory = Path(assignment["worktree"]), _operation(assignment, identity)
    require(not (directory / "intent.json").exists(), "materialization already owns this reservation")
    algorithm = value["object_format"]
    from workflow_revision_retirement import _git_bytes
    tree = e.git(worker, ["rev-parse", "HEAD^{tree}"], "bind new baseline tree")
    baseline = _leaves(tree, algorithm, lambda oid, kind: _git_bytes(worker, "cat-file", kind, oid))
    index = _index(assignment)
    index_sha = _sha(_raw(index, MAX_BYTES))
    head_files = _head_binding(assignment)
    before = _scan(worker, algorithm)
    require(before["entries"] == baseline, "materialization preflight is not pristine")
    after = dict(baseline)
    claims = tuple(e.WriteClaim(**v) for v in assignment["write_claims"])
    e._verify_worker_paths(worker, list(value["delta"]), claims, assignment["project_scope"], run)
    staged = {}
    for number, (name, change) in enumerate(value["delta"].items()):
        require(baseline.get(name) == change["before"], "donor preimage differs from new baseline")
        for side in ("before", "after"):
            row = change[side]
            if row is not None:
                blob = objects(row["oid"], "blob")
                _binary(directory / "content" / f"{number}-{side}", blob, 0o755 if row["mode"] == "100755" else 0o644)
        staged[name] = {"number": number, **change}
        if change["after"] is None:
            after.pop(name)
        else:
            after[name] = change["after"]
    new_dirs = {str(p) for name in after for p in PurePosixPath(name).parents if str(p) != "."}
    require(not (set(after) & new_dirs), "candidate has a directory/file collision")
    intent = {"schema": INTENT, "context": context, "donor": binding["donor"], "closure": closure,
              "object_format": algorithm, "before": before,
              "after": {"entries": after, "directories": sorted(set(before["directories"]) | new_dirs)},
              "changes": staged, "index": str(index), "index_sha256": index_sha, "head_files": head_files}
    require(directory.stat().st_dev == worker.stat().st_dev, "atomic materialization requires one filesystem")
    _save(directory / "intent.json", intent)
    _apply(worker, directory, intent, "after")
    _unchanged_metadata(intent)
    require(_scan(worker, algorithm) == intent["after"], "materialized candidate changed")
    _save(directory / "materialized.json", {"intent_sha256": digest(intent)})


def _entry(path, algorithm):
    if not os.path.lexists(path):
        return None
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1, "materialization target has unsafe type")
    return {"mode": "100755" if metadata.st_mode & 0o111 else "100644",
            "oid": _oid("blob", _raw(path, MAX_BYTES), algorithm)}


def _staging(directory, intent):
    expected = {f"{change['number']}-{side}": row for change in intent["changes"].values()
                for side, row in (("before", change["before"]), ("after", change["after"])) if row is not None}
    for path in (directory / "content").iterdir():
        require(path.name in expected and _entry(path, intent["object_format"]) == expected[path.name],
                "materialization staging contains unowned bytes")
    allowed = {"content", "intent.json", "materialized.json", "abort-requested.json", "abort.json", "aborted.json"}
    require(all(path.name in allowed and not path.is_symlink() for path in directory.iterdir()),
            "materialization contains unowned staging paths")


def _apply(worker, directory, intent, side):
    """Consume files staged before intent; no child, filter or partial target write."""
    e = _engine()
    _staging(directory, intent)
    for name, change in intent["changes"].items():
        path, selected = worker / _path(name), change[side]
        e._reject_symlink_components(path.parent, "materialization parent")
        actual = _entry(path, intent["object_format"])
        require(actual in (change["before"], change["after"]), "materialization found unowned target bytes")
        if actual == selected:
            continue
        if selected is None:
            path.unlink()
            e._fsync_directory(path.parent)
        else:
            for parent in reversed(path.parents):
                if parent != worker and parent.is_relative_to(worker):
                    parent.mkdir(exist_ok=True, mode=0o755)
                    e._fsync_directory(parent.parent)
            source = directory / "content" / f"{change['number']}-{side}"
            require(_entry(source, intent["object_format"]) == selected, "materialization staging is missing or changed")
            os.replace(source, path)
            e._fsync_directory(source.parent)
            e._fsync_directory(path.parent)
    if side == "before":
        for name in sorted(set(intent["after"]["directories"]) - set(intent["before"]["directories"]),
                           key=lambda n: (n.count("/"), n), reverse=True):
            path = worker / name
            if path.exists():
                path.rmdir()
                e._fsync_directory(path.parent)


def abort_prestart(assignment, state, termination):
    """Restore exact owner writes, then let unchanged requeue guards run."""
    if assignment.get("candidate_preservation") is None:
        return
    identity = state.get("reserved_native_session_sha256")
    directory = _operation(assignment, identity)
    if not (directory / "intent.json").exists():
        return
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator
    from workflow_native_launch import prestart_termination
    run, worker = Path(assignment["run_dir"]), Path(assignment["worktree"])
    authorize_coordinator(run, native_session_id())
    intent = read(directory / "intent.json")
    require(intent["schema"] == INTENT and intent["context"] == _context(assignment, state, identity, retiring=True),
            "prestart abort context changed")
    proof = prestart_termination(run, assignment, state, termination)
    _unchanged_metadata(intent)
    _staging(directory, intent)
    fence = {"intent_sha256": digest(intent), "termination": proof}
    _save(directory / "abort-requested.json", fence)
    observed = _scan(worker, intent["object_format"])
    changes = intent["changes"]
    require(all(observed["entries"].get(n) in (c["before"], c["after"]) for n, c in changes.items())
            and {n: r for n, r in observed["entries"].items() if n not in changes}
            == {n: r for n, r in intent["before"]["entries"].items() if n not in changes}
            and set(intent["before"]["directories"]) <= set(observed["directories"])
            <= set(intent["after"]["directories"]), "prestart abort found unowned candidate changes")
    claim_path = run / "factory/sessions" / (identity + ".json")
    if claim_path.exists():
        require(read(directory / "materialized.json") == {"intent_sha256": digest(intent)}
                and read(claim_path) == {**{k: assignment[k] for k in ("execution_id", "wave_id", "task_id")},
                                        "worker_session_hash": identity}, "prestart session claim is not this transaction")
    _save(directory / "abort.json", fence)
    _apply(worker, directory, intent, "before")
    _unchanged_metadata(intent)
    require(_scan(worker, intent["object_format"]) == intent["before"], "prestart abort did not restore pristine state")
    _save(directory / "aborted.json", {"abort_sha256": digest(fence)})


def verify_started(assignment, state):
    if assignment.get("candidate_preservation") is None:
        return
    require(state["worker_session_hash_history"], "preserved worker lost its initial native identity")
    directory = _operation(assignment, state["worker_session_hash_history"][0])
    intent = read(directory / "intent.json")
    require(not (directory / "abort-requested.json").exists()
            and read(directory / "materialized.json") == {"intent_sha256": digest(intent)}
            and intent["context"]["assignment_digest"] == assignment["assignment_digest"],
            "running worker lacks completed materialization")
