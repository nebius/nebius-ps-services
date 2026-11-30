"""Explicit current-contract execution of a retained incident.

This is a new execution authority, not a diagnosis. It preserves the original
issue, causal evidence, suspended repairs and ordinary acceptance producers.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from workflow_state import try_lock, digest, lock, read, write
import workflow_unresolved_recovery as recovery

KIND = "CURRENT_CONTRACT_REVALIDATION"
SCHEMA = "workflow/current-contract-revalidation-v1"
_activation = ContextVar("current_contract_activation", default=None)


def activating(run, execution):
    return _activation.get() == (str(run.absolute()), execution)


@contextmanager
def _scope(run, execution):
    token = _activation.set((str(run.absolute()), execution))
    try:
        yield
    finally:
        _activation.reset(token)


def _root(run, execution, identity):
    recovery.require(isinstance(identity, str) and recovery.HASH.fullmatch(identity),
                     "invalid current-contract generation")
    return recovery._root(run, execution) / "generations" / identity


def _intent(run, execution, identity):
    value = read(_root(run, execution, identity) / "intent.json")
    recovery.require(value.get("schema") == SCHEMA and value.get("execution_id") == execution
                     and digest(value["candidate"]) == identity
                     and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"}),
                     "generation intent changed")
    anchor = read(recovery._root(run, execution) / "anchors" / (value["anchor_sha256"] + ".json"))
    recovery.require(digest(anchor) == value["anchor_sha256"], "generation anchor changed")
    recovery._verify_anchor(run, execution, anchor)
    return value


def authority(run, execution, classification, dispatch=None, *, active=False):
    """Verify the typed authority without asserting historical causality."""
    owner = recovery._owner()
    identity = classification.get("current_contract_generation")
    intent = _intent(run, execution, identity)
    recovery.require(classification["classification"] == KIND
                     and classification["event_id"] == intent["control"]["current_event_id"]
                     and classification["diagnosis_id"] == intent["control"]["current_diagnosis_id"]
                     and classification["blocker_key"] == intent["control"]["active_blocker"]["blocker_key"]
                     and classification["confidence"] == "unknown"
                     and classification["source"] == "explicit_current_contract_decision",
                     "current-contract classification changed its retained incident")
    recovery.require(classification.get("current_contract_intent_sha256") == intent["sha256"],
                     "classification lost its exact current-contract intent")
    if active:
        control = owner._load_control(run, execution)
        recovery.require(control["current_classification_id"] == classification["classification_id"],
                         "current-contract classification is no longer active")
    if dispatch is not None:
        receipt = read(run / "repairs" / execution / "dispatches" / (dispatch + ".json"))
        recovery.require(receipt["classification_id"] == classification["classification_id"]
                         and receipt["blocker_key"] == classification["blocker_key"]
                         and receipt["event_id"] == classification["event_id"],
                         "current-contract dispatch changed")
        if active:
            recovery.require(receipt in owner._load_control(run, execution)["active_blocker"]["attempts"],
                             "current-contract dispatch is not pending")
    return {"event_id": classification["event_id"], "classification_id": classification["classification_id"],
            "dispatch_id": dispatch, "diagnosis_id": classification["diagnosis_id"],
            "classification": KIND, "integration_commit": intent["coordinator"]["integration_head"],
            "blocker_key": classification["blocker_key"], "oracle": intent["candidate"]["oracle"]}


def _classify(run, execution, identity, intent):
    """Use the classifier's immutable records and existing lifetime counter."""
    owner = recovery._owner()
    control = owner._load_control(run, execution)
    original = intent["control"]
    inherited = owner._validated_invalidations(run, execution, original["invalidations"])
    record = {"schema": owner.CLASSIFICATION_SCHEMA, "execution_id": execution,
              "event_id": original["current_event_id"], "diagnosis_id": original["current_diagnosis_id"],
              "blocker_key": original["active_blocker"]["blocker_key"], "inherited_invalidations": inherited,
              "classification": KIND, "next_recommended_skill": "sdlc-create-plan", "status": "routed",
              "reason": "Explicit root decision requests fresh execution of the unchanged acceptance contract.",
              "confidence": "unknown", "source": "explicit_current_contract_decision",
              "corrective_mode": "current_contract_revalidation", "current_contract_generation": identity,
              "current_contract_intent_sha256": intent["sha256"],
              "invalidates": [name for name in owner.REVALIDATION_ROUTES
                              if name in {row["surface"] for row in inherited} | {
                                  "plan", "execution_preparation", "implementation", "validation", "tests",
                                  "evaluation", "documentation", "alignment", "commit"}]}
    record["classification_id"] = owner._digest(record)
    owner._store_immutable(owner._classification_path(run, execution, record["classification_id"]),
                           record, "current-contract classification")
    if control["current_classification_id"] != record["classification_id"]:
        recovery.require(control == original, "incident changed before current-contract admission")
        control["route_history"].append({"classification_id": record["classification_id"],
            "event_id": record["event_id"], "diagnosis_id": record["diagnosis_id"], "classification": KIND,
            "next_recommended_skill": "sdlc-create-plan", "semantic_key": KIND + "|" + record["blocker_key"],
            "evidence_key": identity, "status": "routed"})
        control["current_classification_id"] = record["classification_id"]
        control["status"] = "routed"
        for surface in record["invalidates"]:
            row = {"event_id": record["event_id"], "classification_id": record["classification_id"], "surface": surface}
            if row not in control["invalidations"]:
                control["invalidations"].append(row)
        owner._write_json_atomic(owner._control_path(run, execution), control)
    authority(run, execution, record, active=True)
    return record


