"""One counted retry of the original prepared-TDD setup/collection command."""
import hashlib
import os
from pathlib import Path
import re
import stat


def require(owner, ok, message):
    if not ok:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def _root(owner, run, execution):
    return owner._repair_root(run, execution) / "initial-setup"


def fingerprints(owner, run, event):
    """Prepared phases bind a basis/plan, not the later phase's full map."""
    from workflow_publication import _basis
    from workflow_state import read
    from project_specs_lib.source_bundle import read_source
    execution = event["execution_id"]
    coordinator = owner._workflow_engine()._load_coordinator(run, execution)
    phase = owner._phase_state(run, execution)
    identifiers = phase.get("fingerprint_ids")
    require(owner, isinstance(identifiers, list) and identifiers,
            "prepared setup phase fingerprints are missing")
    selected = {}
    for item in identifiers:
        require(owner, isinstance(item, str) and ":" in item
                and owner.DIGEST_RE.fullmatch(item.split(":", 1)[1]),
                "prepared setup phase fingerprint is invalid")
        name, value = item.split(":", 1)
        require(owner, name not in selected, "prepared setup phase fingerprint is duplicated")
        selected[name] = value.removeprefix("sha256:")
    identity = _basis(run, execution)
    require(owner, identity is not None and selected.get("basis") == identity,
            "prepared setup basis differs from its phase")
    basis = read(run / "bases" / execution / (identity + ".json"))
    plan = Path(coordinator["plan_path"])
    require(owner, plan.is_relative_to(run / "plans") and not plan.is_symlink()
            and basis["execution_id"] == execution and basis["plan_path"] == str(plan)
            and basis["plan_digest"] == selected.get("plan") == coordinator["plan_digest"]
            == hashlib.sha256(read_source(run, str(plan.relative_to(run)))).hexdigest(),
            "prepared setup locked plan changed")
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    actual = {"basis": identity, "plan": coordinator["plan_digest"],
              **{name: hashlib.sha256(read_source(project, f"docs/{name}.md")).hexdigest()
                 for name in ("requirements", "design")}}
    original = event["fingerprints"]
    require(owner, set(original) == set(actual)
            and all(isinstance(value, str) and owner.DIGEST_RE.fullmatch(value)
                    and value.removeprefix("sha256:") == actual[name] for name, value in original.items()),
            "initial setup inputs or worker ownership changed")
    return original


def _snapshot(owner, run, event, *, quiescence=True):
    engine = owner._workflow_engine()
    coordinator = engine._load_coordinator(run, event["execution_id"])
    integration = Path(coordinator["integration_worktree"])
    from workflow_objectives import _writers_quiescent
    if quiescence:
        _writers_quiescent(run)
    require(owner, coordinator["status"] == "prepared"
            and coordinator["integration_head"] == engine.head(integration) == event["integration_commit"]
            and fingerprints(owner, run, event) == event["fingerprints"]
            and not any((run / "execution" / event["execution_id"] / "assignments").rglob("*.json")),
            "initial setup inputs or worker ownership changed")
    cwd = integration / coordinator["project_scope"]
    names = engine.git(integration, ["ls-files", "-z", "--cached", "--others", "--exclude-standard",
                                     "--", coordinator["project_scope"]], "inspect retained TDD inputs").split("\0")
    require(owner, len(names) <= 100_000, "initial setup input inventory exceeds bound")
    files = {}
    total_bytes = 0
    for name in sorted(set(names) - {""}):
        path = integration / name
        require(owner, path.resolve().is_relative_to(cwd.resolve()) and not path.is_symlink(),
                "initial setup input escapes its checkout")
        before = path.stat()
        require(owner, stat.S_ISREG(before.st_mode),
                "initial setup input is unsupported")
        total_bytes += before.st_size
        require(owner, total_bytes <= 1024**3, "initial setup input inventory exceeds 1 GiB")
        fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        fingerprint = hashlib.sha256()
        actual_size = 0
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as stream:
            require(owner, all(getattr(before, field) == getattr(os.fstat(stream.fileno()), field)
                               for field in fields), "initial setup input changed before hashing")
            while chunk := stream.read(1024 * 1024):
                actual_size += len(chunk)
                require(owner, actual_size <= before.st_size, "initial setup input grew while hashing")
                fingerprint.update(chunk)
            require(owner, actual_size == before.st_size
                    and all(getattr(before, field) == getattr(os.fstat(stream.fileno()), field)
                            for field in fields), "initial setup input changed while hashing")
        after = path.stat()
        require(owner, all(getattr(before, name) == getattr(after, name) for name in fields),
                "initial setup input changed during observation")
        files[name] = {"sha256": fingerprint.hexdigest(), "mode": stat.S_IMODE(before.st_mode)}
    return {"cwd": str(cwd), "head": coordinator["integration_head"],
            "fingerprints": event["fingerprints"],
            "phase_fingerprints": owner._phase_state(run, event["execution_id"])["fingerprint_ids"], "files": files}


