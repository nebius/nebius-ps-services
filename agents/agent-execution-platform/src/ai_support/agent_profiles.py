"""Read-only project catalog boundary over the release-owned profile snapshot."""

from __future__ import annotations

import hashlib
import secrets

from fastapi import Request
from starlette.responses import JSONResponse

from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import canonical_json
from ai_support.domain import fail
from ai_support.pagination import Page


def install_routes(app, domain, registry, catalog: SpecialistContracts):
    profiles = catalog.profiles()
    for profile in profiles:
        # The release digest covers every field except itself. Custom is
        # the browser's blank starting point, never a release profile.
        content = {key: value for key, value in profile.items() if key != "digest"}
        if (
            type(profile["revision"]) is not int
            or profile["profile_id"] == "custom"
            or hashlib.sha256(canonical_json(content)).hexdigest() != profile["digest"]
        ):
            raise ValueError("Invalid release agent profile")
    catalog_digest = hashlib.sha256(canonical_json(list(profiles))).hexdigest()
    collection = "agent-profiles:" + domain.identity["release_id"] + ":" + catalog_digest
    rows = sorted(
        (hashlib.sha256(profile["profile_id"].encode()).digest(), profile) for profile in profiles
    )

    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-profiles",
        operation_id="list_agent_profiles",
    )
    def list_profiles(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            _db,
            session,
            visible,
        ):
            permissions = session["project_permissions"]
            if not permissions or "project.agents.read" not in permissions["permissions"]:
                fail(403)
            page = Page(
                request, domain.secret, session, visible, collection, application_project_id
            )
            result = page.response([row for row in rows if row[0] > page.after][: page.limit + 1])
            registry.validate("AgentProfilePage", result)
            return JSONResponse(result, headers={"X-Request-ID": secrets.token_hex(16)})
