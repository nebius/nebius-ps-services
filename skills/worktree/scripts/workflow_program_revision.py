"""Reviewed dependency-only revision of untouched future program rows.

This owner changes scheduling, not acceptance. Evidence records the coordinator's
source review; it is not a claim that disjoint names prove semantic independence.
"""
from __future__ import annotations

from pathlib import Path
import re

from workflow_state import WorkflowError, digest, lock, read, stable, write


def require(condition, message):
    if not condition:
        raise WorkflowError("PROGRAM_REVISION_INVALID", message)


def _immutable(path, value):
    require(len(stable(value)) <= 4 * 1024 * 1024, "program revision exceeds private record bound")
    if path.exists():
        require(read(path) == value, "immutable program revision changed")
    else:
        write(path, value, exclusive=True)


def reviewed_delta(run, before, after, review, bundle, objective_sha):
    """Exact stable IDs/criteria/mappings; only explicitly reviewed edges change."""
    from workflow_program import validate_definition, _preserve_delivered_slices
    from project_specs_lib.source_bundle import relative_path
    from workflow_security import contains_sensitive
    validate_definition(after, bundle["coverage"], bundle["planning"])
    _preserve_delivered_slices(run, after)
    require(set(before) == set(after) and all(before[key] == after[key] for key in before if key != "slices")
            and len(before["slices"]) == len(after["slices"]), "program identity, phases and UAT coverage must remain exact")
    removed, retained_ancestors = [], []
    graph = {row["id"]: set(row["depends_on"]) for row in before["slices"]}
    def ancestors(names):
        found, pending = set(), list(names)
        while pending:
            name = pending.pop()
            if name not in found:
                found.add(name)
                pending.extend(graph[name] - found)
        return found
    for old, new in zip(before["slices"], after["slices"]):
        require(set(old) == set(new) and all(old[key] == new[key] for key in old if key != "depends_on"),
                "slice IDs, order, criteria, classification and mappings must remain exact")
        added = set(new["depends_on"]) - set(old["depends_on"])
        require(added <= ancestors(old["depends_on"]),
                "replacement prerequisites must already be transitive ancestors")
        retained_ancestors.extend({"execution_id": old["id"], "predecessor": dependency}
                                  for dependency in new["depends_on"] if dependency in added)
        removed.extend({"execution_id": old["id"], "predecessor": dependency}
                       for dependency in old["depends_on"] if dependency not in new["depends_on"])
    require(bool(removed), "no dependency change was proposed")
    expected = {"schema", "objective_sha256", "before_sha256", "after_sha256", "coverage_sha256",
                "obligation_basis_sha256", "independence"}
    require(isinstance(review, dict) and set(review) == expected
            and review["schema"] == "workflow/program-independence-review-v1"
            and review["objective_sha256"] == objective_sha
            and review["before_sha256"] == digest(before) and review["after_sha256"] == digest(after)
            and review["coverage_sha256"] == digest(bundle["coverage"])
            and review["obligation_basis_sha256"] == digest(bundle["obligation_basis"])
            and isinstance(review["independence"], list) and len(review["independence"]) == len(removed)
            and len(stable(review)) <= 256 * 1024 and not contains_sensitive(stable(review).decode()),
            "positive review must bind complete source coverage and every removed edge")
    evidence = {}
    for edge, proof in zip(removed, review["independence"]):
        require(isinstance(proof, dict) and set(proof) == {"execution_id", "predecessor", "rationale", "evidence"}
                and all(proof[key] == value for key, value in edge.items())
                and isinstance(proof["rationale"], str) and 20 <= len(proof["rationale"].strip()) <= 4096
                and isinstance(proof["evidence"], list) and 1 <= len(proof["evidence"]) <= 8,
                "each removed edge requires a bounded source independence review")
        for ref in proof["evidence"]:
            require(isinstance(ref, dict) and set(ref) == {"reference", "sha256"}
                    and isinstance(ref["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", ref["sha256"]),
                    "independence evidence reference is invalid")
            relative_path(ref["reference"])
            require(ref["reference"].startswith(("context/", "evidence/")), "independence evidence must be owner-private")
            value = read(run / ref["reference"])
            require(digest(value) == ref["sha256"], "independence evidence changed")
            evidence[ref["reference"]] = ref["sha256"]
    return {"removed_edges": removed, "retained_ancestor_edges": retained_ancestors, "evidence": evidence}


COHORT_SCHEMA = "workflow/program-revision-cohort-v1"
LIMIT = 4096


def _record(run, relative):
    """Bounded immutable evidence reads; no current product checkout reads."""
    import hashlib
    import stat
    from project_specs_lib.source_bundle import relative_path
    relative_path(relative)
    path = run / relative
    require(path.is_relative_to(run), "cohort evidence escapes run")
    require(all(not parent.is_symlink() for parent in (path, *path.parents)),
            "cohort evidence contains a symlink")
    try:
        info = path.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_size <= 4 * 1024 * 1024,
                "cohort evidence exceeds its regular-file bound")
        with path.open("rb") as stream:
            raw = stream.read(4 * 1024 * 1024 + 1)
        require(len(raw) <= 4 * 1024 * 1024, "cohort evidence grew beyond its bound")
        return hashlib.sha256(raw).hexdigest()
    except OSError as error:
        raise WorkflowError("PROGRAM_REVISION_INVALID", "retained cohort evidence is unavailable") from error