def admit(owner, run, event, classification, reference):
    """Bind the retry to an original command already in the failure evidence."""
    from workflow_state import read
    path = run / reference
    require(owner, not Path(reference).is_absolute() and ".." not in Path(reference).parts
            and path.resolve().is_relative_to(run) and not path.is_symlink(),
            "initial setup observation must be retained in the run")
    require(owner, path.stat().st_size <= 1024**2, "initial setup observation exceeds bound")
    raw = path.read_bytes()
    require(owner, "sha256:" + hashlib.sha256(raw).hexdigest() in event["evidence_digests"].values(),
            "initial setup command is not bound to the original failure")
    observed = read(path)
    context = _snapshot(owner, run, event)
    argv = observed.get("argv")
    require(owner, observed.get("cwd") == context["cwd"] and isinstance(argv, list) and argv
            and all(isinstance(arg, str) and arg and "\0" not in arg for arg in argv)
            and type(observed.get("exit_code")) is int and observed["exit_code"] != 0,
            "initial setup observation lacks the original failed invocation")
    value = {"schema": "agentic-sdlc/initial-setup-inputs-v1", "event_id": event["event_id"],
             "classification_id": classification["classification_id"], "observation": reference,
             "observation_sha256": hashlib.sha256(raw).hexdigest(), "context": context,
             "check": {"id": "initial-tdd-setup", "argv": argv,
                       "environment_keys": ["PATH", "LANG", "LC_ALL", "TZ"],
                       "execution_policy": {"observation_interval_seconds": 30, "deadline": None}}}
    owner._store_immutable(_root(owner, run, event["execution_id"]) /
                           (classification["classification_id"] + ".json"), value, "initial setup inputs")
    return value


