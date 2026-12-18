"""Fixed retained C10 joins; historical correspondence never grants current rights.

The operation reader requires the separately registered fixed-owner SELECT
policy. It never supplies tenant GUCs, changes roles or reauthorizes old work.
"""

from __future__ import annotations

import base64

from psycopg.rows import dict_row

from ai_support.configuration_admission import _record
from ai_support.contracts import canonical_json, strict_json
from ai_support.model_configurations.policy import candidate_digest
from ai_support.model_configurations.qualification import MAX_EXECUTION_SECONDS
from ai_support.model_configurations.qualification_store import operation_context

from .case_verification_records import PROFILE as CASE_PROFILE
from .configuration_evidence import _COLUMNS as EVIDENCE_COLUMNS
from .configuration_evidence import _retained
from .configuration_evidence_migration import BLOB_LIMITS, RETAINED_LIMIT
from .configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    CanonicalRecord,
    closed,
    digest,
    hex_digest,
    integer,
    require,
    selected_authentication,
    timestamp,
)
from .configuration_plan_history import plan_v1, reconstruct_plan_v1
from .configuration_publication import _read_imported_configuration
from .configuration_verification import _execution_deadline

MIB = 1024**2
POLICY = "c10_accounting_original"
TEXT = {
    "plan_sha256": "p.record_sha256",
    "template_sha256": "p.template_sha256",
    "context_sha256": "p.context_sha256",
    "plan_import_sha256": "p.import_sha256",
    **{
        f"operation_{key}": f"o.{key}"
        for key in (
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "operation_id",
            "candidate_digest",
            "principal_id",
            "session_hash",
            "environment_id",
            "kind",
            "state",
        )
    },
    **{
        f"evidence_{key}": f"e.{key}"
        for key in (
            "deployment_id",
            "environment_id",
            "review_evidence_id",
            "evidence_artifact_id",
            "operation_id",
            "request_sha256",
            "metadata_sha256",
        )
    },
}
BLOBS = {
    "plan_record": ("p.record", 65536),
    "template": ("p.template_bytes", MIB),
    "operation_context": ("o.context_bytes", 256 * 1024),
    "operation_record": ("convert_to(o.record::text,'UTF8')", 256 * 1024),
    "evidence_metadata": ("convert_to(e.metadata::text,'UTF8')", RETAINED_LIMIT),
    "evidence_metadata_bytes": ("e.metadata_bytes", RETAINED_LIMIT),
    **{f"evidence_{key}": (f"e.{key}", size) for key, size in BLOB_LIMITS.items()},
}
NUMBERS = {"plan_generation": "p.generation", "operation_revision": "o.revision"}
JOINS = """
LEFT JOIN aep.configuration_verification_plans p
 ON p.deployment_id=g.deployment_id AND p.environment_id=g.environment_id
 AND p.operation_id=g.operation_id
LEFT JOIN aep.project_model_operations o ON o.operation_id=g.operation_id
LEFT JOIN aep.configuration_evidence e
 ON e.deployment_id=i.deployment_id AND e.environment_id=i.environment_id
 AND (e.review_evidence_id=(convert_from(i.record,'UTF8')::jsonb)->'desired_revision'->>'review_evidence_id'
 OR e.evidence_artifact_id=(convert_from(i.record,'UTF8')::jsonb)->'review_evidence'->>'evidence_artifact_id')
"""
# Catalog comparison is source-owned, including role/session binding. A new
# current human or a permissive scoped GUC cannot satisfy this prerequisite.
VISIBILITY = """
EXISTS (SELECT 1 FROM pg_class c JOIN pg_policy v ON v.polrelid=c.oid
 WHERE c.oid='aep.project_model_operations'::regclass
 AND c.relrowsecurity AND c.relforcerowsecurity
 AND pg_get_userbyid(c.relowner)=current_user
 AND v.polname='c10_accounting_original' AND v.polcmd='r' AND v.polpermissive
 AND v.polroles=ARRAY[c.relowner] AND v.polwithcheck IS NULL
 AND pg_get_expr(v.polqual,v.polrelid,false)=
     format('(SESSION_USER = %%L::name)',session_user))
"""


