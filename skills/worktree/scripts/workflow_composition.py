"""One exact-head composition writer; independent candidate workers may continue.

The managed outer is advanced only by the existing promotion owner after this
owner has executed all incoming and incorporated frozen checks on the new tree.
"""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
import hashlib
from pathlib import Path
import re
import time

from workflow_state import WorkflowError, digest, lock, read, write
from workflow_factory import immutable, binding, candidate_admission
from workflow_factory import admission as admission  # re-exported as composition.admission

SHA = re.compile(r"[0-9a-f]{64}\Z")


def require(condition, message):
    if not condition:
        raise WorkflowError("COMPOSITION_BLOCKED", message)


def execution_quiescent(run_dir, execution_id):
    from workflow_validation import require_quiescent
    from workflow_resources import active_leases
    require_quiescent(run_dir, execution_id)
    require(not any(read(path).get("active_task_ids")
                    for path in (run_dir / "execution" / execution_id / "waves").glob("*.json")),
            "incoming candidate still has active workers")
    require(not any(item.get("execution_id") == execution_id for item in active_leases(run_dir)),
            "incoming candidate retains runtime leases")


def require_candidate_mutable(run_dir, execution_id):
    root, intent = _latest(run_dir, execution_id, enforce_writer=False)
    if intent is not None:
        status = read(root / "operation.json")["status"] if (root / "operation.json").exists() else "preparing"
        require(status in {"retired", "superseded", "complete"}, "retire the aggregate transaction or supersede its helper basis before changing its candidate")


def finalized_candidate(run_dir, execution_id, coordinator):
    import workflow_execution as engine
    reference = coordinator.get("factory_finalization")
    require(isinstance(reference, str) and SHA.fullmatch(reference), "candidate finalization is missing")
    value = read(run_dir / "factory/finalizations" / (reference + ".json"))
    checkout = Path(coordinator["integration_worktree"])
    require(digest(value) == reference and value.get("schema") == "workflow/factory-finalization-v1"
            and value["execution_id"] == execution_id and value["head"] == coordinator["integration_head"]
            and value["plan_sha256"] == coordinator["plan_digest"]
            and value["issue_evidence"] == coordinator.get("issue_evidence")
            and engine.clean(checkout) and engine.head(checkout) == value["head"]
            and engine.branch(checkout) == coordinator["integration_branch"], "finalized candidate drifted")
    return reference


def delivery_scope(run_dir, execution_id, *, historical=False):
    coordinator = read(run_dir / "execution" / execution_id / "coordinator.json")
    if coordinator.get("factory_epoch") is None:
        return None
    value = proof(run_dir, execution_id, reference=coordinator.get("composition"), historical=historical)
    require(value["receipt"]["head"] == coordinator.get("promoted_head")
            and value["intent"]["candidate_head"] == coordinator["integration_head"],
            "delivery composition changed")
    return sorted([*value["intent"]["incorporated"], execution_id])


def _selected(run_dir):
    pointer = read(run_dir / "factory/aggregate-operation.json")
    require(set(pointer) == {"sha256"} and isinstance(pointer["sha256"], str)
            and SHA.fullmatch(pointer["sha256"]), "aggregate reservation is invalid")
    root = run_dir / "factory/compositions" / pointer["sha256"]
    intent = read(root / "intent.json")
    require(digest(intent) == pointer["sha256"] and intent.get("schema") == "workflow/composition-intent-v1"
            and intent["run_id"] == run_dir.name, "aggregate intent changed")
    return root, intent