def run_retry(owner, run, execution, dispatch_id):
    from workflow_objectives import authorize_coordinator
    from workflow_transition import runtime_session_identity
    from workflow_validation import _run_check
    from workflow_state import WorkflowError, lock, read, write
    from workflow_author_operations import guard_mutation
    run = Path(run).resolve()
    execution = owner._feature_id(execution)
    require(owner, isinstance(dispatch_id, str) and re.fullmatch(r"[0-9a-f]{64}", dispatch_id),
            "initial setup dispatch identity is invalid")
    root = _root(owner, run, execution)
    operation = run / "execution" / execution / "validation/operations" / (
        owner._digest(["initial-tdd-setup", dispatch_id]) + ".json")
    with lock(root / "operations" / dispatch_id):
        with owner._failure_transition_lock(run, execution, worker_bound=True):
            authorize_coordinator(run, runtime_session_identity(), owner="agentic-sdlc")
            guard_mutation(run, "verification", execution)
            classification, dispatch = owner._pending_repair(run, execution, owner._load_control(run, execution))
            require(owner, dispatch["dispatch_id"] == dispatch_id
                    and classification.get("corrective_mode") == "initial_tdd_setup_retry",
                    "initial setup requires its charged dispatch")
            event = owner._load_event(run, execution, dispatch["event_id"])
            inputs = owner._read_json(root / (classification["classification_id"] + ".json"))
            output = root / (dispatch_id + ".result.json")
            if output.exists():
                receipt = completion(owner, run, execution, classification, dispatch,
                                     str(output.relative_to(run)), historical=True, expected_outcome=None)
                saved = read(operation)
                require(owner, saved["target"]["dispatch_id"] == dispatch_id
                        and saved["inputs_sha256"] == owner._digest(inputs), "setup reservation changed")
                write(operation, {**saved, "status": "verified", "receipt": receipt})
                return receipt
            started = root / (dispatch_id + ".started.json")
            require(owner, not started.exists(), "interrupted setup needs diagnosis; command is never replayed")
            intent = {"dispatch_id": dispatch_id, "inputs_sha256": owner._digest(inputs)}
            reservation = {"schema": "workflow/validation-operation-v2", "status": "running",
                           "target": {"execution_id": execution, "stage": "initial-tdd-setup",
                                      "dispatch_id": dispatch_id}, "inputs_sha256": owner._digest(inputs)}
            if operation.exists():
                # Publication cut before started.json: the operation lock is
                # reacquired and the command could not yet have been invoked.
                require(owner, read(operation) == reservation, "setup reservation changed")
                require(owner, inputs["context"] == _snapshot(owner, run, event, quiescence=False),
                        "retained TDD drafts changed")
            else:
                require(owner, inputs["context"] == _snapshot(owner, run, event), "retained TDD drafts changed")
                write(operation, reservation, exclusive=True)
            owner._store_immutable(started, intent, "initial setup start")

        def authority(sample=None):
            try:
                with owner._failure_transition_lock(run, execution, worker_bound=True):
                    authorize_coordinator(run, runtime_session_identity(), owner="agentic-sdlc")
                    guard_mutation(run, "verification", execution)
                    _, pending = owner._pending_repair(run, execution, owner._load_control(run, execution))
                    require(owner, pending["dispatch_id"] == dispatch_id, "initial setup dispatch changed")
                return "continue"
            except WorkflowError as error:
                if error.code == "WORKFLOW_BUSY":
                    return "health_unknown"
                raise

        quiescent = False
        try:
            result = _run_check(inputs["check"], Path(inputs["context"]["cwd"]), control=authority, run_dir=run)
            quiescent = result["local_group_quiescent"] is True
            with owner._failure_transition_lock(run, execution, worker_bound=True):
                authorize_coordinator(run, runtime_session_identity(), owner="agentic-sdlc")
                guard_mutation(run, "verification", execution)
                _, pending = owner._pending_repair(run, execution, owner._load_control(run, execution))
                require(owner, pending["dispatch_id"] == dispatch_id and read(operation) == reservation,
                        "initial setup dispatch or reservation changed")
                require(owner, inputs["context"] == _snapshot(owner, run, event, quiescence=False),
                        "retained TDD drafts changed")
                receipt = {"schema": "agentic-sdlc/initial-setup-result-v1", **intent, "result": result}
                owner._store_immutable(output, receipt, "initial setup result")
                write(operation, {**reservation, "status": "verified", "receipt": receipt})
                return receipt
        except BaseException as error:
            quiescent = quiescent or getattr(error, "observation", {}).get("local_group_quiescent") is True
            write(operation, {**reservation, "status": "interrupted", "termination_proven": quiescent})
            raise


def completion(owner, run, execution, classification, dispatch, reference, *, historical,
               expected_outcome="passed"):
    root = _root(owner, run, execution)
    expected = root / (dispatch["dispatch_id"] + ".result.json")
    require(owner, reference == str(expected.relative_to(run)), "initial setup requires its producer receipt")
    inputs = owner._read_json(root / (classification["classification_id"] + ".json"))
    receipt = owner._read_json(expected)
    result = receipt.get("result", {})
    outcome = result.get("outcome")
    code = result.get("exit_code")
    valid_result = (outcome in {"passed", "failed"}
                    and (code is None or type(code) is int)
                    and (outcome == "passed") == (code == 0 and result.get("stop_reason") == "exited"))
    require(owner, receipt.get("schema") == "agentic-sdlc/initial-setup-result-v1"
            and receipt.get("dispatch_id") == dispatch["dispatch_id"]
            and receipt.get("inputs_sha256") == owner._digest(inputs)
            and owner._read_json(root / (dispatch["dispatch_id"] + ".started.json")) == {
                "dispatch_id": dispatch["dispatch_id"], "inputs_sha256": owner._digest(inputs)}
            and result.get("check_sha256") == owner._digest(inputs["check"])
            and valid_result and (expected_outcome is None or outcome == expected_outcome)
            and result.get("output_complete") is True and result.get("local_group_quiescent") is True,
            "initial setup retry did not prove successful collection" if expected_outcome == "passed"
            else "initial setup terminal result is invalid or differs from the requested outcome")
    if not historical:
        event = owner._load_event(run, execution, dispatch["event_id"])
        require(owner, inputs["context"] == _snapshot(owner, run, event), "retained TDD drafts changed")
    return receipt
