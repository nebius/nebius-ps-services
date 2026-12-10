"""Protected project review history; no current enrollment or publication authority."""

from __future__ import annotations

import asyncio
import hashlib
import time
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb
from starlette.requests import Request

from ai_support.configuration_evidence_inputs import capture_originals
from ai_support.configuration_native_resources import (
    _revision_declaration,
    _scope,
    parse_native_resource_reviews,
)
from ai_support.configuration_review_evidence import read_configuration_review_evidence
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_evidence import (
    _assemble_originals,
    _cancelled,
    _join,
)
from ai_support.deployment_control.configuration_evidence_migration import (
    BLOB_LIMITS,
    INPUT_LIMITS,
    RETAINED_LIMIT,
)
from ai_support.deployment_control.inputs import identity
from ai_support.deployment_control.registry import _binding, _bounds, _clock, _deadline, _owner
from ai_support.domain import COOKIE, CurrentAuthorityError, Domain, fail
from ai_support.security import digest

from .disablement import PERMISSIONS
from .review_compilation import _read_revision

_IDENTITIES = (
    "tenant_id",
    "application_project_id",
    "deployment_id",
    "environment_id",
    "review_evidence_id",
    "evidence_artifact_id",
    "operation_id",
    "principal_id",
)
_COLUMNS = (
    *_IDENTITIES,
    "request_sha256",
    "metadata",
    "metadata_bytes",
    "metadata_sha256",
    *BLOB_LIMITS,
)
_SELECT = sql.SQL("SELECT {} FROM aep.project_configuration_evidence ").format(
    sql.SQL(",").join(map(sql.Identifier, _COLUMNS))
)


class ProjectConfigurationEvidenceError(ValueError):
    """Fixed diagnostic without original content, credentials or database details."""


def _require(value):
    if not value:
        raise ProjectConfigurationEvidenceError("Project configuration evidence rejected")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class _Admission:
    domain: Domain
    tenant: str
    project: str
    principal: str
    session_hash: str

    def __reduce__(self):
        raise TypeError("Project evidence admission is not serializable")

    @classmethod
    def capture(cls, domain, request, tenant, project, *, _bounded=False):
        _require(type(domain) is Domain and isinstance(request, Request))
        with domain.session_context(
            request, project, tenant, content=True, activity=False, _bounded=_bounded
        ) as context:
            if not context.authority.project_permissions >= PERMISSIONS:
                fail(403)
            result = cls(
                domain,
                tenant,
                project,
                context.authority.current_session.principal_id,
                digest(request.cookies.get(COOKIE, "")),
            )
        return result

    def check(self, connection):
        try:
            authority = self.domain.current_project_authority(
                connection, self.tenant, self.session_hash, self.project, content=True
            )
        except CurrentAuthorityError as error:
            fail(error.status)
        if not authority.project_permissions >= PERMISSIONS:
            fail(403)
        if authority.current_session.principal_id != self.principal:
            fail(404)
        return authority


@contextmanager
def _transaction(connection, binding, admission, cancel_event):
    _cancelled(cancel_event)
    _require(connection.info.transaction_status == TransactionStatus.IDLE)
    _require(binding == admission.domain.pool.binding)
    with connection.transaction():
        started = time.monotonic()
        _bounds(connection)
        _owner(connection, binding)
        with tenant_transaction(
            connection,
            tenant_id=admission.tenant,
            application_project_id=admission.project,
            principal_id="session-resolution",
        ):
            admission.check(connection)
            yield started
        # The committing connection resolves authority again after every wait,
        # including release of the inner savepoint, before the outer COMMIT.
        admission.check(connection)
        _deadline(started)
        _cancelled(cancel_event)


