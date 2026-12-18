"""Actual physical differences and opaque custody of one source/metadata savepoint."""

from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from urllib.parse import unquote

from psycopg.rows import dict_row

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain_budgets.c10_tail_records import (
    GROWTH_FIELDS,
    MODEL_PROFILE,
    C10Head,
    C10Tail,
)
from ai_support.domain_budgets.enrollment_records import digest, require
from ai_support.domain_budgets.source_tail_records import RELATIONS, SCOPE_FIELDS, changes_growth

from .c10_source_footprint import _capture_current
from .c10_source_guard import _assert_current


@dataclass(frozen=True, slots=True)
class _PhysicalChange:
    relation: str
    key: bytes
    before: tuple[str, int] | None
    after: tuple[str, int]

    @property
    def growth(self):
        return (
            int(self.before is None),
            max(0, self.after[1] - (self.before[1] if self.before else 0)),
        )


def _physical_changes(before, after):
    """Diff scanner originals by physical relation/key, never offset shrinkage."""
    require(
        tuple(name for name, _ in before.rows) == tuple(name for name, _ in after.rows),
        "c10_source_incomplete",
    )
    changes = []
    for (name, old), (_, new) in zip(before.rows, after.rows, strict=True):
        previous = {key: (sha, size) for key, sha, size in old}
        current = {key: (sha, size) for key, sha, size in new}
        require(len(previous) == len(old) and len(current) == len(new), "c10_source_incomplete")
        require(previous.keys() <= current.keys(), "c10_source_deletion")
        for key, value in current.items():
            prior = previous.get(key)
            if value != prior:
                require(prior is None or value[0] != prior[0], "c10_source_incomplete")
                changes.append(_PhysicalChange(name.removeprefix("aep."), key, prior, value))
    require(bool(changes) == (before.source_sha256 != after.source_sha256), "c10_source_incomplete")
    return tuple(sorted(changes, key=lambda row: (row.relation, digest(row.key))))


def _source_witnesses(changes):
    """Project at most five actual source-family rows into the selected wire data."""
    result = []
    for row in changes:
        require(row.relation in RELATIONS, "c10_source_foreign_row")
        result.append(
            dict(
                relation=row.relation,
                key_sha256=digest(row.key),
                before=(dict(sha256=row.before[0], bytes=row.before[1]) if row.before else None),
                after=dict(sha256=row.after[0], bytes=row.after[1]),
            )
        )
    changes_growth(result)
    return result


@dataclass(slots=True, repr=False, eq=False)
class _SourceChange:
    owner: object
    lease: object
    connection: object
    authority: object
    before: object
    stored: object
    after: object = None
    persisted: object = None

    def __reduce_ex__(self, protocol):
        raise TypeError("Current source changes cannot be serialized")


def _assert_change(owner, lease, change):
    _assert_current(owner, lease)
    require(
        type(change) is _SourceChange
        and getattr(owner, "_current_source_change", None) is change
        and change.owner is owner
        and change.lease is lease
        and change.connection is owner._opened_connection,
        "c10_source_change_unavailable",
    )


def _key_values(row):
    return tuple(cell["value"] for cell in strict_json(row.key))


