"""Continue a suspended initial-TDD verification obligation, without acceptance.

Current causal proof is not a reconstruction of an unknown historical cause.
The ordinary recurrence ledger owns LIFO restoration and lifetime accounting.
"""
from dataclasses import asdict
from pathlib import Path

import repair_recurrence as recurrence

SCHEMA = "agentic-sdlc/initial-tdd-continuation-v1"
REVIEW = "agentic-sdlc/initial-tdd-continuation-review-v1"
LIMITS = ["historical-cause-unproven", "no-acceptance-credit", "no-worker-authority",
          "original-verification-unchanged", "immediate-parent-unresolved", "opaque-wrapper-mapping-reviewed"]


def require(owner, value, message):
    recurrence.require(owner, value, message)


def reference(owner, value):
    return recurrence.reference(owner, value)


def _lineage(owner, run, execution, control, review):
    key = recurrence.lineage(owner, run, execution, control, review)
    ancestor = owner._load_suspension(run, execution, review["ancestor_suspension_id"])
    for context in (ancestor["context"], control):
        classification, attempt = owner._pending_repair(run, execution, context)
        event = owner._load_event(run, execution, context["current_event_id"])
        require(owner, classification["classification"] == "VALIDATION_DEFECT"
                and classification["next_recommended_skill"] == "sdlc-tdd"
                and classification.get("corrective_mode") == "initial_tdd_draft_repair"
                and attempt["remedy_scale"] == "localized"
                and event["execution_lifecycle"] == "prepared" and event["phase"] == "sdlc-tdd"
                and not owner._worker_bound(event) and not event.get("initial_tdd_continuation"),
                "continuation requires original pending initial-TDD repairs")
    old = owner._load_event(run, execution, review["ancestor_event_id"])
    diagnosis = owner._load_diagnosis(run, execution,
        ancestor["context"]["current_diagnosis_id"], old)
    obligation = {"expected": old["expected"], "regression_oracle": diagnosis["regression_oracle"],
                  "required_regression_test": diagnosis["required_regression_test"]}
    require(owner, review["original_obligation"] == obligation,
            "continuation changes the original verification obligation")
    require(owner, "sha256:" + review["contract"]["sha256"] in old["evidence_digests"].values(),
            "original verification contract is not bound by the ancestor event")
    return key


