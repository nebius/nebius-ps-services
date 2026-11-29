"""Shared canonical-input epochs and explicit quiescent factory activation.

This owner does not schedule agents or approve tests. Queued input changes stop
new candidate admissions while existing authorized writers drain normally.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from workflow_state import WorkflowError, digest, lock, read, stable, write

SHA = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"(?:FEAT|SLICE)-[0-9]{3,}\Z")


def require(condition, message):
    if not condition:
        raise WorkflowError("FACTORY_EPOCH_INVALID", message)


def immutable(path, value):
    require(len(stable(value)) <= 4 * 1024 * 1024, "factory record exceeds private bound")
    if path.exists():
        require(read(path) == value, "immutable factory record changed")
    else:
        write(path, value, exclusive=True)


def inputs(run_dir):
    from workflow_objectives import validate_run
    from project_specs_lib.source_bundle import read_source
    run, objective = validate_run(run_dir, owner="agentic-sdlc")
    latest = objective["revisions"][-1]
    snapshot = read(run_dir / latest["snapshot"])
    project = Path(run["project_root"])
    return {"objective_sha256": latest["sha256"], "inputs": snapshot["inputs"],
            "pair": {name: hashlib.sha256(read_source(project, f"docs/{name}.md")).hexdigest()
                     for name in ("requirements", "design")}}


def epoch(run_dir, identity=None, *, read_record=None):
    read_record = read if read_record is None else read_record
    if identity is None:
        pointer = read_record(run_dir / "factory/epoch.json")
        require(set(pointer) == {"sha256"}, "epoch selection is invalid")
        identity = pointer["sha256"]
    require(isinstance(identity, str) and SHA.fullmatch(identity), "epoch identity is invalid")
    value = read_record(run_dir / "factory/epochs" / (identity + ".json"))
    require(set(value) == {"schema", "run_id", "number", "parent", "inputs", "change"}
            and value["schema"] == "workflow/input-epoch-v1" and value["run_id"] == run_dir.name
            and type(value["number"]) is int and value["number"] >= 1
            and digest(value) == identity, "immutable input epoch changed")
    return value


def _quiescent(run_dir):
    from workflow_objectives import _writers_quiescent
    from workflow_resources import require_released
    _writers_quiescent(run_dir)
    require_released(run_dir)
    roots = {path.parent for pattern in ("*/intent.json", "*/operation.json")
             for path in (run_dir / "factory/compositions").glob(pattern)}
    if (run_dir / "factory/aggregate-operation.json").exists():
        from workflow_composition import _selected
        selected, _ = _selected(run_dir)
        roots.add(selected)
    for root in roots:
        if (root / "operation.json").exists() and read(root / "operation.json").get("status") == "retired":
            from workflow_composition import retirement
            retirement(run_dir, root.name)
            continue
        if (root / "operation.json").exists() and read(root / "operation.json").get("status") == "superseded":
            from workflow_composition_recovery import supersession
            supersession(run_dir, root.name)
            continue
        require((root / "intent.json").exists() and (root / "operation.json").exists()
                and read(root / "operation.json").get("status") == "complete"
                and not (root / "checkout").exists(), "aggregate transaction is not complete")


def activate(run_dir, *, expected_policy, session):
    """Explicit upgrade; preserve historical executions and root checkpoints."""
    from workflow_objectives import authorize_coordinator
    from workflow_capacity import policy, digest as policy_digest, SCHEMA
    from workflow_delivery import verify_completion
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "epoch")
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        limits = policy(run_dir)
        require(limits["schema"] == SCHEMA and policy_digest(limits) == expected_policy,
                "factory activation requires the exact selected policy")
        path = run_dir / "factory/activation.json"
        journal = run_dir / "factory/activation-intent.json"
        if path.exists():
            value = read(path)
            require(read(journal) == value and value["policy_sha256"] == expected_policy,
                    "factory activation identity changed")
            epoch(run_dir)
            return value
        _quiescent(run_dir)
        completed = {}
        for coordinator in (run_dir / "execution").glob("*/coordinator.json"):
            value = read(coordinator)
            require(value["status"] == "done", "finish or explicitly resolve old candidates before upgrade")
            completed[coordinator.parent.name] = digest(verify_completion(
                run_dir, read(run_dir / "delivery" / coordinator.parent.name / "completion.json")))
        if journal.exists():
            intent = read(journal)
            require(intent["policy_sha256"] == expected_policy and intent["completed"] == completed
                    and intent["epoch"]["inputs"] == inputs(run_dir), "activation replay inputs changed")
        else:
            state = read(run_dir / "current-state.json")
            require(state.get("status") not in {"paused", "blocked"} and not state.get("needs_human")
                    and not run.get("fence"), "global pause or unresolved checkpoint prevents activation")
            number = int(state["checkpoint_id"].removeprefix("checkpoint-")) + 1
            target = {**state, "current_execution": None, "current_phase": "sdlc-coordinator",
                      "next_recommended_skill": "sdlc-coordinator", "status": "running",
                      "checkpoint_id": f"checkpoint-{number:04}", "factory": "workflow/factory-v1"}
            intent = {"schema": "workflow/factory-activation-v1", "run_id": run_dir.name,
                      "policy_sha256": expected_policy, "completed": completed,
                      "before": state, "after": target,
                      "epoch": {"schema": "workflow/input-epoch-v1", "run_id": run_dir.name,
                                "number": 1, "parent": None, "inputs": inputs(run_dir), "change": None}}
            immutable(journal, intent)
        require(read(run_dir / "current-state.json") in (intent["before"], intent["after"]),
                "activation cannot replace later global state")
        first = intent["epoch"]
        immutable(run_dir / "factory/epochs" / (digest(first) + ".json"), first)
        write(run_dir / "factory/epoch.json", {"sha256": digest(first)})
        target = intent["after"]
        immutable(run_dir / "checkpoints" / (target["checkpoint_id"] + ".json"), target)
        write(run_dir / "current-state.json", target)
        write(run_dir / "checkpoints/latest.json", {"checkpoint_id": target["checkpoint_id"],
              "path": "checkpoints/" + target["checkpoint_id"] + ".json"})
        immutable(path, intent)
        return intent


def active(run_dir, *, read_record=None):
    read_record = read if read_record is None else read_record
    path = run_dir / "factory/activation.json"
    if not path.exists():
        require(not (run_dir / "factory").exists(), "factory activation is incomplete")
        return False
    value = read_record(path)
    require(value == read_record(run_dir / "factory/activation-intent.json")
            and value.get("schema") == "workflow/factory-activation-v1"
            and value.get("run_id") == run_dir.name, "factory activation is invalid")
    epoch(run_dir, read_record=read_record)
    return True


def pending(run_dir, *, read_record=None):
    read_record = read if read_record is None else read_record
    path = run_dir / "factory/pending.json"
    if not path.exists():
        require(not any((run_dir / "factory/changes").glob("*.json")),
                "input-change history has lost its selection")
        return None
    pointer = read_record(path)
    require(set(pointer) == {"sha256", "request"} and isinstance(pointer["sha256"], str)
            and SHA.fullmatch(pointer["sha256"]), "canonical change selection is invalid")
    value = read_record(run_dir / "factory/changes" / (pointer["sha256"] + ".json"))
    require(value == pointer["request"] and digest(value) == pointer["sha256"] and value.get("schema") == "workflow/input-change-v1"
            and value.get("run_id") == run_dir.name, "queued input change is invalid")
    completed = run_dir / "factory/changes" / (pointer["sha256"] + ".completed.json")
    if completed.exists():
        proof = read_record(completed)
        selected = epoch(run_dir, proof["epoch_sha256"], read_record=read_record)
        require(selected["change"] == pointer["sha256"] and selected["parent"] == value["before"],
                "queued change completion is foreign")
        if digest(epoch(run_dir, read_record=read_record)) == proof["epoch_sha256"]:
            return None
        require(digest(epoch(run_dir, read_record=read_record)) == value["before"], "epoch completion has lost its predecessor")
    return value


def _admission_open(run_dir):
    require(active(run_dir), "explicit factory activation is required")
    require(pending(run_dir) is None, "canonical input publication is queued; drain existing writers")


def admission(run_dir):
    _admission_open(run_dir)
    selected = epoch(run_dir)
    require(selected["inputs"] == inputs(run_dir), "canonical inputs changed without an epoch transition")
    return selected


def candidate_admission(run_dir, execution_id):
    """Read under the project lock; binding ends with the fresh input check."""
    _admission_open(run_dir)
    try:
        return binding(run_dir, execution_id)
    except (WorkflowError, OSError):
        # Preserve the input-fence precedence of admission() then binding().
        # A failed binding never skips current admission, grants authority or
        # retries its body; unexpected errors and cancellation still propagate.
        admission(run_dir)
        raise


def _select_binding(run_dir, value):
    immutable(run_dir / "factory/binding-history" / (digest(value) + ".json"), value)
    write(run_dir / "factory/bindings" / (value["execution_id"] + ".json"), {"sha256": digest(value)})
    return value


def bind(run_dir, execution_id):
    """Called under the project transition lock before candidate allocation."""
    from workflow_state import lock
    with lock(run_dir.parent):
        require(isinstance(execution_id, str) and ID.fullmatch(execution_id), "candidate identity is invalid")
        value = admission(run_dir)
        pointer = run_dir / "factory/bindings" / (execution_id + ".json")
        if pointer.exists():
            return binding(run_dir, execution_id)
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "binding", execution_id)
        result = {"schema": "workflow/epoch-binding-v2", "execution_id": execution_id,
                  "epoch_sha256": digest(value), "generation": 1, "parent": None, "transition": None}
        return _select_binding(run_dir, result)


def binding(run_dir, execution_id, *, current=True, reference=None):
    if reference is None:
        pointer = read(run_dir / "factory/bindings" / (execution_id + ".json"))
        require(set(pointer) == {"sha256"}, "candidate binding selection is invalid")
        reference = pointer["sha256"]
    require(isinstance(reference, str) and SHA.fullmatch(reference), "candidate binding identity is invalid")
    value = read(run_dir / "factory/binding-history" / (reference + ".json"))
    require(set(value) == {"schema", "execution_id", "epoch_sha256", "generation", "parent", "transition"}
            and value["schema"] == "workflow/epoch-binding-v2" and value["execution_id"] == execution_id
            and type(value["generation"]) is int and 1 <= value["generation"] <= 4096
            and digest(value) == reference, "candidate epoch binding is invalid")
    epoch(run_dir, value["epoch_sha256"])
    if value["generation"] == 1:
        require(value["parent"] is None and value["transition"] is None, "initial binding has foreign history")
    else:
        require(isinstance(value["parent"], str) and SHA.fullmatch(value["parent"])
                and isinstance(value["transition"], str) and SHA.fullmatch(value["transition"]),
                "candidate binding history reference is invalid")
        previous = read(run_dir / "factory/binding-history" / (value["parent"] + ".json"))
        require(digest(previous) == value["parent"] and previous["execution_id"] == execution_id
                and previous["generation"] + 1 == value["generation"]
                and isinstance(value["transition"], str) and SHA.fullmatch(value["transition"]),
                "candidate binding predecessor changed")
        transition = read(run_dir / "factory/rebindings" / (value["transition"] + ".json"))
        require(digest(transition) == value["transition"] and transition["execution_id"] == execution_id
                and transition["before"] == previous and transition["epoch_sha256"] == value["epoch_sha256"],
                "candidate binding transition changed")
    if current:
        selected = epoch(run_dir)
        require(selected["inputs"] == inputs(run_dir) and digest(selected) == value["epoch_sha256"],
                "candidate needs fresh planning under the new epoch")
    return value


def advance_binding(run_dir, execution_id, transition):
    """Internal publication after a journaled source/rebind transaction."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "binding", execution_id)
        identity = digest(transition)
        immutable(run_dir / "factory/rebindings" / (identity + ".json"), transition)
        old = transition["before"]
        require(transition["execution_id"] == execution_id and transition["epoch_sha256"] == digest(epoch(run_dir)),
                "candidate transition targets another epoch")
        value = {"schema": "workflow/epoch-binding-v2", "execution_id": execution_id,
                 "epoch_sha256": transition["epoch_sha256"], "generation": old["generation"] + 1,
                 "parent": digest(old), "transition": identity}
        require(binding(run_dir, execution_id, current=False) in (old, value), "candidate binding CAS lost its predecessor")
        return _select_binding(run_dir, value)