def _checks(run_dir, executions, *, historical_executions=()):
    from workflow_validation import load_frozen_plan, checks_for
    from workflow_impact import canonical_digest
    records = []
    for execution in executions:
        coordinator = read(run_dir / "execution" / execution / "coordinator.json")
        pointer = read(run_dir / "objective-impact/execution" / (execution + ".json"))
        basis = read(run_dir / pointer["path"])
        require(canonical_digest(basis) == pointer["sha256"] and basis["execution_id"] == execution
                and basis["plan_digest"] == coordinator["plan_digest"]
                and basis["validation_plan_sha256"] == coordinator["validation_plan_sha256"], "composition basis changed")
        historical = execution in historical_executions
        plan = load_frozen_plan(run_dir, execution, pointer["sha256"], historical=historical)
        # Qualified keys retain the execution and plan; check IDs may repeat
        # across slices. All incorporated checks are rerun when impact is unknown.
        records.extend({"execution_id": execution, "plan_sha256": coordinator["plan_digest"],
                        "basis_sha256": pointer["sha256"], "check": check}
                       for check in checks_for(plan, stage="composition", historical=historical))
    require(bool(records), "composition requires executable acceptance")
    return records


def _historical_checks(run_dir, intent):
    """Rebuild final-stage checks from frozen bases, never mutable pointers."""
    from workflow_validation import load_frozen_plan, checks_for
    records = []
    for execution in [*sorted(intent["incorporated"]), intent["execution_id"]]:
        selected = [row for row in intent["checks"] if row.get("execution_id") == execution]
        require(bool(selected), "composition omits frozen final acceptance")
        fingerprint = selected[0]["basis_sha256"]
        plan = load_frozen_plan(run_dir, execution, fingerprint, historical=True)
        basis = read(run_dir / "bases" / execution / (fingerprint + ".json"))
        records.extend({"execution_id": execution, "plan_sha256": basis["plan_digest"],
                        "basis_sha256": fingerprint, "check": check}
                       for check in checks_for(plan, stage="composition", historical=True))
    return records


def _latest(run_dir, execution_id, *, enforce_writer=True):
    """Recover one execution's append-only lineage independently of writer selection."""
    paths = list((run_dir / "factory/compositions").glob("*/intent.json"))
    require(len(paths) <= 4096, "composition history exceeds its record bound")
    rows = []
    for path in paths:
        value = read(path)
        require(digest(value) == path.parent.name, "composition history changed")
        operation = path.parent / "operation.json"
        observed = read(operation) if operation.exists() else {"status": "preparing"}
        status = observed.get("status")
        if status == "retired":
            retirement(run_dir, path.parent.name)
        elif status == "superseded":
            from workflow_composition_recovery import supersession
            supersession(run_dir, path.parent.name)
        elif status == "complete":
            completion = read(run_dir / "delivery" / value["execution_id"] / "completion.json")
            require(observed.get("completion_sha256") == digest(completion)
                    and observed.get("head") == completion.get("result_sha")
                    and not (path.parent / "checkout").exists(), "completed aggregate reservation changed")
            # Full delivery verification occurs below for every incorporated
            # result before a new intent or Git effect is published.
        require(not enforce_writer or status in {"complete", "retired", "superseded"} or value["execution_id"] == execution_id,
                "another retained aggregate intent owns the writer, including unpublished initialization")
        if value["execution_id"] == execution_id:
            rows.append((path.parent, value))
    rows.sort(key=lambda item: item[1]["generation"])
    predecessor = None
    for index, (root, value) in enumerate(rows, 1):
        require(type(value["generation"]) is int and value["generation"] == index
                and value["predecessor"] == predecessor, "composition history is forked or incomplete")
        predecessor = root.name
    return rows[-1] if rows else (None, None)


def derive_merge(repo, outer, candidate):
    """The single Git merge policy shared by composition and typed pin derivation."""
    import workflow_execution as engine
    merge = engine._run(["git", "merge-tree", "--write-tree", outer, candidate],
                        repo, "freeze aggregate merge tree", check=False)
    require(merge.returncode in {0, 1}, "merge-tree observation failed before composition")
    return {"merge_exit_code": merge.returncode,
            "merge_output_sha256": hashlib.sha256(merge.stdout.encode()).hexdigest(),
            "tree": merge.stdout.splitlines()[0] if merge.returncode == 0 else None}