def _validate_candidate(run, session, candidate):
    import workflow_execution as engine
    import workflow_factory as factory
    from workflow_objectives import _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent, load_plan
    from workflow_security import contains_sensitive
    recovery.require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "epoch_sha256", "decision", "review", "evidence", "oracle", "hypothesis"},
        "invalid current-contract candidate")
    execution = candidate["execution_id"]
    owner = recovery._authorized(run, session)
    head = recovery.current(run, execution)
    recovery.require(head and head["state"] == "diagnosing" and head["sha256"] == candidate["expected_head"],
                     "current-contract recovery head changed")
    retained = recovery.verify_frozen(run, execution)
    _writers_quiescent(run)
    require_released(run)
    require_quiescent(run)
    selected = factory.admission(run)
    recovery.require(digest(selected) == candidate["epoch_sha256"], "current-contract target epoch changed")
    decision = candidate["decision"]
    recovery.require(isinstance(decision, dict) and set(decision) == {"approved", "root_intent_sha256", "summary"}
                     and decision["approved"] is True
                     and isinstance(decision["root_intent_sha256"], str)
                     and recovery.HASH.fullmatch(decision["root_intent_sha256"])
                     and isinstance(decision["summary"], str) and 0 < len(decision["summary"]) <= 2048
                     and not contains_sensitive(json.dumps(decision)),
                     "explicit bounded root decision is required")
    recovery.require(all(isinstance(candidate[key], str) and 0 < len(candidate[key]) <= 2048
                         and not contains_sensitive(candidate[key]) for key in ("oracle", "hypothesis")),
                     "original acceptance oracle and new hypothesis are required")
    coordinator = engine._load_coordinator(run, execution)
    original = retained["coordinator"]
    recovery.require(original.get("active_wave") is not None, "current execution needs an exact retained failed wave")
    stopped = retained.get("stopped_writers", {}).get("tasks", {})
    wave = read(engine.wave_path(run, execution, original["active_wave"]))
    allocated = {key.stem for key in (engine.execution_dir(run, execution) / "assignments" / wave["wave_id"]).glob("*.json")}
    recovery.require((stopped and set(stopped) == {wave["wave_id"] + "/" + key for key in allocated}
                      and not wave.get("integrated_task_ids"))
                     or (not stopped and wave["status"] == "integrated" and not wave["active_task_ids"]),
                     "revalidation needs one fully stopped wave or one fully integrated failed wave")
    reviewed = recovery._reviewed_basis(run, execution, coordinator, candidate["review"])
    evidence = recovery._evidence(run, candidate["evidence"])
    control = recovery._owner()._load_control(run, execution)
    recovery.require(control["current_diagnosis_id"] is not None
                     and not control["active_blocker"]["stop_trigger"]
                     and recovery._owner()._issue_count(run, execution, control["active_blocker"]["blocker_key"]) < 10,
                     "fresh execution needs retained diagnosis and remaining original allowance")
    project, integration = Path(coordinator["project_root"]), Path(coordinator["integration_worktree"])
    recovery.require(engine.clean(project) and engine.clean(integration)
                     and engine.head(integration) == coordinator["integration_head"]
                     and engine.branch(integration) == coordinator["integration_branch"]
                     and engine.branch(project) == coordinator["base_branch"], "current candidate or aggregate drifted")
    merge = _merge_preview(project, engine.head(integration), engine.head(project), candidate["evidence"], run,
                           coordinator["project_scope"])
    tree = merge["tree"]
    # A current canonical pair and current source manifest are required before
    # charging. Product changes remain in the candidate's own ancestry.
    from workflow_revision import _raw_git
    for kind, expected in selected["inputs"]["pair"].items():
        raw = _raw_git(project, "show", tree + ":" + (Path(coordinator["project_scope"]) / "docs" / (kind + ".md")).as_posix())
        recovery.require(hashlib.sha256(raw).hexdigest() == expected,
                         "current-contract merge has a different canonical pair")
    from workflow_program import _verify_inputs, _slice_basis
    from project_specs_lib.source_bundle import validate_bundle, read_source
    accepted_inputs = selected["inputs"]["inputs"]
    source = Path(coordinator["selected_project_root"])
    inputs = _verify_inputs(run, source, accepted_inputs)
    token = recovery._helper_basis_scope.set((str(run.resolve()), execution, digest(retained)))
    try:
        current_program = _slice_basis(run, execution, inputs)
    finally:
        recovery._helper_basis_scope.reset(token)
    prior_program = reviewed["old"]["program_basis"]
    recovery.require({k: v for k, v in current_program["slice"].items() if k != "depends_on"}
                     == {k: v for k, v in prior_program["slice"].items() if k != "depends_on"},
                     "current slice changed the original acceptance membership")
    bundle = validate_bundle(source, accepted_inputs["manifest"], accepted_inputs["manifest_sha256"])
    for name in {*bundle["paths"], accepted_inputs["manifest"]}:
        recovery.require(_raw_git(project, "show", tree + ":" + (Path(coordinator["project_scope"]) / name).as_posix())
                         == read_source(source, name), "merged source input differs from current authority")
    failed = None if stopped else _failed_reference(run, execution, coordinator, reviewed["old"], wave)
    value = {"schema": SCHEMA, "execution_id": execution, "candidate": candidate,
            "anchor_sha256": head["anchor_sha256"], "coordinator": coordinator,
            "coordinator_session_sha256": owner["coordinator_session_sha256"],
            "control": control, "reviewed_basis": reviewed, "retained": retained, "evidence": evidence,
            "validation_plan": load_plan(run, execution, historical=True), "epoch": selected,
            "before": factory.binding(run, execution, current=False),
            "aggregate_head": engine.head(project), "tree": tree, "merge": merge, "program_basis": current_program,
            "failed_validation": failed}
    value["sha256"] = digest(value)
    return value


