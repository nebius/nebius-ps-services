"""Fixed immutable model-revision/receipt joins; no caller digest is authority."""

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import closed, digest, require
from ai_support.domain_budgets.model_draft_source_records import (
    SCOPE_FIELDS,
    check_identity,
    check_terminal_admission,
    location,
)
from ai_support.model_configurations.policy import (
    LIMITS,
    candidate_digest,
    exact_integer,
    unavailable_views,
)

from .c10_source_guard import _assert_current

# A successful authored response is below one MiB. This covers its immutable
# settings plus the fixed pins/row envelope without an unbounded client fetch.
MAX_ORIGINAL_BYTES = 2 * 1024 * 1024
REVISION_FIELDS = (
    "tenant_id",
    "application_project_id",
    "configuration_id",
    "revision",
    "settings",
    "candidate_digest",
    "source_pins",
    "requires_credentials_manage",
    "connection_id",
    "connection_revision",
)


def _revision(identity, row, revision):
    require(row is not None, "model_draft_originals")
    closed(row, REVISION_FIELDS)
    require(len(canonical_json(row)) <= MAX_ORIGINAL_BYTES, "model_draft_originals")
    require(
        all(
            row[k] == identity[k]
            for k in ("tenant_id", "application_project_id", "configuration_id")
        )
        and type(row["revision"]) is int
        and row["revision"] == revision
        and type(row["requires_credentials_manage"]) is bool,
        "model_draft_originals",
    )
    registry = ContractRegistry()
    registry.validate("ProjectModelSettings", row["settings"])
    registry.validate("ProjectModelDraftSourcePins", row["source_pins"])
    require(
        all(
            exact_integer(row["settings"][name], 0 if name == "max_cost_microunits" else 1)
            for name in LIMITS
        )
        and row["settings"]["connection_grant_id"] is None
        and row["connection_id"] == row["settings"]["connection_id"]
        and type(row["connection_revision"]) is int
        and type(row["source_pins"]["connection_revision"]) is int
        and row["connection_revision"] == row["source_pins"]["connection_revision"],
        "model_draft_originals",
    )
    require(
        row["candidate_digest"]
        == candidate_digest(
            tenant=identity["tenant_id"],
            project=identity["application_project_id"],
            environment=identity["environment_id"],
            settings=row["settings"],
            pins=row["source_pins"],
        ),
        "model_draft_originals",
    )
    return digest(canonical_json(row))


def _check_originals(identity, row, predecessor, receipt):
    """Validate actual original data; this pure check does not authorize effects."""
    check_identity(identity)
    require(
        _revision(identity, row, identity["configuration_revision"]) == identity["revision_sha256"]
        and row["candidate_digest"] == identity["candidate_digest"],
        "model_draft_originals",
    )
    if identity["action"] == "create":
        require(
            predecessor is None and row["requires_credentials_manage"] is False,
            "model_draft_originals",
        )
        body = dict(environment_id=identity["environment_id"], settings=row["settings"])
    else:
        require(
            _revision(identity, predecessor, identity["expected_revision"])
            == identity["predecessor_sha256"],
            "model_draft_originals",
        )
        require(
            row["requires_credentials_manage"]
            == (
                row["source_pins"]["effective_binding_sha256"]
                != predecessor["source_pins"]["effective_binding_sha256"]
            ),
            "model_draft_originals",
        )
        body = dict(expected_revision=identity["expected_revision"], settings=row["settings"])
    scope = identity["idempotency_scope"]
    request_sha = digest(
        canonical_json(dict(operation=scope["operation"], target=scope["target"], body=body))
    )
    require(
        request_sha == identity["request_sha256"]
        and type(receipt) is tuple
        and len(receipt) == 4
        and receipt[0] == request_sha
        and type(receipt[1]) is int
        and receipt[1] == 200
        and receipt[3] == location(identity),
        "model_draft_receipt_originals",
    )
    response = receipt[2]
    require(len(canonical_json(response)) <= MAX_ORIGINAL_BYTES, "model_draft_receipt_originals")
    ContractRegistry().validate("ProjectModelConfiguration", response)
    require(
        exact_integer(response["revision"], 1)
        and all(
            response[name] is None or exact_integer(response[name], 1)
            for name in ("active_revision", "credential_generation")
        )
        and (
            response["active_revision"] is None
            or response["active_revision"] <= response["revision"]
        ),
        "model_draft_receipt_originals",
    )
    require(
        all(
            exact_integer(response["settings"][name], 0 if name == "max_cost_microunits" else 1)
            for name in LIMITS
        ),
        "model_draft_receipt_originals",
    )
    require(
        response
        == dict(
            configuration_id=identity["configuration_id"],
            tenant_id=identity["tenant_id"],
            application_project_id=identity["application_project_id"],
            environment_id=identity["environment_id"],
            revision=identity["configuration_revision"],
            candidate_digest=row["candidate_digest"],
            settings=row["settings"],
            active_revision=response["active_revision"],
            credential_generation=response["credential_generation"],
            state="draft",
            blocking_codes=["configuration_not_checked"],
            **unavailable_views(),
        ),
        "model_draft_receipt_originals",
    )
    if identity["action"] == "create":
        require(
            response["active_revision"] is response["credential_generation"] is None,
            "model_draft_receipt_originals",
        )
    return response


