"""Laptop-local HQ binding and single-successor SDLC recovery.

Native tools stay in the skill: this owner records their observed results, never
starts a service, replays a product body or infers death from a heartbeat.
"""
from __future__ import annotations

from pathlib import Path
import hashlib
import uuid

from workflow_state import WorkflowError, digest, lock, read, write
import workflow_objectives as objectives

SCHEMA = "workflow/hq-continuation-v1"
OBSERVATION = "workflow/coordinator-observation-v1"
RECOVERY_ACTIONS = {"inspect", "author-close", "author-reconcile", "drain",
                    "adopt-runtime", "finish", "support-request"}
INVENTORIES = {
    "coordinator": ("run.json", "current-state.json", "checkpoints/latest.json", "objective.json",
                    "execution-policy.json", "factory/epoch.json", "factory/pending.json",
                    "factory/bindings/*.json", "factory/sessions/*.json", "factory/native-launches/*.json",
                    "steering/*.json", "phase/index.json", "phase/*/current-state.json",
                    "continuation/retired-launches/*.json", "continuation/resume.json",
                    "continuation/resumes/*.json", "continuation/resumed/*.json"),
    "worker": ("execution/*/coordinator.json", "execution/*/waves/*.json", "execution/*/tasks/*/*.json",
               "execution/*/assignments/*/*.json", "execution/*/current-assignments/*/*.json",
               "execution/*/results/*/*.json", "execution/*/worker-results/*/*.json",
               "execution/*/terminations/*.json", "execution/*/admissions/*.json",
               "execution/*/sessions/*.json", "execution/*/reconciliations/*.json"),
    "author": ("author-operations/pending.json", "author-operations/*/*.json",
               "author-operations/*/files/*.json", "author-operations/preflight/*/*.json",
               "author-operations/preflight/*/children/*.json", "material-adoptions/**/*.json"),
    "evaluation": ("execution/*/validation/operations/*.json", "execution/*/validation/receipts/*.json",
                   "task-acceptance/operations/*.json", "task-acceptance/receipts/*.json",
                   "task-acceptance/tasks/*.json", "delivery-admission/operations/*.json",
                   "delivery-admission/receipts/*.json", "validation-isolation/**/*.json",
                   "uat/**/*.json", "qualification/*/*/*.json"),
    "runtime": ("runtime/current.json", "runtime/provenance.json", "runtime/adoptions/*.json",
                "resource-reservations/*.json"),
    "repair": ("repairs/*/repair-control.json", "repairs/*/events/*.json", "repairs/*/diagnoses/*.json",
               "repairs/*/classifications/*.json", "repairs/*/dispatches/*.json", "repairs/*/approvals/*.json",
               "repairs/*/revalidations/*.json", "repairs/*/completions/*.json",
               "repairs/*/helper-continuations/*.json", "execution/*/helper-revisions/*/*.json",
               "support-repairs/*/*.json", "unresolved-queue/issues/*.json", "unresolved-queue/executions/*.json"),
    "delivery": ("delivery/**/*.json", "aggregation/*.json", "aggregation/operations/*.json",
                 "aggregation/receipts/*.json", "aggregation/delivery-targets/*.json",
                 "aggregation/promotion-intents/*.json", "aggregation/destination-cleanup/*.json",
                 "execution/interop.json"),
}


def require(ok, message, code="CONTINUATION_BLOCKED"):
    if not ok:
        raise WorkflowError(code, message)


def path(run):
    return run / "continuation" / "current.json"


def retirement_path(run, nonce):
    require(__import__("re").fullmatch(r"[0-9a-f]{32}", str(nonce)), "invalid launch nonce")
    return run / "continuation/retired-launches" / (nonce + ".json")


def retired_targets(run):
    files = list((run / "continuation/retired-launches").glob("*.json"))
    require(len(files) <= 4096, "retired launch inventory exceeds its bound")
    targets = set()
    for file in files:
        receipt = read(file)
        require(receipt.get("schema") == "workflow/retired-launch-v1" and receipt.get("run_id") == run.name
                and receipt["launch"]["nonce"] == file.stem, "retired launch identity changed")
        verify_route(receipt["launch"]["target_native"], receipt["launch"]["target_session_sha256"])
        targets.add(receipt["launch"]["target_session_sha256"])
    return targets


def native_route(session, source=None):
    """Private routing data; hashes and generations remain the authority."""
    from agent_runtime import agent_name, claude_session_identity
    source = source or agent_name() + "-native"
    require(source in {"codex-native", "claude-native"} and isinstance(session, str)
            and 0 < len(session) <= 512 and session.isprintable(), "invalid native routing identity")
    route = {"source": source, "identity": session, "session_id": session}
    if source == "claude-native":
        size, separator, value = session.partition(":")
        # The shared codec leaves root session IDs plain and frames a worker
        # as '<session length>:<session>:<agent>'; agents may contain colons.
        if separator and size.isdecimal():
            length = int(size)
            require(0 < length < len(value) and value[length] == ":" and value[length + 1:],
                    "invalid native Claude routing identity")
            route["session_id"] = value[:length]
            route["agent_id"] = value[length + 1:]
        require(claude_session_identity(route) == session, "native Claude routing identity changed")
    return route