def _review(owner, run, execution, path):
    from workflow_material_adoption_integration import _json_file, _file, _native_rows, _terminal_chain
    from workflow_state import digest
    require(owner, isinstance(path, Path) and path.is_absolute() and path.is_relative_to(run / "context")
            and path == path.resolve(), "continuation review must be canonical owner-private context")
    # The shared safe reader checks regular-file ownership, links and byte bounds.
    import hashlib
    from workflow_material_adoption_git import _read_regular
    raw, _ = _read_regular(path, root=run, limit=4 * 1024 * 1024)
    ref = {"reference": str(path.relative_to(run)), "sha256": hashlib.sha256(raw).hexdigest()}
    value = _json_file(run, ref)
    fields = {"schema", "execution_id", "ancestor_suspension_id", "ancestor_event_id", "ancestor_dispatch_id",
              "parent_event_id", "parent_classification_id", "parent_dispatch_id", "original_obligation",
              "native_session", "archive", "records", "operations", "contract", "causal_evidence",
              "verification_dependency_evidence", "independent_parent_evidence", "review"}
    require(owner, set(value) == fields and value["schema"] == REVIEW
            and value["execution_id"] == execution, "continuation review identity is invalid")
    for key in ("ancestor_suspension_id", "ancestor_event_id", "ancestor_dispatch_id",
                "parent_event_id", "parent_classification_id", "parent_dispatch_id"):
        require(owner, recurrence.HASH.fullmatch(str(value[key])), "invalid continuation lineage identity")
    for key in ("verification_dependency_evidence", "independent_parent_evidence"):
        owner._bounded_string(value[key], key, maximum=2048)
    semantic = value["review"]
    require(owner, type(semantic) is dict and set(semantic) == {"subject_sha256", "rationale", "limits"}
            and semantic["subject_sha256"] == digest({k: v for k, v in value.items() if k != "review"})
            and semantic["limits"] == LIMITS
            and type(semantic["rationale"]) is str and 40 <= len(semantic["rationale"]) <= 8192,
            "continuation semantic review is incomplete or changed")
    _file(run, value["contract"])
    evidence = value["causal_evidence"]
    require(owner, type(evidence) is list and 1 <= len(evidence) <= 8
            and len({row["reference"] for row in evidence}) == len(evidence),
            "continuation needs bounded distinct current causal evidence")
    for row in evidence:
        _file(run, row)
    operations = value["operations"]
    require(owner, type(operations) is list and len(operations) == 2
            and all(type(row) is dict for row in operations)
            and [row.get("kind") for row in operations] == ["verification", "diagnostic"],
            "continuation requires both failed verification and current diagnostic")
    rows, used, last_output = _native_rows(value), set(), 0
    for operation in operations:
        require(owner, set(operation) == {"kind", "chain", "exit_code", "invocation", "qualification",
                                         "outcome", "artifacts", "closure", "binding"}
                and type(operation["exit_code"]) is int and type(operation["closure"]) is str
                and 40 <= len(operation["closure"]) <= 8192
                and type(operation["artifacts"]) is list and 1 <= len(operation["artifacts"]) <= 16
                and all(type(row) is dict for row in operation["artifacts"]),
                "continuation operation custody is incomplete")
        terminal = _terminal_chain(rows, operation["chain"], used, exit_code=operation["exit_code"])
        require(owner, terminal[0]["call"] > last_output,
                "current diagnostic must follow the distinct original verification")
        last_output = terminal[-1]["output"]
        invocation = _json_file(run, operation["invocation"])
        qualification = _json_file(run, operation["qualification"])
        outcome = _json_file(run, operation["outcome"])
        require(owner, type(invocation.get("returncode")) is int and invocation["returncode"] != 0
                and type(invocation.get("argv")) is list and invocation["argv"]
                and type(invocation.get("started_at")) is str and type(invocation.get("completed_at")) is str,
                "continuation invocation is not a retained failed trial")
        require(owner, qualification.get("quiescent") is True
                and qualification.get("scope") == "harness-only"
                and qualification.get("status") == "qualification_failed"
                and type(qualification.get("records")) is list and qualification["records"]
                and all(type(row) is dict for row in qualification["records"])
                and any(row.get("expected_observed") is False for row in qualification["records"]),
                "continuation qualification is not failed and quiescent")
        require(owner, outcome.get("session_quiescent") is True
                and outcome.get("memory_observer_reaped") is True
                and type(outcome.get("memory_observer_exit")) is int and outcome["memory_observer_exit"] == 0
                and outcome.get("owner_error") is False and outcome.get("scope") == "harness-only"
                and outcome.get("session_status") == "qualification_failed"
                and outcome.get("harness_predicates_observed") is False
                and outcome.get("status") == "session_evidence_retained"
                and type(qualification.get("pending_product_obligations")) is list
                and outcome.get("pending_product_obligations") == qualification["pending_product_obligations"]
                and recurrence.HASH.fullmatch(str(outcome.get("launch_sha256")))
                and any(row.get("sha256") == outcome["launch_sha256"] for row in operation["artifacts"]),
                "continuation retains unknown custody or claims acceptance")
        for artifact in operation["artifacts"]:
            _file(run, artifact)
    require(owner, used == set(rows), "continuation native inventory is incomplete or unrelated")
    recurrence.validate_proof(owner, value)
    return ref, value