def derive_driver_projection(repo, outer, candidate):
    """Expose clean driver blobs without claiming a conflicted aggregate passed.

    The merge policy is identical to derive_merge. Structured output is needed
    because conflict markers alone cannot identify every unresolved path. Only
    regular-file content conflicts are usable for this partial projection.
    """
    import workflow_execution as engine
    merge = engine._run(["git", "merge-tree", "--write-tree", "--messages", "-z", outer, candidate],
                        repo, "derive selected driver merge", check=False)
    require(merge.returncode in {0, 1} and len(merge.stdout.encode()) <= 1024 * 1024,
            "driver merge observation failed or exceeded its bound")
    fields = merge.stdout.split("\0")
    require(fields[-1] == "" and re.fullmatch(r"[0-9a-f]{40}", fields[0]) is not None,
            "driver merge framing is invalid")
    tree, index, stages = fields[0], 1, {}
    def safe_path(name):
        path = Path(name)
        return (bool(name) and not path.is_absolute() and path.as_posix() == name
                and not {"..", ".git"}.intersection(path.parts)
                and not any(ord(char) < 32 for char in name))
    while index < len(fields) and fields[index]:
        match = re.fullmatch(r"(100644|100755) [0-9a-f]{40} ([123])\t(.+)", fields[index])
        require(match is not None and safe_path(match[3]), "unsupported driver merge conflict entry")
        name, stage = match[3], int(match[2])
        require(stage not in stages.setdefault(name, set()), "duplicate driver merge conflict stage")
        stages[name].add(stage)
        index += 1
    require(index < len(fields), "driver merge section separator is absent")
    index += 1
    conflicts = set()
    while index < len(fields) - 1:
        require(fields[index].isdigit() and 1 <= int(fields[index]) <= 64,
                "driver merge informational paths are malformed")
        count = int(fields[index])
        require(index + count + 2 < len(fields) - 1, "driver merge informational record is incomplete")
        paths = fields[index + 1:index + 1 + count]
        kind = fields[index + 1 + count]
        require(all(safe_path(name) for name in paths), "driver merge informational path is unsafe")
        if kind != "Auto-merging":
            require(kind == "CONFLICT (contents)" and count == 1,
                    "driver projection requires ordinary content conflicts")
            conflicts.update(paths)
        index += count + 3
    require(index == len(fields) - 1 and set(stages) == conflicts
            and all(value == {1, 2, 3} for value in stages.values())
            and (merge.returncode == 1) == bool(conflicts) and len(conflicts) <= 64,
            "driver merge conflict closure is incomplete")
    return {"merge_exit_code": merge.returncode,
            "merge_output_sha256": hashlib.sha256(merge.stdout.encode()).hexdigest(),
            "tree": tree, "unresolved_paths": sorted(conflicts)}