def _merge_baseline(integration, aggregate, preview):
    import workflow_execution as engine
    if preview["conflicts"]:
        merged = subprocess.run(["git", "merge", "--no-ff", "--no-commit", aggregate],
                                cwd=integration, capture_output=True)
        recovery.require(merged.returncode == 1, "reviewed assertion union needs its exact merge conflict")
        staged = _conflict_rows(integration)
        recovery.require(staged == preview["conflicts"], "activation conflict differs from reviewed inputs")
        from workflow_revision import _raw_git
        for name, row in staged.items():
            target = integration / name
            engine._reject_symlink_components(target, "reviewed assertion-union target")
            raw = _raw_git(integration, "cat-file", "blob", preview["resolved"][name]["blob"])
            recovery.require(hashlib.sha256(raw).hexdigest() == preview["resolved"][name]["sha256"],
                             "reviewed union blob changed")
            target.write_bytes(raw)
        engine.git(integration, ["add", "-A"], "stage exact reviewed assertion union")
        recovery.require(engine.git(integration, ["write-tree"], "verify staged union") == preview["tree"],
                         "staged union differs from reviewed tree")
        engine.git(integration, ["commit", "-m", "Merge current authority with reviewed assertion union"],
                   "commit reviewed current-contract baseline")
    else:
        engine.git(integration, ["merge", "--no-ff", "--no-edit", aggregate],
                   "merge current-contract baseline")

def _conflict_rows(repo, output=None):
    """Read exact regular-file stages; never accept a deletion or mode conflict."""
    if output is None:
        output = subprocess.check_output(["git", "ls-files", "--unmerged"], cwd=repo, text=True)
    rows = {}
    for line in output.splitlines():
        if "\t" not in line:
            continue
        metadata, name = line.split("\t", 1)
        fields = metadata.split()
        recovery.require(len(fields) == 3 and fields[0] == "100644" and fields[2] in {"1", "2", "3"}
                         and re.fullmatch(r"[A-Za-z0-9_./-]+", name) and ".." not in Path(name).parts,
                         "reviewed union requires ordinary bounded text conflicts")
        rows.setdefault(name, {})[fields[2]] = fields[1]
    recovery.require(0 < len(rows) <= 16 and all(set(row) == {"1", "2", "3"} for row in rows.values()),
                     "reviewed union needs complete three-way regular-file conflicts")
    return rows


def _merge_preview(repo, parent, aggregate, evidence, run, scope):
    """Allow only explicitly reviewed, assertion-preserving Python test unions."""
    import ast
    from workflow_revision import _raw_git
    result = subprocess.run(["git", "merge-tree", "--write-tree", parent, aggregate], cwd=repo, capture_output=True, text=True)
    recovery.require(result.returncode in {0, 1} and result.stdout.splitlines(), "current-contract merge preview failed")
    tree = result.stdout.splitlines()[0]
    if result.returncode == 0:
        return {"tree": tree, "conflicts": {}, "resolved": {}}
    conflicts = _conflict_rows(repo, result.stdout)
    reviews = []
    for reference in evidence:
        path = run / reference["path"]
        if path.suffix == ".json":
            value = read(path)
            if value.get("schema") == "workflow/current-contract-merge-review-v1":
                reviews.append(value)
    recovery.require(len(reviews) == 1, "merge conflict needs one explicit assertion-union review")
    review = reviews[0]
    recovery.require(set(review) == {"schema", "parent", "aggregate", "files", "code_review", "security_review", "checks"}
                     and review["parent"] == parent and review["aggregate"] == aggregate
                     and review["code_review"] == review["security_review"] == "passed"
                     and set(review["files"]) == set(conflicts) and review["checks"] == "preserved both assertion sets; Python syntax passed",
                     "assertion-union review does not bind exact merge inputs")
    resolved = {}
    with tempfile.TemporaryDirectory(prefix="current-contract-merge-") as temporary:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(temporary) / "index")}
        subprocess.run(["git", "read-tree", tree], cwd=repo, env=env, capture_output=True, check=True)
        for name, row in conflicts.items():
            relative = Path(name)
            recovery.require(relative.is_relative_to(Path(scope) / "tests") and relative.suffix == ".py",
                             "reviewed union is limited to existing Python test source")
            blobs = [_raw_git(repo, "cat-file", "blob", row[key]) for key in ("1", "2", "3")]
            recovery.require(all(len(raw) <= 1024 * 1024 and b"\x00" not in raw for raw in blobs),
                             "assertion-union source is binary or oversized")
            merged = subprocess.run(["git", "merge-file", "--union", "--object-id", row["2"], row["1"], row["3"]],
                                    cwd=repo, capture_output=True, text=True)
            recovery.require(merged.returncode == 0, "assertion union failed")
            blob = merged.stdout.strip()
            raw = _raw_git(repo, "cat-file", "blob", blob)
            recovery.require(len(raw) <= 2 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == review["files"][name],
                             "union differs from reviewed bytes")
            syntax = ast.parse(raw)
            compile(syntax, name, "exec")
            asserts = {ast.dump(node, include_attributes=False) for node in ast.walk(syntax) if isinstance(node, ast.Assert)}
            recovery.require(all({ast.dump(node, include_attributes=False) for node in ast.walk(ast.parse(original))
                                  if isinstance(node, ast.Assert)} <= asserts for original in blobs[1:]),
                             "union lost an original assertion")
            resolved[name] = {"blob": blob, "sha256": hashlib.sha256(raw).hexdigest()}
            subprocess.run(["git", "update-index", "--add", "--cacheinfo", "100644", blob, name],
                           cwd=repo, env=env, capture_output=True, check=True)
        tree = subprocess.check_output(["git", "write-tree"], cwd=repo, env=env, text=True).strip()
    return {"tree": tree, "conflicts": conflicts, "resolved": resolved}


def _failed_reference(run, execution, coordinator, basis, wave):
    """Address the old producer target directly; never claim it is current."""
    import workflow_execution as engine
    from workflow_validation import _root as validation_root, verify_failed_wave_receipt, digest as validation_digest
    target = {"run_id": run.name, "execution_id": execution, "wave_id": wave["wave_id"], "task_id": None,
              "basis_sha256": engine.canonical_digest(basis), "head": wave["integration_head"],
              "tree": engine.git(Path(coordinator["integration_worktree"]), ["rev-parse", wave["integration_head"] + "^{tree}"],
                                 "verify historical validation tree"),
              "inputs": {task: read(engine.result_path(run, execution, wave["wave_id"], task))["result_digest"]
                         for task in wave["task_ids"]}}
    index = read(validation_root(run, execution) / "targets" / (validation_digest(target) + ".json"))
    reference = {"receipt_sha256": index["receipt_sha256"], "target": target}
    verify_failed_wave_receipt(run, execution, reference)
    return reference