def _inventory(paths):
    values = []
    for path in paths:
        require(len(values) < LIMIT, "cohort inventory exceeds its bound")
        values.append(path)
    return sorted(values)


def _prepared(run, execution, coordinator, records):
    import workflow_execution as engine
    from workflow_factory import binding
    from workflow_impact import canonical_digest
    from workflow_revision_retirement import _identity
    from workflow_source_revision import _index_flags
    directory = engine.execution_dir(run, execution)
    require(coordinator["status"] == "prepared" and coordinator.get("active_wave") is None
            and not coordinator.get("factory_replan_from"), "candidate is not clean unsealed prepared work")
    for name in ("assignments", "worker-results", "results", "terminations", "helper-revisions"):
        require(not _inventory((directory / name).rglob("*.json")), "prepared candidate has allocated or result history")
    require(not _inventory((run / "resource-reservations").glob(execution + "-*.json"))
            and not (run / "worktrees" / execution / "waves").exists(),
            "prepared candidate retains worker resource allocations")
    checkout = Path(coordinator["integration_worktree"])
    require(checkout == run / "worktrees" / execution / "integration"
            and coordinator["integration_head"] == coordinator["base_head"]
            and engine.clean(checkout), "prepared candidate contains authored or sealed changes")
    _identity(Path(coordinator["git_root"]), checkout, coordinator["integration_branch"], coordinator["integration_head"])
    _index_flags(checkout)
    engine._verify_execution_objective_impact(run, execution, coordinator)
    plan = Path(coordinator["plan_path"])
    require(plan.is_relative_to(run / "plans"), "prepared plan is outside its owner")
    _record(run, str(plan.relative_to(run)))
    definitions = {task.task_id: task for task in engine.parse_locked_plan(plan.read_text())}
    waves, tasks = {}, {}
    for path in _inventory((directory / "waves").glob("*.json")):
        wave = read(path)
        require(wave.get("schema") == engine.WAVE_SCHEMA and wave.get("execution_id") == execution
                and wave.get("wave_id") == path.stem and wave.get("status") == "planned"
                and wave.get("task_ids") == wave.get("ready_task_ids")
                and not any(wave.get(key) for key in ("active_task_ids", "admitted_task_ids", "integrated_task_ids",
                                                    "base_head", "integration_head", "cleanup_retained")),
                "prepared wave has execution effects")
        waves[path.stem] = wave
        for task_id in wave["task_ids"]:
            path = engine.task_path(run, execution, wave["wave_id"], task_id)
            task = read(path)
            require(task_id in definitions and task.get("task") == engine._task_json(definitions[task_id])
                    and task.get("task_definition_digest") == engine._task_definition_digest(definitions[task_id])
                    and task.get("schema") == engine.TASK_SCHEMA and task.get("status") == "planned"
                    and task.get("wave_id") == wave["wave_id"] and task.get("attempt") == 0
                    and not any(task.get(key) for key in ("assignment_digest", "result_digest", "commit", "worker_session_hash",
                        "worker_session_hash_history", "dispatched_at", "worker_started_at", "last_heartbeat_at", "finish_intent")),
                    "prepared task has allocation or worker history")
            tasks[str(path.relative_to(run))] = task
    require(list(waves) == coordinator["wave_ids"] and waves
            and sorted(task["task"]["task_id"] for task in tasks.values()) == sorted(definitions)
            and set(tasks) == {str(path.relative_to(run)) for path in _inventory((directory / "tasks").glob("*/*.json"))},
            "prepared task inventory differs from its planned waves")
    basis = read(run / "objective-impact/execution" / (execution + ".json"))
    require(basis.get("path") == f"bases/{execution}/{basis.get('sha256')}.json"
            and canonical_digest(read(run / basis["path"])) == basis["sha256"], "prepared basis changed")
    plan = Path(coordinator["plan_path"])
    require(plan.is_relative_to(run / "plans"), "prepared plan is outside its owner")
    from workflow_task_acceptance import policy_path
    from workflow_validation import plan_path
    for path in (run / basis["path"], plan, plan.with_suffix(plan.suffix + ".lock"), policy_path(plan), plan_path(plan)):
        relative = str(path.relative_to(run))
        records[relative] = _record(run, relative)
    require(records[str(plan.relative_to(run))] == coordinator["plan_digest"], "prepared plan digest changed")
    epoch_binding = binding(run, execution)
    require(epoch_binding == coordinator.get("factory_epoch"), "prepared coordinator epoch binding changed")
    relative = f"factory/binding-history/{digest(epoch_binding)}.json"
    records[relative] = _record(run, relative)
    return {"basis": basis, "epoch_binding": epoch_binding, "waves": waves, "tasks": tasks,
            "checkout": {"head": engine.head(checkout), "branch": engine.branch(checkout),
                         "tree": engine.git(checkout, ["rev-parse", "HEAD^{tree}"], "bind prepared tree")}}