def prepare(run_dir, execution_id, *, expected_outer_head, session):
    import workflow_execution as engine
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_delivery import verify_completion
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "composition", execution_id)
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        check_dispatch(run_dir)
        cohort = candidate_admission(run_dir, execution_id)
        coordinator = engine._load_coordinator(run_dir, execution_id)
        execution_quiescent(run_dir, execution_id)
        require(coordinator["status"] == "integrated", "finalize the integrated candidate before composition")
        finalization = finalized_candidate(run_dir, execution_id, coordinator)
        engine._require_resolved_failures(run_dir, execution_id, coordinator)
        candidate, repo = Path(coordinator["integration_worktree"]), Path(coordinator["project_root"])
        require(engine.clean(candidate) and engine.head(candidate) == coordinator["integration_head"]
                and engine.branch(candidate) == coordinator["integration_branch"], "sealed candidate drifted")
        engine._verify_execution_objective_impact(run_dir, execution_id, coordinator)
        require(engine.clean(repo) and engine.branch(repo) == coordinator["base_branch"]
                and engine.head(repo) == expected_outer_head, "aggregate compare-and-swap predecessor changed")
        incorporated = {}
        for path in sorted((run_dir / "delivery").glob("*/completion.json")):
            value = verify_completion(run_dir, read(path))
            require(value["execution_id"] != execution_id, "candidate already completed")
            engine.git(repo, ["merge-base", "--is-ancestor", value["result_sha"], expected_outer_head], "verify incorporated slice")
            incorporated[value["execution_id"]] = digest(value)
        checks = _checks(run_dir, [*sorted(incorporated), execution_id], historical_executions=incorporated)
        from workflow_completed_test_revision import require_original_checks
        require_original_checks(run_dir, execution_id, coordinator, checks)
        recovery = None
        generation, predecessor = 1, None
        pointer = run_dir / "factory/aggregate-operation.json"
        previous_root, previous = _latest(run_dir, execution_id)
        if previous is not None:
            prior_status = (read(previous_root / "operation.json")["status"]
                            if (previous_root / "operation.json").exists() else "preparing")
            if prior_status == "retired":
                retired = retirement(run_dir, digest(previous))
                _repair_authority(run_dir, execution_id, retired["authority"]["dispatch_id"],
                                  retired["failure"], require_active=True)
                recovery = {"intent_sha256": digest(previous), "retirement_sha256": digest(retired)}
                generation, predecessor = previous["generation"] + 1, digest(previous)
            elif prior_status == "superseded":
                from workflow_composition_recovery import supersession
                superseded = supersession(run_dir, digest(previous))
                incoming = [record for record in checks if record["execution_id"] == execution_id]
                require(incoming and all(record["basis_sha256"] == superseded["candidate"]["new_basis_sha256"]
                        and record["plan_sha256"] == superseded["candidate"]["plan_sha256"] for record in incoming),
                        "superseded composition requires fresh settlement of its reviewed helper basis")
                recovery = {"intent_sha256": digest(previous), "helper_supersession_sha256": digest(superseded)}
                generation, predecessor = previous["generation"] + 1, digest(previous)
            elif prior_status != "complete":
                recovery = previous.get("recovery")
                generation, predecessor = previous["generation"], previous["predecessor"]
            else:
                require(False, "execution already owns completed aggregate history")
        merge = derive_merge(repo, expected_outer_head, coordinator["integration_head"])
        if merge["merge_exit_code"] == 0:
            from workflow_completed_test_revision import require_pin_projection
            require_pin_projection(run_dir, execution_id, coordinator, expected_outer_head, merge["tree"])
        intent = {"schema": "workflow/composition-intent-v1", "run_id": run_dir.name,
                  "execution_id": execution_id, "candidate_head": coordinator["integration_head"],
                  "candidate_base": coordinator["base_head"], "outer_head": expected_outer_head,
                  "outer_branch": coordinator["base_branch"], "repository": str(repo),
                  "epoch": cohort, "incorporated": incorporated, "checks": checks,
                  "finalization": finalization, "recovery": recovery,
                  "generation": generation, "predecessor": predecessor,
                  "producer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  **merge}
        if previous is not None and prior_status not in {"complete", "retired", "superseded"}:
            require(previous == intent, "initialization replay cannot replace retained composition inputs")
        root = run_dir / "factory/compositions" / digest(intent)
        if pointer.exists():
            previous_root, previous = _selected(run_dir)
            if previous != intent:
                require((previous_root / "operation.json").exists()
                        and read(previous_root / "operation.json").get("status") in {"complete", "retired", "superseded"},
                        "another aggregate transaction is retained; complete or recover its owner")
        immutable(root / "intent.json", intent)
        write(pointer, {"sha256": digest(intent)})
        operation = root / "operation.json"
        if merge["merge_exit_code"]:
            failed = {"status": "failed", "termination_proven": True, "outcomes": [],
                      "failure_code": "COMPOSITION_CONFLICT", "head": None, "tree": None, "candidate": None}
            immutable(root / "failure.json", failed)
            if not operation.exists():
                write(operation, failed, exclusive=True)
            require(False, "aggregate merge conflict retained; classify and count recovery before retry")
        if operation.exists():
            prior = read(operation)
            require(prior["status"] in {"preparing", "prepared", "verified"}, "failed composition requires counted recovery")
            if prior["status"] != "preparing":
                _candidate(root, intent)
                return prior
        else:
            write(operation, {"status": "preparing"}, exclusive=True)
        checkout = root / "checkout"
        if not checkout.exists():
            from workflow_capacity import resource_capacity, _occupied_worktrees, policy
            require(resource_capacity(run_dir, 1) > 0, "composition admission lacks memory or CPU headroom")
            require(len(_occupied_worktrees(run_dir, repo, policy(run_dir))) <= policy(run_dir)["worker_worktree_limit"],
                    "composition exceeds retained worktree budget")
            engine.git(repo, ["worktree", "add", "--detach", str(checkout), expected_outer_head], "allocate aggregate candidate")
        require(engine.clean(checkout), "interrupted aggregate merge retains changes; diagnose without retry")
        current = engine.head(checkout)
        if current == expected_outer_head:
            engine.git(checkout, ["merge", "--no-ff", "--no-edit", intent["candidate_head"]], "compose finalized candidate")
            current = engine.head(checkout)
        parents = engine.git(checkout, ["show", "-s", "--format=%P", "HEAD"], "verify aggregate parents").split()
        require(parents == [expected_outer_head, intent["candidate_head"]]
                and engine.git(checkout, ["rev-parse", "HEAD^{tree}"], "verify aggregate contents") == intent["tree"],
                "composition parent identities or merged contents changed")
        value = {"status": "prepared", "head": current,
                 "tree": engine.git(checkout, ["rev-parse", "HEAD^{tree}"], "bind aggregate tree")}
        write(operation, value)
        return value


def _candidate(root, intent):
    import workflow_execution as engine
    value = read(root / "operation.json")
    checkout = root / "checkout"
    require(value["status"] in {"prepared", "validating", "verified"}
            and engine.clean(checkout) and engine.head(checkout) == value["head"]
            and engine.git(checkout, ["rev-parse", "HEAD^{tree}"], "verify aggregate tree") == value["tree"] == intent["tree"]
            and engine.git(checkout, ["show", "-s", "--format=%P", "HEAD"], "verify aggregate lineage").split()
            == [intent["outer_head"], intent["candidate_head"]], "aggregate candidate drifted")
    return value, checkout


@contextmanager
def _finalization_lock(run_dir):
    """Retry only acquisition contention; never replay protected body effects."""
    with ExitStack() as acquired:
        while True:
            try:
                acquired.enter_context(lock(run_dir.parent))
                break
            except WorkflowError as error:
                if error.code != "WORKFLOW_BUSY":
                    raise
                time.sleep(.05)
        yield


def validate(run_dir, execution_id, *, session):
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_validation import _run_check
    import workflow_execution as engine
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "composition", execution_id)
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        check_dispatch(run_dir)
        root, intent = _selected(run_dir)
        require(intent["execution_id"] == execution_id and intent["epoch"] == binding(run_dir, execution_id),
                "aggregate reservation belongs to another candidate or epoch")
        value, checkout = _candidate(root, intent)
        if value["status"] == "validating" and (root / "produced.json").exists():
            proof(run_dir, execution_id)
            write(root / "operation.json", {"status": "verified", "head": value["head"], "tree": value["tree"]})
            return proof(run_dir, execution_id)
        if value["status"] == "verified":
            return proof(run_dir, execution_id)
        require(value["status"] == "prepared", "prior aggregate evaluation must be reconciled")
        require(engine.head(Path(intent["repository"])) == intent["outer_head"], "aggregate parent moved before evaluation")
        running = {**value, "status": "validating", "session_sha256": run["coordinator_session_sha256"]}
        write(root / "operation.json", running)
    outcomes = []
    quiet = True
    def authority(sample=None):
        try:
            with lock(run_dir.parent):
                current, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
                check_dispatch(run_dir)
                require(current["coordinator_session_sha256"] == running["session_sha256"]
                        and read(root / "operation.json") == running, "aggregate evaluator authority changed")
            return "continue"
        except WorkflowError as error:
            if error.code == "WORKFLOW_BUSY":
                return "health_unknown"
            raise
    try:
        for record in intent["checks"]:
            check = record["check"]
            while authority() != "continue":
                time.sleep(check["execution_policy"]["observation_interval_seconds"])
            quiet = False
            result = _run_check(check, checkout, control=authority, run_dir=run_dir)
            quiet = result.get("local_group_quiescent") is True
            outcomes.append({"execution_id": record["execution_id"], "plan_sha256": record["plan_sha256"], "result": result})
            if result["outcome"] != "passed":
                break
        with _finalization_lock(run_dir):
            authorize_coordinator(run_dir, session, owner="agentic-sdlc")
            check_dispatch(run_dir)
            require(read(root / "operation.json") == running, "aggregate evaluation reservation changed")
            _candidate(root, intent)
            require(engine.head(Path(intent["repository"])) == intent["outer_head"], "aggregate parent moved during evaluation")
            require(intent["epoch"] == binding(run_dir, execution_id)
                    and intent["checks"] == _checks(run_dir, [*sorted(intent["incorporated"]), execution_id],
                                                   historical_executions=intent["incorporated"]),
                    "aggregate inputs changed during evaluation")
            receipt = {"schema": "workflow/composition-validation-v1", "intent_sha256": digest(intent),
                       "head": value["head"], "tree": value["tree"], "outcomes": outcomes}
            immutable(root / "attempt.json", receipt)
            require(quiet and len(outcomes) == len(intent["checks"])
                    and all(row["result"]["outcome"] == "passed" for row in outcomes),
                    "aggregate acceptance failed; retain the candidate and failed evidence")
            immutable(root / "produced.json", {"sha256": digest(receipt)})
            write(root / "operation.json", {**value, "status": "verified"})
            return proof(run_dir, execution_id)
    except BaseException as error:
        if not quiet:
            quiet = getattr(error, "observation", {}).get("local_group_quiescent") is True
        with _finalization_lock(run_dir):
            if (read(root / "operation.json").get("status") == "validating"
                    and not (root / "produced.json").exists()):
                from workflow_continuation import _candidate as failed_candidate
                failed = {**value, "status": "failed", "termination_proven": quiet,
                          "candidate": failed_candidate(checkout) if quiet else None,
                          "outcomes": outcomes, "failure_code": getattr(error, "code", "VALIDATION_INTERRUPTED")}
                immutable(root / "failure.json", failed)
                write(root / "operation.json", failed)
        raise


