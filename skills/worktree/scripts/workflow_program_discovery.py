"""Bounded current-program planning hints; never dependency or recovery authority."""
from __future__ import annotations

from workflow_state import WorkflowError, digest, stable
from workflow_program import PHASE, SCHEMA as PROGRAM_SCHEMA, SLICE

SCHEMA = "workflow/program-discovery-v1"
MAX_NODES = 4096
MAX_EDGES = 16384
MAX_OUTPUT_BYTES = 4 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise WorkflowError("PROGRAM_DISCOVERY_INVALID", message)


def _index(program):
    """Check the scheduling projection, without re-reading source/history."""
    require(program.get("schema") == PROGRAM_SCHEMA, "program schema is invalid")
    phases, slices = {}, {}
    edges = 0
    for name, pattern, index in (("phases", PHASE, phases), ("slices", SLICE, slices)):
        rows = program.get(name)
        require(isinstance(rows, list) and 0 < len(rows) <= MAX_NODES,
                "program discovery node bound exceeded or inventory is absent")
        for row in rows:
            require(isinstance(row, dict) and isinstance(row.get("id"), str)
                    and pattern.fullmatch(row["id"]) and row["id"] not in index,
                    "program discovery identity is invalid")
            dependencies = row.get("depends_on")
            require(isinstance(dependencies, list) and len(dependencies) <= MAX_NODES
                    and all(isinstance(item, str) and pattern.fullmatch(item) for item in dependencies)
                    and len(dependencies) == len(set(dependencies)),
                    "program discovery dependencies are invalid")
            edges += len(dependencies)
            require(edges <= MAX_EDGES, "program discovery edge bound exceeded")
            index[row["id"]] = row
        require(all(set(row["depends_on"]) <= index.keys() for row in rows),
                "program discovery dependency is unknown")
        # Iterative cycle check also bounds work for malformed immutable inputs.
        waiting = {identity: set(row["depends_on"]) for identity, row in index.items()}
        done = set()
        while waiting:
            ready = {identity for identity, dependencies in waiting.items() if dependencies <= done}
            require(bool(ready), "program discovery graph contains a cycle")
            done.update(ready)
            for identity in ready:
                del waiting[identity]
    require(all(isinstance(row.get("phase"), str) and row["phase"] in phases
                for row in slices.values()), "program discovery slice phase is unknown")
    return phases, slices


def _ancestors(identity, index):
    found, pending = set(), list(index[identity]["depends_on"])
    while pending:
        current = pending.pop()
        if current not in found:
            found.add(current)
            pending.extend(index[current]["depends_on"])
    return found


def _completion(read_record, run_dir, execution):
    value = read_record(run_dir / "delivery" / execution / "completion.json", optional=True)
    if value is not None:
        require(value.get("execution_id") == execution
                and (value.get("schema"), value.get("status")) in {
                    ("workflow/local-delivery-completion-v1", "local-promoted"),
                    ("workflow/delivery-completion-v1", "result-verified")},
                "observed dependency completion is foreign or incomplete")
    return value


