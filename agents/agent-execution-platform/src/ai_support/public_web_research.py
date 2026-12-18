"""Prepare an exact active read for the effects owner. No dispatch or grant issuance.

The authenticated scope, egress decision, counters and policy observations
come from independent owners. The returned plan is a projection, never a
capability. Persist and recheck the single scope allowance before dispatch.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from ai_support._bounded_json import bounded_canonical_json
from ai_support.contracts import canonical_json, strict_json
from ai_support.public_web_admission import _priced_attempt, _timestamp, admit


def _text(value: object, limit: int = 512) -> None:
    if (
        type(value) is not str
        or not 0 < len(value) <= limit
        or not value.strip()
        or "\x00" in value
    ):
        raise ValueError


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


@dataclass(frozen=True, slots=True)
class ResearchScope:
    """Stable owner identities. A replacement task or epoch cannot reset the scope."""

    tenant_id: str
    application_project_id: str
    lineage_id: str
    objective_id: str
    evidence_gap_id: str

    def digest(self) -> str:
        identity = {
            "tenant_id": self.tenant_id,
            "application_project_id": self.application_project_id,
            "lineage_id": self.lineage_id,
            "objective_id": self.objective_id,
            "evidence_gap_id": self.evidence_gap_id,
        }
        for value in identity.values():
            _text(value)
        return _hash(identity)


@dataclass(frozen=True, slots=True)
class PublicRelease:
    """Authenticated egress observation. Its issuer decides disclosure, never the model."""

    release_id: str
    authorized: bool
    scope_sha256: str
    arguments_sha256: str
    policy_sha256: str
    expires_at: str


@dataclass(frozen=True, slots=True)
class ResearchPlan:
    scope_sha256: str
    arguments_sha256: str
    intent_sha256: str
    binding_id: str
    template_id: str
    policy_sha256: str
    release_id: str
    model: str
    reason_sha256: str
    _quote: bytes = field(repr=False)

    def quote(self) -> dict[str, Any]:
        """The final request digest is supplied only by the checked action proposal."""
        return strict_json(self._quote, max_bytes=16384)

    def parameters(self) -> dict[str, str]:
        return {
            "scope_sha256": self.scope_sha256,
            "intent_sha256": self.intent_sha256,
            "arguments_sha256": self.arguments_sha256,
            "policy_sha256": self.policy_sha256,
            "release_id": self.release_id,
            "model": self.model,
            "reason_sha256": self.reason_sha256,
            "reservation_sha256": hashlib.sha256(self._quote).hexdigest(),
        }


def prepare_research(
    *,
    admission: dict[str, Any],
    tool_id: str,
    policy_sha256: str,
    scope: ResearchScope,
    release: PublicRelease,
    brief: str,
    model: str,
    reason: str,
    reservation: dict[str, Any],
    task_calls: int,
    tenant_in_flight: int,
    provider_in_flight: int,
) -> ResearchPlan:
    """Price one authorized brief without changing its bytes or exposing its content."""
    try:
        if (
            type(scope) is not ResearchScope
            or type(release) is not PublicRelease
            or release.authorized is not True
            or type(admission) is not dict
            or type(tool_id) is not str
            or type(policy_sha256) is not str
            or type(model) is not str
            or model not in ("mini", "pro")
            or type(reservation) is not dict
            or {"request_id", "request_digest"} & reservation.keys()
        ):
            raise ValueError
        decision = admit(**admission)
        if (
            decision["active_tool_ids"] != [tool_id]
            or admission["current"]["policy_sha256"] != policy_sha256
        ):
            raise ValueError
        integration = admission["integration"]
        policy = integration["public_web_policy"]
        template = admission["qualification"]["action_template"]
        tool = next(item for item in admission["tools"] if item["tool_id"] == tool_id)
        if model not in policy["research"]["allowed_models"]:
            raise ValueError
        _text(release.release_id)
        _text(reason)
        _text(brief, policy["max_input_bytes"])
        payload = bounded_canonical_json(
            {"input": brief, "model": model},
            limit=policy["max_input_bytes"],
            label="Research input",
        )
        arguments = hashlib.sha256(payload).hexdigest()
        scope_id = scope.digest()
        if (
            type(release.arguments_sha256) is not str
            or type(release.policy_sha256) is not str
            or type(release.scope_sha256) is not str
            or release.arguments_sha256 != arguments
            or release.policy_sha256 != policy_sha256
            or release.scope_sha256 != scope_id
            or _timestamp(reservation["deadline"]) > _timestamp(release.expires_at)
        ):
            raise ValueError
        reason_digest = _hash(reason)
        intent = _hash(
            {
                "scope_sha256": scope_id,
                "arguments_sha256": arguments,
                "reason_sha256": reason_digest,
                "integration_sha256": _hash(integration),
                "tool_sha256": _hash(tool),
                "template_sha256": _hash(template),
                "policy_sha256": policy_sha256,
                "release_id": release.release_id,
            }
        )
        priced = _priced_attempt(
            policy=policy,
            now=admission["now"],
            reservation={**reservation, "request_id": scope_id, "request_digest": intent},
            credits=policy["pricing"]["research_credit_ceilings"][model],
            duration=template["max_duration_seconds"],
            task_calls=task_calls,
            tenant_in_flight=tenant_in_flight,
            provider_in_flight=provider_in_flight,
        )
        # Validate the full budget shape up front, but the intent is not a
        # dispatch digest. The proposal must cover the quote without a cycle.
        del priced["request_digest"]
        return ResearchPlan(
            scope_id,
            arguments,
            intent,
            integration["binding_id"],
            template["template_id"],
            policy_sha256,
            release.release_id,
            model,
            reason_digest,
            canonical_json(priced),
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid Research request") from None