def _operation_original(owner, lease, identity):
    """Read immutable operation originals; identity fields are checked locators."""
    _assert_current(owner, lease)
    with owner._opened_connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT tenant_id,application_project_id,configuration_id,revision,operation_id,"
            "candidate_digest,principal_id,session_hash,environment_id,kind,state,context_bytes,record,"
            "send_claimed_at FROM aep.project_model_operations "
            "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
            (identity["tenant_id"], identity["application_project_id"], identity["operation_id"]),
        )
        row = cursor.fetchone()
    require(row is not None, "c10_source_operation_originals")
    raw = bytes(row["context_bytes"])
    context = strict_json(raw, max_bytes=262144)
    require(
        canonical_json(context) == raw and digest(raw) == identity["context_sha256"],
        "c10_source_operation_originals",
    )
    ContractRegistry().validate("ProjectModelOperation", row["record"])
    mapping = {"configuration_revision": "revision", "operation_kind": "kind"}
    for field in (
        "tenant_id",
        "application_project_id",
        "configuration_id",
        "configuration_revision",
        "operation_id",
        "candidate_digest",
        "operation_kind",
        "environment_id",
    ):
        actual = mapping.get(field, field)
        require(row[actual] == identity[field], "c10_source_operation_originals")
        if actual != "environment_id":
            require(row["record"][actual] == row[actual], "c10_source_operation_originals")
    require(
        row["record"]["state"] == row["state"]
        and context["authority"]["principal_id"] == row["principal_id"]
        and identity["idempotency_scope"]["principal_id"] == row["principal_id"],
        "c10_source_operation_originals",
    )
    if row["kind"] == "disable":
        require(
            set(context)
            == {
                "kind",
                "authority",
                "previous_state",
                "previous_blocking_codes",
                "credential_generation",
                "active_revision",
            }
            and context["kind"] == "disable",
            "c10_source_operation_originals",
        )
    else:
        from ai_support.model_configurations.qualification_store import operation_context

        context = operation_context(raw)
        project = context["project_revision"]
        for field in (
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "revision",
            "candidate_digest",
            "environment_id",
        ):
            require(project[field] == row[field], "c10_source_operation_originals")
        require(
            row["record"]["created_at"] == context["admitted_at"], "c10_source_operation_originals"
        )
        ContractRegistry().validate("ProjectModelSettings", project["settings"])
    _assert_current(owner, lease)
    return row, context


def _plan_original(owner, lease, request, operation):
    from . import configuration_accounting_provenance as provenance
    from .configuration_model_control import _authenticated_template
    from .configuration_publication import _read_imported_configuration
    from .configuration_verification import _plan

    identity = request["identity"]
    with owner._opened_connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation "
            "FROM aep.configuration_verification_plans WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
            tuple(identity[name] for name in ("deployment_id", "environment_id", "operation_id")),
        )
        row = cursor.fetchone()
    require(row is not None, "c10_source_plan_originals")
    require(
        {name: row[name] for name in request["plan"]} == request["plan"],
        "c10_source_plan_originals",
    )
    raw = bytes(row["record"])
    plan = _plan(raw)
    require(
        digest(raw) == row["record_sha256"] and plan["operation_id"] == identity["operation_id"],
        "c10_source_plan_originals",
    )
    imported = _read_imported_configuration(
        owner._opened_connection,
        deployment_id=identity["deployment_id"],
        environment_id=identity["environment_id"],
        generation=row["generation"],
    )
    require(digest(imported.canonical_bytes) == row["import_sha256"], "c10_source_plan_originals")
    members = [
        name
        for name, value in imported.artifact_bytes_by_id
        if digest(value) == row["template_sha256"]
    ]
    require(len(members) == 1, "c10_source_plan_originals")
    template = _authenticated_template(
        imported,
        SimpleNamespace(template_artifact_id=members[0], template_sha256=row["template_sha256"]),
    )
    require(template == bytes(row["template_bytes"]), "c10_source_plan_originals")
    original = {"operation_" + key: value for key, value in operation.items()}
    original.update(
        operation_context=bytes(operation["context_bytes"]),
        operation_record=canonical_json(operation["record"]),
        operation_id=identity["operation_id"],
        environment=identity["environment_id"],
        context_sha256=row["context_sha256"],
        operation_send_claimed_at=None
        if operation["send_claimed_at"] is None
        else operation["send_claimed_at"].isoformat(),
    )
    provenance._operation(original, plan)
    selected = strict_json(template)
    require(
        plan
        == dict(
            schema_version=1,
            profile=MODEL_PROFILE,
            operation_id=identity["operation_id"],
            model_profile_id=selected["fixture_manifest"]["model_profile_id"],
            target_scope_id=selected["fixture_manifest"]["target_scope_id"],
            tenant_id=selected["fixture_manifest"]["tenant_id"],
            fixture_manifest=selected["fixture_manifest"],
            expires_at=selected["grant_expires_at"],
            budget=dict(
                max_tokens=selected["max_tokens"],
                max_cost_microunits=selected["max_cost_microunits"],
                deadline=selected["budget_deadline"],
            ),
        ),
        "c10_source_plan_originals",
    )
    _assert_current(owner, lease)