def _replay_validate(run, execution, intent):
    """Recheck mutable authority at every pre-effect replay boundary."""
    import workflow_factory as factory
    import workflow_execution as engine
    from workflow_impact import _identity_files
    from workflow_resources import require_released
    from workflow_validation import require_quiescent, plan_path
    from workflow_deferred_writers import require_no_live_writers
    from workflow_continuation import _execution_candidate
    recovery.require(factory.admission(run) == intent["epoch"], "current-contract authority changed")
    recovery._evidence(run, intent["candidate"]["evidence"])
    require_released(run)
    require_quiescent(run)
    require_no_live_writers(run, except_wave=(execution, intent["retained"]["coordinator"]["active_wave"]))
    c = engine._load_coordinator(run, execution)
    prior = intent["coordinator"]
    aggregate = Path(prior["project_root"])
    recovery.require(engine.head(aggregate) == intent["aggregate_head"] and engine.clean(aggregate)
                     and engine.branch(aggregate) == prior["base_branch"],
                     "aggregate changed before current-contract effect")
    integration = Path(c["integration_worktree"])
    parent, current = prior["integration_head"], engine.head(integration)
    recovery.require(engine.clean(integration) and engine.branch(integration) == prior["integration_branch"],
                     "integration changed before current-contract effect")
    if current != parent:
        recovery.require(engine.git(integration, ["rev-parse", current + "^{tree}"], "verify replay merge tree") == intent["tree"]
                         and engine.git(integration, ["show", "-s", "--format=%P", current], "verify replay parents").split()
                         == [parent, intent["aggregate_head"]], "integration is outside the exact recovery merge")
    recovery.require(c["integration_head"] in {parent, current}
                     and c["status"] in {"deferred", intent["retained"]["coordinator"]["status"], "repair_required"}
                     and c.get("active_wave") in {None, intent["retained"]["coordinator"]["active_wave"]},
                     "integration coordinator is outside the recovery stages")
    binding = factory.binding(run, execution, current=False)
    if binding != intent["before"]:
        transition = read(run / "factory/rebindings" / (binding["transition"] + ".json"))
        dispatch = read(_root(run, execution, digest(intent["candidate"])) / "dispatch.json")["attempt"]
        recovery.require(transition == {"schema": SCHEMA + "/binding", "execution_id": execution,
            "before": intent["before"], "epoch_sha256": intent["candidate"]["epoch_sha256"],
            "generation": digest(intent["candidate"]), "dispatch_id": dispatch["dispatch_id"], "candidate_head": current},
            "replay adopted an unrelated epoch binding")
    recovery.require(c["factory_epoch"] in (intent["before"], binding), "coordinator epoch drifted")
    recovery.require(_identity_files(Path(c["selected_project_root"]), owner=prior["owner"],
                     task_policy=intent["reviewed_basis"]["old"]["task_acceptance_policy"])
                     == intent["reviewed_basis"]["current"]["identities"], "reviewed helper closure changed")
    recovery.require(hashlib.sha256(Path(prior["plan_path"]).read_bytes()).hexdigest() == prior["plan_digest"]
                     and read(plan_path(Path(prior["plan_path"]))) == intent["validation_plan"],
                     "retained acceptance contract changed")
    saved = read(run / intent["retained"]["snapshot"])["snapshot"]
    recovery.require(_execution_candidate(run, execution, c)["workers"] == saved["workers"],
                     "retained worker candidate changed")
    for key, row in intent["retained"].get("stopped_writers", {}).get("tasks", {}).items():
        wave, task = key.split("/")
        state = read(engine.task_path(run, execution, wave, task))
        if state["status"] == "superseded":
            state = {**state, "status": "running"}
        recovery.require(digest(state) == row["state_sha256"], "stopped writer state changed")
    allowed = {"status", "updated_at", "deferred_sha256", "active_wave", "integration_head", "factory_epoch",
               "factory_replan_from", "current_contract_generation"}
    recovery.require({k: v for k, v in c.items() if k not in allowed}
                     == {k: v for k, v in prior.items() if k not in allowed}, "recovery coordinator drifted")