def verify_route(route, identity):
    require(isinstance(route, dict) and route == native_route(route.get("identity"), route.get("source"))
            and objectives.session_hash(route["identity"]) == identity, "native routing handle differs from role authority")


def current(run):
    if not path(run).exists() and not path(run).is_symlink():
        return None
    value = read(path(run))
    require(value.get("schema") == SCHEMA and value.get("run_id") == run.name,
            "continuation identity changed")
    require(type(value.get("hq_generation")) is int and value["hq_generation"] > 0
            and type(value.get("coordinator_generation")) is int
            and value["coordinator_generation"] >= 0, "invalid role generation")
    verify_route(value.get("hq_native"), value["hq_session_sha256"])
    require(isinstance(value.get("hq_routes"), dict) and len(value["hq_routes"]) <= 4096
            and set(value["hq_routes"]) == set(value["hq_history"]) | {value["hq_session_sha256"]},
            "HQ routing history changed")
    for identity, route in value["hq_routes"].items():
        verify_route(route, identity)
    require(value["hq_routes"][value["hq_session_sha256"]] == value["hq_native"], "current HQ routing changed")
    if value.get("coordinator_native") is not None:
        verify_route(value["coordinator_native"], value["coordinator_session_sha256"])
    if value["launch"] and value["launch"]["target_session_sha256"] is not None:
        verify_route(value["launch"].get("target_native"), value["launch"]["target_session_sha256"])
    return value


def inventory(run):
    """References only; owners must re-read and validate before any effect."""
    result = {}
    for owner, patterns in INVENTORIES.items():
        paths = sorted({p for pattern in patterns for p in run.glob(pattern)})
        require(len(paths) <= 16384, "owner inventory exceeds the supported bound")
        result[owner] = [{"path": str(p.relative_to(run)), "sha256": digest(read(p))}
                         for p in paths]
    # Cross-run owners retain their records in shared private roots. Store only
    # the selected row or exact owned reference; never import another run.
    from workflow_resources import active_leases
    import workflow_projects as projects
    result["resource_leases"] = [{"owner": "workflow_resources", "sha256": digest(row),
                                   "run_dir": str(run)} for row in active_leases(run)]
    row = projects.get(run)
    result["project_registry"] = [] if row is None else [{"owner": "workflow_projects",
                                                         "sha256": digest(row), "run_dir": str(run)}]
    capacity = run.parents[2] / "workflow-capacity/reservations.json"
    if capacity.exists():
        selected = read(capacity).get("runs", {}).get(str(run))
        result["capacity"] = [{"path": str(capacity), "row": str(run), "sha256": digest(selected)}]
    record = read(run / "run.json")
    project = Path(record["project_root"])
    from workflow_publication import registry_path
    registry = registry_path(project)
    result["paired_specs"] = [{"owner": "maintain-project-specs", "project_root": str(project),
                              "registry": str(registry),
                              "registry_sha256": digest(read(registry)) if registry.exists() else None}]
    return result


def initialize(run, session, record, *, fresh=False):
    require(record["owner"] == "agentic-sdlc", "HQ is owned by SDLC")
    require(not path(run).exists(), "continuation already initialized")
    value = {"schema": SCHEMA, "run_id": run.name,
             "hq_session_sha256": objectives.session_hash(session), "hq_generation": 1,
             "hq_native": native_route(session), "coordinator_native": None,
             "hq_routes": {objectives.session_hash(session): native_route(session)},
             "hq_history": [], "coordinator_generation": 0 if fresh else 1,
             "coordinator_session_sha256": record["coordinator_session_sha256"],
             "mode": "unclaimed" if fresh else "ready", "launch": None,
             "verifier": None, "recovery": None,
             "coordinator_history": [], "continue_requested": True,
             "predecessor_run": record, "inventory": inventory(run)}
    write(path(run), value, exclusive=True)
    return value


def authorize_hq(run, session, generation):
    value = current(run)
    require(value is not None and value["hq_session_sha256"] == objectives.session_hash(session)
            and value["hq_generation"] == generation,
            "HQ identity or generation is stale", "HQ_RETIRED")
    return value


def authorize_execution(run, session):
    value = current(run)
    if value is None:
        return  # Existing coordinator stays authoritative until explicit adoption.
    require(value["coordinator_session_sha256"] == objectives.session_hash(session)
            and value["mode"] == "ready" and value["continue_requested"],
            "coordinator has recovery-only authority or is retired", "RECOVERY_REQUIRED")


