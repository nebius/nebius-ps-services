"""Declared historical rows only; no issued grant or authentic completion proof."""

import base64
from datetime import timedelta

from psycopg import sql
from psycopg.types.json import Jsonb
from tests.unit.test_configuration_references import documents
from tests.unit.test_configuration_verification import NOW, grant, plan, report_value
from tests.unit.test_foundation_contract import budget_policy

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control.configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    CanonicalRecord,
    digest,
    utc,
)


def history(
    states=("issued",),
    *,
    deployment="deployment",
    environments=None,
    revoked=False,
    plan_version=1,
    max_model_calls=None,
):
    # Historical v1 remains the default, independent of current test factories.
    # Explicit v2 rows are synthetic provenance facts, never issued authority.
    assert type(plan_version) is int and plan_version in (1, 2)
    if plan_version == 1:
        assert max_model_calls is None
    else:
        assert type(max_model_calls) is int and 1 <= max_model_calls <= 10000
    policy = budget_policy()
    policy["deployment_id"] = deployment
    allocations = {"tokens": 1000000, "tool_calls": 200000, "cost_microunits": 300000}
    for dimension in policy["dimensions"]:
        maximum = allocations.get(dimension["dimension"], 1000)
        dimension["tenant_limit"] = maximum
        dimension["domain_allocations"] = {
            "application_db": maximum,
            "knowledge_db": 0,
            "memory_db": 0,
        }
    raw_policy = canonical_json(policy)
    profile, registry, manifest = documents()
    profile["spec"]["resource_management"]["workload_profiles"] = profile["spec"][
        "resource_management"
    ]["workload_profiles"][:1]
    profile["spec"].pop("configuration_digest", None)
    profile["spec"].pop("release_manifest_digest", None)
    raw_payload = canonical_json(profile)
    fixture = plan()["fixture_manifest"]
    selected_model = profile["spec"]["model_profiles"][0]
    selected_service = next(
        x for x in profile["spec"]["services"] if x["binding_id"] == selected_model["binding_id"]
    )
    selected_service["endpoint"] = fixture["endpoint"]
    wire = next(
        x
        for x in registry["model_wire_contracts"]
        if x["wire_contract_id"] == selected_model["wire_contract_id"]
    )
    auth = {
        "profile_id": "declared-auth",
        "target": {"kind": "model_provider", "definition_id": "provider"},
        "auth_profile": "none",
        "allowed_destination_binding_ids": [selected_service["binding_id"]],
    }
    registry = {"model_wire_contracts": [wire], "authentication_profiles": [auth]}
    selected = {
        "model_profile_id": selected_model["profile_id"],
        "target_binding_id": selected_service["binding_id"],
        "model_profile_digest": digest(canonical_json(selected_model)),
        "provider_binding_digest": digest(canonical_json(selected_service)),
        "wire_contract_id": wire["wire_contract_id"],
        "wire_contract_digest": digest(canonical_json(wire)),
    }
    fixture.update(
        model_profile_id=selected_model["profile_id"],
        target_binding_id=selected_service["binding_id"],
        authentication_profile_id=auth["profile_id"],
        authentication_profile_sha256=digest(canonical_json(auth)),
        authentication_target=auth["target"],
        wire_contract_sha256=digest(canonical_json(wire)),
    )
    request, response = b"declared request", b"declared response"
    fixture.update(
        request_sha256=digest(request),
        response_sha256=digest(response),
        tenant_id=policy["tenant_id"],
    )
    template = canonical_json(
        {
            "schema_version": plan_version,
            "profile": verification.MODEL_PROFILE,
            "fixture_manifest": fixture,
            "grant_expires_at": utc(NOW + timedelta(seconds=60)),
            "budget_deadline": utc(NOW + timedelta(seconds=40)),
            "max_tokens": 10,
            "max_cost_microunits": 2,
            **({"max_model_calls": max_model_calls} if plan_version == 2 else {}),
            "request_base64": base64.b64encode(request).decode(),
            "response_base64": base64.b64encode(response).decode(),
        }
    )
    manifest["artifacts"] = [
        {
            "artifact_id": "declared-template",
            "kind": "policy",
            "digest_kind": "blob",
            "digest": digest(template),
        }
    ]
    raw_manifest = canonical_json(manifest)
    assembled = strict_json(raw_payload)
    assembled["spec"].update(
        configuration_digest=digest(raw_payload), release_manifest_digest=digest(raw_manifest)
    )
    environments = environments or ["environment"] * len(states)
    rows = []
    for index, (state, environment) in enumerate(zip(states, environments, strict=True)):
        key = deployment + ":" + str(index)
        root = verification._budget_identity(policy, environment)
        profile["metadata"]["name"] = deployment
        profile["spec"]["configuration_repositories"][0].update(
            binding_id="repository", environment_id=environment
        )
        raw_payload = canonical_json(profile)
        assembled = strict_json(raw_payload)
        assembled["spec"].update(
            configuration_digest=digest(raw_payload), release_manifest_digest=digest(raw_manifest)
        )
        desired = {
            "repository_binding_id": "repository",
            "environment_id": environment,
            "configuration_digest": digest(raw_payload),
            "commit_sha": "a" * 40,
            "generation": 1,
            "review_evidence_id": "review",
        }
        original = canonical_json(
            {
                "bytes": {
                    key: base64.b64encode(value).decode()
                    for key, value in {
                        **dict.fromkeys(LOADER_BYTES, b"{}"),
                        "raw_payload": raw_payload,
                        "raw_registry": canonical_json(registry),
                        "raw_manifest": raw_manifest,
                        "raw_tenant_budget_policy": raw_policy,
                        "raw_revision": canonical_json(desired),
                    }.items()
                },
                "public": {
                    **dict.fromkeys(LOADER_PUBLIC, {}),
                    "expected_deployment_id": deployment,
                    "expected_environment_id": environment,
                    "expected_repository_binding_id": "repository",
                },
                "artifacts": {"declared-template": base64.b64encode(template).decode()},
            }
        )
        imported = canonical_json(
            {
                "deployment_id": deployment,
                "environment_id": environment,
                "desired_revision": {
                    "repository_binding_id": "repository",
                    "environment_id": environment,
                    "configuration_digest": digest(raw_payload),
                    "commit_sha": "a" * 40,
                    "generation": 1,
                    "review_evidence_id": "review",
                },
                "policy_sha256": digest(raw_policy),
                "release_manifest_digest": digest(raw_manifest),
                "profile_sha256": digest(canonical_json(assembled)),
                "payload_digests": [digest(template)],
                "selected": selected,
                "review_evidence": {
                    "repository_binding_id": "repository",
                    "environment_id": environment,
                    "configuration_digest": digest(raw_payload),
                    "commit_sha": "a" * 40,
                    "review_evidence_id": "review",
                    "evidence_artifact_id": "artifact",
                    "source": "direct_git",
                    "review_status": "approved",
                },
                "recovery_generation": "recovery",
            }
        )
        value = grant()
        value.update(
            deployment_id=deployment,
            environment_id=environment,
            verification_id="verification-" + key,
            allowed_tenant_ids=[policy["tenant_id"]],
            configuration_digest=digest(raw_payload),
            release_manifest_digest=digest(raw_manifest),
        )
        value["budget"].update(
            reservation_id="reservation-" + key,
            root_ledger_id=root,
            max_tokens=10,
            max_cost_microunits=2,
        )
        operation = "operation-" + key
        plan_value = plan()
        plan_value.update(
            schema_version=plan_version,
            operation_id=operation,
            tenant_id=policy["tenant_id"],
            model_profile_id=fixture["model_profile_id"],
            fixture_manifest=fixture,
        )
        plan_value["budget"]["max_cost_microunits"] = 2
        if plan_version == 1:
            plan_value["budget"].pop("max_model_calls", None)
        else:
            plan_value["budget"]["max_model_calls"] = max_model_calls
            value["budget"]["max_model_calls"] = max_model_calls
        raw_plan = canonical_json(plan_value)
        plan_hash = digest(raw_plan)
        operation_record = {
            "tenant_id": policy["tenant_id"],
            "application_project_id": "project",
            "configuration_id": "configuration-" + key,
            "revision": 1,
            "operation_id": operation,
            "candidate_digest": "a" * 64,
            "kind": "probe",
            "state": "accepted",
            "blocking_codes": [],
            "created_at": utc(NOW),
        }
        settings = {
            "provider_profile_id": "provider",
            "model_profile_id": fixture["model_profile_id"],
            "provider_revision": "revision",
            "purpose": "general",
            "max_output_tokens": 10,
            "max_cost_microunits": 2,
            "deadline_seconds": 29,
            "connection_id": "connection",
            "connection_grant_id": None,
            "cache_policy": None,
        }
        context = {
            "project_revision": {
                **{
                    k: operation_record[k]
                    for k in (
                        "tenant_id",
                        "application_project_id",
                        "configuration_id",
                        "revision",
                        "candidate_digest",
                    )
                },
                "environment_id": environment,
                "settings": settings,
                "connection_id": "connection",
                "connection_revision": 1,
                "source_pins": {},
                "requires_credentials_manage": False,
            },
            "connection_revision": {},
            "authority": {"principal_id": "principal"},
            "admitted_at": utc(NOW),
            "approval_document": {},
        }
        from ai_support.model_configurations.policy import candidate_digest

        approvals = {
            "deployment_profile_sha256": "a" * 64,
            "approvals": [
                {
                    "tenant_id": policy["tenant_id"],
                    "application_project_id": "project",
                    "environment_id": environment,
                    "provider_profile_id": "provider",
                    "model_profile_id": fixture["model_profile_id"],
                    "purpose": "general",
                }
            ],
        }
        pins = {
            "approval_policy_sha256": digest(canonical_json(approvals)),
            "deployment_profile_sha256": "a" * 64,
            "connection_revision": 1,
            "effective_binding_sha256": "a" * 64,
        }
        candidate = candidate_digest(
            tenant=policy["tenant_id"],
            project="project",
            environment=environment,
            settings=settings,
            pins=pins,
        )
        operation_record["candidate_digest"] = candidate
        context["project_revision"].update(candidate_digest=candidate, source_pins=pins)
        connection_settings = {
            "name": "declared",
            "environment_id": environment,
            "provider_profile_id": "provider",
            "provider_metadata": {
                "kind": "self_hosted",
                "locality": "region",
                "budget_owner_ref": "budget",
            },
        }
        context["connection_revision"] = {
            "tenant_id": policy["tenant_id"],
            "application_project_id": "project",
            "connection_id": "connection",
            "revision": 1,
            "settings": connection_settings,
            "candidate_digest": digest(canonical_json(connection_settings)),
            "credential_connection_id": "connection",
        }
        context["authority"].update(
            principal_revision=1,
            tenant_revision=1,
            project_revision=1,
            authentication_provider_id="provider",
            authentication_provider_revision=1,
            recovery_generation="recovery",
        )
        context["approval_document"] = approvals
        raw_context = canonical_json(context)
        record = CanonicalRecord(
            canonical_json(
                {
                    "grant": value,
                    "profile": verification.MODEL_PROFILE,
                    "fence": 1,
                    "policy_sha256": digest(raw_policy),
                    "operation_id": operation,
                    "fixture_manifest": fixture,
                    "plan_sha256": plan_hash,
                    "import_sha256": digest(imported),
                    "issued_at": utc(NOW),
                }
            )
        )
        claimed = state in ("claimed", "unknown", "completed")
        status = {
            "state": state,
            "revision": {"issued": 1, "held": 2, "claimed": 3, "unknown": 4, "completed": 4}[state],
            "request_sha256": None if state == "issued" else fixture["request_sha256"],
            "operation_id": None if state == "issued" else operation,
            "attempt_id": "attempt-" + key if claimed else None,
            "claim_receipt": None,
            "revoked_at": None,
            "settled_cost_microunits": 0 if state == "completed" else None,
        }
        if claimed:
            status["claim_receipt"] = canonical_json(
                {
                    "schema_version": 1,
                    "attempt_id": status["attempt_id"],
                    "reservation": verification._reference(
                        record, {**status, "revision": 2}
                    ).record,
                    "claimed_at": utc(NOW + timedelta(seconds=1)),
                    "execution_deadline": utc(NOW + timedelta(seconds=30)),
                    "plan_sha256": plan_hash,
                    "grant_sha256": record.digest,
                }
            )
        receipt = report = None
        artifacts = canonical_json({"declared_synthetic_history": key})
        if state == "completed":
            report_value_now = report_value()
            report_value_now.update(
                verification_id=value["verification_id"],
                reservation_id=value["budget"]["reservation_id"],
                operation_id=operation,
                request_sha256=fixture["request_sha256"],
                response_sha256=fixture["response_sha256"],
                model_profile_digest=selected["model_profile_digest"],
                wire_contract_digest=selected["wire_contract_digest"],
            )
            report = CanonicalRecord(canonical_json(report_value_now))
            receipt = verification._completion(
                record,
                {**status, "state": "claimed", "revision": 3, "settled_cost_microunits": None},
                report,
                NOW + timedelta(seconds=20),
            )
        if revoked:
            status["revoked_at"] = NOW + timedelta(seconds=25)
            status["revision"] += 1
        row = {
            "bounded": True,
            "grant_present": True,
            "import_present": True,
            "completion_present": state == "completed",
            "root": root,
            "policy_sha256": digest(raw_policy),
            "environment": environment,
            "verification_id": value["verification_id"],
            "operation_id": operation,
            "request_sha256": plan_hash,
            "generation": 1,
            "reservation_id": value["budget"]["reservation_id"],
            "reservation_revision": status["revision"],
            "reservation_request_sha256": status["request_sha256"],
            "reservation_operation_id": status["operation_id"],
            "attempt_id": status["attempt_id"],
            "state": state,
            "claim": status["claim_receipt"],
            "revoked_at": status["revoked_at"],
            "settled_cost": status["settled_cost_microunits"],
            "grant_record": record.canonical_bytes,
            "grant_sha256": record.digest,
            "import_record": imported,
            "import_sha256": digest(imported),
            "original": original,
            "original_sha256": digest(original),
            "configuration_digest": digest(raw_payload),
            "completion_reservation_id": value["budget"]["reservation_id"] if receipt else None,
            "completion_record": receipt.canonical_bytes if receipt else None,
            "completion_sha256": receipt.digest if receipt else None,
            "report": report.canonical_bytes if report else None,
            "report_sha256": report.digest if report else None,
            "artifacts_sha256": digest(artifacts) if receipt else None,
            "artifacts_actual_sha256": digest(artifacts) if receipt else None,
            "max_tokens": 1000000,
            "max_calls": 200000,
            "max_cost": 300000,
            "tokens": 10 * len(states),
            "calls": len(states),
            "cost": 2 * len(states),
            "_artifacts": artifacts,
            "owner_visibility": True,
            "plan_record": raw_plan,
            "plan_sha256": plan_hash,
            "plan_generation": 1,
            "template": template,
            "template_sha256": digest(template),
            "plan_import_sha256": digest(imported),
            "context_sha256": digest(raw_context),
            "operation_context": raw_context,
            "operation_record": canonical_json(operation_record),
            **{
                "operation_" + name: operation_record[name]
                for name in (
                    "tenant_id",
                    "application_project_id",
                    "configuration_id",
                    "operation_id",
                    "candidate_digest",
                    "revision",
                    "kind",
                    "state",
                )
            },
            "operation_principal_id": "principal",
            "operation_session_hash": "a" * 64,
            "operation_environment_id": environment,
            "operation_send_claimed_at": None,
        }
        from ai_support.deployment_control.configuration_accounting_provenance import BLOBS, TEXT

        row.update({name: None for name in (*TEXT, *BLOBS) if name.startswith("evidence_")})
        row["source_bytes"] = sum(
            len(value.encode() if isinstance(value, str) else value)
            for name, value in row.items()
            if name != "_artifacts" and isinstance(value, bytes | str)
        )
        rows.append(row)
    return rows