def settlement_quiescence(run_dir, execution_id, proposed_basis):
    """A sibling may run only under the same unchanged shared helper closure."""
    from workflow_objectives import _writers_quiescent
    from workflow_impact import canonical_digest
    if proposed_basis.get("factory_epoch") is None:
        _writers_quiescent(run_dir)
        return
    from workflow_composition import execution_quiescent
    require(proposed_basis["factory_epoch"] == binding(run_dir, execution_id), "settlement epoch changed")
    for path in (run_dir / "execution").glob("*/coordinator.json"):
        if path.parent.name == execution_id or read(path).get("status") in {"done", "deferred"}:
            continue
        pointer = read(run_dir / "objective-impact/execution" / (path.parent.name + ".json"))
        prior = read(run_dir / pointer["path"])
        require(canonical_digest(prior) == pointer["sha256"] and prior["execution_id"] == path.parent.name,
                "peer settlement basis changed")
        peer_epoch = prior.get("factory_epoch", {}).get("epoch_sha256")
        if (peer_epoch != proposed_basis["factory_epoch"]["epoch_sha256"]
                or any(proposed_basis["identities"].get(key) != value for key, value in prior["identities"].items())):
            _writers_quiescent(run_dir)
            return
    execution_quiescent(run_dir, execution_id)