def _bind_operations(owner, run, review, context):
    """Check exact values covered by the coordinator's opaque-wrapper review.

    Native readers authenticate retained call/terminal facts, not arbitrary JS
    semantics. The review explicitly maps those facts to these pinned inputs.
    """
    from workflow_material_adoption_integration import _json_file, _file
    from workflow_state import digest
    contract = _json_file(run, review["contract"])
    require(owner, type(contract.get("observations")) is int and 0 < contract["observations"] <= 4096
            and contract.get("scope") == "harness-only", "original harness contract is unsupported")
    for operation in review["operations"]:
        binding = operation["binding"]
        fields = {"native_chain_sha256", "argv", "cwd", "entrypoint", "launch", "launch_path", "source_pins",
                  "candidate", "contract_sha256"}
        require(owner, type(binding) is dict and set(binding) == fields
                and binding["native_chain_sha256"] == digest(operation["chain"])
                and binding["candidate"] == context["candidate_binding"]
                and binding["contract_sha256"] == review["contract"]["sha256"],
                "trial binding differs from exact native chain, candidate or original contract")
        invocation = _json_file(run, operation["invocation"])
        require(owner, type(binding["argv"]) is list and len(binding["argv"]) >= 2
                and all(type(arg) is str and arg for arg in binding["argv"])
                and binding["argv"] == invocation.get("argv") and binding["cwd"] == invocation.get("cwd")
                and type(binding["cwd"]) is str and Path(binding["cwd"]).is_absolute(),
                "reviewed native command differs from retained invocation")
        entry = binding["entrypoint"]
        require(owner, type(entry) is dict and set(entry) == {"path", "artifact"}
                and type(entry["path"]) is str and Path(entry["path"]).is_absolute()
                and binding["argv"].count(entry["path"]) == 1
                and entry["artifact"] in operation["artifacts"], "trial entrypoint is not exactly retained")
        entry_bytes = _file(run, entry["artifact"])
        require(owner, binding["launch"] in operation["artifacts"], "trial launch is not retained")
        launch = _json_file(run, binding["launch"])
        outcome = _json_file(run, operation["outcome"])
        require(owner, outcome["launch_sha256"] == binding["launch"]["sha256"]
                and type(launch.get("observations")) is int and launch["observations"] == contract["observations"]
                and launch.get("scope") == contract["scope"] and type(launch.get("pins")) is dict,
                "trial launch/outcome changes the original observation contract")
        owner_pin, python_pin = launch["pins"].get("root_owner"), launch["pins"].get("python")
        require(owner, type(owner_pin) is dict and owner_pin.get("path") == entry["path"]
                and owner_pin.get("resolved") == entry["path"]
                and owner_pin.get("sha256") == entry["artifact"]["sha256"]
                and type(owner_pin.get("bytes")) is int and owner_pin["bytes"] == len(entry_bytes)
                and type(python_pin) is dict and type(python_pin.get("path")) is str
                and Path(python_pin["path"]).is_absolute()
                and type(binding["launch_path"]) is str and Path(binding["launch_path"]).is_absolute()
                and binding["argv"] == [python_pin["path"], "-I", "-B", entry["path"],
                                        binding["launch_path"], binding["launch"]["sha256"]],
                "trial must use the exact pinned owner and explicit launch path/hash ABI")
        source_pins = binding["source_pins"]
        require(owner, type(source_pins) is dict and 1 <= len(source_pins) <= 256,
                "trial has no bounded current candidate source mapping")
        for name, pin_name in source_pins.items():
            require(owner, name in context["candidate_files"] and type(pin_name) is str
                    and pin_name in launch["pins"], "trial source pin is outside current authored candidate")
            pin, actual = launch["pins"][pin_name], context["candidate_files"][name]
            expected_path = str(Path(context["coordinator"]["integration_worktree"]) / name)
            require(owner, type(pin) is dict and pin.get("path") == expected_path
                    and pin.get("resolved") == expected_path and pin.get("sha256") == actual["sha256"]
                    and type(pin.get("bytes")) is int and pin["bytes"] == actual["bytes"],
                    "trial source bytes differ from current authored candidate")