def _insert(connection, table, values):
    connection.execute(
        sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, values)),
            sql.SQL(",").join(sql.Placeholder() for _ in values),
        ),
        tuple(Jsonb(v) if isinstance(v, dict | list) else v for v in values.values()),
    )


def reader_visibility_fixture(connection):
    """Explicit FUTURE-policy setup for SQL mechanics, not ordinary migration proof."""
    owner, migration = connection.execute("SELECT current_user,session_user").fetchone()
    connection.execute(
        sql.SQL(
            "CREATE POLICY c10_accounting_original ON aep.project_model_operations FOR SELECT TO {} USING (SESSION_USER = {}::name)"
        ).format(sql.Identifier(owner), sql.Literal(migration))
    )


def _seed_operation(connection, row):
    record = strict_json(row["operation_record"])
    tenant, project = record["tenant_id"], record["application_project_id"]
    connection.execute(
        "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
        (tenant, project),
    )
    if not connection.execute("SELECT 1 FROM aep.tenants WHERE tenant_id=%s", (tenant,)).fetchone():
        _insert(
            connection,
            "tenants",
            {
                "tenant_id": tenant,
                "slug": tenant,
                "display_name": "Declared C10 fixture",
                "authorization_revision": 1,
            },
        )
        _insert(
            connection,
            "access_projects",
            {
                "tenant_id": tenant,
                "application_project_id": project,
                "record": {"declared_fixture": True},
            },
        )
        _insert(
            connection,
            "identity_providers",
            {
                "tenant_id": tenant,
                "identity_provider_id": "provider",
                "state": "draft",
                "revision": 1,
                "connection": {
                    "tenant_id": tenant,
                    "identity_provider_id": "provider",
                    "revision": 1,
                },
                "profile": {},
                "credential_location": None,
            },
        )
        _insert(
            connection,
            "principals",
            {
                "tenant_id": tenant,
                "principal_id": "principal",
                "identity_provider_id": "provider",
                "issuer": "https://issuer.example.invalid",
                "subject": "declared",
                "email": "fixture@example.invalid",
                "display_name": "Declared fixture",
                "access_state": "active",
                "authorization_revision": 1,
            },
        )
        _insert(
            connection,
            "model_connection_revisions",
            {
                "tenant_id": tenant,
                "application_project_id": project,
                "connection_id": "connection",
                "revision": 1,
                "settings": {},
                "candidate_digest": "a" * 64,
                "credential_connection_id": "connection",
            },
        )
    context = strict_json(row["operation_context"])
    _insert(
        connection,
        "project_model_revisions",
        {
            "tenant_id": tenant,
            "application_project_id": project,
            "configuration_id": record["configuration_id"],
            "revision": 1,
            "settings": context["project_revision"]["settings"],
            "candidate_digest": record["candidate_digest"],
            "source_pins": {},
            "requires_credentials_manage": False,
            "connection_id": "connection",
            "connection_revision": 1,
        },
    )
    if not row.get("_omit_operation", False):
        _insert(
            connection,
            "project_model_operations",
            {
                **{
                    key: row["operation_" + key]
                    for key in (
                        "tenant_id",
                        "application_project_id",
                        "configuration_id",
                        "revision",
                        "operation_id",
                        "candidate_digest",
                        "principal_id",
                        "session_hash",
                        "environment_id",
                        "kind",
                        "state",
                    )
                },
                "context_bytes": row["operation_context"],
                "record": record,
                "send_claimed_at": row["operation_send_claimed_at"],
            },
        )
    if row.get("_omit_plan", False):
        return
    if row.get("_plan_generation_fixture", False):
        _insert(
            connection,
            "configuration_publication_imports",
            {
                "deployment_id": strict_json(row["grant_record"])["grant"]["deployment_id"],
                "environment_id": row["environment"],
                "generation": 2,
                "operation_id": row["operation_id"] + "-wrong-generation",
                "request_sha256": "a" * 64,
                "configuration_digest": "f" * 64,
                "record": row["import_record"],
                "record_sha256": row["import_sha256"],
                "original_inputs": row["original"],
                "original_inputs_sha256": row["original_sha256"],
            },
        )
    _insert(
        connection,
        "configuration_verification_plans",
        {
            "deployment_id": strict_json(row["grant_record"])["grant"]["deployment_id"],
            "environment_id": row["environment"],
            "operation_id": row["operation_id"],
            "record": row["plan_record"],
            "record_sha256": row["plan_sha256"],
            "template_bytes": row["template"],
            "template_sha256": row["template_sha256"],
            "context_sha256": row["context_sha256"],
            "import_sha256": row["plan_import_sha256"],
            "generation": row["plan_generation"],
        },
    )