def _deferred(run, execution, records):
    from workflow_continuation import verify_deferred
    from workflow_unresolved_recovery import current
    recovery = current(run, execution)
    require(recovery is None or recovery["state"] == "deferred",
            "material intent cannot interrupt an admitted diagnosis")
    value = verify_deferred(run, execution)
    control = read(run / "repairs" / execution / "repair-control.json")
    require(digest(control) == value["control_sha256"], "deferred control changed during observation")
    paths = [f"unresolved-queue/executions/{execution}.json", value["snapshot"]]
    for stopped in value.get("stopped_writers", {}).get("tasks", {}).values():
        paths.extend(stopped[key] for key in ("assignment_path", "receipt_path", "termination_path"))
    paths.extend(str(path.relative_to(run)) for path in
                 (run / "unresolved-queue/recovery" / execution).rglob("*.json"))
    for identity in value["issues"]:
        relative = f"unresolved-queue/issues/{identity}.json"
        issue = read(run / relative)
        paths.extend((relative, f"unresolved-queue/controls/{issue['repair_control_sha256']}.json"))
    for relative in paths:
        records[relative] = _record(run, relative)
    return {"deferred": value, "control": control}


def _retained_deferral(run, execution, value, records):
    original = f"unresolved-queue/executions/{execution}.json"
    if value == read(run / original):
        return original in records
    from workflow_unresolved_recovery import history
    for row in history(run, execution):
        path = f"unresolved-queue/recovery/{execution}/events/{row['sequence']:06d}.json"
        if (row["action"] == "defer" and row["payload"]["deferral"] == value and path in records):
            return True
    return False


