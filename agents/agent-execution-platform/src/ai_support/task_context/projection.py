"""Private, deterministic projection of a single coherent context-owner snapshot.

Trusted callers supply the original launch-bound objective, committed head and
inputs, active claims and independent ledger facts. No route, grant or dispatch
is created here. Newer objectives must come from the steering owner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ai_support.contracts import canonical_json

from .inputs import (
    binary,
    decode,
    digest,
    integer,
    public,
    require,
    sha,
    text,
    validate_closure,
)
from .records import WorkingStateError
from .resource_view import ResourceSnapshot, project_resource
from .snapshot import inspect_head


@dataclass(frozen=True, slots=True, repr=False)
class ContextSources:
    snapshot: bytes
    inputs: bytes
    policy: bytes
    resource: ResourceSnapshot
    active_claims: tuple[bytes, ...]
    constraints: tuple[str, ...]
    verified_progress_receipt_ids: tuple[str, ...]
    unresolved_effect_ids: tuple[str, ...]
    pending_work: tuple[str, ...]
    optional_evidence_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ContextProjection:
    envelope: bytes
    manifest: bytes | None


def _blocked(outcome: str) -> ContextProjection:
    return ContextProjection(
        canonical_json(
            {
                "outcome": outcome,
                "brief": None,
                "manifest": None,
                "reason_code": outcome,
                "resource_view": None,
            }
        ),
        None,
    )


def _ids(values: tuple[str, ...], maximum: int) -> list[str]:
    require(type(values) is tuple and len(values) <= maximum)
    result = [text(item, 128, private=True) for item in values]
    require(len(set(result)) == len(result))
    return result


def _lines(values: tuple[str, ...]) -> list[str]:
    require(type(values) is tuple and len(values) <= 50)
    return [text(item, 2000) for item in values]


def _claims(
    source: ContextSources, head: dict, limits: dict, aliases: set[str]
) -> tuple[list, list]:
    claims = source.active_claims
    require(type(claims) is tuple and len(claims) <= limits["active_claims"])
    active = []
    cited = set()
    for raw in claims:
        value = public("TaskWorkingClaim", decode(raw))
        text(value["claim_id"], 128, private=True)
        text(value["text"], limits["claim_characters"])
        refs = _ids(tuple(value["evidence_refs"]), limits["evidence_refs_per_claim"])
        require(set(refs) <= aliases)
        active.append(value)
        cited.update(refs)
    active.sort(key=lambda row: row["claim_id"])
    require([row["claim_id"] for row in active] == head["active_claim_ids"])
    return active, sorted(cited)


def _dependencies(members: tuple) -> list[dict]:
    # A node ID is local to its receipt. Use the existing namespaced member
    # identity while preserving the canonical foreign reference verbatim.
    rows = []
    for metadata, raw in members:
        if metadata["member_kind"] == "dependency":
            original = decode(raw)
            rows.append({**original, "dependency_id": metadata["member_id"]})
    return rows


def _render(
    brief: dict, manifest: dict, resource: dict, measure: Callable[[bytes], int], maximum: int
) -> ContextProjection | None:
    view = {
        name: manifest[name]
        for name in (
            "manifest_id",
            "context_revision",
            "authorization_epoch",
            "lineage_complete",
            "selection_policy_id",
            "tokenizer_digest",
            "progress_sequence",
        )
    }
    view.update(
        dependency_count=len(manifest["dependencies"]),
        omitted_optional_count=len(manifest["omitted_optional_ids"]),
    )
    envelope = {
        "outcome": "ready",
        "brief": brief,
        "manifest": view,
        "reason_code": None,
        "resource_view": resource,
    }
    # The public digest also changes when the durable count changes. Emit
    # only a stable count over the final bytes, never a pre-digest estimate.
    for _ in range(8):
        durable = canonical_json(manifest)
        view["content_digest"] = sha(durable)
        wire = canonical_json(envelope)
        observed = integer(measure(wire), 1)
        if observed > maximum:
            return None
        if observed == brief["tokens_used"]:
            public("TaskContextManifest", manifest)
            public("TaskContextResult", envelope)
            return ContextProjection(wire, durable)
        brief["tokens_used"] = manifest["brief_tokens"] = observed
    raise WorkingStateError("bounded_profile_exceeded")


def prepare_context(
    source: ContextSources,
    *,
    current: Callable[[ContextSources, tuple[bytes, ...]], bool],
    clock: Callable[[], datetime],
    measure: Callable[[bytes], int],
    tokenizer_digest: str,
) -> ContextProjection:
    """Validate the full input closure, preserving every mandatory fact or blocking.

    The owner must confirm all supplied ledger facts, checkpoint and resource
    state, and reauthorize every original, including uncited inputs. The private
    manifest stays with that owner and never substitutes for a fresh decision.
    """
    try:
        require(type(source) is ContextSources)
        head, limits = inspect_head(source.snapshot)
        require(not head["closed"] and head["checkpoint_reference"] is not None)
        launch = decode(binary(head["original_launch_bytes"]))
        binding = decode(binary(head["current_binding_bytes"]))
        require(binding == launch["binding"])
        require(head["cancellation_generation"] == launch["cancellation_generation"])
        policy = public("TaskContextPolicy", decode(source.policy))
        opened = clock()
        resource = project_resource(source.resource, launch, opened)
        require(policy["model_profile_id"] == launch["model_profile_id"])
        require(policy["tokenizer_digest"] == digest(tokenizer_digest))
        target, maximum = policy["brief_target_tokens"], policy["brief_max_tokens"]
        require(target <= maximum)
        inputs, members = validate_closure(source.inputs, head=head, limits=limits)
        dependencies = _dependencies(members)
        originals = tuple(canonical_json(item) for item in dependencies)
        require(current(source, originals) is True)

        def release(result: ContextProjection) -> ContextProjection:
            # Even overflow discloses information about the previous snapshot.
            require(current(source, originals) is True)
            now = clock()
            require(project_resource(source.resource, launch, now) == resource and now >= opened)
            return result

        aliases = {item["evidence_ref"] for item in inputs["citation_bindings"]}
        claims, cited = _claims(source, head, limits, aliases)
        optional = _ids(source.optional_evidence_refs, limits["citation_bindings"])
        require(set(optional) <= aliases and set(optional).isdisjoint(cited))
        for values, cap in (
            (source.constraints, 50),
            (source.pending_work, 50),
            (source.verified_progress_receipt_ids, 50),
            (source.unresolved_effect_ids, 100),
        ):
            require(type(values) is tuple)
            if len(values) > cap:
                return release(_blocked("blocked_overflow"))
        if (
            len(cited) > 100
            or len(launch["objective"]) > 4000
            or any(
                type(line) is str and len(line) > 2000
                for line in source.constraints + source.pending_work
            )
        ):
            return release(_blocked("blocked_overflow"))
        mandatory = {
            "schema_version": 1,
            "task_id": binding["task_id"],
            "context_revision": head["context_revision"],
            "objective_revision": binding["objective_revision"],
            "objective": launch["objective"],
            "constraints": _lines(source.constraints),
            "verified_progress_receipt_ids": _ids(source.verified_progress_receipt_ids, 50),
            "working_claims": claims,
            "unresolved_effect_ids": _ids(source.unresolved_effect_ids, 100),
            "pending_work": _lines(source.pending_work),
        }
        lineage = {
            "schema_version": 1,
            "binding": binding,
            "context_revision": head["context_revision"],
            "checkpoint_id": head["checkpoint_reference"]["checkpoint_id"],
            "input_manifest_id": head["input_manifest_id"],
            "producer_execution_id": head["producer_execution_id"],
            "dependencies": dependencies,
            "lineage_complete": True,
            "authorized_dependency_ids": [row["dependency_id"] for row in dependencies],
            "authorization_epoch": head["authorization_epoch"],
            "selection_policy_id": policy["policy_id"],
            "tokenizer_digest": tokenizer_digest,
            "eligible_for_reuse": False,
            "progress_sequence": head["progress_sequence"],
        }
        identity = sha(
            canonical_json(
                [
                    sha(source.snapshot),
                    sha(source.inputs),
                    sha(source.policy),
                    resource,
                    mandatory,
                    cited,
                    optional,
                ]
            )
        )
        count = min(len(optional), 100 - len(cited))
        if resource["state"] not in ("normal", "warning"):
            count = 0
        while True:
            key = [identity, count]
            brief = {
                **mandatory,
                "brief_id": sha(canonical_json(["brief", *key])),
                "evidence_refs": cited + optional[:count],
                "omitted_optional_count": len(optional) - count,
                "completeness": "complete" if count == len(optional) else "optional_omitted",
                "tokens_used": 0,
            }
            manifest = {
                **lineage,
                "manifest_id": sha(canonical_json(["manifest", *key])),
                "omitted_optional_ids": optional[count:],
                "brief_tokens": 0,
            }
            result = _render(brief, manifest, resource, measure, target if count else maximum)
            if result is not None:
                return release(result)
            if not count:
                return release(_blocked("blocked_overflow"))
            count //= 2
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
        return _blocked("blocked_required_state")
