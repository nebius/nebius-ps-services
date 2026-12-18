"""Fixed historical publication joins under the genuine current-source lease.

No current head, current qualification expiry or caller-supplied plan selects
historical liabilities. This reader grants no execution or publisher authority.
"""

from dataclasses import replace
from urllib.parse import unquote

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import digest, require
from ai_support.domain_budgets.publication_source_records import check_identity, plan_binding
from ai_support.domain_budgets.source_tail_records import SCOPE_FIELDS
from ai_support.model_configurations.qualification_reader import (
    _mapping,
    _read_retained_qualification,
)

from .c10_source_delta import _key_values, _operation_original, _source_witnesses
from .c10_source_guard import _assert_current
from .configuration_publication import _read_imported_configuration
from .publication_profile_records import PublicationPlan, PublicationProfile


def _retained_imports(connection, plan):
    value = plan.record
    original, whole = value["original"], value["whole_publication"]
    scope = {name: original[name] for name in ("deployment_id", "environment_id")}
    imported = _read_imported_configuration(
        connection, **scope, generation=original["desired_generation"]
    )
    require(
        digest(imported.canonical_bytes) == original["import_sha256"], "publication_import_changed"
    )
    active = None
    if whole["expected_active_generation"] is not None:
        active = _read_imported_configuration(
            connection, **scope, generation=whole["expected_active_generation"]
        )
        row = connection.execute(
            "SELECT publication_id FROM aep.configuration_publication_activations "
            "WHERE deployment_id=%s AND environment_id=%s AND generation=%s",
            (*scope.values(), whole["expected_active_generation"]),
        ).fetchone()
        require(
            row == (whole["expected_active_publication_id"],)
            and active.record["desired_revision"]["configuration_digest"]
            == whole["expected_active_digest"],
            "publication_predecessor_changed",
        )
        active = replace(active, active_publication_id=row[0])
    return imported, active


def _historical_mappings(connection, imported, active):
    from .publication_profile_plan import _key

    old = {_key(entry): entry for entry in active.project_model_publications} if active else {}
    rows = []
    for entry in sorted(imported.project_model_publications, key=_key):
        previous = old.get(_key(entry))
        retained = _read_retained_qualification(
            connection,
            deployment_id=imported.record["deployment_id"],
            environment_id=imported.record["environment_id"],
            qualification_id=entry["qualification_record_id"],
            tenant_id=entry["tenant_id"],
            application_project_id=entry["application_project_id"],
            configuration_id=entry["configuration_id"],
            revision=entry["configuration_revision"],
            candidate_digest=entry["candidate_digest"],
        )
        require(
            retained.digest == entry["qualification_digest"]
            and all(entry[key] == value for key, value in _mapping(retained.record).items()),
            "publication_qualification_changed",
        )
        same = previous is not None and canonical_json(previous) == canonical_json(entry)
        rows.append(
            dict(
                declaration=entry,
                expected_active_revision=previous["configuration_revision"] if previous else None,
                expected_active_publication_id=active.active_publication_id if active else None,
                qualification_valid_until=None if same else retained.record["valid_until"],
                mapping_kind="active_carryover" if same else "new_or_changed",
            )
        )
    return tuple(rows)


def _reconstruct(connection, plan, template_raw, reference):
    from .publication_profile_plan import _derive, _scopes, _template

    imported, active = _retained_imports(connection, plan)
    value = plan.record
    profile = PublicationProfile(value["template"]["artifact_id"], value["template"]["sha256"])
    require(_template(imported, profile) == template_raw, "publication_template_changed")
    _scopes(imported, active, reference)
    mappings = _historical_mappings(connection, imported, active)
    expected = _derive(
        imported, active, reference, profile, template_raw, value["gateway"], mappings
    )
    require(expected.canonical_bytes == plan.canonical_bytes, "publication_original_changed")
    return imported, active