def proof(run_dir, execution_id, *, reference=None, historical=False):
    """Verify exact produced evidence; historical reads grant no promotion authority."""
    from workflow_validation import digest as check_digest
    if reference is None:
        root, intent = _selected(run_dir)
        identity = digest(intent)
    else:
        require(isinstance(reference, str) and SHA.fullmatch(reference), "invalid composition reference")
        root = run_dir / "factory/compositions" / reference
        intent = read(root / "intent.json")
        identity = reference
    require(digest(intent) == identity and intent["execution_id"] == execution_id, "composition intent changed")
    require(intent["checks"] == _historical_checks(run_dir, intent), "composition final-stage checks changed")
    receipt = read(root / "attempt.json")
    require(receipt.get("schema") == "workflow/composition-validation-v1" and receipt["intent_sha256"] == identity
            and read(root / "produced.json") == {"sha256": digest(receipt)}
            and len(receipt["outcomes"]) == len(intent["checks"]), "aggregate validation was not produced")
    for record, outcome in zip(intent["checks"], receipt["outcomes"]):
        result = outcome["result"]
        require(outcome["execution_id"] == record["execution_id"] and outcome["plan_sha256"] == record["plan_sha256"]
                and result["check_sha256"] == check_digest(record["check"]) and result["id"] == record["check"]["id"]
                and result["outcome"] == "passed" and result["exit_code"] == 0
                and result.get("local_group_quiescent") is True and result.get("output_complete") is True,
                "aggregate check proof is incomplete or changed")
    import workflow_execution as engine
    repo = Path(intent["repository"])
    require(engine.git(repo, ["rev-parse", receipt["head"] + "^{tree}"], "verify composed Git tree") == receipt["tree"] == intent["tree"]
            and engine.git(repo, ["show", "-s", "--format=%P", receipt["head"]], "verify composed Git parents").split()
            == [intent["outer_head"], intent["candidate_head"]], "composition Git lineage changed")
    if not historical:
        require(read(root / "operation.json").get("status") != "superseded",
                "superseded composition success is historical evidence only")
        require(intent["producer_sha256"] == hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
                and intent["epoch"] == binding(run_dir, execution_id)
                and intent["checks"] == _checks(run_dir, [*sorted(intent["incorporated"]), execution_id],
                                               historical_executions=intent["incorporated"]),
                "aggregate validation is stale")
    return {"reference": identity, "intent": intent, "receipt": receipt}