def _context(owner, run, execution):
    from workflow_transition import runtime_session_identity
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_validation_revision import _test_native_inventory
    from workflow_author_operations import guard_mutation, _candidate
    from workflow_material_adoption_integration import _prepared, _records
    from workflow_material_adoption import pristine_records
    from workflow_tdd_authoring import claims, _safe_path
    from workflow_phase import current
    from workflow_state import digest, read
    engine = owner._workflow_engine()
    owned, objective = authorize_coordinator(run, runtime_session_identity(), owner="agentic-sdlc")
    guard_mutation(run, "admission", execution)
    phase = current(run, execution)
    coordinator = engine._load_coordinator(run, execution)
    require(owner, phase.get("current_execution") == execution and phase.get("status") == "running"
            and phase.get("current_phase") == "sdlc-tdd" and not phase.get("needs_human")
            and coordinator.get("status") == "prepared" and coordinator.get("active_wave") is None,
            "continuation requires current unsealed initial TDD")
    engine._factory_admission(run, coordinator)
    basis = engine._verify_execution_objective_impact(run, execution, coordinator)
    _writers_quiescent(run)
    require_released(run)
    require_quiescent(run)
    _test_native_inventory(run)
    expected_waves, expected_tasks, waves, tasks = _prepared(run, execution, coordinator)
    root = engine.execution_dir(run, execution)
    forbidden = {key: [] for key in ("assignments selected_assignments results admissions native_launches sessions "
        "worker_paths worker_branches worker_registrations allocation_journals worker_slots diagnostic_slots "
        "evaluators runtime_leases recovery_history revision_history").split()}
    for folder in ("assignments", "current-assignments", "results", "worker-results", "admissions", "sessions",
                   "allocation", "recoveries", "terminations", "helper-revisions", "baseline-revisions",
                   "test-revisions", "design-revisions", "validation-revisions", "source-revisions"):
        require(owner, not _records(root / folder), "initial TDD retains worker or revision history")
    checkout = Path(coordinator["integration_worktree"])
    engine._reject_symlink_components(checkout, "initial TDD continuation checkout")
    registered = engine.worktrees(Path(owned["git_root"]))
    worker_root = run / "worktrees" / execution / "waves"
    require(owner, not worker_root.exists() and not worker_root.is_symlink()
            and not any(path.is_relative_to(worker_root) for path in registered),
            "initial TDD retains an allocated worker checkout")
    for name in coordinator["wave_ids"]:
        journal = engine.journal_path(run, execution, name)
        require(owner, not journal.exists() and not journal.is_symlink(), "initial TDD has allocation intent")
        for task in waves[name]["task_ids"]:
            branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run.name)}/{engine._safe_id(execution)}/"
                      f"{engine._safe_id(name)}/{engine._safe_id(task)}")
            require(owner, not engine.local_branch_exists(Path(owned["git_root"]), branch),
                    "initial TDD retains a worker branch")
    for folder in ("resource-reservations", "factory/native-launches", "factory/sessions"):
        for path in (run / folder).glob("*.json"):
            require(owner, read(path).get("execution_id") != execution,
                    "initial TDD retains resource or native history")
    require(owner, checkout.resolve() in registered and engine.head(checkout) == coordinator["integration_head"]
            and engine.branch(checkout) == coordinator["integration_branch"]
            and engine.git_common_dir(checkout) == Path(coordinator["git_common_dir"]),
            "initial TDD checkout identity changed")
    pristine_records(coordinator, waves, {"/".join(k): v for k, v in tasks.items()}, expected_waves,
                     {"/".join(k): v for k, v in expected_tasks.items()}, forbidden)
    plan = Path(coordinator["plan_path"])
    candidate = _candidate(checkout, [asdict(row) for row in claims(plan.read_text(), coordinator["project_scope"])], [])
    for name in candidate["files"]:
        _safe_path(name, coordinator["project_scope"])
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    fingerprints = owner._current_fingerprints(run, execution)
    require(owner, fingerprints.get("basis") == "sha256:" + pointer["sha256"]
            and fingerprints.get("plan") == "sha256:" + coordinator["plan_digest"],
            "initial TDD checkpoint does not bind its current basis and plan")
    files = {name: {key: row[key] for key in ("sha256", "mode", "bytes")}
             for name, row in candidate["files"].items()}
    return {"run": owned, "objective": objective, "phase": phase, "coordinator": coordinator,
            "basis": basis, "basis_pointer": pointer,
            "fingerprints": fingerprints, "candidate_sha256": digest(candidate),
            "candidate_files": files, "candidate_binding": {"head": candidate["head"],
                "index_sha256": candidate["index_sha256"], "files_sha256": digest(files)},
            "prepared_sha256": digest({"waves": waves, "tasks": {"/".join(k): v for k, v in tasks.items()}})}