def require_execution_ready(run):
    value = current(run)
    require(value is None or value["mode"] == "ready" and value["continue_requested"],
            "new execution waits for coordinator recovery", "RECOVERY_REQUIRED")


def control(run, session, generation, action):
    require(action in {"pause", "cancel"}, "unsupported HQ control")
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        value["continue_requested"] = False
        value["control"] = {"action": action, "hq_generation": generation}
        if action == "cancel" and value["mode"] == "ready":
            from workflow_recovery_drain import snapshot
            value["recovery"] = {"nonce": uuid.uuid4().hex, "claim_nonce": None,
                                 "drain_inventory": snapshot(run)}
            value["mode"] = "recovering"
        write(path(run), value)
        return {**status(run, value), "status": "CONTROL_PENDING",
                "next_action": "Relay the retained control to the coordinator's existing pause/cancellation owner."}


def authorize_control(run, session, action):
    value = current(run)
    require(value is not None and value["coordinator_session_sha256"] == objectives.session_hash(session)
            and value.get("control", {}).get("action") == action and not value["continue_requested"],
            "coordinator control differs from the pending HQ request")
    return value


def consume_control(run, session):
    with lock(run.parent):
        value = current(run)
        require(value is not None, "no HQ control")
        action = value.get("control", {}).get("action")
        authorize_control(run, session, action)
        require(action in {"pause", "cancel"}, "no supported HQ control")
        if action == "cancel":
            objectives.fence(run, session, "cancelled")
        from workflow_corrections import pause
        pause(run, True, session, hq_control=action)
        value["control"]["consumed"] = True
        write(path(run), value)
        if action == "cancel":
            from workflow_reconcile import cancel_complete
            cancel_complete(run, session, hq_control="cancel")
        return {**status(run, value), "status": "CONTROL_APPLIED"}


def resume(run, home, session):
    with lock(run.parent):
        record, _ = objectives.authorize_coordinator(run, session, owner="agentic-sdlc")
        value = current(run)
        require(value is not None and value["continue_requested"], "HQ has not requested continuation")
        require(record.get("fence") is None, "steering or cancellation prevents checkpoint resume")
        from workflow_checkpoint_resume import prepare, publish
        intent = prepare(run, record, value) if record["status"] not in objectives.TERMINAL else None
        result = objectives.continue_run(Path(record.get("logical_project_root", record["project_root"])),
                                         home, "agentic-sdlc", session)
        if result["status"] == "CONTINUE":
            publish(run, record, intent)
        return result


def authorize_recovery(run, session, generation, action):
    value = current(run)
    require(action in RECOVERY_ACTIONS and value is not None
            and value["coordinator_session_sha256"] == objectives.session_hash(session)
            and value["coordinator_generation"] == generation
            and value["mode"] == "recovering", "recovery capability is stale or out of scope")
    return value


def status(run, value=None):
    value = current(run) if value is None else value
    record, objective = objectives.validate_run(run, owner="agentic-sdlc")
    return {**objectives.result(run, record, objective, "HQ_BOUND"),
            "role": "hq", "hq_generation": value["hq_generation"],
            "coordinator_generation": value["coordinator_generation"],
            "coordinator_session_sha256": value["coordinator_session_sha256"],
            "recovery_mode": value["mode"], "launch": ({key: item for key, item in value["launch"].items()
                                                       if key != "target_native"} if value["launch"] else None),
            "execution_resumed": False,
            "next_action": "Observe the native coordinator; reconnect if healthy, otherwise reserve its successor."}


def routing_status(run, session):
    value = current(run)
    require(value is not None and objectives.session_hash(session) in {
        value["hq_session_sha256"], value["coordinator_session_sha256"]}, "private routing requires a current role")
    return {**status(run, value),
            "role": "hq" if objectives.session_hash(session) == value["hq_session_sha256"] else "coordinator",
            "routing": {"hq": value["hq_native"],
                "coordinator": value["coordinator_native"],
                "pending_coordinator": value["launch"].get("target_native") if value["launch"] else None,
                "retired_hq": [value["hq_routes"][identity] for identity in value["hq_history"]]}}