def observe(run_dir, epoch, registered, *, read_record):
    """Observe all future rows through the caller's bounded, rechecked snapshot.

    Retained deferral files survive successful recovery. Do not label their
    existence as an unresolved incident or replay recovery history in polling.
    Explicitly request an owner review; only slice_basis can establish readiness.
    """
    inputs = epoch.get("inputs")
    require(isinstance(inputs, dict) and "inputs" in inputs, "input epoch is incomplete")
    selected = inputs["inputs"]
    result = {"schema": SCHEMA, "status": "not-applicable", "authority": "advisory",
              "history_verified": False, "program_sha256": None, "slice_count": 0,
              "registered_count": 0, "completion_observed_count": 0, "candidates": []}
    if selected is None:
        return result
    identity = selected.get("program_sha256") if isinstance(selected, dict) else None
    require(isinstance(identity, str) and len(identity) == 64
            and all(c in "0123456789abcdef" for c in identity), "program selection is invalid")
    program = read_record(run_dir / "program" / (identity + ".json"))
    require(digest(program) == identity, "selected immutable program changed")
    phases, slices = _index(program)
    completions = {execution: _completion(read_record, run_dir, execution) for execution in slices}
    deferred = {}
    for execution in slices:
        value = read_record(run_dir / "unresolved-queue/executions" / (execution + ".json"), optional=True)
        if value is not None:
            require(value.get("schema") == "workflow/deferred-execution-v1"
                    and value.get("execution_id") == execution, "retained deferral identity is invalid")
            deferred[execution] = digest(value)
    result.update(status="observed", program_sha256=identity, slice_count=len(slices),
                  registered_count=len(set(slices) & set(registered)),
                  completion_observed_count=sum(value is not None for value in completions.values()))
    output_bytes = len(stable(result))
    for position, (execution, row) in enumerate(slices.items()):
        if execution in registered or completions[execution] is not None:
            continue
        blockers = []
        claim = read_record(run_dir / "program/claims" / (execution + ".json"), optional=True)
        if claim is not None:
            require(claim.get("schema") == "workflow/program-claim-v1"
                    and claim.get("execution_id") == execution and claim.get("position") == position
                    and claim.get("slice") == row, "existing program claim differs from its current row")
        coordinator = read_record(run_dir / "execution" / execution / "coordinator.json", optional=True)
        if coordinator is not None:
            from workflow_execution import COORDINATOR_SCHEMA
            require(coordinator.get("schema") == COORDINATOR_SCHEMA
                    and coordinator.get("owner") == "agentic-sdlc"
                    and coordinator.get("execution_id") == execution
                    and isinstance(coordinator.get("status"), str), "existing execution identity is invalid")
        if claim is not None or coordinator is not None:
            blockers.append("existing_execution_requires_owner_review")
        dependency_evidence = {}
        for dependency in row["depends_on"]:
            value = completions[dependency]
            if value is None:
                blockers.append("dependency_delivery_pending:" + dependency)
            else:
                dependency_evidence[dependency] = digest(value)
        phase_evidence = {}
        phase_ancestors = _ancestors(row["phase"], phases)
        for phase in sorted(phase_ancestors):
            value = read_record(run_dir / "program/phase-exits" / (phase + ".json"), optional=True)
            if value is None:
                blockers.append("phase_exit_pending:" + phase)
            else:
                require(value.get("schema") == "workflow/phase-exit-v2"
                        and value.get("phase") == phase
                        and value.get("definition_sha256") == digest(phases[phase]),
                        "observed phase exit is foreign or stale")
                phase_evidence[phase] = digest(value)
        relevant = _ancestors(execution, slices) | {execution}
        relevant.update(sid for sid, definition in slices.items()
                        if definition["phase"] in phase_ancestors)
        retained = {sid: deferred[sid] for sid in sorted(relevant & deferred.keys())}
        if retained:
            blockers.append("retained_deferral_requires_owner_review")
        candidate = {"execution_id": execution, "phase": row["phase"], "program_position": position,
                     "definition_sha256": digest(row), "depends_on": row["depends_on"],
                     "phase_depends_on": phases[row["phase"]]["depends_on"],
                     "dependency_completions_observed": dependency_evidence,
                     "phase_exits_observed": phase_evidence, "retained_deferrals_observed": retained,
                     "existing_program_claim_observed": digest(claim) if claim is not None else None,
                     "existing_coordinator_observed": digest(coordinator) if coordinator is not None else None,
                     "eligibility": "requires_owner_recheck", "blockers": blockers,
                     "suggested_action": None}
        if not blockers:
            candidate["suggested_action"] = "review-and-register-program-slice"
        elif not set(blockers) - {"retained_deferral_requires_owner_review", "existing_execution_requires_owner_review"}:
            candidate["suggested_action"] = ("review-existing-program-slice" if claim is not None or coordinator is not None
                                             else "review-retained-program-slice")
        output_bytes += len(stable(candidate))
        require(output_bytes <= MAX_OUTPUT_BYTES, "program discovery output bound exceeded")
        result["candidates"].append(candidate)
    return result