def _repair_authority(run_dir, execution_id, dispatch_id, failure, *, require_active):
    from workflow_task_acceptance import _repair_owner
    try:
        return _repair_owner().composition_recovery_authority(
            run_dir, execution_id, dispatch_id, digest(failure), require_active=require_active)
    except RuntimeError as error:
        if not hasattr(error, "code"):
            raise
        raise WorkflowError(error.code, str(error)) from error


def _retained_checkout(root, intent, failed):
    import workflow_execution as engine
    checkout, repo = root / "checkout", Path(intent["repository"])
    if failed["head"] is None:
        require(not checkout.exists() and checkout.resolve() not in engine.worktrees(repo),
                "unallocated conflict unexpectedly owns a checkout")
    else:
        from workflow_continuation import _candidate as failed_candidate
        require(failed["tree"] == intent["tree"] and failed.get("candidate") is not None
                and failed_candidate(checkout) == failed["candidate"], "retained failed aggregate changed")


def failure(run_dir, reference):
    require(isinstance(reference, str) and SHA.fullmatch(reference), "invalid failed composition reference")
    root = run_dir / "factory/compositions" / reference
    intent, failed = read(root / "intent.json"), read(root / "failure.json")
    require(digest(intent) == reference and failed.get("status") == "failed"
            and failed.get("termination_proven") is True and not (root / "produced.json").exists(),
            "composition failure is not quiescent or has produced success")
    _retained_checkout(root, intent, failed)
    return {"schema": "workflow/composition-failure-v1", "intent_sha256": reference,
            "failure_sha256": digest(failed), "execution_id": intent["execution_id"],
            "candidate_head": intent["candidate_head"], "candidate_plan": next(
                row["plan_sha256"] for row in intent["checks"] if row["execution_id"] == intent["execution_id"])}