def _snapshot(
    admission,
    operation_id,
    review_evidence_id,
    evidence_artifact_id,
    environment_id,
    assembly_inputs,
    review_inputs,
):
    assembly, review, blobs, public = capture_originals(assembly_inputs, review_inputs)
    scope = {
        "tenant_id": admission.tenant,
        "application_project_id": admission.project,
        "deployment_id": identity(assembly["expected_deployment_id"]),
        "environment_id": environment_id,
        "review_evidence_id": identity(review_evidence_id),
        "evidence_artifact_id": identity(evidence_artifact_id),
        "operation_id": identity(operation_id),
        "principal_id": identity(admission.principal),
    }
    _require(assembly["expected_environment_id"] == environment_id)
    _require(
        strict_json(blobs["raw_expected_review_scope"])
        == {
            "kind": "project",
            "tenant_id": admission.tenant,
            "application_project_id": admission.project,
        }
    )
    semantic = {
        "action": "retain_project_configuration_evidence",
        "version": 1,
        **scope,
        "repository_binding_id": assembly["expected_repository_binding_id"],
        "configuration_signer_identity": assembly["configuration_signer_identity"],
        "public_trust": public,
        "original_inputs": {
            name: {"sha256": _sha(raw), "size": len(raw)} for name, raw in blobs.items()
        },
        "review_request_id": review["review_request_id"],
        "application_directory": review["application_directory"],
        "prior_desired_commit_sha": review["prior_desired_commit_sha"],
    }
    raw = canonical_json(semantic)
    _require(len(raw) + sum(map(len, blobs.values())) <= RETAINED_LIMIT)
    return assembly, review, blobs, semantic, _sha(raw)


def _declarations(raw_payload, scope):
    return tuple(
        strict_json(row.declaration_bytes)
        for row in parse_native_resource_reviews(raw_payload=raw_payload)
        if (row.tenant_id, row.application_project_id, row.environment_id)
        == tuple(scope[name] for name in ("tenant_id", "application_project_id", "environment_id"))
    )


def _native_membership(connection, admission, raw_payload, scope):
    """Bind every supported kind to exact retained revisions, never current heads."""
    declarations = _declarations(raw_payload, scope)
    for declaration in declarations:
        binding = declaration["binding"]
        revision = _read_revision(connection, binding)
        admission.check(connection)
        if revision is None:
            fail(404)
        observed = _revision_declaration(binding, revision, admission.domain.registry.schema)
        _require(observed == declaration)
        admission.check(connection)
    return declarations


@dataclass(frozen=True, slots=True, repr=False)
class RetainedProjectConfigurationEvidence:
    """Detached historical bytes; no current permission or applicability."""

    metadata_bytes: bytes
    original_bytes: tuple[tuple[str, bytes], ...]

    @property
    def receipt(self):
        return strict_json(self.metadata_bytes, max_bytes=RETAINED_LIMIT)["receipt"]

    @property
    def review_evidence(self):
        return strict_json(self.metadata_bytes, max_bytes=RETAINED_LIMIT)["review_evidence"]

    @property
    def native_declarations(self):
        return strict_json(self.metadata_bytes, max_bytes=RETAINED_LIMIT)["native_declarations"]


