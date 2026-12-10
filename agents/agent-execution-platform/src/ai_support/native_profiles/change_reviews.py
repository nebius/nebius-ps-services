"""Original-owned historical content correspondence, never draft approval."""

from __future__ import annotations

import asyncio

from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import integer, require
from ai_support.deployment_control.inputs import identity
from ai_support.domain import fail

from .change_drafts import _change_id, _inputs
from .change_review_binding import _compare_configuration_change_review
from .change_storage import _hydrate_revision, _read_metadata
from .review_evidence import _Admission, _read_project_evidence


async def _observe(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    change_id,
    revision,
    evidence_artifact_id,
):
    original, _, scope, _, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    change_id = _change_id(change_id)
    revision = integer(revision)
    evidence_artifact_id = identity(evidence_artifact_id)

    def capture():
        owner._local()
        admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:

            def check():
                admission.check(connection)
                owner._local()

            with tenant_transaction(
                connection,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                principal_id="session-resolution",
            ):
                check()
                metadata = _read_metadata(
                    connection, scope=scope, change_id=change_id, revision=revision
                )
                check()
                if metadata is None:
                    fail(404)
                draft = _hydrate_revision(
                    connection,
                    scope=scope,
                    change_id=change_id,
                    revision=revision,
                    expected_metadata_sha256=metadata.metadata_sha256,
                    schema=schema,
                )
                check()
                retained = _read_project_evidence(
                    connection, **scope, evidence_artifact_id=evidence_artifact_id
                )
                check()
                if retained is None:
                    fail(404)
                result = _compare_configuration_change_review(draft, retained, schema=schema)
                check()
            check()
        owner._local()
        # Sample current session authority once more after the original COMMIT.
        # This bounded, activity-free admission owns its properly scoped transaction.
        final_admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        require(final_admission == admission)
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result