def _candidate_event(owner, run, payload, review, context):
    _bind_operations(owner, run, review, context)
    candidate = dict(payload)
    binding = {"execution_id": review["execution_id"], "phase": "sdlc-tdd", "execution_lifecycle": "prepared",
               "integration_commit": context["coordinator"]["integration_head"], "fingerprints": context["fingerprints"]}
    for key, value in binding.items():
        require(owner, key not in candidate or candidate[key] == value, "continuation caller binding conflicts")
        candidate[key] = value
    require(owner, candidate.get("cause_status") == "proven"
            and candidate.get("proposed_classification") == "VALIDATION_DEFECT",
            "continuation requires a proven current validation cause")
    require(owner, candidate.get("independent_blocker_evidence") in (None, review["independent_parent_evidence"]),
            "continuation independence evidence conflicts with review")
    candidate["independent_blocker_evidence"] = review["independent_parent_evidence"]
    from workflow_state import digest
    candidate["evidence_digests"] = {**candidate.get("evidence_digests", {}),
        "initial_tdd_review": "sha256:" + digest(review), "initial_tdd_context": "sha256:" + digest(context)}
    return candidate


def historical(owner, run, event):
    ref = reference(owner, event["initial_tdd_continuation"])
    proof = owner._read_json(owner._repair_root(run, event["execution_id"]) / "initial-tdd-continuations" / (ref["sha256"] + ".json"))
    recurrence.validate_proof(owner, proof)
    require(owner, owner._digest(proof) == ref["sha256"] and proof.get("schema") == SCHEMA
            and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"],
            "initial TDD continuation proof changed")
    _, review = _review(owner, run, event["execution_id"], run / proof["review_reference"]["reference"])
    require(owner, review == proof["review"], "initial TDD continuation review changed")
    key = _lineage(owner, run, event["execution_id"], proof["parent_control"], review)
    candidate = _candidate_event(owner, run, proof["input"], review, proof["context"])
    candidate["initial_tdd_continuation"] = ref
    require(owner, key == ref["blocker_key"] == proof["blocker_key"]
            and owner.build_failure_event(candidate) == event, "initial TDD continuation event changed")
    return proof


def current(owner, run, event, proof):
    recurrence.current(owner, run, event, proof)
    require(owner, _context(owner, run, event["execution_id"]) == proof["context"],
            "initial TDD continuation candidate or authority changed")


def capture(owner, run, execution, payload, review_path):
    execution = owner._feature_id(execution)
    require(owner, run == run.resolve(), "continuation run is not canonical")
    recurrence.validate_input(owner, payload)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        ref, review = _review(owner, run, execution, review_path)
        publication = owner._repair_root(run, execution) / "initial-tdd-publications" / (owner._digest(review) + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"review_sha256": owner._digest(review), "event_id": event["event_id"]}
                    and proof["input"] == payload and proof["review_reference"] == ref,
                    "initial TDD continuation replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        context = _context(owner, run, execution)
        import hashlib
        require(owner, hashlib.sha256(review["native_session"].encode()).hexdigest()
                == context["run"]["coordinator_session_sha256"],
                "continuation trials belong to a different coordinator")
        control = owner._load_control(run, execution)
        if control["current_event_id"] != review["parent_event_id"]:
            event = owner._load_event(run, execution, control["current_event_id"])
            require(owner, event.get("initial_tdd_continuation"), "initial TDD continuation parent changed")
            proof = historical(owner, run, event)
            require(owner, proof["input"] == payload and proof["review_reference"] == ref
                    and proof["context"] == context, "partial initial TDD continuation changed")
            result = owner._record_failure_event_unlocked(run, event, initial_tdd_proof=proof)
        else:
            key = _lineage(owner, run, execution, control, review)
            candidate = _candidate_event(owner, run, payload, review, context)
            proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "blocker_key": key,
                     "review_reference": ref, "review": review, "input": payload,
                     "parent_control": control, "context": context}
            candidate["initial_tdd_continuation"] = {"sha256": owner._digest(proof), "blocker_key": key}
            event = owner.build_failure_event(candidate)
            recurrence.validate_proof(owner, proof)
            owner._prepare_suspension(run, control, event)
            owner._store_immutable(owner._repair_root(run, execution) / "initial-tdd-continuations" /
                                   (owner._digest(proof) + ".json"), proof, "initial TDD continuation proof")
            result = owner._record_failure_event_unlocked(run, event, initial_tdd_proof=proof)
        owner._store_immutable(publication, {"review_sha256": owner._digest(review), "event_id": event["event_id"]},
                               "initial TDD continuation publication")
        return result