def admit(run, session, candidate):
    """Charge once, retain failed work, and select a current planning baseline.

An immutable intent permits only exact replay. No old task is certified, no
historical diagnosis is replaced, and a distinct locked plan is still required.
"""
    import workflow_execution as engine
    import workflow_factory as factory
    execution = candidate.get("execution_id")
    recovery._root(run, execution)
    identity = digest(candidate)
    root = _root(run, execution, identity)
    with lock(run.parent), try_lock(engine.execution_dir(run, execution)):
        recovery._authorized(run, session)
        if (root / "complete.json").exists():
            receipt = read(root / "complete.json")
            retained = _intent(run, execution, identity)
            recovery.require(receipt.get("schema") == SCHEMA + "/admitted" and receipt.get("generation") == identity
                             and receipt.get("intent_sha256") == retained["sha256"], "generation receipt changed")
            events = [row for row in recovery.history(run, execution) if row["sha256"] == receipt["recovery_sha256"]]
            recovery.require(len(events) == 1 and events[0]["action"] == "revalidate"
                             and events[0]["payload"]["generation"] == identity
                             and events[0]["payload"]["result"]["attempt"]["dispatch_id"] == receipt["dispatch_id"],
                             "generation lost its exact recovery event")
            recovery.require(factory.binding(run, execution, current=False, reference=digest(receipt["binding"]))
                             == receipt["binding"], "generation binding changed")
            return receipt
        if (root / "intent.json").exists():
            intent = _intent(run, execution, identity)
            recovery.require(intent["candidate"] == candidate
                             and factory.digest(factory.epoch(run)) == candidate["epoch_sha256"],
                             "interrupted generation changed its authority")
        else:
            for previous in (recovery._root(run, execution) / "generations").glob("*/intent.json"):
                prior_root = previous.parent
                recovery.require((prior_root / "complete.json").exists(), "finish the existing current-contract generation")
                prior = read(prior_root / "complete.json")
                recovery.require((run / "repairs" / execution / "completions" / (prior["dispatch_id"] + ".json")).exists(),
                                 "reconcile the previous counted generation before another attempt")
            intent = _validate_candidate(run, session, candidate)
            recovery._put(root / "intent.json", intent)
        owner = recovery._owner()
        _replay_validate(run, execution, intent)
        with recovery._diagnostic_scope(run, execution), owner._transition_lock(run, execution):
            classification = _classify(run, execution, identity, intent)
            result = owner._begin_remediation_unlocked(run, execution, classification["classification_id"],
                "localized", candidate["hypothesis"],
                str((root / "intent.json").relative_to(run)))
        recovery._put(root / "dispatch.json", {"attempt": result["attempt"]})
        _replay_validate(run, execution, intent)
        with _scope(run, execution):
            _activate(run, execution, identity, intent, classification, result["attempt"])
        head = recovery.current(run, execution)
        if head["sha256"] == candidate["expected_head"]:
            head = recovery._append(run, execution, "revalidate", "recovering",
                {"operation_id": identity, "result": {"attempt": result["attempt"]},
                 "control": owner._load_control(run, execution), "generation": identity},
                previous=head["sha256"], anchor=head["anchor_sha256"])
        recovery.require(head["payload"].get("generation") == identity, "generation publication changed")
        receipt = {"schema": SCHEMA + "/admitted", "generation": identity, "recovery_sha256": head["sha256"],
                   "dispatch_id": result["attempt"]["dispatch_id"], "next_skill": "sdlc-create-plan",
                   "intent_sha256": intent["sha256"], "binding": factory.binding(run, execution)}
        recovery._put(root / "complete.json", receipt)
        return receipt


def _activate(run, execution, identity, intent, classification, attempt):
    import workflow_execution as engine
    import workflow_factory as factory
    from workflow_revision import _reconcile
    coordinator = engine._load_coordinator(run, execution)
    original = intent["retained"]["coordinator"]
    if coordinator["status"] == "deferred":
        engine._save_coordinator(run, execution, {k: v for k, v in original.items() if k != "deferred_sha256"})
    stopped = intent["retained"].get("stopped_writers", {}).get("tasks", {})
    waves = {key.split("/")[0] for key in stopped}
    recovery.require(len(waves) <= 1, "current revalidation supports one stopped wave")
    if stopped:
        wave = next(iter(waves))
        rows = []
        for key, retained in stopped.items():
            task = key.split("/")[1]
            assignment = read(run / retained["assignment_path"])
            proof = {"schema": "workflow/writer-reconciliation-v1", "execution_id": execution,
                "wave_id": wave, "task_id": task, "assignment_digest": assignment["assignment_digest"],
                "basis_sha256": assignment["basis_sha256"], "termination_sha256": retained["termination_sha256"],
                "retained_worktree": assignment["worktree"], "retained_branch": assignment["branch"],
                "disposition": "superseded", "prior_status": "running", "current_contract_revision_id": identity}
            rows.append({"task_id": task, "proof": proof,
                         "proof_path": f"execution/{execution}/reconciliations/{wave}-{task}.json"})
        _reconcile(run, execution, {"writers": rows, "wave_id": wave, "revision_id": identity}, "current_contract")
        coordinator = engine._load_coordinator(run, execution)
        coordinator.update(active_wave=None, status="repair_required")
        engine._save_coordinator(run, execution, coordinator)
    elif original.get("active_wave"):
        # Retirement cannot use ordinary completion: that producer correctly
        # requires the old epoch to still be current. No success is recorded.
        from workflow_validation import verify_failed_wave_receipt
        wave_id = original["active_wave"]
        path = engine.wave_path(run, execution, wave_id)
        wave = read(path)
        bound = authority(run, execution, classification, attempt["dispatch_id"], active=True)
        if wave.get("status") != "failed":
            recovery.require(wave.get("status") == "integrated"
                             and wave["integration_head"] == bound["integration_commit"]
                             and not wave["active_task_ids"], "retained integrated failure changed")
            failed = intent["failed_validation"]
            receipt = verify_failed_wave_receipt(run, execution, failed)
            recovery.require(receipt["target"]["head"] == wave["integration_head"],
                             "retained failure targets another integration")
            evidence = "Retained failed producer; explicit current-contract revalidation."
            failure = {"schema": "agentic-sdlc/wave-failure-v1", "wave_id": wave_id,
                "integration_head": wave["integration_head"], "authority": bound,
                "evidence": evidence, "validation_failure": failed}
            failure["digest"] = engine.sha256_json(failure)
            wave.update(status="failed", combined_failure=failure, combined_evidence=evidence)
            write(path, wave)
        else:
            recovery.require(engine._validated_wave_failure(run, execution, wave) == bound,
                             "retained failed wave belongs to another authority")
        coordinator = engine._load_coordinator(run, execution)
        coordinator.update(active_wave=None, status="repair_required")
        engine._save_coordinator(run, execution, coordinator)
    coordinator = engine._load_coordinator(run, execution)
    repo, integration = Path(coordinator["project_root"]), Path(coordinator["integration_worktree"])
    parent = intent["coordinator"]["integration_head"]
    recovery.require(engine.head(repo) == intent["aggregate_head"] and engine.clean(repo)
                     and engine.branch(repo) == coordinator["base_branch"]
                     and engine.branch(integration) == coordinator["integration_branch"],
                     "current-contract baseline changed during activation")
    if engine.head(integration) == parent:
        recovery.require(engine.clean(integration), "interrupted current-contract merge requires diagnosis")
        _merge_baseline(integration, intent["aggregate_head"], intent["merge"])
    current = engine.head(integration)
    recovery.require(engine.clean(integration) and engine._is_ancestor(repo, parent, current)
                     and engine._is_ancestor(repo, intent["aggregate_head"], current)
                     and engine.git(integration, ["rev-parse", current + "^{tree}"], "verify recovery tree") == intent["tree"],
                     "current-contract baseline differs from reviewed merge")
    if current != parent:
        recovery.require(engine.git(integration, ["show", "-s", "--format=%P", current], "verify recovery parents").split()
                         == [parent, intent["aggregate_head"]], "current-contract merge has foreign ancestry")
    transition = {"schema": SCHEMA + "/binding", "execution_id": execution, "before": intent["before"],
                  "epoch_sha256": intent["candidate"]["epoch_sha256"], "generation": identity,
                  "dispatch_id": attempt["dispatch_id"], "candidate_head": current}
    binding = factory.advance_binding(run, execution, transition)
    coordinator.update(integration_head=current, factory_epoch=binding,
                       factory_replan_from=intent["coordinator"]["plan_digest"], current_contract_generation=identity)
    engine._save_coordinator(run, execution, coordinator)


