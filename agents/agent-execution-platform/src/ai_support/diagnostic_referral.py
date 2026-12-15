"""Review a proposed diagnostic sibling under the original root's ledger.

The caller authenticates the root, signed role selection, previously inspected
source result, complete ordered delegation history and remaining funds. This
projection cannot issue grants, create a child or change the budget.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ai_support.diagnostic_result import _ids
from ai_support.task_context.inputs import decode, digest, integer, public, require, sha, text
from ai_support.wire_time import instant_key


@dataclass(frozen=True, slots=True, repr=False)
class ChildReceipt:
    child_task_id: str
    source_task_id: str
    source_result_sha256: str
    delegation: bytes
    active: bool
    evidence_digests: tuple[str, ...]
    execution_epoch: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ReferralState:
    """One current controller snapshot. Evidence digests denote decision-relevant originals."""

    root_launch_sha256: str
    actor_task_id: str
    root_ledger_id: str
    cancellation_generation: int
    remaining_cost_microunits: int
    allowed_profiles: tuple[str, ...]
    catalog_sha256: str
    source_result_sha256: str
    history: tuple[ChildReceipt, ...]
    decision_evidence: dict[str, str]


@dataclass(frozen=True, slots=True)
class ReferralReview:
    status: str
    parent_task_id: str = field(repr=False)
    request_sha256: str = field(repr=False)
    child_task_id: str | None = field(default=None, repr=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _roles(raw: bytes, root: str, target: str) -> tuple[str, set[str]]:
    catalog = decode(raw, canonical=False)
    require(
        catalog["limits"] == {"max_depth": 1, "max_concurrent_children": 3, "max_total_children": 6}
        and all(type(value) is int for value in catalog["limits"].values())
    )
    roles = catalog["roles"]
    require(type(roles) is list)
    _ids([entry["role_id"] for entry in roles])
    (source,) = [entry for entry in roles if entry["role_id"] == root]
    (selected,) = [entry for entry in roles if entry["role_id"] == target]
    require(source["may_request_children_when_root"] is True)
    require(
        type(source["tool_profiles"]) is list and "agent-control" in _ids(source["tool_profiles"])
    )
    for entry in (source, selected):
        profile = entry["diagnostic_profile"]
        require(
            entry["execution_mode"] == "application-managed"
            and entry["workspace"] == "read-only"
            and profile["input_definition"] == "DiagnosticContext"
            and profile["output_definition"] == "DiagnosticTaskResult"
            and entry["role_id"] == text(profile["domain"]) + "-troubleshooter"
        )
    require(type(selected["tool_profiles"]) is list)
    return selected["diagnostic_profile"]["domain"], _ids(selected["tool_profiles"])


def _request(raw: bytes) -> dict[str, Any]:
    request = public("Delegation", decode(raw))
    referral = request["diagnostic_referral"]
    require(
        request["role_id"] == referral["requested_domain"] + "-troubleshooter"
        and request["question"] == referral["question"]
        and bool(request["question"].strip())
        and bool(request["success_criteria"])
        and all(item.strip() for item in request["success_criteria"])
        and _ids(request["evidence_ids"]) == _ids(referral["evidence_ids"])
        and _ids(request["denied_scope"]) >= _ids(referral["denied_scope"])
    )
    return request


def _history(
    root: dict[str, Any],
    state: ReferralState,
    source_id: str,
    source_epoch: int,
    request: dict[str, Any],
    raw: bytes,
    evidence_digests: tuple[str, ...],
) -> tuple[str, str | None]:
    proof = set(evidence_digests)
    history = state.history
    budget = root["budget"]
    require(type(history) is tuple and len(history) <= budget["max_children"])
    root_id = root["root_task_id"]
    origins = {root_id: root["role_id"]}
    epochs = {root_id: root["binding"]["execution_epoch"]}
    seen = set()
    replay = None
    active = 0
    # Only follow the referring branch when looking for reversals. Work on an
    # unrelated sibling is neither progress nor a reason to reset this path.
    paths: dict[str, tuple[str | None, int, set[str]]] = {root_id: (None, 0, set())}
    duplicate = False
    previous_evidence: set[str] = set()
    for row in history:
        require(type(row) is ChildReceipt and type(row.active) is bool)
        child = text(row.child_task_id)
        source = text(row.source_task_id)
        digest(row.source_result_sha256)
        require(child not in origins and source in origins)
        prior = _request(row.delegation)
        epochs[child] = integer(row.execution_epoch, 1)
        require(
            type(row.evidence_digests) is tuple
            and len(row.evidence_digests) == len(prior["evidence_ids"])
        )
        pins = {digest(pin) for pin in row.evidence_digests}
        key = prior["objective_revision"], prior["delegation_request_id"]
        require(key not in seen)
        seen.add(key)
        if key == (request["objective_revision"], request["delegation_request_id"]):
            require(
                row.delegation == raw
                and source == source_id
                and row.source_result_sha256 == state.source_result_sha256
                and row.evidence_digests == evidence_digests
            )
            replay = child
        target = prior["role_id"]
        origins[child] = target
        active += int(row.active)
        predecessor, reversals, known = paths[source]
        turns = 0 if pins - known else reversals + int(target == predecessor)
        paths[child] = (origins[source], turns, known | pins)
        ref = prior["diagnostic_referral"]
        context = root["diagnostic_context"]
        if (
            ref["context_id"] == context["context_id"]
            and ref["context_revision"] == context["revision"]
            and target == request["role_id"]
            # Compare whitespace only for equivalent work. Replay still pins
            # the exact delegation bytes and each evidence ID in order.
            and prior["question"].split() == request["question"].split()
        ):
            duplicate = True
            previous_evidence.update(pins)

    require(active <= budget["max_parallel_children"] and source_id in origins)
    require(epochs[source_id] == source_epoch and origins[source_id] != request["role_id"])
    if replay is not None:
        return "replay", replay
    predecessor, reversals, known = paths[source_id]
    if not proof - known and reversals + int(predecessor == request["role_id"]) >= 2:
        return "synthesize", None
    if duplicate and not proof - previous_evidence:
        return "duplicate", None
    if len(history) >= budget["max_children"] or active >= budget["max_parallel_children"]:
        return "capacity", None
    return "propose", None


def review_referral(
    *,
    launch: bytes,
    catalog: bytes,
    result: bytes,
    delegation: bytes,
    state: ReferralState,
    now: str,
) -> ReferralReview:
    """Compare a delegation to its original referral. No proposal is executable."""
    try:
        root = public("TaskLaunch", decode(launch))
        source = public("DiagnosticTaskResult", decode(result))
        request = _request(delegation)
        ref = request["diagnostic_referral"]
        root_id = root["root_task_id"]
        budget = root["budget"]
        context = root["diagnostic_context"]
        diagnostic = source["diagnostic"]
        _ids([item["referral_id"] for item in diagnostic["referrals"]])
        require(type(state) is ReferralState and type(catalog) is bytes and type(now) is str)
        require(
            root["parent_task_id"] is None
            and root["binding"]["task_id"] == root_id == text(state.actor_task_id)
            and root["result_schema"] == "DiagnosticTaskResult"
            and root["access_phase"] == "target_enabled"
            and "agent-control" in root["tool_profile_ids"]
            and sha(launch) == digest(state.root_launch_sha256)
            and sha(catalog) == digest(state.catalog_sha256)
            and sha(result) == digest(state.source_result_sha256)
            and source["status"] in ("completed", "unresolved")
            and root["cancellation_generation"] == integer(state.cancellation_generation)
            and budget["root_ledger_id"] == text(state.root_ledger_id)
            and budget["max_parallel_children"] <= budget["max_children"]
            and request["objective_revision"] == root["binding"]["objective_revision"]
            and all(
                source["binding"][key] == value
                for key, value in root["binding"].items()
                if key not in ("task_id", "execution_epoch")
            )
            and context["context_id"] == ref["context_id"] == diagnostic["context_id"]
            and context["revision"] == ref["context_revision"] == diagnostic["context_revision"]
            and diagnostic["referrals"].count(ref) == 1
            and set(request["evidence_ids"]) <= _ids(source["evidence_ids"])
            and instant_key(source["observed_at"])
            <= instant_key(now)
            < instant_key(budget["deadline"])
        )
        domain, ceiling = _roles(catalog, root["role_id"], request["role_id"])
        profiles = _ids(ref["requested_tool_profile_ids"])
        require(type(state.allowed_profiles) is tuple and type(state.decision_evidence) is dict)
        require(
            domain == ref["requested_domain"]
            and "agent-control" not in profiles
            and profiles <= ceiling
            and profiles <= _ids(state.allowed_profiles)
        )
        proof = tuple(digest(state.decision_evidence[key]) for key in request["evidence_ids"])
        cost = integer(state.remaining_cost_microunits, maximum=budget["max_cost_microunits"])
        status, child = _history(
            root,
            state,
            source["binding"]["task_id"],
            source["binding"]["execution_epoch"],
            request,
            delegation,
            proof,
        )
        seconds, fraction = instant_key(now)
        end = seconds + request["requested_duration_seconds"], fraction
        if status == "propose" and (
            request["requested_cost_microunits"] > cost or end > instant_key(budget["deadline"])
        ):
            status = "budget"
        return ReferralReview(status, root_id, sha(delegation), child)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError("Invalid diagnostic referral") from None