def _cohort(run, before, after):
    """Observe once before objective CAS; freeze identities, never adopt them."""
    import workflow_execution as engine
    from workflow_phase import index, current
    from workflow_composition import execution_quiescent
    from workflow_delivery import verify_completion
    phase = index(run) if (run / "phase/index.json").exists() else None
    paths = _inventory((run / "execution").glob("*/coordinator.json"))
    coordinators = {path.parent.name: engine._load_coordinator(run, path.parent.name) for path in paths}
    registered = {} if phase is None else phase["executions"]
    from workflow_continuation import deferred as current_deferrals
    deferred = set(current_deferrals(run))
    identities = sorted(set(registered) | set(coordinators) | deferred)
    require(len(identities) <= LIMIT, "cohort execution inventory exceeds its bound")
    rows, records = {}, {}
    for execution in identities:
        position = next((i for i, row in enumerate(before["slices"]) if row["id"] == execution), None)
        require(position is not None and before["slices"][position] == after["slices"][position],
                "registered or historical program row changed")
        if execution in registered:
            current(run, execution)
            relative = f"phase/{execution}/registration.json"
            records[relative] = _record(run, relative)
        coordinator = coordinators.get(execution)
        row = {"position": position, "slice": before["slices"][position], "coordinator": coordinator,
               "kind": "registered", "proof": None}
        if coordinator is None and execution in deferred:
            row.update(kind="deferred", proof=_deferred(run, execution, records))
        elif coordinator is None:
            require(not _inventory((run / "execution" / execution).rglob("*.json"))
                    and not (run / "worktrees" / execution).exists(), "registered execution has unowned resources")
        else:
            require(coordinator.get("execution_id") == execution, "cohort coordinator identity changed")
            # Deferred active membership is retained history, not native
            # liveness. Its canonical owner verifies every stopped writer and
            # released lease below; runnable candidates use ordinary drainage.
            if coordinator["status"] != "deferred":
                execution_quiescent(run, execution)
            row["kind"] = coordinator["status"]
            if row["kind"] == "done":
                completion = f"delivery/{execution}/completion.json"
                value = verify_completion(run, read(run / completion))
                require(value["execution_id"] == execution, "completion belongs to another execution")
                records[completion] = _record(run, completion)
                row["proof"] = {"completion": completion, "sha256": digest(value)}
            elif row["kind"] == "deferred":
                row["proof"] = _deferred(run, execution, records)
            elif row["kind"] == "prepared":
                require(execution in registered, "prepared execution has no phase registration")
                row["proof"] = _prepared(run, execution, coordinator, records)
            else:
                require(False, "cohort must be done, canonically deferred or clean unallocated prepared work")
        rows[execution] = row
    value = {"schema": COHORT_SCHEMA, "run_id": run.name, "phase_index": phase, "executions": rows, "records": records}
    _verify_cohort(run, value, before, after)
    return value