def retirement(run_dir, reference):
    root = run_dir / "factory/compositions" / reference
    value = read(root / "retirement.json")
    require(value.get("schema") == "workflow/composition-retirement-v1"
            and value["failure"] == failure(run_dir, reference), "retired failure proof changed")
    authority = _repair_authority(run_dir, value["failure"]["execution_id"],
                                  value["authority"]["dispatch_id"], value["failure"], require_active=False)
    require(authority == value["authority"] and read(root / "operation.json")
            == {"status": "retired", "retirement_sha256": digest(value)}, "retirement receipt changed")
    return value


def retire(run_dir, execution_id, *, reference, dispatch_id, session):
    """Retain failed evidence and release its writer reservation after counted repair."""
    from workflow_objectives import authorize_coordinator, check_dispatch
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "composition", execution_id)
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        check_dispatch(run_dir)
        root, intent = _selected(run_dir)
        require(digest(intent) == reference and intent["execution_id"] == execution_id,
                "retirement must select the exact active aggregate")
        execution_quiescent(run_dir, execution_id)
        failed = failure(run_dir, reference)
        if read(root / "operation.json").get("status") == "retired":
            value = retirement(run_dir, reference)
            require(value["authority"]["dispatch_id"] == dispatch_id, "retirement belongs to another counted repair")
            return value
        authority = _repair_authority(run_dir, execution_id, dispatch_id, failed, require_active=True)
        require(authority["integration_commit"] == failed["candidate_head"]
                and authority["plan_sha256"] == "sha256:" + failed["candidate_plan"],
                "repair belongs to another candidate or plan")
        value = {"schema": "workflow/composition-retirement-v1", "failure": failed, "authority": authority}
        immutable(root / "retirement.json", value)
        write(root / "operation.json", {"status": "retired", "retirement_sha256": digest(value)})
        return retirement(run_dir, reference)