def queue_change(run_dir, proposal, *, expected_epoch, session):
    """Queue a retained private proposal; never publish its bytes automatically."""
    from workflow_objectives import authorize_coordinator
    from workflow_security import contains_sensitive
    from project_specs_lib.source_bundle import relative_path
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "queue")
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        require(active(run_dir) and digest(epoch(run_dir)) == expected_epoch, "input epoch changed")
        require(isinstance(proposal, dict) and set(proposal) == {"reference", "sha256", "reason"}
                and isinstance(proposal["reason"], str) and 1 <= len(proposal["reason"]) <= 2048
                and isinstance(proposal["sha256"], str) and SHA.fullmatch(proposal["sha256"])
                and not contains_sensitive(stable(proposal).decode()), "input proposal is invalid")
        relative_path(proposal["reference"])
        require(proposal["reference"].startswith("context/"), "input proposal must be private coordinator context")
        proposed = read(run_dir / proposal["reference"])
        require(digest(proposed) == proposal["sha256"], "input proposal changed")
        # Conservatively fence the entire epoch. No caller-supplied affected
        # subset can omit a candidate whose semantic dependencies are unknown.
        value = {"schema": "workflow/input-change-v1", "run_id": run_dir.name,
                 "before": expected_epoch, "proposal": proposal, "scope": "entire-epoch"}
        pointer = run_dir / "factory/pending.json"
        selected = {"sha256": digest(value), "request": value}
        if pointer.exists() and read(pointer) == selected:
            immutable(run_dir / "factory/changes" / (digest(value) + ".json"), value)
            return value
        previous = pending(run_dir)
        require(previous is None or previous == value, "another canonical change is already queued")
        write(pointer, selected)
        immutable(run_dir / "factory/changes" / (digest(value) + ".json"), value)
        return value