def continue_project(project, home, session, **options):
    """HQ-only binding: no coordinator transfer, writer drain or pause clearing."""
    from workflow_automatic import matches
    root, _, _, _ = objectives.project_context(project, home, "agentic-sdlc")
    with lock(root):
        pointer = read(root / "active-run.json")
        require(objectives.RUN_ID.fullmatch(str(pointer.get("run_id", ""))), "invalid active run")
        run = root / pointer["run_id"]
        record, _ = objectives.validate_run(run, owner="agentic-sdlc")
        require(matches(record, project), "selected project differs from active run")
        require(options.get("takeover") is None and options.get("input_dependencies") is None,
                "continue does not revise inputs or accept manual takeover; use coordinator steering")
        from workflow_capacity import policy
        policy(run, worker_limit=options.get("max_parallel_workers"),
               min_available_memory_gib=options.get("min_available_memory_gib"))
        if record["status"] in objectives.TERMINAL:
            return objectives.result(run, record, objectives.validate_run(run)[1], "ALREADY_COMPLETE")
        identity = objectives.session_hash(session)
        require(identity != record["coordinator_session_sha256"],
                "public continue is HQ-only; the coordinator uses its private continuation owner")
        value = current(run)
        if value is None:
            require(record["coordinator_session_sha256"] is not None or record.get("hq_start") is True,
                    "retained cooperative handoff needs its bound claim owner")
            value = initialize(run, session, record, fresh=record["coordinator_session_sha256"] is None)
        require(not value["launch"] or value["launch"]["target_session_sha256"] != identity,
                "a reserved coordinator cannot become HQ")
        require(identity not in {row["session_sha256"] for row in value["coordinator_history"]},
                "a retired coordinator cannot become HQ")
        require(identity not in retired_targets(run), "a retired launch cannot become HQ")
        if identity != value["hq_session_sha256"]:
            require(identity not in value["hq_history"], "this HQ generation was retired", "HQ_RETIRED")
            value["hq_history"].append(value["hq_session_sha256"])
            value["hq_session_sha256"] = identity
            value["hq_native"] = native_route(session)
            require(len(value["hq_routes"]) < 4096, "HQ routing history exceeds its bound")
            value["hq_routes"][identity] = value["hq_native"]
            value["hq_generation"] += 1
        value["continue_requested"] = True
        require(value.get("control", {}).get("action") != "cancel",
                "cancellation must be reconciled by its owner before continuation")
        value.pop("control", None)
        checkpoint = run / "current-state.json"
        value["resume_checkpoint"] = digest(read(checkpoint)) if checkpoint.exists() else None
        value["inventory"] = inventory(run)
        write(path(run), value)
        return status(run, value)


def project_status(project, home, session):
    root, _, _, _ = objectives.project_context(project, home, "agentic-sdlc")
    with lock(root):
        pointer = read(root / "active-run.json")
        require(objectives.RUN_ID.fullmatch(str(pointer.get("run_id", ""))), "invalid active run")
        run = root / pointer["run_id"]
        value = current(run)
        if value is None:
            record, objective = objectives.validate_run(run, owner="agentic-sdlc")
            return {**objectives.result(run, record, objective, "CONTINUE_REQUIRED"), "role": "unbound"}
        observed = status(run, value)
        observed["role"] = "hq" if value["hq_session_sha256"] == objectives.session_hash(session) else "observer"
        return observed


def request_support(run, session, candidate, *, recovery_generation=None):
    """Bind HQ work to an already charged coordinator-owned repair dispatch."""
    from workflow_runtime import immutable
    from workflow_support_revision import _repair_owner
    import re
    with lock(run.parent):
        if recovery_generation is None:
            objectives.authorize_coordinator(run, session, owner="agentic-sdlc")
        else:
            authorize_recovery(run, session, recovery_generation, "support-request")
        require(set(candidate) == {"operation_id", "execution", "dispatch_id", "files"}
                and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", str(candidate["operation_id"]))
                and re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", str(candidate["execution"]))
                and isinstance(candidate["files"], list) and candidate["files"], "invalid HQ repair request")
        _repair_owner()
        import repair_control
        control = repair_control._load_control(run, candidate["execution"])
        _, attempt = repair_control._pending_repair(run, candidate["execution"], control)
        require(attempt["dispatch_id"] == candidate["dispatch_id"], "support request differs from charged dispatch")
        destination = run / "support-repairs" / candidate["operation_id"] / "request.json"
        if destination.exists():
            retained = read(destination)
            require(retained.get("schema") == "workflow/hq-support-request-v1"
                    and retained["request"] == candidate and retained["dispatch_sha256"] == digest(attempt),
                    "support request replay differs from the original charged dispatch")
            return retained
        receipt = {"schema": "workflow/hq-support-request-v1", "request": candidate,
                   "dispatch_sha256": digest(attempt), "issuer_session_sha256": objectives.session_hash(session)}
        immutable(destination, receipt)
        return receipt