def _source_originals(owner, lease, request, changes):
    identity, scope = request["identity"], request["identity"]["idempotency_scope"]
    if identity["operation_kind"] == "activate":
        from .publication_source_originals import _publication_source_originals

        _publication_source_originals(owner, lease, request, changes)
        return
    if identity["operation_kind"] == "runtime_request":
        from .runtime_request_originals import _runtime_request_originals

        _runtime_request_originals(owner, lease, request, changes)
        return
    if identity["operation_kind"] == "model_draft":
        from .model_draft_originals import _model_draft_originals

        _model_draft_originals(owner, lease, request, changes)
        return
    if identity["operation_kind"] == "workspace_lifecycle":
        from .workspace_lifecycle_originals import _workspace_originals

        _workspace_originals(owner, lease, request, changes)
        return
    row, _context = _operation_original(owner, lease, identity)
    require(
        row["state"] == request["operation_state"]
        and row["record"]["blocking_codes"] == request["blocking_codes"],
        "c10_source_operation_originals",
    )
    tenant, project, configuration, operation = (
        identity[name]
        for name in ("tenant_id", "application_project_id", "configuration_id", "operation_id")
    )
    expected = {
        "project_model_operations": (tenant, project, operation),
        "project_model_configurations": (tenant, project, configuration),
        "project_model_disablement_audit": (tenant, project, operation),
        "project_model_disablement_outbox": (tenant, project, operation),
        "idempotency_requests": tuple(scope[name] for name in SCOPE_FIELDS),
        "configuration_verification_plans": (
            identity["deployment_id"],
            identity["environment_id"],
            operation,
        ),
    }
    require(
        all(_key_values(change) == expected[change.relation] for change in changes),
        "c10_source_foreign_row",
    )
    if request["transition"] == "plan":
        _plan_original(owner, lease, request, row)
    elif request["transition"] == "admit":
        require(
            scope["operation"] == identity["operation_kind"] + "_project_model_configuration"
            and unquote(scope["target"])
            == f"/v1/tenants/{tenant}/projects/{project}/model-configurations/{configuration}/{identity['operation_kind']}",
            "c10_source_idempotency_originals",
        )
        retained = owner._opened_connection.execute(
            "SELECT request_digest,status,response,location FROM aep.idempotency_requests "
            "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
            tuple(scope[name] for name in SCOPE_FIELDS),
        ).fetchone()
        request_digest = digest(
            canonical_json(
                dict(operation=scope["operation"], target=scope["target"], body=identity["command"])
            )
        )
        require(
            retained is not None
            and retained[:3] == (request_digest, 202, row["record"])
            and unquote(retained[3])
            == f"/v1/tenants/{tenant}/projects/{project}/model-configurations/operations/{operation}",
            "c10_source_idempotency_originals",
        )
    _assert_current(owner, lease)