def _verify_cohort(run, value, before, after):
    """Historical verification reads only immutable source and owner evidence."""
    require(isinstance(value, dict) and set(value) == {"schema", "run_id", "phase_index", "executions", "records"}
            and value["schema"] == COHORT_SCHEMA and value["run_id"] == run.name
            and isinstance(value["executions"], dict) and len(value["executions"]) <= LIMIT
            and isinstance(value["records"], dict) and len(value["records"]) <= LIMIT
            and len(stable(value)) <= 4 * 1024 * 1024, "program cohort proof is invalid")
    phase = value["phase_index"]
    require(phase is None or isinstance(phase, dict) and set(phase) == {"schema", "run_id", "executions"}
            and phase["schema"] == "workflow/phase-index-v1" and phase["run_id"] == run.name
            and isinstance(phase["executions"], dict) and set(phase["executions"]) <= set(value["executions"]),
            "cohort registration inventory changed")
    for path, identity in value["records"].items():
        require(isinstance(identity, str) and re.fullmatch(r"[0-9a-f]{64}", identity)
                and _record(run, path) == identity, "retained cohort evidence changed")
    for execution, row in value["executions"].items():
        require(isinstance(execution, str) and re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", execution)
                and isinstance(row, dict) and set(row) == {"position", "slice", "coordinator", "kind", "proof"}
                and type(row["position"]) is int and 0 <= row["position"] < len(before["slices"])
                and row["slice"] == before["slices"][row["position"]] == after["slices"][row["position"]]
                and row["slice"]["id"] == execution, "retained cohort program row changed")
        coordinator = row["coordinator"]
        require(row["kind"] in {"registered", "done", "deferred", "prepared"}
                and ((row["kind"] == "registered" and coordinator is None and row["proof"] is None)
                     or row["kind"] == "deferred" and coordinator is None and isinstance(row["proof"], dict)
                     or isinstance(coordinator, dict) and coordinator.get("execution_id") == execution
                     and coordinator.get("status") == row["kind"] and isinstance(row["proof"], dict)),
                "retained cohort status proof changed")
        if phase is not None and execution in phase["executions"]:
            registration = phase["executions"][execution]
            require(isinstance(registration, dict) and set(registration) == {"registration", "sha256"}
                    and isinstance(registration["registration"], dict)
                    and digest(registration["registration"]) == registration["sha256"]
                    and read(run / f"phase/{execution}/registration.json") == registration["registration"],
                    "retained phase registration changed")
        if row["kind"] == "registered":
            require(phase is not None and execution in phase["executions"], "unprepared row lacks registration")
        elif row["kind"] == "prepared":
            proof = row["proof"]
            require(phase is not None and execution in phase["executions"]
                    and set(proof) == {"basis", "epoch_binding", "waves", "tasks", "checkout"}
                    and isinstance(proof["basis"], dict) and set(proof["basis"]) == {"schema", "path", "sha256"}
                    and proof["basis"]["schema"] == "workflow/execution-basis-pointer-v2"
                    and isinstance(proof["basis"]["path"], str) and proof["basis"]["path"] in value["records"]
                    and isinstance(proof["epoch_binding"], dict)
                    and isinstance(proof["waves"], dict) and isinstance(proof["tasks"], dict)
                    and isinstance(proof["checkout"], dict) and set(proof["checkout"]) == {"head", "branch", "tree"}
                    and {"integration_head", "base_head", "integration_branch"} <= set(coordinator)
                    and proof["epoch_binding"] == read(run / f"factory/binding-history/{digest(proof['epoch_binding'])}.json")
                    and proof["checkout"]["head"] == coordinator["integration_head"] == coordinator["base_head"]
                    and proof["checkout"]["branch"] == coordinator["integration_branch"], "retained prepared identities changed")
        elif row["kind"] == "done":
            proof = row["proof"]
            require(set(proof) == {"completion", "sha256"} and proof["completion"] == f"delivery/{execution}/completion.json"
                    and digest(read(run / proof["completion"])) == proof["sha256"], "retained completed proof changed")
        else:
            proof = row["proof"]
            require(set(proof) == {"deferred", "control"} and isinstance(proof["deferred"], dict)
                    and _retained_deferral(run, execution, proof["deferred"], value["records"])
                    and proof["deferred"].get("execution_id") == execution
                    and digest(proof["control"]) == proof["deferred"].get("control_sha256")
                    and (coordinator is None and proof["deferred"].get("coordinator") is None
                         or isinstance(coordinator, dict) and digest(proof["deferred"]) == coordinator.get("deferred_sha256")),
                    "retained deferred proof changed")