def authorize_support(run, session, generation, operation, files):
    authorize_hq(run, session, generation)
    require(isinstance(operation, str) and __import__("re").fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", operation),
            "invalid support operation")
    receipt = read(run / "support-repairs" / operation / "request.json")
    request = receipt["request"]
    require(receipt.get("schema") == "workflow/hq-support-request-v1" and request["operation_id"] == operation
            and set(files) == set(request["files"]), "HQ repair escapes its admitted files")
    from workflow_support_revision import _repair_owner
    _repair_owner()
    import repair_control
    control = repair_control._load_control(run, request["execution"])
    _, attempt = repair_control._pending_repair(run, request["execution"], control)
    require(digest(attempt) == receipt["dispatch_sha256"] and attempt["dispatch_id"] == request["dispatch_id"],
            "HQ repair dispatch changed or already completed")
    return objectives.validate_run(run, owner="agentic-sdlc")


def observe(run, session, generation, evidence):
    """Persist a bounded native observation supplied by the actual HQ tools."""
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        require(type(evidence) is dict and set(evidence) == {
            "schema", "session_sha256", "native_session", "status", "source", "evidence_sha256"}
            and evidence["schema"] == OBSERVATION
            and evidence["session_sha256"] == value["coordinator_session_sha256"]
            and evidence["status"] in {"healthy", "ended", "crashed", "incapable", "unknown"}
            and evidence["source"] in {"codex-native", "claude-native"}
            and objectives.SHA.fullmatch(str(evidence["evidence_sha256"])),
            "invalid native coordinator observation")
        route = native_route(evidence["native_session"], evidence["source"])
        verify_route(route, value["coordinator_session_sha256"])
        require(route["source"] == value["hq_native"]["source"]
                and value["coordinator_native"] in (None, route), "coordinator native routing changed")
        require(value["mode"] in {"ready", "draining", "recovering"}, "an uncertain launch must be reconciled first")
        value["observation"] = evidence
        value["coordinator_native"] = route
        if evidence["status"] in {"ended", "crashed", "incapable"}:
            if value["mode"] in {"ready", "recovering"}:
                from workflow_recovery_drain import snapshot
                value["drain_inventory"] = snapshot(run)
            if value["mode"] == "recovering":
                from workflow_runtime import immutable
                retained = value["recovery"]
                immutable(run / "continuation/replaced" / (retained["nonce"] + ".json"), retained)
                value["last_claim"] = retained.get("claim_nonce")
                value["launch"] = None
                value["recovery"] = None
            value["mode"] = "draining"
        write(path(run), value)
        return status(run, value)


def arm(run, session, generation):
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        if value["launch"] is not None:
            return {**status(run, value), "status": "RECONCILE_LAUNCH", "launch_allowed": False}
        require(value["mode"] in {"unclaimed", "draining"},
                "a healthy or unobserved coordinator cannot be replaced")
        # Existing workers retain their issuer and claims. The successor may only
        # observe/drain/reconcile until those owners admit ordinary continuation.
        value["launch"] = {"nonce": uuid.uuid4().hex,
                           "prior_mode": value["mode"], "run_sha256": digest(read(run / "run.json")),
                           "generation": value["coordinator_generation"] + 1,
                           "target_session_sha256": None, "target_native": None, "state": "reserved",
                           "drain_inventory": value.get("drain_inventory", {})}
        value["mode"] = "launching"
        write(path(run), value)
        return {**status(run, value), "status": "LAUNCH_ONCE", "launch_allowed": True}


def bind(run, session, generation, nonce, target):
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        launch = value["launch"]
        require(launch is not None and launch["nonce"] == nonce, "launch reservation changed")
        require(not retirement_path(run, nonce).exists(), "launch is retired")
        identity = objectives.session_hash(target)
        require(identity not in {value["hq_session_sha256"], value["coordinator_session_sha256"]}
                and identity not in value["hq_history"]
                and identity not in {row["session_sha256"] for row in value["coordinator_history"]}
                and identity not in retired_targets(run),
                "coordinator must be a separate fresh session")
        require(launch["target_session_sha256"] in {None, identity}, "another native successor is bound")
        require(launch["state"] in {"reserved", "bound"}, "launch is already claimed")
        route = native_route(target)
        require(route["source"] == value["hq_native"]["source"], "coordinator native host changed")
        launch.update(target_session_sha256=identity, target_native=route, state="bound")
        write(path(run), value)
        return status(run, value)