def promotion_target(run_dir, execution_id, coordinator):
    """Called under the existing promotion lock; no merge or test replay."""
    import workflow_execution as engine
    value = proof(run_dir, execution_id)
    root, selected = _selected(run_dir)
    require(selected == value["intent"] and read(root / "operation.json")["status"] == "verified",
            "aggregate reservation is not ready for promotion")
    _candidate(root, selected)
    require(selected["candidate_head"] == coordinator["integration_head"]
            and selected["candidate_base"] == coordinator["base_head"]
            and selected["outer_branch"] == coordinator["base_branch"]
            and selected["repository"] == coordinator["project_root"], "aggregate belongs to another candidate")
    repo = Path(selected["repository"])
    require(engine.clean(repo) and engine.branch(repo) == selected["outer_branch"]
            and engine.head(repo) in {selected["outer_head"], value["receipt"]["head"]},
            "aggregate predecessor changed after validation")
    return value


def complete(run_dir, execution_id):
    """Release only the exact composition after normal local delivery proof."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "composition", execution_id)
        import workflow_execution as engine
        from workflow_delivery import verify_completion
        coordinator = read(run_dir / "execution" / execution_id / "coordinator.json")
        reference = coordinator.get("composition")
        require(isinstance(reference, str) and SHA.fullmatch(reference), "normal promotion has no composition receipt")
        root = run_dir / "factory/compositions" / reference
        intent = read(root / "intent.json")
        require(intent["execution_id"] == execution_id and digest(intent) == reference, "aggregate reservation belongs to another slice")
        completion = verify_completion(run_dir, read(run_dir / "delivery" / execution_id / "completion.json"))
        value = proof(run_dir, execution_id, reference=digest(intent), historical=True)
        require(completion["result_sha"] == value["receipt"]["head"], "normal completion differs from aggregate result")
        expected = {"status": "complete", "head": value["receipt"]["head"],
                    "tree": value["receipt"]["tree"], "completion_sha256": digest(completion)}
        if read(root / "operation.json").get("status") == "complete":
            require(read(root / "operation.json") == expected and not (root / "checkout").exists(),
                    "completed aggregate cleanup changed")
            return
        require(_selected(run_dir)[1] == intent, "another aggregate owns the active reservation")
        checkout = root / "checkout"
        repo = Path(intent["repository"])
        if checkout.exists():
            _candidate(root, intent)
            engine.git(repo, ["merge-base", "--is-ancestor", value["receipt"]["head"], "HEAD"], "verify aggregate reachability")
            engine.git(repo, ["worktree", "remove", str(checkout)], "release exact aggregate candidate")
        require(checkout.resolve() not in engine.worktrees(repo) and not checkout.exists(), "aggregate cleanup is incomplete")
        write(root / "operation.json", expected)