def _read_originals(connection, identity):
    """Read fixed immutable rows in the caller's existing transaction, fail closed."""
    check_identity(identity)
    key = tuple(identity[k] for k in ("tenant_id", "application_project_id", "configuration_id"))

    def read(revision):
        result = connection.execute(
            "SELECT CASE WHEN octet_length(convert_to(to_jsonb(r)::text,'UTF8'))<=%s "
            "THEN to_jsonb(r) ELSE NULL END FROM aep.project_model_revisions r "
            "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=%s",
            (MAX_ORIGINAL_BYTES, *key, revision),
        ).fetchone()
        require(result is not None and result[0] is not None, "model_draft_originals")
        return result[0]

    row = read(identity["configuration_revision"])
    predecessor = read(identity["expected_revision"]) if identity["action"] == "revise" else None
    receipt = connection.execute(
        "SELECT request_digest,status,CASE WHEN octet_length(convert_to(response::text,'UTF8'))<=%s "
        "THEN response ELSE NULL END,location FROM aep.idempotency_requests "
        "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
        (MAX_ORIGINAL_BYTES, *(identity["idempotency_scope"][k] for k in SCOPE_FIELDS)),
    ).fetchone()
    require(receipt is not None and receipt[2] is not None, "model_draft_receipt_originals")
    return _check_originals(identity, row, predecessor, receipt)


def _model_draft_originals(owner, lease, request, changes):
    """Join the actual revision and receipt under the existing original-owned lease."""
    _assert_current(owner, lease)
    check_terminal_admission(request)
    identity = request["identity"]
    original = strict_json(owner._lineage.payload_raw)["origin"]["identity"]
    require(
        all(identity[k] == original[k] for k in ("deployment_id", "environment_id")),
        "model_draft_source_scope",
    )
    require(
        len(changes) == 2
        and [row.relation for row in changes]
        == ["idempotency_requests", "project_model_configurations"]
        and changes[0].before is None
        and (changes[1].before is None) == (identity["action"] == "create"),
        "c10_source_foreign_row",
    )
    expected = (
        tuple(identity["idempotency_scope"][k] for k in SCOPE_FIELDS),
        tuple(identity[k] for k in ("tenant_id", "application_project_id", "configuration_id")),
    )
    require(
        all(
            tuple(cell["value"] for cell in strict_json(row.key)) == key
            for row, key in zip(changes, expected, strict=True)
        ),
        "c10_source_foreign_row",
    )
    response = _read_originals(owner._opened_connection, identity)
    head = owner._opened_connection.execute(
        "SELECT environment_id,revision,active_revision,credential_generation,state,blocking_codes "
        "FROM aep.project_model_configurations WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
        expected[1],
    ).fetchone()
    require(
        head
        == tuple(
            response[k]
            for k in (
                "environment_id",
                "revision",
                "active_revision",
                "credential_generation",
                "state",
                "blocking_codes",
            )
        ),
        "model_draft_head_originals",
    )
    _assert_current(owner, lease)