def retire_launch(run, session, generation, candidate):
    """Retire only an observed failed native binding before its claim journal."""
    from workflow_runtime import immutable
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        require(isinstance(candidate, dict) and set(candidate) == {"nonce", "observation"},
                "invalid launch retirement")
        destination = retirement_path(run, candidate["nonce"])
        retained = read(destination) if destination.exists() else None
        launch = retained["launch"] if retained else value["launch"]
        require(launch is not None and launch["nonce"] == candidate["nonce"]
                and launch["state"] == "bound" and "claim" not in launch
                and not (run / "continuation/claims" / (candidate["nonce"] + ".json")).exists(),
                "only a bound launch without a claim journal can be retired")
        evidence = candidate["observation"]
        require(isinstance(evidence, dict) and set(evidence) == {
            "schema", "session_sha256", "native_session", "status", "source", "evidence_sha256"}
            and evidence["schema"] == OBSERVATION
            and evidence["status"] in {"ended", "crashed", "incapable"}
            and evidence["session_sha256"] == launch["target_session_sha256"]
            and objectives.SHA.fullmatch(str(evidence["evidence_sha256"])),
            "retirement needs an exact native observation of the failed launch")
        require(native_route(evidence["native_session"], evidence["source"]) == launch["target_native"],
                "retirement native handle changed")
        receipt = {"schema": "workflow/retired-launch-v1", "run_id": run.name,
                   "launch": launch, "observation": evidence}
        if retained:
            require(retained == receipt, "retirement replay differs")
            if value["launch"] != launch:
                return {**status(run, value), "status": "LAUNCH_RETIRED"}
        require(value["launch"] == launch and value["mode"] == "launching"
                and launch["prior_mode"] in {"unclaimed", "draining"}
                and launch["generation"] == value["coordinator_generation"] + 1
                and launch["run_sha256"] == digest(read(run / "run.json")),
                "ownership changed across launch retirement")
        immutable(destination, receipt)
        value["launch"] = None
        value["mode"] = launch["prior_mode"]
        write(path(run), value)
        return {**status(run, value), "status": "LAUNCH_RETIRED"}


def claim(run, home, session, nonce):
    with lock(run.parent):
        require(not retirement_path(run, nonce).exists(), "launch is retired")
        value = current(run)
        require(value is not None, "no coordinator launch reservation")
        if value["launch"] is None:
            completed = run / "continuation/completed" / (nonce + ".json")
            require(__import__("re").fullmatch(r"[0-9a-f]{32}", str(nonce))
                    and completed.exists() and read(completed)["target_session_sha256"] == objectives.session_hash(session)
                    and value["coordinator_session_sha256"] == objectives.session_hash(session),
                    "no current coordinator launch reservation")
            return {**status(run, value), "status": "CLAIMED", "role": "coordinator"}
        launch = value["launch"]
        identity = objectives.session_hash(session)
        require(identity != value["hq_session_sha256"] and identity not in value["hq_history"],
                "coordinator cannot claim HQ identity")
        require(launch["nonce"] == nonce and launch["target_session_sha256"] == identity,
                "only the observed native successor can claim")
        record, objective = objectives.validate_run(run, owner="agentic-sdlc")
        if launch["state"] == "claimed":
            require(record["coordinator_session_sha256"] == identity, "claimed coordinator changed")
            return {**status(run, value), "status": "CLAIMED", "role": "coordinator"}
        require(launch["state"] == "bound", "launch is not bound")
        for target in launch["drain_inventory"]:
            execution, wave, task = target.split("/")
            from workflow_execution import task_path
            pending = read(task_path(run, execution, wave, task))
            if pending.get("worker_session_hash") is None:
                from workflow_runtime import adoption_pending, binding
                require(not adoption_pending(run) and
                        (Path(binding(run)["catalog"]) / "worktree/scripts/workflow_hq.py").exists(),
                        "wait for the original worker startup; its retained runtime predates role-aware grants")
        # Journal the exact before/after cut before changing the existing owner.
        successor = {**record, "coordinator_session_sha256": identity}
        if "claim" not in launch:
            launch["claim"] = {"before": record, "after": successor}
            write(path(run), value)
        proof = launch["claim"]
        require(record in (proof["before"], proof["after"]), "run changed across coordinator claim")
        from workflow_runtime import immutable
        immutable(run / "continuation/claims" / (launch["nonce"] + ".json"), {
            "generation": launch["generation"], "nonce": launch["nonce"], **proof})
        write(run / "run.json", proof["after"])
        objectives._bind(home, "agentic-sdlc", session, run, proof["after"], objective)
        value["coordinator_history"].append({"generation": value["coordinator_generation"],
                                              "session_sha256": value["coordinator_session_sha256"],
                                              "native": value["coordinator_native"]})
        value["coordinator_generation"] = launch["generation"]
        value["coordinator_session_sha256"] = identity
        value["coordinator_native"] = launch["target_native"]
        value["mode"] = "recovering"
        launch["state"] = "claimed"
        value["recovery"] = {"nonce": launch["nonce"], "claim_nonce": launch["nonce"],
                             "drain_inventory": launch["drain_inventory"]}
        write(path(run), value)
        return {**status(run, value), "status": "CLAIMED", "role": "coordinator"}