def review_plan(run, execution, coordinator, plan, replacement, policy):
    """Bind a genuinely new plan while preserving every original check."""
    identity = coordinator.get("current_contract_generation")
    if identity is None:
        return None
    import workflow_execution as engine
    import workflow_factory as factory
    intent = _intent(run, execution, identity)
    root = _root(run, execution, identity)
    admitted = read(root / "complete.json")
    dispatch = read(root / "dispatch.json")["attempt"]
    classification = recovery._owner()._load_classification(run, execution, dispatch["classification_id"])
    authority(run, execution, classification, dispatch["dispatch_id"], active=True)
    recovery.require(admitted["binding"] == factory.binding(run, execution), "current-contract planning epoch changed")
    old = intent["validation_plan"]
    from workflow_validation import checks_for
    recovery.require(replacement["wave_checks"] == old["wave_checks"]
                     and checks_for(replacement, stage="final") == checks_for(old, stage="final", historical=True)
                     and all(replacement["task_checks"].get(task) == checks for task, checks in old["task_checks"].items()),
                     "current-contract planning cannot weaken original acceptance")
    tasks = engine.parse_locked_plan(plan.read_text())
    new_tasks = [task for task in tasks if task.task_id not in coordinator["task_waves"]]
    recovery.require(bool(new_tasks), "current-contract execution requires a fresh corrective task")
    for task in new_tasks:
        recovery.require(task.diagnosis_id == classification["diagnosis_id"]
                         and task.regression_oracle == intent["candidate"]["oracle"],
                         "fresh task lost its historical diagnosis or original oracle")
        criteria = policy["tasks"][task.task_id]["criteria"]
        checks = [row["check"]["definition"] for row in criteria
                  if row["disposition"] == "check" and row["purpose"] == "implementation"
                  and row.get("check", {}).get("kind") == "command"]
        recovery.require(all(check in checks for check in [*old["wave_checks"],
                         *checks_for(old, stage="final", historical=True)]),
                         "fresh task must execute every original acceptance check")
    # A superseded worker is never a PASS. Carry its task-only mandatory checks
    # and prerequisite obligations into the new tasks as well as wave checks.
    new_policies = [policy["tasks"][task.task_id] for task in new_tasks]
    new_checks = [row["check"] for item in new_policies for row in item["criteria"]
                  if row["purpose"] == "implementation" and row["disposition"] == "check"]
    new_requires = [value for item in new_policies for value in item["requires"]]
    for key in intent["retained"].get("stopped_writers", {}).get("tasks", {}):
        old_policy = intent["reviewed_basis"]["old"]["task_acceptance_policy"]["tasks"][key.split("/")[1]]
        recovery.require(all(row["check"] in new_checks for row in old_policy["criteria"]
                             if row["purpose"] == "implementation" and row["disposition"] != "not_applicable")
                         and all(value in new_requires for value in old_policy["requires"]),
                         "fresh tasks omit original stopped-task checks or prerequisites")
        recovery.require(all(check in replacement["task_checks"][task.task_id]
                             for check in old["task_checks"][key.split("/")[1]] for task in new_tasks),
                         "fresh task validation omits stopped-task checks")
    proof = {"schema": SCHEMA + "/plan", "generation": identity, "intent_sha256": intent["sha256"],
             "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
             "validation_plan_sha256": engine.canonical_digest(replacement),
             "task_acceptance_policy_sha256": engine.canonical_digest(policy),
             "new_task_ids": [task.task_id for task in new_tasks], "original_checks": old["wave_checks"],
             "dispatch_id": dispatch["dispatch_id"], "binding": admitted["binding"]}
    fingerprint = digest(proof)
    recovery._put(root / "plans" / (fingerprint + ".json"), proof)
    return fingerprint


