"""Owner-supplied evidence for the effects transaction, without grant issuance."""

from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_public_web_research import approved, digest, prepare

from ai_support.domain_budgets.inputs import validated
from ai_support.public_web_grants import ResearchAuthority, bind_research


def criterion(name):
    return {"criterion_id": name, "description": name, "definition_digest": digest(name)}


def rehash(bundle):
    preview, proposal, grant = (bundle[key] for key in ("preview", "proposal", "grant"))
    proposal["preview_digest"] = digest(preview)
    proposal["proposal_digest"] = digest(
        {k: v for k, v in proposal.items() if k != "proposal_digest"}
    )
    grant["proposal_digest"] = proposal["proposal_digest"]


def records():
    request = approved()
    plan = prepare(request)
    template = request["admission"]["qualification"]["action_template"]
    binding = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "case_id": None,
        "generation": None,
        "run_id": "run",
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "generation",
        "principal_id": "requester",
        "audience_id": "audience",
        "project_authorization_revision": 3,
    }
    permission = digest("manifest")
    preview = {
        "action_template_digest": digest(template),
        "targets": [
            {
                "target_id": plan.binding_id,
                "display_name": "Public Research",
                "environment": "nonproduction",
                "expected_state_digest": digest("state"),
                "expected_state_summary": "Current profile",
            }
        ],
        "preconditions": [criterion(k) for k in template["precondition_ids"]],
        "acceptance_criteria": [criterion(k) for k in template["verification_criterion_ids"]],
        "intended_effect": "Read public reference material",
        "impact_and_risks": ["Billed public disclosure"],
        "rollback_plan": "Reconcile remaining external charges",
        "review_binding": None,
        "diagnostic_experiment": None,
        "review_artifact_ids": [],
        "permission_manifest_digest": permission,
    }
    proposal = {
        "action_id": "action",
        "binding": deepcopy(binding),
        "action_template_id": plan.template_id,
        "target_scope_id": plan.binding_id,
        "parameters": plan.parameters(),
        "precondition_manifest_id": "preconditions",
        "policy_digest": digest("effective-policy"),
        "expires_at": "2026-10-22T12:02:00Z",
        "acceptance_criteria_ids": template["verification_criterion_ids"].copy(),
        "effect_class": "active_read",
        "approval_requirement": "task_scope",
        "permission_manifest_digest": permission,
        "task_access_lease_id": "lease",
        "authority_kind": "task",
    }
    grant = {
        "grant_id": "grant",
        "action_id": "action",
        "principal_id": "policy-owner",
        "decision": "approve",
        "policy_digest": proposal["policy_digest"],
        "target_scope_id": plan.binding_id,
        "issued_at": "2026-10-22T11:59:59Z",
        "expires_at": "2026-10-22T12:01:00Z",
        "consumed_at": None,
        "cancellation_generation": 0,
        "recovery_generation": "generation",
        "permission_manifest_digest": permission,
    }
    authority = ResearchAuthority(
        binding=binding,
        scope_sha256=plan.scope_sha256,
        initial_submissions=0,
        policy_issuer_id="policy-owner",
        policy_digest=proposal["policy_digest"],
        cancellation_generation=0,
        permission_manifest_digest=permission,
        task_access_lease_id="lease",
        action_id="action",
        grant_id="grant",
        precondition_manifest_id="preconditions",
        preview_sha256=digest(preview),
        checked_at=request["admission"]["now"],
        expires_at="2026-10-22T12:01:30Z",
    )
    bundle = dict(
        request=request, preview=preview, proposal=proposal, grant=grant, authority=authority
    )
    rehash(bundle)
    return bundle


def test_single_use_unconsumed_policy_evidence_binds_final_reservation_to_proposal():
    bundle = records()
    prior = deepcopy(bundle)
    hold = bind_research(**bundle)
    assert bundle == prior
    assert hold == validated(hold)
    assert hold["request_digest"] == bundle["proposal"]["proposal_digest"]
    assert hold["request_id"] == bundle["authority"].scope_sha256
    assert hold["amounts"]["cost_microunits"] == 880000
    assert bundle["authority"].binding["principal_id"] != bundle["grant"]["principal_id"]
    assert bundle["grant"]["consumed_at"] is None


