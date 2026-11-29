"""Counted, observation-backed reconciliation of an orphan validation producer."""
from pathlib import Path
import hashlib
import json
import os

from workflow_state import WorkflowError, read, write, lock, directory, _regular, _identity
from workflow_validation import digest


def require(condition, message):
    if not condition:
        raise WorkflowError("VALIDATION_RECOVERY_INVALID", message)


def _snapshot(path):
    """Parse and hash one bounded, pinned, owner-private file observation."""
    with directory(path.parent) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            before = os.fstat(fd)
            _regular(before)
            data = bytearray()
            while chunk := os.read(fd, 65536):
                data.extend(chunk)
                require(len(data) <= 4 * 1024 * 1024, "evidence exceeds its bound")
            after = os.fstat(fd)
            bound = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            require(_identity(before) == _identity(after) == _identity(bound),
                    "evidence changed during observation")
        finally:
            os.close(fd)
    try:
        value = json.loads(data)
        require(isinstance(value, dict), "evidence must be an object")
        return value, hashlib.sha256(data).hexdigest(), data.decode("utf-8")
    except (ValueError, UnicodeError) as error:
        raise WorkflowError("VALIDATION_RECOVERY_INVALID", "evidence is not valid JSON") from error


def _evidence(run, reference):
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"},
            "bounded evidence reference is required")
    name = reference["path"]
    require(isinstance(name, str) and not Path(name).is_absolute()
            and ".." not in Path(name).parts and Path(name).parts[:1] == ("evidence",),
            "termination evidence must belong to the run")
    path = run / name
    value, raw_sha, _ = _snapshot(path)
    require(raw_sha == reference["sha256"],
            "termination evidence changed")
    return value


def _candidate(run, execution, identity, original, review):
    import workflow_execution as e
    from workflow_support_revision import _basis, _helper_delta
    from workflow_candidate import _verify_history
    from workflow_state import digest as state_digest
    from workflow_validation_isolation import recovery_policy

    coordinator = e._load_coordinator(run, execution)
    cwd = Path(coordinator["integration_worktree"])
    recovery_policy(run, identity, original, cwd)
    old = read(run / "bases" / execution / (identity["basis_sha256"] + ".json"))
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    require(e.canonical_digest(old) == identity["basis_sha256"] == pointer.get("sha256"),
            "orphan validation basis changed")
    current = _basis(run, execution, coordinator, old)
    changed = _helper_delta(old, current)
    require(isinstance(review, dict) and set(review) == {"files", "code_review", "security_review", "checks"}
            and review["files"] == changed and review["code_review"] == review["security_review"] == "passed"
            and isinstance(review["checks"], list) and review["checks"]
            and all(isinstance(row, dict) and row.get("outcome") == "passed"
                    and isinstance(row.get("command"), str) and row["command"] for row in review["checks"]),
            "orphan reconciliation requires the exact reviewed helper-only delta")
    require(coordinator["status"] == "integrated" and coordinator.get("active_wave") is None
            and e.clean(cwd) and e.head(cwd) == identity["head"] == coordinator["integration_head"]
            and e.git(cwd, ["rev-parse", "HEAD^{tree}"], "read orphan candidate tree").strip() == identity["tree"]
            and all(e._wave_satisfied(run, execution, coordinator, wave) for wave in coordinator["wave_ids"]),
            "orphan candidate no longer matches its completed clean target")
    from workflow_validation import load_plan
    _verify_history(run, execution, coordinator, cwd)
    require(digest(load_plan(run, execution, historical=True)) == original["plan_sha256"]
            and identity["inputs"] == {
                "waves": {wave: state_digest(read(e.wave_path(run, execution, wave)))
                          for wave in coordinator["wave_ids"]},
                "authoring_checkpoints": coordinator.get("authoring_checkpoints", [])},
            "orphan plan or recorded candidate inputs changed")