def _retained_plan(connection, scope):
    row = connection.execute(
        "SELECT record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation "
        "FROM aep.configuration_verification_plans WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
        scope,
    ).fetchone()
    require(row is not None, "publication_plan_missing")
    plan, template_raw = PublicationPlan(bytes(row[0])), bytes(row[2])
    value = plan.record
    require(
        (
            plan.digest,
            digest(template_raw),
            value["context_sha256"],
            value["original"]["import_sha256"],
            value["original"]["desired_generation"],
        )
        == (row[1], row[3], row[4], row[5], row[6]),
        "publication_original_changed",
    )
    require(
        scope
        == (
            value["original"]["deployment_id"],
            value["original"]["environment_id"],
            value["operation_id"],
        ),
        "publication_original_changed",
    )
    return plan, template_raw


def _publication_originals(owner, lease, request):
    _assert_current(owner, lease)
    identity = request["identity"]
    check_identity(identity)
    row, _context = _operation_original(owner, lease, identity)
    require(
        row["send_claimed_at"] is None
        and row["state"] == request["operation_state"]
        and row["record"]["blocking_codes"] == request["blocking_codes"],
        "publication_operation_changed",
    )
    connection = owner._opened_connection
    scope = identity["idempotency_scope"]
    target = (
        f"/v1/tenants/{identity['tenant_id']}/projects/{identity['application_project_id']}"
        f"/model-configurations/{identity['configuration_id']}/activate"
    )
    require(unquote(scope["target"]) == target, "publication_receipt_changed")
    receipt = connection.execute(
        "SELECT request_digest,status,response,location FROM aep.idempotency_requests "
        "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
        tuple(scope[name] for name in SCOPE_FIELDS),
    ).fetchone()
    accepted = row["record"] | dict(state="accepted", blocking_codes=[])
    require(
        receipt is not None
        and receipt[0]
        == digest(
            canonical_json(
                dict(operation=scope["operation"], target=scope["target"], body=identity["command"])
            )
        )
        and type(receipt[1]) is int
        and receipt[1] == 202
        and receipt[2] == accepted
        and unquote(receipt[3])
        == target.rsplit("/", 1)[0].rsplit("/", 1)[0] + "/operations/" + identity["operation_id"],
        "publication_receipt_changed",
    )
    key = tuple(identity[name] for name in ("deployment_id", "environment_id", "operation_id"))
    if request["transition"] == "admit":
        from .publication_profile_plan import _pending_plan

        plan, template_raw = _pending_plan(owner, lease)
        require(
            connection.execute(
                "SELECT 1 FROM aep.configuration_verification_plans WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
                key,
            ).fetchone()
            is None,
            "publication_plan_order",
        )
    else:
        plan, template_raw = _retained_plan(connection, key)
    require(plan_binding(plan) == identity["publication_binding"], "publication_binding_changed")
    reference = (
        row["principal_id"],
        row["session_hash"],
        bytes(row["context_bytes"]),
        canonical_json(accepted),
    )
    _reconstruct(connection, plan, template_raw, reference)
    if request["transition"] == "plan":
        require(
            request["plan"]
            == dict(
                record_sha256=plan.digest,
                template_sha256=digest(template_raw),
                context_sha256=identity["context_sha256"],
                import_sha256=plan.record["original"]["import_sha256"],
                generation=plan.record["original"]["desired_generation"],
            ),
            "publication_plan_changed",
        )
    _assert_current(owner, lease)
    return plan


def _publication_source_originals(owner, lease, request, changes):
    _publication_originals(owner, lease, request)
    identity = request["identity"]
    scope = identity["idempotency_scope"]
    key = tuple(identity[name] for name in ("deployment_id", "environment_id", "operation_id"))
    expected = {
        "project_model_operations": (
            identity["tenant_id"],
            identity["application_project_id"],
            identity["operation_id"],
        ),
        "idempotency_requests": tuple(scope[name] for name in SCOPE_FIELDS),
        "configuration_verification_plans": key,
    }
    require(_source_witnesses(changes) == request["changes"], "c10_source_foreign_row")
    require(
        all(
            change.relation in expected and _key_values(change) == expected[change.relation]
            for change in changes
        ),
        "c10_source_foreign_row",
    )
    _assert_current(owner, lease)
