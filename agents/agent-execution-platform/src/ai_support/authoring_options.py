"""Current-authorized choices from explicit immutable startup configuration."""

from __future__ import annotations

import hashlib
import json
import secrets
from copy import deepcopy

from fastapi import Request
from starlette.responses import JSONResponse

from ai_support.configuration import agent_configuration_profiles
from ai_support.contracts import canonical_json
from ai_support.domain import fail


def load_startup_options(
    deployment_profile, registry, *, public_origin, release_id
) -> bytes | None:
    """Retain only allowlisted choices and content identities as immutable bytes.

    The operator supplies this input. Its declared identity and computed hashes
    do not authenticate a signed or currently active configuration revision.
    """
    if deployment_profile is None:
        return None
    profile = deepcopy(deployment_profile)
    resources, budgets = agent_configuration_profiles(profile, registry=registry)
    if profile["spec"]["public_origin"] != public_origin:
        raise ValueError("Authoring configuration public origin differs")
    source = canonical_json(profile)
    return canonical_json(
        {
            "source": "startup_configuration",
            "release_id": release_id,
            "declared_configuration_digest": profile["spec"]["configuration_digest"],
            "deployment_profile_sha256": hashlib.sha256(source).hexdigest(),
            "resource_profiles": [
                {key: resources[identity][key] for key in ("profile_id", "requests", "limits")}
                for identity in sorted(resources)
                if resources[identity]["workload_class"] == "runtime"
            ],
            "budget_profiles": [budgets[identity] for identity in sorted(budgets)],
            "qualified_for_runtime": False,
        }
    )


def project_options(snapshot: bytes, registry, *, tenant_id, application_project_id):
    """Produce a detached, content-bound projection for an authorized scope."""
    result = json.loads(snapshot)
    result.update(tenant_id=tenant_id, application_project_id=application_project_id)
    result["projection_sha256"] = hashlib.sha256(canonical_json(result)).hexdigest()
    registry.validate("AgentAuthoringOptions", result)
    return result


def install_routes(app, domain, registry, snapshot: bytes | None):
    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-authoring-options",
        operation_id="get_agent_authoring_options",
    )
    def options(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            _db,
            session,
            _visible,
        ):
            permissions = session["project_permissions"]
            if not permissions or "project.agents.read" not in permissions["permissions"]:
                fail(403)
            if request.query_params:
                fail(400)
            if snapshot is None:
                fail(503)
            else:
                result = project_options(
                    snapshot,
                    registry,
                    tenant_id=tenant_id,
                    application_project_id=application_project_id,
                )
                return JSONResponse(result, headers={"X-Request-ID": secrets.token_hex(16)})