def _verification(run, execution, identity):
    """Read actual ordinary producers; a narrative PASS cannot close recovery."""
    import workflow_execution as engine
    import workflow_factory as factory
    from workflow_resources import require_released
    from workflow_validation import require_quiescent, verify_recorded_wave
    from workflow_objectives import _writers_quiescent
    require_released(run)
    require_quiescent(run)
    _writers_quiescent(run)
    intent = _intent(run, execution, identity)
    root = _root(run, execution, identity)
    coordinator = engine._load_coordinator(run, execution)
    recovery.require(coordinator.get("current_contract_generation") == identity
                     and not coordinator.get("factory_replan_from") and not coordinator.get("active_wave"),
                     "current-contract corrective execution is incomplete")
    admitted = read(root / "complete.json")
    recovery.require(factory.binding(run, execution) == admitted["binding"], "current-contract verification epoch changed")
    engine._verify_execution_objective_impact(run, execution, coordinator)
    plan_id = coordinator.get("current_contract_plan")
    recovery.require(isinstance(plan_id, str) and recovery.HASH.fullmatch(plan_id), "fresh plan proof is missing")
    path = root / "plans" / (plan_id + ".json")
    plan = read(path)
    recovery.require(digest(plan) == plan_id and plan["generation"] == identity
                     and plan["plan_sha256"] == coordinator["plan_digest"], "fresh plan proof changed")
    records = {str(path.relative_to(run)): digest(plan), str((root / "intent.json").relative_to(run)): digest(intent)}
    covered = set()
    for wave_id in coordinator["wave_ids"]:
        recovery.require(engine._wave_satisfied(run, execution, coordinator, wave_id), "original acceptance remains unfinished")
        wave_path = engine.wave_path(run, execution, wave_id)
        wave = read(wave_path)
        if wave["status"] != "done":
            continue
        _, receipt = verify_recorded_wave(run, execution, wave, coordinator)
        if any(task in plan["new_task_ids"] for task in wave["task_ids"]):
            recovery.require(receipt["plan_sha256"] == plan["validation_plan_sha256"],
                             "fresh wave did not run the frozen corrective plan")
            records.update(recovery._wave_records(run, execution, wave_path, wave_path))
            covered.update(wave["task_ids"])
    recovery.require(set(plan["new_task_ids"]) <= covered, "fresh tasks lack ordinary task and combined acceptance")
    return {"schema": SCHEMA + "/verification", "execution_id": execution, "generation": identity,
            "dispatch_id": admitted["dispatch_id"], "intent_sha256": intent["sha256"],
            "head": coordinator["integration_head"], "plan_sha256": coordinator["plan_digest"],
            "disposition": "current_contract_verified", "records": records}


def verify_completion(run, execution, dispatch, reference):
    """Classifier gate for this typed completion, including historical replay."""
    relative = Path(reference)
    prefix = Path("evidence/current-contract") / execution
    recovery.require(relative.parent == prefix and recovery.HASH.fullmatch(relative.stem)
                     and relative.suffix == ".json", "current-contract completion needs its producer verification")
    proof = read(run / relative)
    recovery.require(digest(proof) == relative.stem and proof.get("schema") == SCHEMA + "/verification"
                     and proof.get("execution_id") == execution and proof.get("dispatch_id") == dispatch
                     and proof.get("disposition") == "current_contract_verified", "current-contract verification changed")
    intent = _intent(run, execution, proof["generation"])
    recovery.require(proof["intent_sha256"] == intent["sha256"], "verification lost its generation authority")
    recovery._verify_resolution_records(run, {"payload": {"records": proof["records"]}})
    completed = run / "repairs" / execution / "completions" / (dispatch + ".json")
    if completed.exists():
        recovery.require(read(completed)["verification_reference"] == reference,
                         "historical completion selected another verification")
    else:
        recovery.require(proof == _verification(run, execution, proof["generation"]),
                         "completion was not produced by fresh ordinary acceptance")
    return proof


def observe_obligations(run, execution, parent_dispatch, *, admitted=None, prospective_completion=None):
    """Carry the exact retained parent gates; never certify a parent repair."""
    owner = recovery._owner()
    matches = []
    for path in (recovery._root(run, execution) / "generations").glob("*/complete.json"):
        generation = path.parent.name
        if admitted is not None and generation != admitted.get("generation"):
            continue
        intent = _intent(run, execution, generation)
        chain = intent["control"]["suspended_repairs"]
        frames = [owner._load_suspension(run, execution, item) for item in chain]
        if not any(frame["dispatch_id"] == parent_dispatch for frame in frames):
            continue
        receipt = read(path)
        recovery.require(receipt["generation"] == generation and receipt["intent_sha256"] == intent["sha256"],
                         "obligation generation receipt changed")
        child = receipt["dispatch_id"]
        dispatch = read(run / "repairs" / execution / "dispatches" / (child + ".json"))
        classification = owner._load_classification(run, execution, dispatch["classification_id"])
        recovery.require(classification.get("current_contract_generation") == generation
                         and classification.get("current_contract_intent_sha256") == intent["sha256"],
                         "obligation child belongs to another generation")
        authority(run, execution, classification, child)
        events = [row for row in recovery.history(run, execution) if row["sha256"] == receipt["recovery_sha256"]]
        recovery.require(len(events) == 1 and events[0]["action"] == "revalidate"
                         and events[0]["payload"].get("generation") == generation
                         and events[0]["payload"]["result"]["attempt"]["dispatch_id"] == child,
                         "obligation generation lost its admitted recovery event")
        completion_path = run / "repairs" / execution / "completions" / (child + ".json")
        completion = read(completion_path) if completion_path.exists() else prospective_completion
        if completion_path.exists() and prospective_completion is not None and prospective_completion.get("dispatch_id") == child:
            recovery.require(completion == prospective_completion, "prospective child completion changed")
        if completion is None or completion.get("dispatch_id") != child:
            continue
        recovery.require(completion["result"] == "succeeded" and completion["execution_id"] == execution
                         and completion["sha256"] == owner._digest({k: v for k, v in completion.items() if k != "sha256"}),
                         "obligation continuation requires exact successful child completion")
        proof = verify_completion(run, execution, child, completion["verification_reference"])
        recovery.require(proof["generation"] == generation and proof["intent_sha256"] == intent["sha256"],
                         "obligation acceptance belongs to another generation")
        invalidations = list(intent["control"]["invalidations"])
        for surface in classification["invalidates"]:
            row = {"event_id": classification["event_id"], "classification_id": classification["classification_id"],
                   "surface": surface}
            if row not in invalidations:
                invalidations.append(row)
        owner._validated_invalidations(run, execution, invalidations)
        matches.append({"schema": SCHEMA + "/obligation-continuation", "execution_id": execution,
            "generation": generation, "intent_sha256": intent["sha256"], "parent_dispatch_id": parent_dispatch,
            "child_dispatch_id": child, "completion_sha256": completion["sha256"],
            "verification_sha256": digest(proof), "suspension_chain": chain,
            "ancestor_dispatch_ids": [frame["dispatch_id"] for frame in frames], "invalidations": invalidations})
    recovery.require(len(matches) <= 1, "current-contract obligation continuation is ambiguous")
    result = matches[0] if matches else None
    recovery.require(admitted is None or result == admitted, "current-contract obligation continuation changed")
    return result