def denied(bundle):
    with pytest.raises(ValueError, match="^Invalid Research approval$"):
        bind_research(**bundle)


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("decision", "deny"),
        ("principal_id", "requester"),
        ("recovery_generation", "old"),
        ("grant_id", "other"),
        ("action_id", "other"),
        ("cancellation_generation", 1),
        ("cancellation_generation", False),
        ("consumed_at", "2026-10-22T12:00:00Z"),
        ("expires_at", "2026-10-22T12:00:59.999999999Z"),
        ("issued_at", "2026-10-22T12:00:00.0000001Z"),
        ("proposal_digest", "0" * 64),
        ("policy_digest", "0" * 64),
        ("permission_manifest_digest", "0" * 64),
        ("target_scope_id", "different"),
    ],
)
def test_grant_rejects_superseded_or_different_authority(field, other):
    bundle = records()
    bundle["grant"][field] = other
    denied(bundle)


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("grant_id", "next"),
        ("action_id", "next"),
        ("task_access_lease_id", "renewed"),
        ("scope_sha256", "a" * 64),
        ("initial_submissions", 1),
        ("initial_submissions", False),
        ("initial_submissions", -1),
        ("precondition_manifest_id", "new"),
        ("policy_issuer_id", "other"),
        ("preview_sha256", "1" * 64),
        ("checked_at", "2026-10-22T12:00:00.000001Z"),
        ("expires_at", "2026-10-22T12:00:59Z"),
        ("cancellation_generation", True),
        ("binding", None),
        ("permission_manifest_digest", "1" * 64),
        ("policy_digest", "0" * 64),
    ],
)
def test_live_observation_cannot_be_skipped(field, other):
    bundle = records()
    bundle["authority"] = replace(bundle["authority"], **{field: other})
    denied(bundle)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("action_template_id", "another"),
        ("task_access_lease_id", "next"),
        ("authority_kind", "access_provisioning"),
        ("effect_class", "mutation"),
        ("approval_requirement", "human_gated"),
        ("precondition_manifest_id", "next"),
        ("acceptance_criteria_ids", []),
        ("permission_manifest_digest", "b" * 64),
        ("expires_at", "2026-10-22T12:00:30Z"),
        ("target_scope_id", "another"),
    ],
)
def test_freshly_pinned_wrong_proposal_still_fails(field, value):
    bundle = records()
    bundle["proposal"][field] = value
    rehash(bundle)
    denied(bundle)


@pytest.mark.parametrize(
    "change",
    [
        "target",
        "precondition",
        "criterion",
        "template",
        "permission",
        "review",
        "injected_parameter",
        "wrong_issuer",
        "binding",
        "tenant",
        "changed_preview",
        "digest",
        "binding_number",
        "cost",
        "deadline",
        "epoch",
    ],
)
def test_cross_owner_substitutions(change):
    bundle = records()
    preview, proposal, request = (bundle[k] for k in ("preview", "proposal", "request"))
    authority = bundle["authority"]
    if change == "target":
        preview["targets"][0]["target_id"] = "another"
    elif change == "precondition":
        preview["preconditions"].pop()
    elif change == "criterion":
        preview["acceptance_criteria"][0]["criterion_id"] = "other"
    elif change == "template":
        preview["action_template_digest"] = "e" * 64
    elif change == "permission":
        preview["permission_manifest_digest"] = "f" * 64
    elif change == "review":
        preview["review_artifact_ids"] = ["irrelevant"]
    elif change == "injected_parameter":
        proposal["parameters"]["input"] = "different"
    elif change == "wrong_issuer":
        bundle["grant"]["principal_id"] = "requester"
        bundle["authority"] = replace(authority, policy_issuer_id="requester")
    elif change == "binding":
        proposal["binding"]["principal_id"] = "other"
    elif change == "tenant":
        authority.binding["tenant_id"] = proposal["binding"]["tenant_id"] = "other"
    elif change == "changed_preview":
        preview["intended_effect"] = "changed"
        return denied(bundle)
    elif change == "digest":
        proposal["proposal_digest"] = bundle["grant"]["proposal_digest"] = "c" * 64
        return denied(bundle)
    elif change == "binding_number":
        proposal["binding"]["execution_epoch"] = True
    elif change == "cost":
        request["reservation"]["envelope_id"] = "other"
    elif change == "deadline":
        request["reservation"]["deadline"] = "2026-10-22T12:00:50Z"
    else:
        proposal["binding"]["execution_epoch"] = 2
    if change in {"target", "precondition", "criterion", "template", "permission", "review"}:
        bundle["authority"] = replace(authority, preview_sha256=digest(preview))
    rehash(bundle)
    denied(bundle)


@pytest.mark.parametrize("key", ["authority", "request"])
def test_cannot_omit_the_request_or_current_task_evidence(key):
    bundle = records()
    bundle[key] = None
    denied(bundle)