def verify_objective_revision(run, previous, revision, snapshot):
    """Historical proof is immutable; it grants no current scheduling authority."""
    ref = revision["program_revision"]
    require(previous is not None and isinstance(ref, str) and re.fullmatch(r"[0-9a-f]{64}", ref),
            "program objective metadata is invalid")
    value = read(run / "factory/program-revisions" / (ref + ".json"))
    old = read(run / previous["snapshot"])
    before = read(run / "program" / (value["before_program_sha256"] + ".json"))
    after = read(run / "program" / (value["after_program_sha256"] + ".json"))
    require(digest(value) == ref and value.get("schema") == "workflow/program-revision-v1"
            and value["objective_sha256"] == previous["sha256"]
            and digest(before) == old["inputs"]["program_sha256"] == value["before_program_sha256"]
            and digest(after) == value["after_program_sha256"]
            and snapshot == {**old, "inputs": {**old["inputs"], "program_sha256": digest(after)}}
            and digest(snapshot) == value["target_objective_sha256"]
            and value["review"]["before_sha256"] == digest(before)
            and value["review"]["after_sha256"] == digest(after), "program revision history changed")
    if "cohort" in value:
        _verify_cohort(run, value["cohort"], before, after)
    for path, identity in value["delta"]["evidence"].items():
        require(digest(read(run / path)) == identity, "retained independence proof changed")


def revise(run, candidate, review, *, expected_epoch, session):
    """At a proven quiescent cohort boundary, advance objective and epoch once."""
    from workflow_objectives import authorize_coordinator, _revision
    from workflow_factory import publication_ready, advance, epoch
    from workflow_program import validate_bundle, admit
    with lock(run.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "program")
        record, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        current = objective["revisions"][-1]
        if current.get("program_revision"):
            previous = objective["revisions"][-2]
            value = read(run / "factory/program-revisions" / (current["program_revision"] + ".json"))
            if value["after_program_sha256"] == digest(candidate) and value["review"] == review:
                verify_objective_revision(run, previous, current, read(run / current["snapshot"]))
                admit(run, candidate)
                return {"revision": value, "epoch": advance(run, expected_epoch=expected_epoch, session=session)}
        request = publication_ready(run)
        require(digest(epoch(run)) == expected_epoch == request["before"], "program revision epoch changed")
        queued = read(run / request["proposal"]["reference"])
        require(digest(queued) == request["proposal"]["sha256"] and queued == {
            "schema": "workflow/program-revision-proposal-v1", "program_sha256": digest(candidate),
            "review_sha256": digest(review)}, "queued proposal differs from the reviewed program change")
        old = read(run / current["snapshot"])
        inputs = old["inputs"]
        require(inputs is not None, "document program inputs are required")
        before = read(run / "program" / (inputs["program_sha256"] + ".json"))
        require(digest(before) == inputs["program_sha256"], "accepted program changed")
        bundle = validate_bundle(Path(record["project_root"]), inputs["manifest"], inputs["manifest_sha256"])
        delta = reviewed_delta(run, before, candidate, review, bundle, current["sha256"])
        cohort = _cohort(run, before, candidate)
        target = {**old, "inputs": {**inputs, "program_sha256": digest(candidate)}}
        value = {"schema": "workflow/program-revision-v1", "objective_sha256": current["sha256"],
                 "before_program_sha256": digest(before), "after_program_sha256": digest(candidate),
                 "target_objective_sha256": digest(target), "epoch_sha256": expected_epoch,
                 "review": review, "delta": delta, "cohort": cohort}
        require(max(len(stable(candidate)), len(stable(value))) <= 4 * 1024 * 1024,
                "program revision exceeds private record bound")
        _immutable(run / "program" / (digest(candidate) + ".json"), candidate)
        _immutable(run / "factory/program-revisions" / (digest(value) + ".json"), value)
        _revision(run, objective, target, program_revision=digest(value))
        admit(run, candidate)
        return {"revision": value, "epoch": advance(run, expected_epoch=expected_epoch, session=session)}