def role_ancestry(run, before, after):
    """Compose immutable role-only transfers without rewriting the producer."""
    if before == after:
        return []
    rows = []
    for file in (run / "continuation/claims").glob("*.json"):
        claim = read(file)
        require(file.stem == claim["nonce"] and claim["after"] == {
            **claim["before"], "coordinator_session_sha256": claim["after"]["coordinator_session_sha256"]},
            "coordinator claim altered product authority")
        rows.append(claim)
    rows.sort(key=lambda claim: claim["generation"])
    require(len(rows) <= 4096 and len({c["generation"] for c in rows}) == len(rows), "claim ancestry is ambiguous")
    selected, state = [], before
    for claim in rows:
        if claim["before"] == state:
            selected.append({"nonce": claim["nonce"], "sha256": digest(claim)})
            state = claim["after"]
            if state == after:
                return selected
    require(False, "original producer has no exact role-only successor chain")


def admit_initial_storage(run):
    """Only completed fresh-start role metadata may precede phase initialization."""
    value = current(run)
    require(value is not None and value["predecessor_run"].get("hq_start") is True
            and value["predecessor_run"]["coordinator_session_sha256"] is None
            and value["mode"] == "ready" and value["continue_requested"]
            and value["launch"] is None and value["recovery"] is None and value["verifier"] is None
            and not value.get("control"), "initial role ownership is not ready")
    allowed = {"current.json", "claims", "completed", "replaced", "retired-launches"}
    from workflow_state import directory
    with directory(run / "continuation") as root:
        import os
        require(set(os.listdir(root)) <= allowed, "non-startup continuation evidence requires recovery")
    claims = {}
    for file in (run / "continuation/claims").glob("*.json"):
        proof = read(file)
        retirement_path(run, proof["nonce"])  # Validate the bounded nonce.
        require(file.stem == proof["nonce"] and proof["after"] == {
                    **proof["before"], "coordinator_session_sha256": proof["after"]["coordinator_session_sha256"]},
                "initial role claim changed product authority")
        claims[file.stem] = proof
    ordered = sorted(claims.values(), key=lambda proof: proof["generation"])
    require(0 < len(ordered) <= 4096 and [proof["generation"] for proof in ordered]
            == list(range(1, value["coordinator_generation"] + 1)), "initial role generations changed")
    shapes = [{key: item for key, item in record.items() if key != "coordinator_session_sha256"}
              for record in (value["predecessor_run"], read(run / "run.json"))]
    previous = None
    for proof in ordered:
        require(proof["before"]["coordinator_session_sha256"] == previous
                and {key: item for key, item in proof["before"].items() if key != "coordinator_session_sha256"} in shapes,
                "initial role ancestry changed")
        previous = proof["after"]["coordinator_session_sha256"]
    require(previous == value["coordinator_session_sha256"], "initial coordinator differs from claim ancestry")
    for folder in ("claims", "completed", "replaced", "retired-launches"):
        parent = run / "continuation" / folder
        if not parent.exists():
            continue
        with directory(parent) as root:
            names = os.listdir(root)
        require(len(names) <= 4096 and all(__import__("re").fullmatch(r"[0-9a-f]{32}\.json", name) for name in names),
                "unexpected initial role evidence")
        if folder in {"completed", "replaced"}:
            for name in names:
                completed = read(parent / name)
                require(completed["nonce"] == name[:-5] and not completed["drain_inventory"],
                        "pre-phase role completion includes execution")
                if "claim" in completed:
                    proof = claims.get(completed["nonce"])
                    require(proof is not None and completed["state"] == "claimed"
                            and completed["generation"] == proof["generation"]
                            and completed["target_session_sha256"] == proof["after"]["coordinator_session_sha256"]
                            and completed["claim"] == {key: proof[key] for key in ("before", "after")},
                            "initial completion differs from its claim")
                    verify_route(completed["target_native"], completed["target_session_sha256"])
                else:
                    require(completed.get("claim_nonce") is None or folder == "replaced"
                            and completed["claim_nonce"] == completed["nonce"] and completed["nonce"] in claims,
                            "initial recovery completion changed")
    retired_targets(run)
    require((run / "continuation/completed" / (ordered[-1]["nonce"] + ".json")).exists(),
            "initial claim is not completed")


def begin_recovery(run, session):
    """A healthy coordinator can reconcile custody without replacing itself."""
    with lock(run.parent):
        objectives.authorize_coordinator(run, session, owner="agentic-sdlc")
        value = current(run)
        require(value is not None and value["launch"] is None, "another coordinator transition is pending")
        from workflow_recovery_drain import snapshot
        value["recovery"] = {"nonce": uuid.uuid4().hex, "claim_nonce": None,
                             "drain_inventory": snapshot(run)}
        value["mode"] = "recovering"
        write(path(run), value)
        return {**status(run, value), "status": "RECOVERY_REQUIRED", "role": "coordinator"}


