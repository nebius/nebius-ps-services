"""Current project admission and immutable revision reads for unsigned review candidates."""

from __future__ import annotations

import copy

from starlette.requests import Request

from ai_support.configuration_native_resources import (
    MAX_BYTES,
    _compile_native_resource_reviews,
    _NativeProfileRevision,
    _scope,
    _select_native_revisions,
)
from ai_support.contracts import canonical_json
from ai_support.domain import Domain, fail

from .disablement import PERMISSIONS, current_authority
from .service import NativeProfiles


def _read_revision(connection, binding):
    """Read exact immutable bytes; the caller owns current authorization."""
    row = connection.execute(
        "SELECT tenant_id,application_project_id,environment_id,profile_id,revision,"
        "configuration_bytes,configuration_digest,connection_id,record "
        "FROM aep.native_profile_revisions WHERE tenant_id=%s AND application_project_id=%s "
        "AND environment_id=%s AND profile_id=%s AND revision=%s",
        tuple(
            binding[name]
            for name in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "resource_id",
                "revision",
            )
        ),
    ).fetchone()
    if row is None:
        return None
    raw = bytes(row[5])
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("native_review_bytes")
    return _NativeProfileRevision(*row[:5], raw, row[6], row[7], canonical_json(row[8]))


def compile_native_review_candidate(
    domain,
    request,
    *,
    tenant_id,
    application_project_id,
    environment_id,
    target_payload_bytes,
    raw_capability_selection,
):
    """Return only after current authority and context-exit checks succeed.

    This internal read-only owner adds no HTTP route or publication authority.
    The caller receives an unsigned candidate for the explicit project scope.
    """
    if type(domain) is not Domain or not isinstance(request, Request):
        raise ValueError("native_review_admission")
    scope = _scope(tenant_id, application_project_id, environment_id)
    if type(target_payload_bytes) is not bytes or not 0 < len(target_payload_bytes) <= MAX_BYTES:
        raise ValueError("native_review_bytes")
    schema = copy.deepcopy(domain.registry.schema)
    selected = _select_native_revisions(raw_capability_selection, scope=scope, schema=schema)
    with domain.session_context(
        request, application_project_id, tenant_id, content=True, activity=False
    ) as context:
        if not context.authority.project_permissions >= PERMISSIONS:
            fail(403)
        service = NativeProfiles(context.db, domain, context.view)
        current_authority(service, request)
        revisions, used = [], 0
        for binding in selected:
            revision = _read_revision(context.db, binding)
            current_authority(service, request)
            if revision is None:
                fail(404)
            used += len(revision.configuration_bytes)
            if used > MAX_BYTES:
                raise ValueError("native_review_bytes")
            revisions.append(revision)
        candidate = _compile_native_resource_reviews(
            raw_payload=target_payload_bytes,
            raw_selection=raw_capability_selection,
            scope=scope,
            revisions=tuple(revisions),
            schema=schema,
        )
        current_authority(service, request)
    return candidate