def fixture_guard(connection, deployment):
    """Fixture setup only; genuine source writers remain separate product work."""
    from ai_support.domain_budgets.enrollment_guard import _enter

    _enter(
        connection,
        "application_db",
        {
            "deployment_id": deployment,
            "environment_id": "fixture",
            "recovery_generation": "fixture",
        },
    )


def seed(connection, rows, *, deployment="deployment"):
    """Fixture setup before a declared read trial; never edit platform identity."""
    fixture_guard(connection, deployment)
    roots, imports = set(), set()
    for row in rows:
        if row["root"] not in roots:
            roots.add(row["root"])
            _insert(
                connection,
                "configuration_verification_budgets",
                {
                    "deployment_id": deployment,
                    "root_ledger_id": row["root"],
                    "policy_sha256": row["policy_sha256"],
                    **{
                        key: row[key]
                        for key in (
                            "max_tokens",
                            "max_calls",
                            "max_cost",
                            "tokens",
                            "calls",
                            "cost",
                        )
                    },
                },
            )
        key = row["environment"], row["generation"]
        if key not in imports:
            imports.add(key)
            _insert(
                connection,
                "configuration_publication_imports",
                {
                    "deployment_id": deployment,
                    "environment_id": row["environment"],
                    "record": row["import_record"],
                    "record_sha256": row["import_sha256"],
                    "generation": row["generation"],
                    "operation_id": "import-" + deployment + ":" + row["environment"],
                    "request_sha256": "a" * 64,
                    "configuration_digest": row["configuration_digest"],
                    "original_inputs": row["original"],
                    "original_inputs_sha256": row["original_sha256"],
                },
            )
        _seed_operation(connection, row)
        if row.get("evidence_operation_id") is not None:
            from ai_support.deployment_control.configuration_evidence import _COLUMNS

            _insert(
                connection,
                "configuration_evidence",
                {
                    key: strict_json(row["evidence_" + key])
                    if key == "metadata"
                    else row["evidence_" + key]
                    for key in _COLUMNS
                },
            )
        _insert(
            connection,
            "configuration_verification_grants",
            {
                "deployment_id": deployment,
                "environment_id": row["environment"],
                "record": row["grant_record"],
                "record_sha256": row["grant_sha256"],
                "root_ledger_id": row["root"],
                "claim_receipt": row["claim"],
                "settled_cost_microunits": row["settled_cost"],
                **{
                    key: row[key]
                    for key in (
                        "verification_id",
                        "operation_id",
                        "request_sha256",
                        "generation",
                        "reservation_id",
                        "reservation_revision",
                        "reservation_request_sha256",
                        "reservation_operation_id",
                        "state",
                        "attempt_id",
                        "revoked_at",
                    )
                },
            },
        )
        if row["completion_present"]:
            _insert(
                connection,
                "configuration_verification_completions",
                {
                    "deployment_id": deployment,
                    "environment_id": row["environment"],
                    "record": row["completion_record"],
                    "record_sha256": row["completion_sha256"],
                    "verification_id": row["verification_id"],
                    "reservation_id": row["completion_reservation_id"],
                    "report": row["report"],
                    "report_sha256": row["report_sha256"],
                    "artifacts": row["_artifacts"],
                    "artifacts_sha256": row["artifacts_sha256"],
                },
            )