def _retained(row):
    data = dict(zip(_COLUMNS, row, strict=True))
    raw = bytes(data["metadata_bytes"])
    _require(0 < len(raw) <= RETAINED_LIMIT)
    metadata = strict_json(raw, max_bytes=RETAINED_LIMIT)
    _require(canonical_json(metadata) == raw and metadata == data["metadata"])
    _require(_sha(raw) == data["metadata_sha256"])
    _require(
        set(metadata)
        == {
            *_IDENTITIES,
            "version",
            "request_sha256",
            "semantic_request",
            "byte_sha256",
            "verification",
            "review_evidence",
            "receipt",
            "native_declarations",
        }
    )
    _require(type(metadata["version"]) is int and metadata["version"] == 1)
    for name in (*_IDENTITIES, "request_sha256"):
        _require(metadata[name] == data[name])
    semantic = metadata["semantic_request"]
    _require(_sha(canonical_json(semantic)) == data["request_sha256"])
    _require(semantic["action"] == "retain_project_configuration_evidence")
    for name in _IDENTITIES:
        _require(semantic[name] == data[name])
    blobs = {name: bytes(data[name]) for name in BLOB_LIMITS}
    _require(set(metadata["byte_sha256"]) == set(blobs))
    for name, value in blobs.items():
        _require(0 < len(value) <= BLOB_LIMITS[name])
        _require(_sha(value) == metadata["byte_sha256"][name])
    _require(len(raw) + sum(map(len, blobs.values())) <= RETAINED_LIMIT)
    for name in INPUT_LIMITS:
        _require(
            semantic["original_inputs"][name]
            == {
                "sha256": _sha(blobs[name]),
                "size": len(blobs[name]),
            }
        )
    evidence, receipt = metadata["review_evidence"], metadata["receipt"]
    expected_scope = {
        "kind": "project",
        **{name: data[name] for name in ("tenant_id", "application_project_id")},
    }
    _require(
        evidence["review_scope"]
        == strict_json(blobs["raw_expected_review_scope"])
        == expected_scope
    )
    for name in ("review_evidence_id", "evidence_artifact_id", "environment_id"):
        _require(evidence[name] == data[name])
    _require(evidence["repository_binding_id"] == semantic["repository_binding_id"])
    for name in (*_IDENTITIES, "request_sha256"):
        _require(receipt[name] == data[name])
    _require(receipt["review_evidence"] == evidence)
    _require(metadata["native_declarations"] == list(_declarations(blobs["raw_payload"], data)))
    return RetainedProjectConfigurationEvidence(raw, tuple(blobs.items()))


def _prior(connection, scope, request_sha256):
    row = connection.execute(
        _SELECT + sql.SQL("WHERE operation_id=%s"), (scope["operation_id"],)
    ).fetchone()
    if row is not None:
        retained = _retained(row)
        metadata = strict_json(retained.metadata_bytes, max_bytes=RETAINED_LIMIT)
        _require(all(metadata[name] == scope[name] for name in _IDENTITIES))
        _require(metadata["request_sha256"] == request_sha256)
        return retained
    conflict = connection.execute(
        "SELECT 1 FROM aep.project_configuration_evidence WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s "
        "AND (review_evidence_id=%s OR evidence_artifact_id=%s)",
        tuple(
            scope[name]
            for name in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "review_evidence_id",
                "evidence_artifact_id",
            )
        ),
    ).fetchone()
    _require(conflict is None)
    return None