def _originals(row, connection, cache):
    source = strict_json(row["original"], max_bytes=32 * MIB)
    closed(source, ("bytes", "public", "artifacts"))
    closed(source["bytes"], LOADER_BYTES)
    public = closed(source["public"], LOADER_PUBLIC)
    require(type(source["artifacts"]) is dict and len(source["artifacts"]) <= 120)
    content = {}
    for name, encoded in source["bytes"].items():
        require(type(encoded) is str and 0 < len(encoded) <= 4 * ((MIB + 2) // 3))
        raw = base64.b64decode(encoded, validate=True)
        require(0 < len(raw) <= MIB and base64.b64encode(raw).decode("ascii") == encoded)
        content[name] = raw
    for artifact_id, encoded in source["artifacts"].items():
        require(type(artifact_id) is str and 0 < len(artifact_id) <= 512)
        require(type(encoded) is str and 0 < len(encoded) <= 4 * ((MIB + 2) // 3))
        raw = base64.b64decode(encoded, validate=True)
        require(0 < len(raw) <= MIB and base64.b64encode(raw).decode("ascii") == encoded)
    # Retain at most one immutable import; original source occurrences still
    # consume the existing accounting byte envelope on every joined row.
    key = (
        row["_deployment"],
        row["environment"],
        row["generation"],
        row["import_record"],
        row["original"],
    )
    if cache.get("key") == key:
        imported = cache["imported"]
    else:
        imported = _read_imported_configuration(
            connection,
            deployment_id=row["_deployment"],
            environment_id=row["environment"],
            generation=row["generation"],
        )
        cache.clear()
        cache.update(key=key, imported=imported)
    require(imported.canonical_bytes == row["import_record"])
    require(imported.loader_inputs.transport_bytes == row["original"])
    value = imported.record
    desired, evidence = value["desired_revision"], value["review_evidence"]
    require(
        public["expected_deployment_id"] == value["deployment_id"] == row["_deployment"]
        and public["expected_environment_id"]
        == value["environment_id"]
        == desired["environment_id"]
        == evidence["environment_id"]
        == row["environment"]
        and public["expected_repository_binding_id"]
        == desired["repository_binding_id"]
        == evidence["repository_binding_id"]
        and desired["review_evidence_id"] == evidence["review_evidence_id"]
        and desired["configuration_digest"]
        == evidence["configuration_digest"]
        == digest(content["raw_payload"])
        and desired["commit_sha"] == evidence["commit_sha"]
        and evidence["source"] == "direct_git"
        and evidence["review_status"] == "approved"
        and digest(content["raw_manifest"]) == value["release_manifest_digest"]
    )
    revision = strict_json(content["raw_revision"])
    _record("DesiredConfigurationRevision", revision)
    require(canonical_json(revision) == content["raw_revision"] and revision == desired)
    profile = strict_json(content["raw_payload"])
    require(canonical_json(profile) == content["raw_payload"])
    require(profile["metadata"]["name"] == row["_deployment"])
    bindings = profile["spec"]["configuration_repositories"]
    require(
        sum(
            b["binding_id"] == desired["repository_binding_id"]
            and b["environment_id"] == row["environment"]
            for b in bindings
        )
        == 1
    )
    manifest = strict_json(content["raw_manifest"])
    require(canonical_json(manifest) == content["raw_manifest"])
    artifacts = source["artifacts"]
    members = [a for a in manifest["artifacts"] if a["digest"] == row["template_sha256"]]
    require(len(members) == 1)
    member = members[0]
    require(member["kind"] == "policy" and member["digest_kind"] == "blob")
    require(sum(a["artifact_id"] == member["artifact_id"] for a in manifest["artifacts"]) == 1)
    require(value["payload_digests"].count(member["digest"]) == 1)
    if strict_json(row["plan_record"]).get("profile") == CASE_PROFILE:
        # The loader artifact collection is closed to model artifacts. The
        # independently retained signed Case template is joined in history().
        return imported, content
    require(member["artifact_id"] in artifacts)
    encoded = artifacts[member["artifact_id"]]
    require(type(encoded) is str and len(encoded) <= 4 * ((MIB + 2) // 3))
    raw = base64.b64decode(encoded, validate=True)
    require(raw == row["template"] and base64.b64encode(raw).decode("ascii") == encoded)
    return imported, content


def _operation(row, plan):
    context = operation_context(row["operation_context"])
    require(digest(row["operation_context"]) == hex_digest(row["context_sha256"]))
    record = strict_json(row["operation_record"], max_bytes=256 * 1024)
    _record("ProjectModelOperation", record)
    authority = closed(
        context["authority"],
        (
            "principal_id",
            "principal_revision",
            "tenant_revision",
            "project_revision",
            "authentication_provider_id",
            "authentication_provider_revision",
            "recovery_generation",
        ),
    )
    project = context["project_revision"]
    closed(
        project,
        (
            "tenant_id",
            "application_project_id",
            "environment_id",
            "configuration_id",
            "revision",
            "settings",
            "candidate_digest",
            "source_pins",
            "connection_id",
            "connection_revision",
            "requires_credentials_manage",
        ),
    )
    settings = project["settings"]
    _record("ProjectModelSettings", settings)
    for key in (
        "tenant_id",
        "application_project_id",
        "configuration_id",
        "revision",
        "candidate_digest",
    ):
        require(record[key] == project[key] == row[f"operation_{key}"])
    require(
        record["operation_id"] == row["operation_operation_id"] == row["operation_id"]
        and record["kind"] == row["operation_kind"] == "probe"
        and record["state"] == row["operation_state"]
        and record["created_at"] == context["admitted_at"]
        and project["environment_id"] == row["operation_environment_id"] == row["environment"]
        and context["authority"]["principal_id"] == row["operation_principal_id"]
    )
    if row["operation_send_claimed_at"] is not None:
        timestamp(row["operation_send_claimed_at"])
    integer(row["operation_revision"])
    hex_digest(row["operation_session_hash"])
    require(integer(settings["deadline_seconds"]) <= MAX_EXECUTION_SECONDS)
    require(
        project["candidate_digest"]
        == candidate_digest(
            tenant=project["tenant_id"],
            project=project["application_project_id"],
            environment=project["environment_id"],
            settings=settings,
            pins=project["source_pins"],
        )
    )
    require(type(project["requires_credentials_manage"]) is bool)
    pins = closed(
        project["source_pins"],
        (
            "approval_policy_sha256",
            "deployment_profile_sha256",
            "connection_revision",
            "effective_binding_sha256",
        ),
    )
    for name in ("approval_policy_sha256", "deployment_profile_sha256", "effective_binding_sha256"):
        hex_digest(pins[name])
    require(digest(canonical_json(context["approval_document"])) == pins["approval_policy_sha256"])
    _record("ModelConfigurationDraftApprovals", context["approval_document"])
    require(
        context["approval_document"]["deployment_profile_sha256"]
        == pins["deployment_profile_sha256"]
    )
    connection = closed(
        context["connection_revision"],
        (
            "tenant_id",
            "application_project_id",
            "connection_id",
            "revision",
            "settings",
            "candidate_digest",
            "credential_connection_id",
        ),
    )
    _record("ModelConnectionSettings", connection["settings"])
    require(connection["candidate_digest"] == digest(canonical_json(connection["settings"])))
    require(
        integer(connection["revision"])
        == integer(project["connection_revision"])
        == integer(pins["connection_revision"])
    )
    for key in ("tenant_id", "application_project_id", "connection_id"):
        require(connection[key] == project[key])
    require(settings["connection_id"] == project["connection_id"])
    require(connection["settings"]["environment_id"] == project["environment_id"])
    require(connection["settings"]["provider_profile_id"] == settings["provider_profile_id"])
    for key in (
        "principal_revision",
        "tenant_revision",
        "project_revision",
        "authentication_provider_revision",
    ):
        integer(authority[key])
    fixture = plan["fixture_manifest"]
    for key in ("tenant_id", "application_project_id"):
        require(fixture[key] == project[key])
    require(fixture["provider_profile_id"] == settings["provider_profile_id"])
    # The retained context is immutable. Its mutable phase is checked as data,
    # never as current execution authority; no present actor/expiry lookup runs.
    return context


def _evidence(row, imported, content):
    if row["evidence_operation_id"] is None:
        return None
    values = {}
    for name in EVIDENCE_COLUMNS:
        value = row[f"evidence_{name}"]
        values[name] = strict_json(value, max_bytes=RETAINED_LIMIT) if name == "metadata" else value
    retained = _retained(tuple(values[name] for name in EVIDENCE_COLUMNS))
    metadata = strict_json(retained.metadata_bytes, max_bytes=RETAINED_LIMIT)
    require(metadata["review_evidence"] == imported.record["review_evidence"])
    require(values["assembled_profile"] == imported.profile_bytes)
    for key in content.keys() & BLOB_LIMITS.keys():
        require(values[key] == content[key])
    return (row["evidence_operation_id"], digest(retained.metadata_bytes))


def _reconstruct_plan_v2(raw_template, operation_id):
    """Reconstruct retained v2 facts without a current clock or admission."""
    from .configuration_model_control import _template

    template, _material = _template(raw_template)
    return {
        "schema_version": 2,
        "profile": template["profile"],
        "operation_id": operation_id,
        **{
            key: template["fixture_manifest"][key]
            for key in ("model_profile_id", "target_scope_id", "tenant_id")
        },
        "fixture_manifest": template["fixture_manifest"],
        "expires_at": template["grant_expires_at"],
        "budget": {
            "max_tokens": template["max_tokens"],
            "max_model_calls": template["max_model_calls"],
            "max_cost_microunits": template["max_cost_microunits"],
            "deadline": template["budget_deadline"],
        },
    }


def _validate(connection, row, deployment, check, cache):
    """Validate SQL-produced originals; callers cannot supply an authority DTO."""
    check()
    require(row["owner_visibility"] is True, "configuration_accounting_visibility_unavailable")
    require(row["plan_record"] is not None)
    envelope = strict_json(row["plan_record"], max_bytes=65536)
    require(type(envelope) is dict)
    version = envelope.get("schema_version")
    require(type(version) is int and version in (1, 2))
    case = envelope.get("profile") == CASE_PROFILE
    if case:
        from .case_verification_records import CaseVerificationPlan

        require(
            version == 1
            and row["operation_context"] is None
            and row["operation_operation_id"] is None
        )
        plan = CaseVerificationPlan(row["plan_record"]).record
    elif version == 1:
        require(row["operation_context"] is not None)
        plan = plan_v1(row["plan_record"])
    else:
        from .configuration_verification import _plan

        require(row["operation_context"] is not None)
        plan = _plan(row["plan_record"])
    require(digest(row["plan_record"]) == row["plan_sha256"] == row["request_sha256"])
    require(digest(row["template"]) == hex_digest(row["template_sha256"]))
    require(row["plan_import_sha256"] == row["import_sha256"])
    require(integer(row["plan_generation"]) == row["generation"])
    row = {**row, "_deployment": deployment}
    imported, content = _originals(row, connection, cache)
    if case:
        from .case_verification_accounting import history

        check()
        sources = history(connection, row)
        check()
        return _CaseHistory(_evidence(row, imported, content), sources)
    context = _operation(row, plan)
    selected, fixture = imported.record["selected"], plan["fixture_manifest"]
    require(selected["model_profile_id"] == fixture["model_profile_id"])
    require(selected["target_binding_id"] == fixture["target_binding_id"])
    selected_authentication(imported.registry_bytes, selected, fixture)
    profile = strict_json(imported.profile_bytes)
    models = [
        x
        for x in profile["spec"]["model_profiles"]
        if x["profile_id"] == selected["model_profile_id"]
    ]
    services = [
        x for x in profile["spec"]["services"] if x["binding_id"] == selected["target_binding_id"]
    ]
    wires = [
        x
        for x in strict_json(imported.registry_bytes)["model_wire_contracts"]
        if x["wire_contract_id"] == selected["wire_contract_id"]
    ]
    require(len(models) == len(services) == len(wires) == 1)
    require(digest(canonical_json(models[0])) == selected["model_profile_digest"])
    require(digest(canonical_json(services[0])) == selected["provider_binding_digest"])
    require(
        digest(canonical_json(wires[0]))
        == selected["wire_contract_digest"]
        == fixture["wire_contract_sha256"]
    )
    require(
        models[0]["binding_id"] == services[0]["binding_id"]
        and models[0]["wire_contract_id"] == wires[0]["wire_contract_id"]
    )
    require(services[0]["endpoint"] == fixture["endpoint"])
    reconstruct = reconstruct_plan_v1 if version == 1 else _reconstruct_plan_v2
    expected = reconstruct(row["template"], row["operation_id"])
    require(plan == expected)
    grant_record = strict_json(row["grant_record"])
    grant = grant_record["grant"]
    budget_keys = ("max_tokens", "max_cost_microunits", "deadline")
    if version == 2:
        require(type(grant["budget"].get("max_model_calls")) is int)
        budget_keys += ("max_model_calls",)
    require(
        grant_record["fixture_manifest"] == plan["fixture_manifest"]
        and grant_record["profile"] == plan["profile"]
        and grant["fixture_manifest_id"] == plan["fixture_manifest"]["fixture_manifest_id"]
        and grant["allowed_target_scope_ids"] == [plan["target_scope_id"]]
        and grant["expires_at"] == plan["expires_at"]
        and all(grant["budget"][key] == plan["budget"][key] for key in budget_keys)
        and timestamp(grant_record["issued_at"]) < timestamp(plan["budget"]["deadline"])
    )
    # Compare historical instants only, never today's clock.
    from datetime import datetime

    require(
        datetime.fromisoformat(context["admitted_at"].replace("Z", "+00:00"))
        <= timestamp(grant_record["issued_at"])
    )
    if row["claim"] is not None:
        claim = strict_json(row["claim"])
        claimed = timestamp(claim["claimed_at"])
        require(timestamp(grant_record["issued_at"]) <= claimed)
        cutoff = _execution_deadline(
            CanonicalRecord(row["grant_record"]),
            claimed,
            context["project_revision"]["settings"]["deadline_seconds"],
            claimed,
        )
        require(timestamp(claim["execution_deadline"]) == cutoff)
        if row["completion_present"]:
            report = strict_json(row["report"])
            require(claimed <= timestamp(report["observed_at"]) < cutoff)
            require(report["model_profile_digest"] == selected["model_profile_digest"])
            require(report["wire_contract_digest"] == selected["wire_contract_digest"])
            if report["status"] == "succeeded":
                require(report["response_sha256"] == fixture["response_sha256"])
    evidence = _evidence(row, imported, content)
    check()
    return evidence


class _CaseHistory:
    def __init__(self, evidence, sources):
        self.evidence = evidence
        self.sources = sources


def _additional(row, evidence):
    """Sources absent from the existing 23-table inventory, charged exactly once."""
    operation = {key: row[key] for key in (*TEXT, *BLOBS) if key.startswith("operation_")}
    operation["operation_revision"] = row["operation_revision"]
    operation["operation_send_claimed_at"] = row["operation_send_claimed_at"]
    groups = []
    if type(evidence) is _CaseHistory:
        yield from evidence.sources
        evidence = evidence.evidence
    else:
        groups.append(("operation:" + row["operation_id"], operation))
    if evidence is not None:
        groups.append(
            (
                "evidence:" + evidence[0],
                {key: row[key] for key in (*TEXT, *BLOBS) if key.startswith("evidence_")},
            )
        )
    for key, fields in groups:
        size, pins = 0, {}
        for name, value in fields.items():
            if value is None:
                pins[name] = None
                continue
            raw = value if type(value) is bytes else str(value).encode("utf-8")
            size += len(raw)
            pins[name] = {"bytes": len(raw), "sha256": digest(raw)}
        yield key, size, digest(canonical_json(pins))


def _assert_inventory_locks(connection):
    """Assert future owner prologue coverage; never acquire a missing lock late."""
    require(
        connection.execute(
            "SELECT count(DISTINCT relation) FROM pg_catalog.pg_locks "
            "WHERE pid=pg_catalog.pg_backend_pid() AND granted AND locktype='relation' "
            "AND mode IN ('ShareLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock') "
            "AND relation IN ('aep.project_model_operations'::regclass,'aep.configuration_evidence'::regclass)"
        ).fetchone()
        == (2,),
        "configuration_accounting_source_locks_unavailable",
    )


def _read(connection, deployment, check):
    """Fixed original-owned reader: only the existing connection, scope and check.

    The accounting owner closes this iterator on cancellation or consumer error.
    All returned records came from this fixed SQL cursor, never a supplied DTO.
    """
    from . import configuration_accounting as accounting

    accounting._identity(deployment)
    total, cache = 0, {}
    with connection.cursor(name="c10_accounting_observation", row_factory=dict_row) as cursor:
        cursor.itersize = 1
        cursor.execute(accounting._SQL, (deployment, accounting._MAX_ROWS + 1))
        for index, row in enumerate(cursor):
            check()
            require(index < accounting._MAX_ROWS and row["bounded"] is True)
            total += integer(row["source_bytes"], 0)
            require(total <= accounting._MAX_SOURCE_BYTES)
            ledger, grant = accounting._row(row, deployment)
            evidence = _validate(connection, row, deployment, check, cache)
            if type(evidence) is _CaseHistory:
                total += sum(size for _, size, _ in evidence.sources)
                require(total <= accounting._MAX_SOURCE_BYTES)
            yield row, ledger, grant, evidence
    check()
