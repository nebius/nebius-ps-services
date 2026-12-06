"""Explicit immutable startup approval for draft intent, never runtime readiness."""

import hashlib
import json

from ai_support.configuration import unique
from ai_support.contracts import canonical_json
from ai_support.domain import fail

MAX_INTEGER = 2**53 - 1
SCOPE = (
    "tenant_id",
    "application_project_id",
    "environment_id",
    "provider_profile_id",
    "model_profile_id",
    "purpose",
)
LIMITS = ("max_output_tokens", "max_cost_microunits", "deadline_seconds")


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def exact_integer(value, minimum=0):
    return type(value) is int and minimum <= value <= MAX_INTEGER


def load_approvals(value, deployment_profile, registry) -> bytes | None:
    """Validate both inputs and retain only nonsecret draft-admission facts."""
    if value is None:
        return None
    registry.validate("ModelConfigurationDraftApprovals", value)
    registry.validate("DeploymentProfile", deployment_profile)
    profile_digest = digest(deployment_profile)
    if value["deployment_profile_sha256"] != profile_digest:
        raise ValueError("Model approval deployment identity differs")
    models = unique(deployment_profile["spec"]["model_profiles"], "profile_id")
    bindings = unique(deployment_profile["spec"]["services"], "binding_id")
    admitted = []
    for approval in value["approvals"]:
        if any("\x00" in part for part in approval.values()):
            raise ValueError("Invalid model approval identity")
        model = models.get(approval["model_profile_id"])
        binding = bindings.get(model["binding_id"]) if model else None
        if (
            model is None
            or binding is None
            or binding["kind"] != "model"
            or model["protocol"] not in ("responses", "messages")
            or not model["role_ids"]
        ):
            raise ValueError("Model approval has no eligible declared profile and binding")
        for field in (*LIMITS, "max_context_tokens", "max_concurrency"):
            if not exact_integer(model[field], 0 if field == "max_cost_microunits" else 1):
                raise ValueError("Model declarations require exact bounded integers")
        admitted.append(
            {
                "approval": approval,
                "provider_revision": model["provider_revision"],
                "limits": {field: model[field] for field in LIMITS},
                "service_binding_sha256": digest(binding),
            }
        )
    return canonical_json(
        {
            "approval_policy_sha256": digest(value),
            "deployment_profile_sha256": profile_digest,
            "admitted": admitted,
        }
    )


def resolve_settings(snapshot, settings, *, tenant, project, environment):
    """Admit exact authored intent against startup declarations, not capabilities."""
    if snapshot is None:
        fail(503)
    policy = json.loads(snapshot)
    approval = {
        "tenant_id": tenant,
        "application_project_id": project,
        "environment_id": environment,
        **{field: settings[field] for field in SCOPE[3:]},
    }
    matched = next((row for row in policy["admitted"] if row["approval"] == approval), None)
    if matched is None:
        fail(403)
    else:
        if settings["provider_revision"] != matched["provider_revision"]:
            fail(422)
        for field in LIMITS:
            if (
                not exact_integer(settings[field], 0 if field == "max_cost_microunits" else 1)
                or settings[field] > matched["limits"][field]
            ):
                fail(422)
        if settings["connection_grant_id"] is not None:
            fail(422)
        return policy, matched["service_binding_sha256"]


def source_pins(policy, *, tenant, project, environment, settings, connection, binding_digest):
    revision, connection_settings, credential = connection
    return {
        "approval_policy_sha256": policy["approval_policy_sha256"],
        "deployment_profile_sha256": policy["deployment_profile_sha256"],
        "connection_revision": revision,
        "effective_binding_sha256": digest(
            {
                "tenant_id": tenant,
                "application_project_id": project,
                "environment_id": environment,
                "connection_id": settings["connection_id"],
                "credential_connection_id": credential,
                "provider_profile_id": settings["provider_profile_id"],
                "provider_metadata": connection_settings["provider_metadata"],
                "service_binding_sha256": binding_digest,
            }
        ),
    }


def candidate_digest(*, tenant, project, environment, settings, pins):
    return digest(
        {
            "tenant_id": tenant,
            "application_project_id": project,
            "environment_id": environment,
            "settings": settings,
            "source_pins": pins,
        }
    )


def unavailable_views():
    """New detached views; configured ceilings do not become observed support."""
    return {
        "supported_settings": {
            "state": "unavailable",
            "qualification_record_id": None,
            "reasoning_effort_values": [],
            "recommended_reasoning_effort": None,
            "temperature_range": None,
            "max_output_tokens": None,
            "settings_digest": None,
        },
        "cache_options": {
            "state": "unavailable",
            "capability_digest": None,
            "policy_digest": None,
            "default_option_id": None,
            "options": [],
            "blocking_code": "cache_qualification_required",
        },
    }