def evidence_row(row):
    """Declared M31 retained bytes; no successful signature result is fabricated."""
    from ai_support.deployment_control.configuration_evidence_migration import (
        BLOB_LIMITS,
        INPUT_LIMITS,
    )

    source = strict_json(row["original"])
    imported = strict_json(row["import_record"])
    blobs = dict.fromkeys(BLOB_LIMITS, b"{}")
    blobs.update({k: base64.b64decode(v) for k, v in source["bytes"].items() if k in BLOB_LIMITS})
    profile = strict_json(blobs["raw_payload"])
    profile["spec"].update(
        configuration_digest=imported["desired_revision"]["configuration_digest"],
        release_manifest_digest=imported["release_manifest_digest"],
    )
    blobs["assembled_profile"] = canonical_json(profile)
    deployment = imported["deployment_id"]
    scope = {
        "deployment_id": deployment,
        "environment_id": row["environment"],
        "review_evidence_id": "review",
        "evidence_artifact_id": "artifact",
        "operation_id": "retained-evidence",
    }
    evidence = imported["review_evidence"]
    evidence["review_scope"] = {
        "kind": "deployment",
        "deployment_id": deployment,
        "environment_id": row["environment"],
    }
    imported["review_evidence"] = evidence
    row["import_record"] = canonical_json(imported)
    row["import_sha256"] = row["plan_import_sha256"] = digest(row["import_record"])
    grant = strict_json(row["grant_record"])
    grant["import_sha256"] = row["import_sha256"]
    row["grant_record"] = canonical_json(grant)
    row["grant_sha256"] = digest(row["grant_record"])
    semantic = {
        **scope,
        "original_inputs": {
            k: {"sha256": digest(blobs[k]), "size": len(blobs[k])} for k in INPUT_LIMITS
        },
    }
    request = digest(canonical_json(semantic))
    metadata = {
        **scope,
        "version": 1,
        "request_sha256": request,
        "semantic_request": semantic,
        "byte_sha256": {k: digest(v) for k, v in blobs.items()},
        "verification": {},
        "review_evidence": evidence,
        "receipt": {
            "request_sha256": request,
            "deployment_id": deployment,
            "environment_id": row["environment"],
            "operation_id": scope["operation_id"],
            "review_evidence": evidence,
        },
    }
    raw = canonical_json(metadata)
    row.update({"evidence_" + k: v for k, v in scope.items()})
    row.update(
        evidence_request_sha256=request,
        evidence_metadata=raw,
        evidence_metadata_bytes=raw,
        evidence_metadata_sha256=digest(raw),
    )
    row.update({"evidence_" + k: v for k, v in blobs.items()})
    return row