def resumption_bridge(run, event, parent, interrupted, child_dispatch, *, admitted=None):
    """Authenticate one frozen provisional-to-diagnosed edge, not a repair."""
    execution = event["execution_id"]
    owner = recovery._owner()
    proof = observe_obligations(run, execution, parent["dispatch_id"],
                               admitted=admitted.get("obligations") if admitted else None)
    recovery.require(proof is not None, "historical interruption lacks completed current-contract authority")
    frames = [owner._load_suspension(run, execution, item) for item in proof["suspension_chain"]]
    indexes = [index for index, frame in enumerate(frames) if frame == parent]
    recovery.require(len(indexes) == 1 and indexes[0] + 1 < len(frames),
                     "historical interruption is not an adjacent frozen edge")
    index = indexes[0]
    child = frames[index + 1]
    classification, attempt = owner._pending_repair(run, execution, child["context"])
    recovery.require(child["dispatch_id"] == child_dispatch == attempt["dispatch_id"]
                     and child["context"]["current_event_id"] == event["event_id"]
                     and parent["interruption_event_id"] == interrupted["event_id"]
                     and event == owner._load_event(run, execution, event["event_id"])
                     and interrupted == owner._load_event(run, execution, interrupted["event_id"]),
                     "historical interruption identities changed")
    recovery.require(interrupted["cause_status"] == "unknown"
                     and interrupted["proposed_classification"] is None
                     and event["cause_status"] in {"proven", "high_confidence"}
                     and classification["classification"] == "TEST_DEFECT"
                     and classification["source"] == "diagnosis",
                     "historical interruption is not a provisional test diagnosis")
    diagnosis = owner._load_diagnosis(run, execution, classification["diagnosis_id"], event)
    recovery.require(diagnosis["result"] == "test_defect"
                     and diagnosis["confidence"] in {"proven", "high_confidence"},
                     "historical interruption lacks its proven diagnosis")
    for key in ("execution_id", "criterion_id", "execution_lifecycle", "integration_commit", "fingerprints"):
        recovery.require(event[key] == interrupted[key], "historical interruption producer changed")
    for key in ("original_acceptance", "worker_result"):
        value = event["evidence_digests"].get(key)
        recovery.require(isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value)
                         and value == interrupted["evidence_digests"].get(key),
                         "historical interruption producer evidence changed")
    root = run / "repairs" / execution
    provisional = []
    for path in (root / "classifications").glob("*.json"):
        row = read(path)
        if row.get("event_id") == interrupted["event_id"]:
            row = owner._load_classification(run, execution, path.stem)
            recovery.require(row["classification"] == "UNKNOWN_DEFECT"
                             and row["diagnosis_id"] is None,
                             "provisional interruption already has a causal classification")
            provisional.append(row["classification_id"])
    recovery.require(len(provisional) == 1, "provisional interruption classification is ambiguous")
    # Consult immutable receipts, never mutable counters: a previous dispatch
    # cannot be erased by restoring a historical control projection.
    for path in (root / "dispatches").glob("*.json"):
        row = read(path)
        recovery.require(row.get("event_id") != interrupted["event_id"],
                         "provisional interruption already has a repair dispatch")
    result = {"schema": SCHEMA + "/historical-interruption", "execution_id": execution,
              "obligations": proof, "parent_suspension_id": proof["suspension_chain"][index],
              "child_suspension_id": proof["suspension_chain"][index + 1],
              "parent_dispatch_id": parent["dispatch_id"], "child_dispatch_id": child_dispatch,
              "provisional_event_id": interrupted["event_id"], "provisional_classification_id": provisional[0],
              "diagnosed_event_id": event["event_id"], "diagnosis_id": diagnosis["diagnosis_id"],
              "classification_id": classification["classification_id"]}
    recovery.require(admitted is None or result == admitted, "historical interruption proof changed")
    return result


def resolve(run, session, candidate):
    """Resolve current acceptance truthfully; keep normal gate obligations."""
    recovery.require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "generation", "evidence"}, "invalid current-contract resolution")
    import workflow_execution as engine
    execution, identity = candidate["execution_id"], candidate["generation"]
    with lock(run.parent), try_lock(engine.execution_dir(run, execution)):
        recovery._authorized(run, session)
        operation = digest(candidate)
        for row in recovery.history(run, execution):
            if row["payload"].get("operation_id") == operation:
                recovery._verify_resolution_records(run, row)
                return row
        head = recovery.current(run, execution)
        recovery.require(head and head["state"] == "recovering" and head["sha256"] == candidate["expected_head"]
                         and head["payload"].get("generation") == identity, "current-contract resolution head changed")
        evidence = recovery._evidence(run, candidate["evidence"])
        proof = _verification(run, execution, identity)
        reference = f"evidence/current-contract/{execution}/{digest(proof)}.json"
        recovery._put(run / reference, proof)
        owner = recovery._owner()
        with owner._transition_lock(run, execution):
            result = owner._complete_remediation_unlocked(run, execution, proof["dispatch_id"], "succeeded", reference)
        completion = run / "repairs" / execution / "completions" / (proof["dispatch_id"] + ".json")
        records = {**proof["records"], reference: digest(proof), str(completion.relative_to(run)): digest(read(completion))}
        intent = _intent(run, execution, identity)
        return recovery._append(run, execution, "resolve", "resolved", {
            "operation_id": operation, "issue_id": recovery._anchor(run, execution)["context"]["issue"]["issue_id"],
            "disposition": "current_contract_verified", "historical_diagnosis_id": intent["control"]["current_diagnosis_id"],
            "evidence": evidence, "records": records, "verification": reference,
            "control": result["control"]}, previous=head["sha256"], anchor=head["anchor_sha256"])