def publication_ready(run_dir):
    """Publication guard only; this is neither publication nor worker authority."""
    require(active(run_dir), "factory is not active")
    value = pending(run_dir)
    require(value is not None and value["before"] == digest(epoch(run_dir)), "queue the canonical change first")
    _quiescent(run_dir)
    return value


def advance(run_dir, *, expected_epoch, session):
    """Record the result of canonical owners after quiescent publication."""
    from workflow_objectives import authorize_coordinator
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "epoch")
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        request = pending(run_dir)
        current = epoch(run_dir)
        if request is None:
            require(current["parent"] == expected_epoch and current["inputs"] == inputs(run_dir),
                    "no matching completed epoch transition")
            return current
        _quiescent(run_dir)
        require(request["before"] == expected_epoch and digest(current) == expected_epoch,
                "epoch advance predecessor changed")
        updated = inputs(run_dir)
        require(updated != current["inputs"], "canonical owners have not published the queued change")
        value = {"schema": "workflow/input-epoch-v1", "run_id": run_dir.name,
                 "number": current["number"] + 1, "parent": expected_epoch,
                 "inputs": updated, "change": digest(request)}
        immutable(run_dir / "factory/epochs" / (digest(value) + ".json"), value)
        immutable(run_dir / "factory/changes" / (digest(request) + ".completed.json"), {"epoch_sha256": digest(value)})
        write(run_dir / "factory/epoch.json", {"sha256": digest(value)})
        return value
