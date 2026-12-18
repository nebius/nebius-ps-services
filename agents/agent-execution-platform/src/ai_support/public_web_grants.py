"""Check current Research approval observations within the existing effects protocol.

The lock owner authenticates the current task binding, preview manifests, scope,
grant and clock. This pure comparison does not issue or consume a grant, acquire a
budget hold, schedule work, or establish that the observations were read atomically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ai_support.domain_budgets.inputs import validated
from ai_support.public_web_admission import _REGISTRY, _json, _timestamp
from ai_support.public_web_research import _hash, _text, prepare_research


@dataclass(frozen=True, slots=True)
class ResearchAuthority:
    binding: dict[str, Any] = field(repr=False)
    scope_sha256: str
    initial_submissions: int
    policy_issuer_id: str
    policy_digest: str
    cancellation_generation: int
    permission_manifest_digest: str
    task_access_lease_id: str
    action_id: str
    grant_id: str
    precondition_manifest_id: str
    preview_sha256: str
    checked_at: str
    expires_at: str


def _check_preview(preview, template, proposal, current):
    if (
        preview["action_template_digest"] != _hash(template)
        or _hash(preview) != proposal["preview_digest"]
        or proposal["preview_digest"] != current.preview_sha256
        or preview["permission_manifest_digest"] != current.permission_manifest_digest
        or preview["review_binding"] is not None
        or preview["diagnostic_experiment"] is not None
        or preview["review_artifact_ids"]
        or [row["target_id"] for row in preview["targets"]] != [proposal["target_scope_id"]]
        or "public-research-binding" not in template["allowed_target_types"]
        or proposal["acceptance_criteria_ids"] != template["verification_criterion_ids"]
    ):
        raise ValueError
    for group, keys in (
        ("preconditions", template["precondition_ids"]),
        ("acceptance_criteria", template["verification_criterion_ids"]),
    ):
        if len(set(keys)) != len(keys) or [row["criterion_id"] for row in preview[group]] != keys:
            raise ValueError


def bind_research(
    *,
    request: dict[str, Any],
    preview: dict[str, Any],
    proposal: dict[str, Any],
    grant: dict[str, Any],
    authority: ResearchAuthority,
) -> dict[str, Any]:
    """Return a proposed budget input for the caller's atomic consume-and-submit step."""
    try:
        if type(authority) is not ResearchAuthority or type(request) is not dict:
            raise ValueError
        for name, record in (
            ("Binding", authority.binding),
            ("ActionProposal", proposal),
            ("ActionPreview", preview),
            ("Grant", grant),
        ):
            _json(record)
            _REGISTRY.validate(name, record)
        for pin in (
            authority.action_id,
            authority.grant_id,
            authority.task_access_lease_id,
            authority.policy_issuer_id,
            authority.precondition_manifest_id,
            authority.scope_sha256,
            authority.policy_digest,
            authority.permission_manifest_digest,
            authority.preview_sha256,
        ):
            _text(pin)
        plan = prepare_research(**request)
        admission = request["admission"]
        scope = request["scope"]
        binding = authority.binding
        if (
            type(authority.initial_submissions) is not int
            or authority.initial_submissions != 0
            or authority.scope_sha256 != plan.scope_sha256
            or binding != proposal["binding"]
            or binding["tenant_id"] != scope.tenant_id
            or binding["application_project_id"] != scope.application_project_id
            or binding["principal_id"] == authority.policy_issuer_id
            or proposal["action_template_id"] != plan.template_id
            or proposal["authority_kind"] != "task"
            or proposal["effect_class"] != "active_read"
            or proposal["approval_requirement"] != "task_scope"
            or "diagnostic_experiment" in proposal
            or proposal["parameters"] != plan.parameters()
            or proposal["task_access_lease_id"] != authority.task_access_lease_id
            or proposal["precondition_manifest_id"] != authority.precondition_manifest_id
        ):
            raise ValueError
        _check_preview(preview, admission["qualification"]["action_template"], proposal, authority)
        digest = _hash({key: value for key, value in proposal.items() if key != "proposal_digest"})
        if (
            proposal["proposal_digest"] != digest
            or grant["proposal_digest"] != digest
            or grant["decision"] != "approve"
            or grant["grant_id"] != authority.grant_id
            or grant["principal_id"] != authority.policy_issuer_id
            or grant["consumed_at"] is not None
            or type(authority.cancellation_generation) is not int
            or grant["cancellation_generation"] != authority.cancellation_generation
            or grant["recovery_generation"] != binding["recovery_generation"]
            or not grant["action_id"] == proposal["action_id"] == authority.action_id
            or not grant["policy_digest"] == proposal["policy_digest"] == authority.policy_digest
            or not grant["target_scope_id"] == proposal["target_scope_id"] == plan.binding_id
            or not grant["permission_manifest_digest"]
            == proposal["permission_manifest_digest"]
            == authority.permission_manifest_digest
        ):
            raise ValueError
        now = _timestamp(authority.checked_at)
        quote = plan.quote()
        deadline = _timestamp(quote["deadline"])
        if (
            now != _timestamp(admission["now"])
            or _timestamp(grant["issued_at"]) > now
            or deadline
            > min(
                _timestamp(authority.expires_at),
                _timestamp(proposal["expires_at"]),
                _timestamp(grant["expires_at"]),
            )
        ):
            raise ValueError
        return validated({**quote, "request_digest": digest})
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid Research approval") from None
