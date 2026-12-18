"""Pure desired-import and activation admission over trusted owner observations.

Integrators must authenticate observations and read them atomically under their
deployment lock. These predicates neither verify signatures nor acquire locks,
persist revisions, run candidate verification, or enable traffic. All arguments
retain their values on admission and denial; returned records are detached copies.
"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime

from ai_support.contracts import ContractRegistry, canonical_json

# Load the packaged contracts once; predicate calls perform no filesystem I/O.
_REGISTRY = ContractRegistry()
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt]"
    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?"
    r"(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_FLAGS = {
    "authorized",
    "release_verified",
    "configuration_verified",
    "dependency_closure_verified",
    "lock_held",
    "ancestry_verified",
}
_IMPORT_OBSERVATIONS = _FLAGS | {
    "repository_binding_id",
    "environment_id",
    "deployment_id",
    "protected_head",
    "configuration_digest",
    "candidate_digest",
    "review_policy_digest",
    "current_desired",
    "expected_prior_generation",
    "review_scope",
}
_ACTIVATION_OBSERVATIONS = _IMPORT_OBSERVATIONS | {
    "current_active_digest",
    "deployment_lock_id",
    "recovery_generation",
    "now",
    "existing_activation",
}
_REVIEW_BINDING = (
    "repository_binding_id",
    "environment_id",
    "commit_sha",
    "configuration_digest",
    "review_evidence_id",
)
_VERIFICATION_BINDING = (
    "verification_id",
    "deployment_id",
    "environment_id",
    "release_manifest_digest",
    "configuration_digest",
    "desired_generation",
    "deployment_lock_id",
    "recovery_generation",
    "fixture_manifest_id",
)


def _integer(value):
    if type(value) is not int:
        raise ValueError("An exact integer is required")


def _record(name, value):
    _REGISTRY.validate(name, value)
    if name == "DesiredConfigurationRevision":
        _integer(value["generation"])
    elif name == "ConfigurationReviewEvidence":
        _timestamp(value["verified_at"])
    elif name == "ConfigurationActivation":
        _integer(value["desired_revision"]["generation"])
        if value["configuration_digest"] != value["desired_revision"]["configuration_digest"]:
            raise ValueError("Activation must bind its desired configuration")
    elif name in {"ConfigurationVerificationGrant", "ConfigurationVerificationEvidence"}:
        _integer(value["desired_generation"])
        if name == "ConfigurationVerificationGrant":
            if value["ordinary_intake"] is not False:
                raise ValueError("Verification never grants ordinary intake")
            for field in (
                "max_tokens",
                "max_tool_calls",
                "max_model_calls",
                "max_cost_microunits",
                "max_children",
                "max_parallel_children",
                "max_model_steps",
            ):
                _integer(value["budget"][field])


def _observation(value, required):
    if not isinstance(value, dict) or not required <= value.keys():
        raise ValueError("Required authoritative observations are missing")
    canonical_json(value)
    if any(type(value[field]) is not bool for field in _FLAGS):
        raise ValueError("Authoritative flags must be booleans")
    if value["authorized"] is not True:
        raise ValueError("Current authorization is required")
    prior_generation = value["expected_prior_generation"]
    if prior_generation is not None:
        _integer(prior_generation)
        if prior_generation < 1:
            raise ValueError("Prior generation must be positive or absent")
    if value["current_desired"] is not None:
        _record("DesiredConfigurationRevision", value["current_desired"])


def _approved_candidate(desired, review, observation):
    if not all(
        observation[field] is True
        for field in (
            "lock_held",
            "release_verified",
            "configuration_verified",
            "dependency_closure_verified",
        )
    ):
        raise ValueError("Locked, independently verified candidate required")
    if review["review_status"] != "approved" or any(
        desired[field] != review[field] for field in _REVIEW_BINDING
    ):
        raise ValueError("Review does not approve the exact desired revision")
    if (
        any(
            review[field] != observation[field]
            for field in (
                "repository_binding_id",
                "environment_id",
                "configuration_digest",
                "candidate_digest",
                "review_policy_digest",
                "review_scope",
            )
        )
        or desired["commit_sha"] != observation["protected_head"]
    ):
        raise ValueError("Candidate differs from current repository or review policy")
    scope = review["review_scope"]
    if scope["kind"] == "deployment" and any(
        scope[field] != observation[field] for field in ("deployment_id", "environment_id")
    ):
        raise ValueError("Review belongs to another deployment")


def _timestamp(value):
    # FormatChecker's date-time dependency is optional. Enforce syntax and
    # offset bounds here, then let datetime reject impossible calendar dates.
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        raise ValueError("An explicit date-time with offset is required")
    return datetime.fromisoformat(value.upper())


def admit_import(desired, review, observation):
    """Return the desired revision for an absence or next-generation CAS.

    An existing desired revision is not an import replay. Updates must carry
    its exact generation and a trusted ancestry observation. Direct-Git review
    needs no application publication receipt.
    """
    _record("DesiredConfigurationRevision", desired)
    _record("ConfigurationReviewEvidence", review)
    _observation(observation, _IMPORT_OBSERVATIONS)
    _approved_candidate(desired, review, observation)
    current = observation["current_desired"]
    expected = observation["expected_prior_generation"]
    if current is None:
        if expected is not None or desired["generation"] != 1:
            raise ValueError("Initial import requires generation one and exact absence")
    elif (
        expected != current["generation"]
        or desired["generation"] != current["generation"] + 1
        or observation["ancestry_verified"] is not True
        or any(
            current[field] != desired[field]
            for field in ("repository_binding_id", "environment_id")
        )
    ):
        raise ValueError("Desired update requires exact prior generation and ancestry")
    return deepcopy(desired)


def admit_activation(activation, review, grant, evidence, observation):
    """Return an activation proposal or the original same-generation receipt.

    ``existing_activation`` is the integrating owner's successful receipt lookup
    for this generation, or authoritative absence. Exact replay checks current
    authorization and already-active repository/environment identity before
    fresh-candidate predicates.
    A proposal does not itself change active state or grant execution authority.
    """
    for name, value in (
        ("ConfigurationActivation", activation),
        ("ConfigurationReviewEvidence", review),
        ("ConfigurationVerificationGrant", grant),
        ("ConfigurationVerificationEvidence", evidence),
    ):
        _record(name, value)
    _observation(observation, _ACTIVATION_OBSERVATIONS)
    desired = activation["desired_revision"]
    if any(
        desired[field] != observation[field]
        for field in ("repository_binding_id", "environment_id")
    ):
        raise ValueError("Activation belongs to another repository or environment")
    active = observation["current_active_digest"]
    if active is not None and (
        not isinstance(active, str) or re.fullmatch(r"[a-f0-9]{64}", active) is None
    ):
        raise ValueError("Current active identity must be an exact digest or absence")
    existing = observation["existing_activation"]
    if existing is not None:
        if not isinstance(existing, dict) or set(existing) != {"activation", "receipt"}:
            raise ValueError("Incomplete successful activation record")
        _record("ConfigurationActivation", existing["activation"])
        if existing["activation"] != activation or active != activation["configuration_digest"]:
            raise ValueError("Successful generation conflicts with requested or active identity")
        if not isinstance(existing["receipt"], dict) or not existing["receipt"]:
            raise ValueError("Original activation receipt required")
        return {"decision": "replay", "receipt": deepcopy(existing["receipt"])}

    _approved_candidate(desired, review, observation)
    if (
        observation["current_desired"] != desired
        or activation["expected_active_digest"] != active
        or any(
            activation[field] != observation[field]
            for field in ("deployment_lock_id", "recovery_generation")
        )
    ):
        raise ValueError("Activation lost its desired, active, lock or recovery binding")
    if (
        any(
            grant[field] != activation[field]
            for field in (
                "verification_id",
                "release_manifest_digest",
                "configuration_digest",
                "deployment_lock_id",
                "recovery_generation",
            )
        )
        or grant["desired_generation"] != desired["generation"]
        or any(grant[field] != observation[field] for field in ("deployment_id", "environment_id"))
        or any(evidence[field] != grant[field] for field in _VERIFICATION_BINDING)
    ):
        raise ValueError("Verification grant and evidence must bind this exact candidate")
    if (
        evidence["status"] != "succeeded"
        or evidence["cleanup_status"] != "quiescent"
        or not set(evidence["tenant_ids"]) <= set(grant["allowed_tenant_ids"])
        or not set(evidence["target_scope_ids"]) <= set(grant["allowed_target_scope_ids"])
    ):
        raise ValueError("Independent success and quiescent, contained verification required")
    now = _timestamp(observation["now"])
    expires = _timestamp(grant["expires_at"])
    completed = _timestamp(evidence["completed_at"])
    if (
        now >= expires
        or completed > now
        or completed >= expires
        or completed > _timestamp(grant["budget"]["deadline"])
        or _timestamp(review["verified_at"]) > now
    ):
        raise ValueError("Verification timestamps do not qualify a fresh activation")
    return {
        "decision": "activate",
        "configuration_digest": activation["configuration_digest"],
        "desired_generation": desired["generation"],
    }