def reconcile(run, execution, operation_id, evidence, helper_review, *, session):
    """Retain the failed trial; no acceptance, basis or budget is advanced."""
    import workflow_execution as e
    import workflow_validation as v
    from workflow_objectives import authorize_coordinator
    from workflow_support_revision import _repair_owner

    require(isinstance(operation_id, str) and e.SHA256_RE.fullmatch(operation_id),
            "exact validation operation identity is required")
    root = v._root(run, execution)
    operation = root / "operations" / (operation_id + ".json")
    initial = read(operation)
    identity = initial.get("target", {})
    require(digest(identity) == operation_id and identity.get("execution_id") == execution
            and identity.get("wave_id") is None and identity.get("task_id") is None,
            "validation operation target changed")
    with lock(root / "operation-locks" / digest([identity.get("wave_id"), identity.get("task_id")])):
        with e._execution_transition_lock(run, execution):
            current, _ = authorize_coordinator(run, session)
            require(helper_review.absolute().is_relative_to(run / "context"),
                    "helper review must belong to the run context")
            review = read(helper_review)
            require(evidence.absolute() == root / "terminations" / (operation_id + ".json"),
                    "exact validation termination observation is required")
            observation = read(evidence)
            require(set(observation) == {"schema", "operation_sha256", "observer_session_sha256",
                    "native_handle", "status", "local_group_quiescent", "resources_quiescent",
                    "observation", "evidence"}
                    and observation["schema"] == "workflow/validation-termination-v1"
                    and observation["observer_session_sha256"] == current["coordinator_session_sha256"]
                    and observation["status"] == "terminated"
                    and observation["local_group_quiescent"] is True
                    and observation["resources_quiescent"] is True
                    and isinstance(observation["native_handle"], str) and observation["native_handle"]
                    and isinstance(observation["observation"], str) and observation["observation"]
                    and set(observation["evidence"]) == {"producer", "processes", "resources"},
                    "independently observed producer and resource termination is required")
            for kind, reference in observation["evidence"].items():
                proof = _evidence(run, reference)
                require(proof.get("operation_id") == operation_id
                        and proof.get("observer_session_sha256") == current["coordinator_session_sha256"]
                        and proof.get("status") == ("terminated" if kind == "producer" else "quiescent"),
                        "termination proof identity or outcome changed")
                if kind == "producer":
                    require(proof.get("native_handle") == observation["native_handle"],
                            "native producer handle changed")

            journal_path = root / "recoveries" / (operation_id + ".json")
            prior = read(journal_path) if journal_path.exists() else None
            if prior:
                original, original_sha, original_bytes = (
                    prior["original_operation"], prior["original_sha256"], prior["original_bytes"])
                require(hashlib.sha256(original_bytes.encode()).hexdigest() == original_sha
                        and json.loads(original_bytes) == original, "original operation snapshot changed")
            else:
                original, original_sha, original_bytes = _snapshot(operation)
            require(original.get("status") in {"preparing", "running"} and original["target"] == identity
                    and original.get("coordinator_session_sha256") == current["coordinator_session_sha256"]
                    and observation["operation_sha256"] == original_sha,
                    "only the exact orphan preparing or running operation can be reconciled")
            owner = _repair_owner()
            if prior:
                attempt = owner._read_json(owner._repair_root(run, execution) / "dispatches" /
                                           (prior["dispatch_id"] + ".json"))
                classification = owner._load_classification(run, execution, prior["classification_id"])
                require(attempt["event_id"] == prior["event_id"]
                        and attempt["classification_id"] == classification["classification_id"]
                        and classification["event_id"] == prior["event_id"], "retained repair authority changed")
            else:
                control = owner._load_control(run, execution)
                classification, attempt = owner._pending_repair(run, execution, control)
            event = owner._load_event(run, execution, attempt["event_id"])
            require(classification["classification"] == "VALIDATION_DEFECT"
                    and event["phase"] == "sdlc-validate-codes"
                    and event["integration_commit"] == identity["head"]
                    and event["evidence_digests"].get("operation") == "sha256:" + original_sha,
                    "counted repair must bind this exact failed validator")
            journal = {"schema": "workflow/validation-recovery-v1", "operation_id": operation_id,
                       "original_sha256": original_sha, "original_operation": original,
                       "original_bytes": original_bytes,
                       "termination_sha256": digest(observation), "termination": observation,
                       "helper_review": review,
                       "event_id": event["event_id"], "classification_id": classification["classification_id"],
                       "dispatch_id": attempt["dispatch_id"]}
            projection = {**original, "status": "interrupted", "termination_proven": True,
                          "failure_code": "ORPHAN_PRODUCER_RECONCILED", "recovery_sha256": digest(journal)}
            require(prior is None or prior == journal, "recovery journal replay changed")
            require(read(operation) in (original, projection), "orphan operation changed during reconciliation")
            result = {"status": "interrupted", "recovery_sha256": digest(journal),
                      "acceptance": "not-established", "requires": "fresh-basis-and-validation"}
            if prior and read(operation) == projection:
                from workflow_validation_isolation import release
                release(run, execution, operation_id)
                return result  # Authenticated historical replay; no current-state effect.
            require(not (root / "targets" / (operation_id + ".json")).exists(),
                    "orphan target already has acceptance")
            _candidate(run, execution, identity, original, review)
            control = owner._load_control(run, execution)
            current_classification, current_attempt = owner._pending_repair(run, execution, control)
            require(current_classification == classification and current_attempt == attempt,
                    "partial recovery no longer has current counted repair authority")
            if prior is None:
                write(journal_path, journal, exclusive=True)
            if read(operation) != projection:
                write(operation, projection)
            from workflow_validation_isolation import release
            release(run, execution, operation_id)
            return result