async def retain_project_configuration_evidence(
    connection,
    binding,
    domain,
    request,
    *,
    tenant_id,
    application_project_id,
    environment_id,
    operation_id,
    review_evidence_id,
    evidence_artifact_id,
    assembly_inputs,
    review_inputs,
    cancel_event,
):
    """Protected internal owner; callers supply raw originals, never verified objects."""
    try:
        _cancelled(cancel_event)
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        tenant_id, application_project_id, environment_id = _scope(
            tenant_id, application_project_id, environment_id
        )
        binding = _binding(binding)
        admission = _Admission.capture(domain, request, tenant_id, application_project_id)
        assembly_args, review_args, blobs, semantic, request_sha256 = _snapshot(
            admission,
            operation_id,
            review_evidence_id,
            evidence_artifact_id,
            environment_id,
            assembly_inputs,
            review_inputs,
        )
        scope = {name: semantic[name] for name in _IDENTITIES}
        with _transaction(connection, binding, admission, cancel_event):
            prior = _prior(connection, scope, request_sha256)
        if prior is not None:
            return prior.receipt
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        assembly = await _assemble_originals(assembly_args, cancel_event=cancel_event)
        with _transaction(connection, binding, admission, cancel_event):
            pass
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        observed = await read_configuration_review_evidence(**review_args)
        _cancelled(cancel_event)
        retained, evidence, verification = _join(assembly, observed, semantic, blobs)
        with _transaction(connection, binding, admission, cancel_event) as started:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ("aep.project.configuration.evidence.operation:" + operation_id,),
            )
            key = canonical_json(
                [
                    "aep.project.configuration.evidence",
                    tenant_id,
                    application_project_id,
                    environment_id,
                ]
            ).decode()
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))
            admission.check(connection)
            _deadline(started)
            _cancelled(cancel_event)
            prior = _prior(connection, scope, request_sha256)
            if prior is not None:
                receipt = prior.receipt
            else:
                declarations = _native_membership(
                    connection, admission, blobs["raw_payload"], scope
                )
                receipt = {
                    **scope,
                    "request_sha256": request_sha256,
                    "migration_role": binding["migration_role"],
                    "recorded_at": _clock(connection).isoformat(),
                    "review_evidence": evidence,
                }
                metadata = {
                    **scope,
                    "version": 1,
                    "request_sha256": request_sha256,
                    "semantic_request": semantic,
                    "byte_sha256": {name: _sha(value) for name, value in retained.items()},
                    "verification": verification,
                    "review_evidence": evidence,
                    "receipt": receipt,
                    "native_declarations": list(declarations),
                }
                raw = canonical_json(metadata)
                _require(len(raw) + sum(map(len, retained.values())) <= RETAINED_LIMIT)
                values = [
                    *(scope[name] for name in _IDENTITIES),
                    request_sha256,
                    Jsonb(metadata),
                    raw,
                    _sha(raw),
                    *(retained[name] for name in BLOB_LIMITS),
                ]
                _cancelled(cancel_event)
                connection.execute(
                    sql.SQL(
                        "INSERT INTO aep.project_configuration_evidence ({}) VALUES ({})"
                    ).format(
                        sql.SQL(",").join(map(sql.Identifier, _COLUMNS)),
                        sql.SQL(",").join(sql.Placeholder() for _ in _COLUMNS),
                    ),
                    values,
                )
        _cancelled(cancel_event)
        return receipt
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    except (
        psycopg.Error,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        UnicodeError,
    ):
        raise ProjectConfigurationEvidenceError("Project configuration evidence rejected") from None


def _read_project_evidence(
    connection,
    *,
    tenant_id,
    application_project_id,
    deployment_id,
    environment_id,
    evidence_artifact_id,
):
    """Read exact immutable history inside the caller's authorized transaction."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    tenant_id, application_project_id, environment_id = _scope(
        tenant_id, application_project_id, environment_id
    )
    parameters = (
        tenant_id,
        application_project_id,
        identity(deployment_id),
        environment_id,
        identity(evidence_artifact_id),
    )
    row = connection.execute(
        _SELECT
        + sql.SQL(
            "WHERE tenant_id=%s AND application_project_id=%s AND deployment_id=%s "
            "AND environment_id=%s AND evidence_artifact_id=%s"
        ),
        parameters,
    ).fetchone()
    return None if row is None else _retained(row)


def read_project_configuration_evidence(
    connection,
    binding,
    domain,
    request,
    *,
    tenant_id,
    application_project_id,
    deployment_id,
    environment_id,
    evidence_artifact_id,
    cancel_event,
):
    """Resolve exact protected project history under current project authority."""
    try:
        tenant_id, application_project_id, environment_id = _scope(
            tenant_id, application_project_id, environment_id
        )
        deployment_id = identity(deployment_id)
        evidence_artifact_id = identity(evidence_artifact_id)
        admission = _Admission.capture(domain, request, tenant_id, application_project_id)
        with _transaction(connection, _binding(binding), admission, cancel_event):
            result = _read_project_evidence(
                connection,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                deployment_id=deployment_id,
                environment_id=environment_id,
                evidence_artifact_id=evidence_artifact_id,
            )
            _require(result is not None)
        return result
    except (
        psycopg.Error,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        UnicodeError,
    ):
        raise ProjectConfigurationEvidenceError("Project configuration evidence rejected") from None