def _c10_growth(owner, lease, request, changes):
    identity, qualification = request["identity"], request["qualification_binding"]
    scope = tuple(identity[name] for name in ("deployment_id", "environment_id", "verification_id"))
    expected = {
        "configuration_verification_grants": scope,
        "configuration_verification_completions": scope,
        "configuration_verification_budgets": (
            identity["deployment_id"],
            identity["root_ledger_id"],
        ),
    }
    if qualification is not None:
        expected["project_model_operations"] = (
            qualification["tenant_id"],
            qualification["application_project_id"],
            identity["operation_id"],
        )
        q = owner._opened_connection.execute(
            "SELECT qualification_id FROM aep.project_model_qualifications WHERE operation_id=%s",
            (identity["operation_id"],),
        ).fetchone()
        if q is not None:
            expected["project_model_qualifications"] = (
                qualification["tenant_id"],
                qualification["application_project_id"],
                q[0],
            )
    growth = dict.fromkeys(GROWTH_FIELDS, 0)
    for row in changes:
        require(
            row.relation in expected and _key_values(row) == expected[row.relation],
            "c10_source_foreign_row",
        )
        rows, size = row.growth
        if row.relation == "project_model_qualifications":
            require(
                request["transition"] == "complete" and row.before is None,
                "c10_qualification_originals",
            )
            category = "qualification"
        elif row.relation == "project_model_operations":
            require(
                request["transition"] in ("claim", "unknown", "complete")
                and row.before is not None,
                "c10_source_operation_originals",
            )
            growth["operation_bytes"] += size
            continue
        elif request["transition"] == "bind":
            require(
                row.relation
                in ("configuration_verification_grants", "configuration_verification_budgets"),
                "c10_source_foreign_row",
            )
            category = "ordinary"
        elif row.relation == "configuration_verification_budgets":
            category = "additional"
        else:
            category = "completion"
        growth[category + "_rows"] += rows
        growth[category + "_bytes"] += size
    _assert_current(owner, lease)
    return growth


def _validate_change(owner, lease, change, plan, stored, *, replay):
    _assert_change(owner, lease, change)
    after = _capture_current(owner, lease)
    changes = _physical_changes(change.before, after)
    if replay or stored.head is None:
        require(not changes, "c10_source_unaccounted_change")
        if stored.head is None:
            head = C10Head(plan.head).record
            require(
                (head["source_rows"], head["source_bytes"])
                == (sum(n for _, n in after.row_counts), after.source_bytes),
                "c10_source_growth_originals",
            )
        return after
    require(len(plan.appended_tails) == 1, "c10_source_unaccounted_change")
    tail = C10Tail(plan.appended_tails[0]).record
    request = tail["body"]["request"]
    if tail["kind"] == "enrollment":
        require(not changes, "c10_source_unaccounted_change")
    else:
        require(
            request["source_before_sha256"] == change.before.source_sha256
            and request["source_after_sha256"] == after.source_sha256,
            "c10_source_originals",
        )
        if tail["kind"] == "source":
            require(
                request["changes"] == _source_witnesses(changes), "c10_source_witness_originals"
            )
            _source_originals(owner, lease, request, changes)
        else:
            require(
                request["growth"] == _c10_growth(owner, lease, request, changes),
                "c10_source_growth_originals",
            )
    old, new = C10Head(stored.head).record, C10Head(plan.head).record
    require(
        new["source_rows"] == old["source_rows"] + sum(row.growth[0] for row in changes)
        and new["source_bytes"] == old["source_bytes"] + sum(row.growth[1] for row in changes),
        "c10_source_growth_originals",
    )
    return after


@contextmanager
def _source_change_current(owner, lease):
    """Own source and metadata effects together; leaving without persistence refuses.

    A Python participant does not authorize SQL. The checked catalog and original
    session remain separate prerequisites, and no ordinary writer calls this API.
    """
    from ai_support.domain_budgets import c10_tail_storage as storage

    _assert_current(owner, lease)
    require(getattr(owner, "_current_source_change", None) is None, "c10_source_change_nested")
    connection = owner._opened_connection
    with connection.transaction():
        authority = storage._authority(owner, lease)
        stored = storage._read(owner, lease, authority)
        if stored.head is not None:
            storage._source_current(owner, lease, authority, stored.head, stored.tails)
        change = _SourceChange(
            owner, lease, connection, authority, _capture_current(owner, lease), stored
        )
        owner._current_source_change = change
        try:
            yield change
            _assert_change(owner, lease, change)
            require(
                change.persisted is not None and change.after is not None,
                "c10_source_missing_persist",
            )
            require(
                _capture_current(owner, lease) == change.after, "c10_source_post_persist_change"
            )
            require(
                storage._read(owner, lease, authority) == change.persisted,
                "c10_source_post_persist_change",
            )
            authority.recheck()
            _assert_change(owner, lease, change)
        finally:
            owner._current_source_change = None