def qualify_verifier(run, session, generation, candidate):
    """Seal reviewed inspection code without changing the run's runtime pin."""
    from workflow_runtime import immutable, verify
    from agent_runtime import agent_home
    with lock(run.parent):
        value = authorize_hq(run, session, generation)
        require(set(candidate) == {"version", "review"}, "invalid recovery verifier candidate")
        relative = Path(candidate["review"])
        require(not relative.is_absolute() and ".." not in relative.parts,
                "verifier review escapes run")
        review = read(run / relative)
        require(review.get("schema") == "workflow/recovery-verifier-review-v1"
                and review.get("version") == candidate["version"]
                and review.get("tests") == "passed" and review.get("compatibility") == "passed"
                and review.get("outcome") == "passed", "verifier needs exact tests and compatibility review")
        catalog = verify(agent_home() / "workflow-runtimes" / candidate["version"], candidate["version"])
        require((catalog / "worktree/scripts/workflow_hq.py").is_file(), "verifier lacks role authority")
        receipt = {"schema": "workflow/recovery-verifier-v1", "run_id": run.name,
                   "candidate": candidate, "review_sha256": digest(review),
                   "hq_session_sha256": value["hq_session_sha256"], "hq_generation": generation}
        key = digest(receipt)
        immutable(run / "continuation/verifiers" / (key + ".json"), receipt)
        value["verifier"] = key
        write(path(run), value)
        return {"status": "VERIFIER_QUALIFIED", "verifier_sha256": key}


def verifier(run, key=None):
    """Authenticate a historical verifier without treating it as producer code."""
    from workflow_runtime import verify
    from agent_runtime import agent_home
    key = current(run)["verifier"] if key is None else key
    require(isinstance(key, str) and objectives.SHA.fullmatch(key), "qualified recovery verifier is required")
    receipt = read(run / "continuation/verifiers" / (key + ".json"))
    require(digest(receipt) == key and receipt["run_id"] == run.name, "verifier receipt changed")
    review = read(run / receipt["candidate"]["review"])
    require(digest(review) == receipt["review_sha256"], "verifier qualification changed")
    version = receipt["candidate"]["version"]
    return verify(agent_home() / "workflow-runtimes" / version, version)


def require_current_verifier(run):
    catalog = verifier(run)
    selected = Path(__file__).resolve().parents[2]
    from workflow_runtime import inventory
    require(inventory(catalog) == inventory(selected),
            "recovery must execute the exact qualified verifier bundle")
    return current(run)["verifier"]


def producer_source(run, intent, source):
    """Only exact original producer bytes, never a replacement source pin."""
    from workflow_runtime import contents
    source = Path(source)
    require(source.is_relative_to(run / "continuation/producers") and source == source.resolve(),
            "historical producer must be retained in its private recovery directory")
    require(hashlib.sha256(contents(source)).hexdigest() == intent["invocation"]["source_sha256"],
            "historical producer differs from original invocation")
    executable = Path(intent["invocation"]["argv"][0])
    require(executable == executable.resolve()
            and hashlib.sha256(executable.read_bytes()).hexdigest() == intent["invocation"]["executable_sha256"],
            "original interpreter identity changed")
    return {"path": str(source.relative_to(run)), "sha256": intent["invocation"]["source_sha256"]}


def finish(run, session, generation):
    """Enable execution only after independent owners settle retained effects."""
    from contextlib import ExitStack
    from workflow_recovery_drain import settled_allocations
    with lock(run.parent), ExitStack() as locks:
        value = authorize_recovery(run, session, generation, "finish")
        record, _ = objectives.validate_run(run, owner="agentic-sdlc")
        from workflow_author_operations import guard_mutation
        from workflow_runtime import binding
        from workflow_resources import require_released
        guard_mutation(run, "handoff")
        locks.enter_context(settled_allocations(run))
        require_released(run)
        from workflow_runtime import adoption_pending, pin
        if adoption_pending(run) and record.get("hq_start") and value["coordinator_generation"] == 1:
            require(not (run / "execution").exists(), "fresh runtime bootstrap cannot adopt retained execution")
            pin(run)
        version = binding(run)
        require((Path(version["catalog"]) / "worktree/scripts/workflow_hq.py").is_file(),
                "adopt a qualified role-aware runtime before ordinary continuation")
        require(value["continue_requested"], "a later HQ control prevents automatic resume")
        require(record["fence"] is None and record["status"] not in objectives.TERMINAL,
                "later steering or cancellation prevents automatic resume")
        value["inventory"] = inventory(run)
        value["mode"] = "ready"
        from workflow_runtime import immutable
        recovery = value["recovery"]
        immutable(run / "continuation/completed" / (recovery["nonce"] + ".json"), value["launch"] or recovery)
        value["last_claim"] = recovery["claim_nonce"]
        value["launch"] = None
        value["recovery"] = None
        write(path(run), value)
        return {**status(run, value), "status": "RECOVERY_COMPLETE", "role": "coordinator"}
