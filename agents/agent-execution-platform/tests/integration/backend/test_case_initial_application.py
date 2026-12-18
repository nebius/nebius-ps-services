"""Declared PostgreSQL mechanics, not genuine publication or worker delivery.

Prerequisites are fixture-written before each product trial. The writer is called
through its actual inert-service login; no fixture supplies an authority result.
No ordinary installation, mandatory-mTLS listener or runtime credit is claimed.
"""

import base64
import copy
import hashlib
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from aep_deployment.application_service_storage import provision_application_service_roles
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.fixtures.application_service_storage import ServiceDatabase
from tests.fixtures.case_intake import predecessor_records, publish_record
from tests.integration.backend.test_case_initial_original import admit, insert
from tests.unit import test_worker_registration_records as worker_fixture
from tests.unit.test_case_initial_application_sql import wire_samples
from tests.unit.test_case_initial_original import original_rows

from ai_support.cases.authority import resolve_pending_case_authority
from ai_support.cases.contracts import CaseIntakeSettings, CaseWorkflowRegistration
from ai_support.cases.initial_application_schema import install_schema, verify_schema
from ai_support.cases.initial_original import read_initial_create_original
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.application_service_binding import PREFIXES
from ai_support.db.migrate import migrate
from ai_support.db.mutation_seal import create_seal, verify_seal
from ai_support.domain import CurrentAuthorityError, Domain

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    database = ServiceDatabase()
    with database:
        service = {
            "schema_version": 1,
            "deployment_id": "fixture-deployment",
            "environment_id": "fixture-environment",
            "database_name": "application_db",
            "domain_binding_sha256": hashlib.sha256(
                canonical_json(database.bindings["application"])
            ).hexdigest(),
        }
        for prefix in PREFIXES:
            service.update(
                {
                    prefix + "_role": "aep_" + prefix,
                    prefix + "_secret_ref": prefix + "-sql",
                    prefix + "_database_access": ["application_db"],
                    prefix + "_pool_limit": 2,
                }
            )
        credentials = database.credentials(service)
        provision_application_service_roles(
            database.admin_url,
            database.bindings,
            service,
            credentials,
            deployment_id=service["deployment_id"],
            environment_id=service["environment_id"],
        )
        migrate(database.migration_urls, database.bindings)
        with database.connect() as connection:
            # Exact existing fresh-schema seal contribution, without synthetic
            # installation authority/provenance/checksum projections.
            create_seal(connection, database.bindings["application"]["runtime_role"])
            verify_seal(
                connection,
                database.bindings["application"]["owner_role"],
                database.bindings["application"]["runtime_role"],
            )
            install_schema(
                connection,
                database.bindings,
                service,
                deployment_id=service["deployment_id"],
                environment_id=service["environment_id"],
            )
        database.service = service
        database.service_urls = {
            prefix: make_conninfo(
                database.admin_url,
                dbname="application_db",
                user=service[prefix + "_role"],
                password=credentials[service[prefix + "_secret_ref"]].read_text(),
            )
            for prefix in PREFIXES
        }
        yield database
        database.service_urls.clear()


@pytest.mark.parametrize("kind", tuple(wire_samples()))
@pytest.mark.parametrize(
    "text", ["plain", 'quote"slash\\control\n\t\b\f\r', "é中😀\u2028\u2029", "e\u0301"]
)
def test_closed_sql_bytes_match_python_oracle(database, kind, text):
    value = copy.deepcopy(wire_samples()[kind])
    for field in ("command_id", "case_id", "workflow_binding_id"):
        if field in value:
            value[field] = text
    with database.connect() as connection:
        result = connection.execute(
            "SELECT aep.case_initial_canonical(%s,%s)", (kind, Jsonb(value))
        ).fetchone()[0]
    assert bytes(result) == canonical_json(value)


def test_catalog_replay_is_exact_and_extra_execute_is_refused(database):
    with database.connect() as connection:
        install_schema(
            connection,
            database.bindings,
            database.service,
            deployment_id=database.service["deployment_id"],
            environment_id=database.service["environment_id"],
        )
        connection.execute(
            "GRANT EXECUTE ON FUNCTION aep.case_initial_canonical(text,jsonb) TO PUBLIC"
        )
        with pytest.raises(ValueError, match="Initial Case schema"):
            verify_schema(
                connection,
                database.bindings,
                database.service,
                deployment_id=database.service["deployment_id"],
                environment_id=database.service["environment_id"],
            )
        connection.rollback()


@pytest.mark.parametrize(
    "login", ["runtime", "case_jira_producer", "effect_control", "case_command_control"]
)
def test_other_actual_logins_cannot_execute(database, login):
    url = (
        database.runtime_urls["application_db"]
        if login == "runtime"
        else database.service_urls[login]
    )
    with psycopg.connect(url) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT aep.commit_initial_create('x','{}',repeat('a',64),now(),now())")


def test_writer_cannot_mutate_tables_or_execute_private_helper(database):
    for query in (
        "DELETE FROM aep.command_receipts",
        "SELECT aep.case_initial_canonical('receipt','{}')",
    ):
        with (
            psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            connection.execute(query)


@pytest.mark.parametrize(
    "raw,state",
    [
        (b"{", "P0400"),
        (b"[]", "P0422"),
        (b"x" * 4097, "P0413"),
        (b'{"schema_version":1,"schema_version":1}', "P0400"),
    ],
)
def test_actual_writer_refuses_malformed_request_before_authority(database, raw, state):
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        prologue(connection)
        connection.execute(
            "SELECT aep.commit_initial_create('x',%s,repeat('a',64),now(),now())", (raw,)
        )
    assert error.value.sqlstate == state


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def seed(database, *, source_bound=False, source_age=None):
    """Pretrial declared records only. Replica mode is fixture setup, never trial code.

    The current fixture has no genuine Case C10/source-grant publisher or signed
    installation original. Admin setup therefore does not claim their execution.
    It retains table CHECKs and uses independently parsed registrar records; all
    triggers/constraints are enabled before the actual service-login trial.
    """
    now = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=10)
    end = now + timedelta(seconds=120)
    suffix = uuid.uuid4().hex
    scope = {"tenant_id": "tenant-" + suffix, "application_project_id": "project-" + suffix}
    person, audience = "person-" + suffix, "audience-" + suffix
    identity = {
        "case_id": "case-" + suffix,
        "command_id": "command-" + suffix,
        "workflow_binding_id": "binding-" + suffix,
    }
    records = predecessor_records(
        tenant=scope["tenant_id"],
        project=scope["application_project_id"],
        person=person,
        group=audience,
        now=now,
    )
    reg = records["settings"]["registrations"][0]
    reg.update(
        deployment_id=database.service["deployment_id"],
        environment_id=database.service["environment_id"],
    )
    observation = records["observation"]
    if source_age is not None:
        records["source"]["max_acl_age_seconds"] = source_age
        records["policy"]["max_entitlement_age_seconds"] = source_age
        records["binding"]["source_profile_digest"] = digest(records["source"])
        for key in ("principal_grant", "audience_grant"):
            records[key]["source_profile_digest"] = digest(records["source"])
            records[key]["source_binding_digest"] = digest(records["binding"])
        records["audience_grant"]["member_grants"][0]["projection_digest"] = digest(
            records["principal_grant"]
        )
        observation["registry_bundle"]["sources"] = [records["source"]]
        observation["registry_bundle"]["policies"] = [records["policy"]]
        observation["registry_sha256"] = digest(observation["registry_bundle"])
    observation["registration"] = copy.deepcopy(reg)
    observation["registration_digest"] = digest(reg)
    observation["activation"]["desired_revision"]["environment_id"] = reg["environment_id"]
    observation["verification"].update(
        deployment_id=reg["deployment_id"], environment_id=reg["environment_id"]
    )
    records["head"].update(
        deployment_id=reg["deployment_id"],
        environment_id=reg["environment_id"],
        observation_digest=digest(observation),
    )
    profile = records["deployment_profile"]
    profile["metadata"]["name"] = reg["deployment_id"]
    profile["spec"]["domain_databases"] = copy.deepcopy(database.bindings)
    profile["spec"]["application_service_database_binding"] = copy.deepcopy(database.service)
    profile["spec"]["cluster_binding"] = "cluster-one"
    profile["spec"]["namespace_bindings"]["control"] = "control"
    with patch.object(worker_fixture, "NOW", now):
        enrollment_raw, _, evidence, _ = worker_fixture.fixture()
    enrollment = json.loads(enrollment_raw)
    changes = {
        **scope,
        "deployment_id": reg["deployment_id"],
        "environment_id": reg["environment_id"],
        "registration_id": "worker-" + suffix,
        "recovery_generation": "recovery-test",
        **{
            k: reg[k]
            for k in (
                "configuration_digest",
                "release_manifest_digest",
                "temporal_namespace",
                "worker_deployment_name",
                "worker_build_id",
            )
        },
    }

    def replace(value):
        if isinstance(value, dict):
            return {k: (changes[k] if k in changes else replace(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [replace(v) for v in value]
        if value == "pod-uid":
            return "pod-" + suffix
        return value

    enrollment, evidence = replace(enrollment), replace(evidence)
    evidence["installer_observation"]["release_manifest_digest"] = (
        "sha256:" + reg["release_manifest_digest"]
    )
    enrollment_raw = canonical_json(enrollment)
    evidence["enrollment_sha256"] = hashlib.sha256(enrollment_raw).hexdigest()
    response = evidence["install_response"]
    response["enrollment_digest"] = evidence["enrollment_sha256"]
    response["request_digest"] = digest(
        {
            "schema_version": 1,
            "operation": "install",
            "registration_id": enrollment["registration_id"],
            "pod_uid": enrollment["pod"]["uid"],
            "enrollment_digest": evidence["enrollment_sha256"],
            "issuer_trust_digest": evidence["issuer_trust_digest"],
            "expires_at": enrollment["expires_at"],
            "csr_sha256": evidence["csr_sha256"],
            "certificate_chain_digest": evidence["certificate_chain_digest"],
        }
    )
    evidence_raw = canonical_json(evidence)
    worker_fixture.records.parse_evidence(evidence_raw, enrollment=enrollment_raw)
    rows = original_rows()
    for index in (0, 2, 3, 5, 6, 7, 8, 10, 12, 14):
        rows[index].update(scope)
        for key, value in identity.items():
            if key in rows[index]:
                rows[index][key] = value
    original_context = {
        **scope,
        "principal_id": person,
        "principal_authorization_revision": 2,
        "tenant_authorization_revision": 3,
        "recovery_generation": "recovery-test",
        "audience": records["audience"],
        "audience_digest": digest(records["audience"]),
        "source_binding": records["binding"] if source_bound else None,
        "source_profile": records["source"] if source_bound else None,
        "principal_grant": records["principal_grant"] if source_bound else None,
        "audience_grant": records["audience_grant"] if source_bound else None,
        "effective_source_expires_at": None,
    }
    payload = rows[3]["record"]
    request = {
        "application_project_id": scope["application_project_id"],
        "message": "Declared fixture intake",
    }
    if source_bound:
        request["source_binding_id"] = records["binding"]["source_binding_id"]
    payload.update(
        case_id=identity["case_id"],
        actor_principal_id=person,
        request=request,
        request_digest=digest({"operation": "create_case", "target": "/v1/cases", "body": request}),
        received_at=now.isoformat(),
        expires_at=end.isoformat(),
        registration=reg,
        registration_head=records["head"],
        registration_observation_digest=digest(observation),
        policy=records["policy"],
        source_context=original_context,
        initiating_authority={
            "session_hash": digest(suffix),
            "principal_id": person,
            "identity_provider_id": "provider-" + suffix,
            "provider_revision": 1,
            "recovery_generation": "recovery-test",
            "original_session_expires_at": end.isoformat(),
        },
    )
    command = rows[2]["record"]
    command.update(scope)
    command.update(identity)
    command.update(
        principal_id=person,
        audience_id=audience,
        payload_ref=identity["command_id"],
        payload_digest=digest(payload),
        received_at=now.isoformat(),
        deadline=end.isoformat(),
    )
    rows[0]["record"] = dict(identity)
    rows[5]["record"].update(
        {k: command[k] for k in ("command_id", "case_id", "workflow_binding_id")}
    )
    rows[6]["record"].update(
        case_id=identity["case_id"],
        registration=reg,
        policy=records["policy"],
        registration_observation_digest=digest(observation),
        generation_deadline=end.isoformat(),
        start_expires_at=end.isoformat(),
        namespace=reg["temporal_namespace"],
        workflow_type="CaseWorkflow",
        task_queue="support-control",
        workflow_id="workflow-" + suffix,
        release=reg["release_manifest_digest"],
        worker_deployment_name=reg["worker_deployment_name"],
        worker_build_id=reg["worker_build_id"],
    )
    rows[14]["record"].update(
        case_id=identity["case_id"],
        application_project_id=scope["application_project_id"],
        updated_at=now.isoformat(),
    )
    for index in (0, 3, 14):
        rows[index + 1] = canonical_json(rows[index]["record"])
        if index != 3:
            rows[index]["record_digest"] = digest(rows[index]["record"])
    generation = observation["activation"]["desired_revision"]["generation"]
    imported = {
        "desired_revision": observation["activation"]["desired_revision"],
        "release_manifest_digest": reg["release_manifest_digest"],
    }
    loader = {
        "bytes": {
            "raw_payload": base64.b64encode(canonical_json(profile)).decode(),
            "raw_registry": base64.b64encode(
                canonical_json(observation["registry_bundle"])
            ).decode(),
        }
    }

    def stored(value):
        raw = canonical_json(value)
        return {"record": raw, "record_sha256": hashlib.sha256(raw).hexdigest()}

    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        # This setup function never runs after writer invocation in a trial.
        admit(connection, rows)
        connection.execute(
            "UPDATE aep.tenants SET authorization_revision=3 WHERE tenant_id=%s",
            (scope["tenant_id"],),
        )
        connection.execute(
            "UPDATE aep.access_projects SET record=%s WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb({"status": "active", "authorization_revision": 3}), *scope.values()),
        )
        connection.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s AND case_id=%s",
            (
                Jsonb(
                    {"recovery_generation": "recovery-test", "generation_deadline": end.isoformat()}
                ),
                scope["tenant_id"],
                identity["case_id"],
            ),
        )
        message = {
            "message_id": "seed-" + identity["case_id"],
            "case_id": identity["case_id"],
            "principal_id": person,
            "message": request["message"],
            "created_at": now.isoformat(),
        }
        connection.execute(
            "UPDATE aep.case_messages SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND case_id=%s",
            (
                Jsonb(message),
                canonical_json(message),
                digest(message),
                scope["tenant_id"],
                identity["case_id"],
            ),
        )
        provider = payload["initiating_authority"]["identity_provider_id"]
        insert(
            connection,
            "identity_providers",
            {
                "tenant_id": scope["tenant_id"],
                "identity_provider_id": provider,
                "state": "active",
                "revision": 1,
                "connection": {"issuer": "https://issuer.example"},
                "profile": {},
                "credential_location": {},
                "candidate_revision": 1,
            },
        )
        insert(
            connection,
            "principals",
            {
                "tenant_id": scope["tenant_id"],
                "principal_id": person,
                "identity_provider_id": provider,
                "issuer": "https://issuer.example",
                "subject": person,
                "email": "fixture@example.test",
                "display_name": "Fixture",
                "access_state": "active",
                "authorization_revision": 2,
            },
        )
        insert(
            connection,
            "sessions",
            {
                "tenant_id": scope["tenant_id"],
                "session_hash": digest(suffix),
                "principal_id": person,
                "identity_provider_id": provider,
                "provider_revision": 1,
                "expires_at": end,
                "validated_at": now,
                "revoked": False,
                "authentication_metadata": {
                    "authorization_revision": 2,
                    "recovery_generation": "recovery-test",
                    "sensitive_authentication_proof": None,
                },
            },
        )
        insert(
            connection,
            "session_activity",
            {
                "tenant_id": scope["tenant_id"],
                "session_hash": digest(suffix),
                "idle_expires_at": end,
            },
        )
        insert(
            connection,
            "groups",
            {
                "tenant_id": scope["tenant_id"],
                "group_id": audience,
                "name": "Fixture",
                "application_project_id": scope["application_project_id"],
                "revision": 1,
            },
        )
        insert(
            connection,
            "group_memberships",
            {
                "tenant_id": scope["tenant_id"],
                "group_id": audience,
                "user_id": person,
                "revision": 1,
            },
        )
        roles = json.loads(
            (
                __import__("ai_support.contracts", fromlist=["DATA"]).DATA
                / "current-human-access.json"
            ).read_text()
        )["builtin_roles"]
        role = next(r for r in roles if r["scope"] == "project" and "chat.use" in r["permissions"])
        insert(
            connection,
            "role_assignments",
            {
                "tenant_id": scope["tenant_id"],
                "assignment_id": suffix,
                "group_id": audience,
                "role_id": role["role_id"],
                "application_project_id": scope["application_project_id"],
                "revision": 1,
            },
        )
        for table, key in (
            ("case_registration_observations", "observation"),
            ("case_registration_heads", "head"),
            ("case_audience_projections", "audience"),
        ):
            publish_record(connection, table, records[key])
        if source_bound:
            for table, key in (
                ("case_source_bindings", "binding"),
                ("case_source_grants", "principal_grant"),
                ("case_source_grants", "audience_grant"),
            ):
                publish_record(connection, table, records[key])
        insert(
            connection,
            "lifecycle_registrations",
            {
                "registration_id": enrollment["registration_id"],
                "certificate_sha256": evidence["certificate_sha256"],
                "deployment_id": reg["deployment_id"],
                "environment_id": reg["environment_id"],
                "service_role": "asa-case-worker",
                "instance_id": enrollment["pod"]["uid"],
                "revision": 1,
                "certificate_not_before": now - timedelta(hours=1),
                "certificate_not_after": end + timedelta(hours=1),
                "registered_at": now + timedelta(seconds=5),
                "expires_at": end,
                "revoked_at": None,
            },
        )
        insert(
            connection,
            "case_worker_bindings",
            {
                "registration_id": enrollment["registration_id"],
                **scope,
                "enrollment_record": enrollment,
                "enrollment_bytes": enrollment_raw,
                "enrollment_sha256": digest(enrollment),
                "evidence_record": evidence,
                "evidence_bytes": evidence_raw,
                "evidence_sha256": digest(evidence),
            },
        )
        # Each subsequent fixture replaces current C10 prerequisites before its
        # trial, with previous writer connections already closed.
        common = {"deployment_id": reg["deployment_id"], "environment_id": reg["environment_id"]}
        if not connection.execute(
            "SELECT 1 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            tuple(common.values()),
        ).fetchone():
            insert(
                connection,
                "local_platforms",
                {**common, "recovery_generation": "recovery-test", "head_sha256": "0" * 64},
            )
            insert(
                connection,
                "configuration_publication_imports",
                {
                    **common,
                    **stored(imported),
                    "generation": generation,
                    "operation_id": "import-" + suffix,
                    "request_sha256": "a" * 64,
                    "configuration_digest": reg["configuration_digest"],
                    "original_inputs": canonical_json(loader),
                    "original_inputs_sha256": digest(loader),
                },
            )
            insert(
                connection,
                "configuration_publication_heads",
                {
                    **common,
                    "revision": 1,
                    "desired_generation": generation,
                    "active_generation": generation,
                    "fence": 1,
                    "lease_uid": "fixture-lease",
                    "holder_identity": "fixture-owner",
                    "recovery_generation": "recovery-test",
                    "policy_sha256": "b" * 64,
                },
            )
            insert(
                connection,
                "configuration_publication_activations",
                {
                    **common,
                    **stored({"activation": observation["activation"]}),
                    "generation": generation,
                    "operation_id": "activation-" + suffix,
                    "request_sha256": "c" * 64,
                    "publication_id": "publication-" + suffix,
                },
            )
        else:
            connection.execute(
                "UPDATE aep.local_platforms SET recovery_generation='recovery-test' WHERE deployment_id=%s AND environment_id=%s",
                tuple(common.values()),
            )
            connection.execute(
                "UPDATE aep.configuration_publication_heads SET active_generation=%s WHERE deployment_id=%s AND environment_id=%s",
                (generation, *common.values()),
            )
            connection.execute(
                "UPDATE aep.configuration_publication_imports SET original_inputs=%s,original_inputs_sha256=%s WHERE deployment_id=%s AND environment_id=%s",
                (canonical_json(loader), digest(loader), *common.values()),
            )
            activation_bytes = canonical_json({"activation": observation["activation"]})
            connection.execute(
                "UPDATE aep.configuration_publication_activations SET record=%s,record_sha256=%s WHERE deployment_id=%s AND environment_id=%s",
                (activation_bytes, hashlib.sha256(activation_bytes).hexdigest(), *common.values()),
            )
        connection.execute("SET LOCAL session_replication_role=origin")
    decision = {
        "schema_version": 1,
        "operation": "commit_initial_create",
        **scope,
        **identity,
        "generation": 1,
        "input_digest": command["payload_digest"],
        "transition_sequence": 1,
    }
    body = {
        "schema_version": 1,
        "command_id": identity["command_id"],
        "workflow_binding_id": identity["workflow_binding_id"],
        "transition_sequence": 1,
        "decision_digest": digest(decision),
    }
    return {
        "scope": scope,
        "identity": identity,
        "rows": rows,
        "records": records,
        "body": body,
        "enrollment": enrollment,
        "evidence": evidence,
        "peer_start": now - timedelta(hours=1),
        "peer_end": end + timedelta(hours=1),
    }


def fixture_mutation(database, fixture, statement, parameters=()):
    """Explicit pretrial corruption/revocation fixture, never a writer side effect."""
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        connection.execute(statement, parameters)


def snapshot(database, fixture):
    scope = tuple(fixture["scope"].values())
    result = {}
    for table in (
        "command_receipts",
        "case_application_heads",
        "case_transitions",
        "case_projections",
        "case_events",
        "workflow_bindings",
    ):
        result[table] = database.observe(
            sql.SQL(
                "SELECT to_jsonb(t) FROM aep.{} t WHERE tenant_id=%s AND application_project_id=%s ORDER BY to_jsonb(t)::text"
            )
            .format(sql.Identifier(table))
            .as_string(),
            scope,
        )
    return result


def python_outcome(database, fixture):
    """Independent existing current resolver; never an argument to the SQL writer."""
    command = fixture["rows"][2]["record"]
    payload = fixture["rows"][3]["record"]
    reg = payload["registration"]
    settings = CaseIntakeSettings(
        (CaseWorkflowRegistration.from_mapping(reg),),
        reg["deployment_id"],
        reg["environment_id"],
        "a" * 64,
        3600,
    )
    domain = Domain(
        None,
        ContractRegistry(),
        b"fixture-only",
        None,
        SimpleNamespace(recovery_generation="recovery-test"),
    )
    with database.connect() as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
            tuple(fixture["scope"].values()),
        )
        try:
            resolve_pending_case_authority(connection, domain, settings, command, payload)
        except CurrentAuthorityError as error:
            return "rejected" if error.outcome == "denied" else error.outcome
    return "applied"


@pytest.mark.parametrize(
    "change,expected",
    [
        ("revoked", "rejected"),
        ("expired", "expired"),
        ("suspended", "rejected"),
        ("no_permission", "rejected"),
        ("missing_session", "unavailable"),
        ("missing_activity", "unavailable"),
        ("provider_revision", "rejected"),
        ("missing_audience", "unavailable"),
        ("audience_epoch", "unavailable"),
        ("metadata_number", "unavailable"),
    ],
)
def test_original_human_outcomes_and_unchanged_unavailability(database, change, expected):
    fixture = seed(database)
    tenant = fixture["scope"]["tenant_id"]
    statements = {
        "revoked": "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s",
        "expired": "UPDATE aep.sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE tenant_id=%s",
        "suspended": "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s",
        "no_permission": "DELETE FROM aep.role_assignments WHERE tenant_id=%s",
        "missing_session": "DELETE FROM aep.sessions WHERE tenant_id=%s",
        "missing_activity": "DELETE FROM aep.session_activity WHERE tenant_id=%s",
        "provider_revision": "UPDATE aep.identity_providers SET revision=2 WHERE tenant_id=%s",
        "missing_audience": "DELETE FROM aep.case_audience_projections WHERE tenant_id=%s",
        "audience_epoch": "UPDATE aep.tenants SET authorization_revision=4 WHERE tenant_id=%s",
        "metadata_number": "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{authorization_revision}','\"2\"'::jsonb) WHERE tenant_id=%s",
    }
    fixture_mutation(database, fixture, statements[change], (tenant,))
    assert python_outcome(database, fixture) == expected
    before = snapshot(database, fixture)
    if expected == "unavailable":
        with (
            psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before
    else:
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            result = call(connection, fixture)
        assert json.loads(result)["status"] == expected
        after = snapshot(database, fixture)
        assert len(after["case_transitions"]) == 1 and len(after["case_application_heads"]) == 1
        assert after["case_projections"] == after["case_events"] == []
        assert after["workflow_bindings"] == before["workflow_bindings"]
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            assert call(connection, fixture) == result


@pytest.mark.parametrize(
    "change,state",
    [
        ("worker_revoked", "P0403"),
        ("wrong_digest", "P0409"),
        ("wrong_case", "P0404"),
        ("unknown_peer", "P0403"),
        ("canceled", "P0403"),
        ("missing_c10", "P0503"),
        ("missing_active", "P0503"),
        ("wrong_service", "P0403"),
        ("wrong_recovery", "P0503"),
        ("wrong_build", "P0503"),
    ],
)
def test_admission_refusals_preserve_all_journal_rows(database, change, state):
    fixture = seed(database)
    tenant = fixture["scope"]["tenant_id"]
    if change == "worker_revoked":
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=clock_timestamp() WHERE registration_id=%s",
            (fixture["enrollment"]["registration_id"],),
        )
    elif change == "wrong_digest":
        fixture["body"]["decision_digest"] = "f" * 64
    elif change == "wrong_case":
        fixture["identity"]["case_id"] = "invisible-case"
    elif change == "unknown_peer":
        fixture["evidence"]["certificate_sha256"] = "f" * 64
    elif change == "canceled":
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s",
            (
                Jsonb(
                    {
                        "cancel_requested": True,
                        "cancellation_generation": 1,
                        "effect_admission_generation": 1,
                    }
                ),
                tenant,
            ),
        )
        fixture_mutation(
            database, fixture, "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (tenant,)
        )
    elif change == "missing_c10":
        fixture_mutation(
            database,
            fixture,
            "DELETE FROM aep.case_registration_heads WHERE tenant_id=%s",
            (tenant,),
        )
    elif change == "missing_active":
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.configuration_publication_heads SET active_generation=NULL WHERE deployment_id=%s",
            (database.service["deployment_id"],),
        )
    elif change == "wrong_service":
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET service_role='model-gateway' WHERE registration_id=%s",
            (fixture["enrollment"]["registration_id"],),
        )
    elif change == "wrong_recovery":
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.local_platforms SET recovery_generation='changed-recovery' WHERE deployment_id=%s AND environment_id=%s",
            (database.service["deployment_id"], database.service["environment_id"]),
        )
    elif change == "wrong_build":
        observation = copy.deepcopy(fixture["records"]["observation"])
        observation["registration"]["worker_build_id"] = "different-qualified-build"
        observation["registration_digest"] = digest(observation["registration"])
        head = {**fixture["records"]["head"], "observation_digest": digest(observation)}
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_registration_observations SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
            (Jsonb(observation), canonical_json(observation), digest(observation), tenant),
        )
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_registration_heads SET observation_digest=%s,record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
            (digest(observation), Jsonb(head), canonical_json(head), digest(head), tenant),
        )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == state
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change,status",
    [
        ("none", "applied"),
        ("grant_revoked", "rejected"),
        ("grant_missing", "unavailable"),
        ("grant_expired", "unavailable"),
        ("long_age", "applied"),
    ],
)
def test_source_bound_current_original_grants(database, change, status):
    fixture = seed(
        database, source_bound=True, source_age=4_000_000_000 if change == "long_age" else None
    )
    tenant = fixture["scope"]["tenant_id"]
    if change == "grant_missing":
        fixture_mutation(
            database,
            fixture,
            "DELETE FROM aep.case_source_grants WHERE tenant_id=%s AND subject_kind='principal'",
            (tenant,),
        )
    elif change in {"grant_revoked", "grant_expired"}:
        value = copy.deepcopy(fixture["records"]["principal_grant"])
        value["revoked_at" if change == "grant_revoked" else "expires_at"] = (
            datetime.now(UTC) - timedelta(seconds=1)
        ).isoformat()
        fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_source_grants SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND subject_kind='principal'",
            (Jsonb(value), canonical_json(value), digest(value), tenant),
        )
    assert python_outcome(database, fixture) == status
    before = snapshot(database, fixture)
    if status == "unavailable":
        with (
            psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503" and snapshot(database, fixture) == before
    else:
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            assert json.loads(call(connection, fixture))["status"] == status


def test_duplicate_concurrent_commits_return_one_original(database):
    fixture = seed(database)

    def run():
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            return call(connection, fixture)

    with ThreadPoolExecutor(max_workers=2) as jobs:
        futures = [jobs.submit(run) for _ in range(2)]
        results = [job.result(timeout=10) for job in futures]
    assert results[0] == results[1]
    state = snapshot(database, fixture)
    assert (
        len(state["case_transitions"])
        == len(state["case_events"])
        == len(state["case_projections"])
        == 1
    )


def test_late_rollback_preserves_received_tuple(database):
    fixture = seed(database)
    before = snapshot(database, fixture)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert json.loads(call(connection, fixture))["status"] == "applied"
        connection.rollback()
    assert snapshot(database, fixture) == before


def test_terminal_replay_does_not_renew_human_and_cancellation_still_denies(database):
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        first = call(connection, fixture)
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    before = snapshot(database, fixture)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == first
    assert snapshot(database, fixture) == before
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s",
        (
            Jsonb(
                {
                    "cancel_requested": True,
                    "cancellation_generation": 1,
                    "effect_admission_generation": 1,
                }
            ),
            fixture["scope"]["tenant_id"],
        ),
    )
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403" and snapshot(database, fixture) == before


def test_noncanonical_stored_terminal_bytes_refuse(database):
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        result = call(connection, fixture)
    bad = b" " + result
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_transitions SET canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
        (bad, hashlib.sha256(bad).hexdigest(), fixture["scope"]["tenant_id"]),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503" and snapshot(database, fixture) == before


@pytest.mark.parametrize("kind", ["enrollment", "evidence"])
def test_fixed_worker_tree_bytes_match_existing_parser(database, kind):
    with patch.object(worker_fixture, "NOW", datetime.now(UTC).replace(microsecond=0)):
        enrollment_raw, _, evidence, _ = worker_fixture.fixture()
    evidence["worker_after"]["pod"]["resource_version"] = 'opaque/"slash\\'
    evidence_raw = canonical_json(evidence)
    worker_fixture.records.parse_evidence(evidence_raw, enrollment=enrollment_raw)
    raw = enrollment_raw if kind == "enrollment" else evidence_raw
    with database.connect() as connection:
        encoded = bytes(
            connection.execute(
                "SELECT aep.case_initial_worker_bytes(%s,%s)", (kind, Jsonb(json.loads(raw)))
            ).fetchone()[0]
        )
    assert encoded == raw
    malformed = [
        b" " + raw,
        json.dumps(json.loads(raw), sort_keys=False).encode(),
        raw.replace(b"/", b"\\/"),
    ]
    for value in malformed:
        if value == raw:
            continue
        with pytest.raises(ValueError):
            if kind == "enrollment":
                worker_fixture.records.parse_enrollment(value)
            else:
                worker_fixture.records.parse_evidence(value, enrollment=enrollment_raw)
        assert encoded != value
    extra = json.loads(raw)
    extra["extra"] = True
    with database.connect() as connection, pytest.raises(psycopg.Error) as error:
        connection.execute("SELECT aep.case_initial_worker_bytes(%s,%s)", (kind, Jsonb(extra)))
    assert error.value.sqlstate == "P0403"


@pytest.mark.parametrize("change", ["whitespace", "escape", "key_order", "intent_digest"])
def test_noncanonical_or_wrong_worker_original_refuses_before_journal(database, change):
    fixture = seed(database)
    value = copy.deepcopy(fixture["evidence"])
    if change == "intent_digest":
        value["install_response"]["request_digest"] = "f" * 64
    raw = canonical_json(value)
    if change == "whitespace":
        raw = b" " + raw
    elif change == "escape":
        raw = raw.replace(b"opaque", b"\\u006fpaque")
    elif change == "key_order":
        raw = json.dumps(value, separators=(",", ":"), sort_keys=False).encode()
    with pytest.raises(ValueError):
        worker_fixture.records.parse_evidence(raw, enrollment=canonical_json(fixture["enrollment"]))
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_worker_bindings SET evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
        (
            Jsonb(value),
            raw,
            hashlib.sha256(raw).hexdigest(),
            fixture["enrollment"]["registration_id"],
        ),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403" and snapshot(database, fixture) == before


def test_existing_closed_digest_preimages_match_python(database):
    fixture = seed(database)
    enrollment = fixture["enrollment"]
    evidence = fixture["evidence"]
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": enrollment["registration_id"],
        "pod_uid": enrollment["pod"]["uid"],
        "enrollment_digest": digest(enrollment),
        "issuer_trust_digest": evidence["issuer_trust_digest"],
        "expires_at": enrollment["expires_at"],
        "csr_sha256": evidence["csr_sha256"],
        "certificate_chain_digest": evidence["certificate_chain_digest"],
    }
    registration = fixture["records"]["observation"]["registration"]
    with database.connect() as connection:
        for kind, value in (("worker_install_intent", intent), ("case_registration", registration)):
            encoded = bytes(
                connection.execute(
                    "SELECT aep.case_initial_canonical(%s,%s)", (kind, Jsonb(value))
                ).fetchone()[0]
            )
            assert encoded == canonical_json(value)
    assert digest(intent) == evidence["install_response"]["request_digest"]
    assert digest(registration) == fixture["records"]["observation"]["registration_digest"]


def wait_for_block(database, pid, blocker):
    deadline = time.monotonic() + 3
    pause = Event()
    while time.monotonic() < deadline:
        if blocker in database.observe("SELECT pg_blocking_pids(%s)", (pid,))[0][0]:
            return
        pause.wait(0.02)
    raise AssertionError("Expected owned fixture lock wait was not observed")


def concurrent_denial(connection, fixture, kind):
    """Declared fixture stimulus, not a genuine C10 publisher/cancel producer.

    Acquire the published conflicting lock before the fixture-only row change.
    Product writer connections retain every original trigger and constraint.
    """
    tenant = fixture["scope"]["tenant_id"]
    if kind == "lifecycle":
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (fixture["lifecycle_lock"],)
        )
    elif kind in {"publication", "human", "tenant"}:
        connection.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (tenant,)
        )
    else:
        connection.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
        )
        if kind == "session":
            connection.execute(
                "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s FOR UPDATE", (tenant,)
            )
        else:
            connection.execute(
                "SELECT case_id FROM aep.case_fences WHERE tenant_id=%s AND case_id=%s FOR UPDATE",
                (tenant, fixture["identity"]["case_id"]),
            )
    connection.execute("SET LOCAL session_replication_role=replica")
    if kind == "publication":
        head = copy.deepcopy(fixture["records"]["head"])
        head.update(revision=head["revision"] + 1, observation_id=None, observation_digest=None)
        connection.execute(
            "UPDATE aep.case_registration_heads SET revision=revision+1,observation_id=NULL,observation_digest=NULL,record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
            (Jsonb(head), canonical_json(head), digest(head), tenant),
        )
    elif kind in {"human", "session"}:
        connection.execute("UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (tenant,))
    elif kind == "tenant":
        connection.execute("DELETE FROM aep.role_assignments WHERE tenant_id=%s", (tenant,))
    elif kind == "lifecycle":
        connection.execute(
            "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=clock_timestamp() WHERE registration_id=%s",
            (fixture["enrollment"]["registration_id"],),
        )
    else:
        connection.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s AND case_id=%s",
            (
                Jsonb(
                    {
                        "cancel_requested": True,
                        "cancellation_generation": 1,
                        "effect_admission_generation": 1,
                    }
                ),
                tenant,
                fixture["identity"]["case_id"],
            ),
        )


@pytest.mark.parametrize(
    "kind,state",
    [
        ("publication", "P0503"),
        ("cancellation", "P0403"),
        ("human", None),
        ("tenant", None),
        ("session", None),
        ("lifecycle", "P0403"),
    ],
)
def test_declared_denial_arrives_before_waiting_writer(database, kind, state):
    fixture = seed(database)
    fixture["lifecycle_lock"] = ordered_advisory_key(database, "lifecycle")
    before = snapshot(database, fixture)
    ready = Event()
    pid = []

    def write():
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            pid.append(connection.info.backend_pid)
            ready.set()
            try:
                return call(connection, fixture)
            except psycopg.Error as error:
                return error.sqlstate

    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as denial:
        concurrent_denial(denial, fixture, kind)
        with ThreadPoolExecutor(max_workers=1) as jobs:
            future = jobs.submit(write)
            try:
                assert ready.wait(2)
                wait_for_block(database, pid[0], denial.info.backend_pid)
                denial.commit()
            finally:
                denial.rollback()
            result = future.result(timeout=10)
    if state:
        assert result == state and snapshot(database, fixture) == before
    else:
        assert json.loads(result)["status"] == "rejected"
        after = snapshot(database, fixture)
        assert len(after["case_transitions"]) == len(after["case_application_heads"]) == 1
        assert after["case_events"] == after["case_projections"] == []
        assert after["workflow_bindings"] == before["workflow_bindings"]


@pytest.mark.parametrize(
    "kind,state",
    [
        ("publication", "P0503"),
        ("cancellation", "P0403"),
        ("tenant", None),
        ("session", None),
        ("lifecycle", "P0403"),
    ],
)
def test_writer_commit_precedes_waiting_declared_denial(database, kind, state):
    fixture = seed(database)
    fixture["lifecycle_lock"] = ordered_advisory_key(database, "lifecycle")
    ready = Event()
    pid = []

    def deny():
        with psycopg.connect(
            make_conninfo(database.admin_url, dbname="application_db")
        ) as connection:
            pid.append(connection.info.backend_pid)
            ready.set()
            concurrent_denial(connection, fixture, kind)

    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        result = call(connection, fixture)
        with ThreadPoolExecutor(max_workers=1) as jobs:
            future = jobs.submit(deny)
            try:
                assert ready.wait(2)
                wait_for_block(database, pid[0], connection.info.backend_pid)
                connection.commit()
            finally:
                connection.rollback()
            future.result(timeout=10)
    assert json.loads(result)["status"] == "applied"
    before = snapshot(database, fixture)
    assert len(before["case_transitions"]) == len(before["case_events"]) == 1
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        if state:
            with pytest.raises(psycopg.Error) as error:
                call(connection, fixture)
            assert error.value.sqlstate == state
        else:
            # Exact committed replay does not renew the original human decision.
            assert call(connection, fixture) == result
    assert snapshot(database, fixture) == before


def test_noncanonical_admitted_input_cannot_create_unreadable_original(database):
    fixture = seed(database)
    payload = fixture["rows"][3]["record"]
    command = copy.deepcopy(fixture["rows"][2]["record"])
    raw = b" " + canonical_json(payload)
    command["payload_digest"] = hashlib.sha256(raw).hexdigest()
    fixture["body"]["decision_digest"] = digest(
        {
            "schema_version": 1,
            "operation": "commit_initial_create",
            **fixture["scope"],
            **fixture["identity"],
            "generation": 1,
            "input_digest": command["payload_digest"],
            "transition_sequence": 1,
        }
    )
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        connection.execute(
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(command), fixture["scope"]["tenant_id"], fixture["identity"]["command_id"]),
        )
        connection.execute(
            "UPDATE aep.command_inputs SET canonical_bytes=%s WHERE tenant_id=%s AND command_id=%s",
            (raw, fixture["scope"]["tenant_id"], fixture["identity"]["command_id"]),
        )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503" and snapshot(database, fixture) == before


def test_closed_payload_and_authority_bytes_match_python(database):
    fixture = seed(database, source_bound=True)
    payload = copy.deepcopy(fixture["rows"][3]["record"])
    payload["request"]["message"] = 'é中😀 quote"slash\\control\n\t\b\f\r\u2028\u2029'
    with database.connect() as connection:
        raw = connection.execute(
            "SELECT aep.case_initial_payload_bytes(%s)", (Jsonb(payload),)
        ).fetchone()[0]
        assert bytes(raw) == canonical_json(payload)
        for kind, key in (
            ("head", "head"),
            ("binding", "binding"),
            ("audience", "audience"),
            ("grant", "principal_grant"),
            ("grant", "audience_grant"),
            ("source", "source"),
        ):
            value = fixture["records"][key]
            raw = connection.execute(
                "SELECT aep.case_initial_authority_bytes(%s,%s)", (kind, Jsonb(value))
            ).fetchone()[0]
            assert bytes(raw) == canonical_json(value)


@pytest.mark.parametrize("surface", ["payload", "authority", "observation"])
def test_closed_encoder_rejects_unknown_fields(database, surface):
    fixture = seed(database, source_bound=True)
    if surface == "payload":
        value = copy.deepcopy(fixture["rows"][3]["record"])
        value["request"]["unknown"] = True
        statement, arguments = "SELECT aep.case_initial_payload_bytes(%s)", (Jsonb(value),)
    elif surface == "authority":
        value = {**fixture["records"]["principal_grant"], "unknown": True}
        statement, arguments = (
            "SELECT aep.case_initial_authority_bytes('grant',%s)",
            (Jsonb(value),),
        )
    else:
        value = {**fixture["records"]["observation"], "unknown": True}
        statement, arguments = (
            "SELECT aep.case_initial_observation_bytes(%s,%s)",
            (Jsonb(value), canonical_json(value["registry_bundle"])),
        )
    with database.connect() as connection, pytest.raises(psycopg.Error) as error:
        connection.execute(statement, arguments)
    assert error.value.sqlstate == "P0503"


@pytest.mark.parametrize("mode", ["whitespace", "escape", "key_order"])
def test_noncanonical_current_grant_is_unavailable_to_python_and_sql(database, mode):
    fixture = seed(database, source_bound=True)
    value = fixture["records"]["principal_grant"]
    raw = canonical_json(value)
    if mode == "whitespace":
        raw = b" " + raw
    elif mode == "escape":
        raw = raw.replace(b'"schema_version"', b'"schema_\\u0076ersion"', 1)
    else:
        raw = json.dumps(
            dict(reversed(list(value.items()))), ensure_ascii=False, separators=(",", ":")
        ).encode()
    assert json.loads(raw) == value and raw != canonical_json(value)
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_source_grants SET canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND subject_kind='principal'",
        (raw, hashlib.sha256(raw).hexdigest(), fixture["scope"]["tenant_id"]),
    )
    assert python_outcome(database, fixture) == "unavailable"
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503" and snapshot(database, fixture) == before


def test_observation_uses_authenticated_registry_original_verbatim(database):
    fixture = seed(database)
    value = copy.deepcopy(fixture["records"]["observation"])
    # Private helper parity control only: these numeric probes are not a claimed
    # RegistryBundle publication. The production import owner validates that schema.
    value["registry_bundle"]["numeric_probe"] = [
        0.0000001,
        0.000001,
        -0.0,
        1e20,
        1e21,
        0.3333333333333333,
    ]
    original = canonical_json(value["registry_bundle"])
    value["registry_sha256"] = hashlib.sha256(original).hexdigest()
    with database.connect() as connection:
        raw = connection.execute(
            "SELECT aep.case_initial_observation_bytes(%s,%s)", (Jsonb(value), original)
        ).fetchone()[0]
        assert bytes(raw) == canonical_json(value)
    with database.connect() as connection, pytest.raises(psycopg.Error) as error:
        connection.execute(
            "SELECT aep.case_initial_observation_bytes(%s,%s)", (Jsonb(value), original + b" ")
        )
    assert error.value.sqlstate == "P0503"


def admit_later_fixture(connection, fixture):
    """Declared competing admission stimulus, not genuine producer authority."""
    rows = fixture["rows"]
    scope = fixture["scope"]
    later = {
        **rows[2]["record"],
        "command_id": fixture["identity"]["command_id"] + "-message",
        "sequence": 2,
        "kind": "message",
    }
    payload = {
        **rows[3]["record"],
        "source_operation": "messages_case",
        "request": {
            "generation": 1,
            "expected_objective_revision": 1,
            "message": "Later fixture message",
        },
    }
    later.update(payload_ref=later["command_id"], payload_digest=digest(payload))
    connection.execute(
        "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (scope["tenant_id"],)
    )
    connection.execute(
        "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s FOR SHARE", (scope["tenant_id"],)
    )
    connection.execute(
        "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s FOR SHARE",
        tuple(scope.values()),
    )
    connection.execute(
        "SELECT case_id FROM aep.case_fences WHERE tenant_id=%s AND case_id=%s FOR UPDATE",
        (scope["tenant_id"], fixture["identity"]["case_id"]),
    )
    connection.execute(
        "SELECT workflow_binding_id FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s FOR UPDATE",
        (scope["tenant_id"], fixture["identity"]["workflow_binding_id"]),
    )
    connection.execute("SET LOCAL session_replication_role=replica")
    connection.execute(
        "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}','3') WHERE tenant_id=%s AND workflow_binding_id=%s",
        (scope["tenant_id"], later["workflow_binding_id"]),
    )
    insert(
        connection,
        "commands",
        {
            **scope,
            "command_id": later["command_id"],
            "workflow_binding_id": later["workflow_binding_id"],
            "sequence": 2,
            "record": later,
        },
    )
    insert(
        connection,
        "command_inputs",
        {
            **scope,
            "command_id": later["command_id"],
            "input_kind": "case_message",
            "approval_id": None,
            "expected_version": None,
            "record": payload,
            "canonical_bytes": canonical_json(payload),
        },
    )
    receipt = {
        **rows[5]["record"],
        "command_id": later["command_id"],
        "sequence": 2,
        "status": "received",
        "projection_version": 0,
    }
    insert(
        connection,
        "command_receipts",
        {**scope, "command_id": later["command_id"], "record": receipt},
    )
    return later


def test_already_admitted_later_command_and_next_sequence_are_preserved(database):
    fixture = seed(database)
    scope = fixture["scope"]
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        later = admit_later_fixture(connection, fixture)
    statement = "SELECT to_jsonb(c),to_jsonb(i),to_jsonb(r) FROM aep.commands c JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id) JOIN aep.command_receipts r USING(tenant_id,application_project_id,command_id) WHERE c.command_id=%s"
    before = database.observe(statement, (later["command_id"],))
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        first = call(connection, fixture)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == first
    assert json.loads(first)["status"] == "applied"
    assert database.observe(statement, (later["command_id"],)) == before
    assert database.observe(
        "SELECT record->>'next_sequence' FROM aep.workflow_bindings WHERE tenant_id=%s",
        (scope["tenant_id"],),
    ) == [("3",)]


def prologue(connection):
    for name, value in (
        ("lock_timeout", "2s"),
        ("statement_timeout", "5s"),
        ("transaction_timeout", "10s"),
        ("idle_in_transaction_session_timeout", "5s"),
    ):
        connection.execute("SELECT set_config(%s,%s,true)", (name, value))


def call(connection, fixture):
    prologue(connection)
    return bytes(
        connection.execute(
            "SELECT aep.commit_initial_create(%s,%s,%s,%s,%s)",
            (
                fixture["identity"]["case_id"],
                canonical_json(fixture["body"]),
                fixture["evidence"]["certificate_sha256"],
                fixture["peer_start"],
                fixture["peer_end"],
            ),
        ).fetchone()[0]
    )


def test_real_entry_requires_preexisting_statement_bound(database):
    with (
        psycopg.connect(database.service_urls["case_initial_writer"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        connection.execute("SELECT aep.commit_initial_create('x','{}',repeat('a',64),now(),now())")
    assert error.value.sqlstate == "P0503" and str(error.value).startswith("case_initial_bounds")


def test_inner_setting_does_not_bound_enclosing_statement(database):
    with database.connect() as connection:
        connection.execute(
            "CREATE FUNCTION pg_temp.timeout_control() RETURNS double precision LANGUAGE plpgsql AS $$DECLARE started timestamptz=clock_timestamp(); BEGIN PERFORM set_config('statement_timeout','50ms',true); PERFORM pg_sleep(0.15); RETURN extract(epoch FROM clock_timestamp()-started); END$$"
        )
        elapsed = connection.execute("SELECT pg_temp.timeout_control()").fetchone()[0]
        assert elapsed >= 0.15
        connection.rollback()


def test_actual_writer_commits_exact_original_and_replays(database):
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id','forged',true),set_config('aep.project_id','forged',true),set_config('aep.principal_id','forged',true)"
        )
        first = call(connection, fixture)
    assert json.loads(first)["status"] == "applied"
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == first
    with database.connect() as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
            tuple(fixture["scope"].values()),
        )
        original = read_initial_create_original(
            connection,
            ContractRegistry(),
            **fixture["scope"],
            case_id=fixture["identity"]["case_id"],
        )
        assert original.receipt.canonical_bytes == first
        event = json.loads(original.event.canonical_bytes)
        assert event["summary"] == "Case created." and event["resource_refs"] == []
        assert (
            event["committed_at"] == json.loads(original.projection.canonical_bytes)["updated_at"]
        )


def ordered_advisory_key(database, kind):
    if kind == "foundation":
        return "aep.foundation.migration"
    return canonical_json(
        ["aep." + kind, database.service["deployment_id"], database.service["environment_id"]]
    ).decode()


def hold_advisory(connection, database, kind):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        (ordered_advisory_key(database, kind),),
    )


@contextmanager
def waiting_initial_writer(database, fixture, blocker):
    """Observe the real writer's wait; always release and join owned work."""
    ready = Event()
    pid = []

    def write():
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            pid.append(connection.info.backend_pid)
            ready.set()
            try:
                return call(connection, fixture)
            except psycopg.Error as error:
                return error.sqlstate

    with ThreadPoolExecutor(max_workers=1) as jobs:
        future = jobs.submit(write)
        try:
            assert ready.wait(2)
            wait_for_block(database, pid[0], blocker.info.backend_pid)
            yield pid[0], future
        finally:
            blocker.rollback()
            future.result(timeout=10)


def test_foundation_wait_precedes_every_protected_relation_access(database):
    fixture = seed(database)
    before = snapshot(database, fixture)
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as owner:
        hold_advisory(owner, database, "foundation")
        with waiting_initial_writer(database, fixture, owner) as (pid, future):
            locks = database.observe(
                "SELECT c.relname,l.mode,l.granted FROM pg_locks l "
                "JOIN pg_class c ON c.oid=l.relation "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE l.pid=%s AND n.nspname='aep' ORDER BY 1,2,3",
                (pid,),
            )
            assert locks == []
            assert snapshot(database, fixture) == before
            owner.commit()
            result = future.result(timeout=10)
    assert json.loads(result)["status"] == "applied"


def test_lifecycle_wait_does_not_hold_the_later_platform_lock(database):
    """Fixed custody-key contention only; no authentic source lease is claimed."""
    fixture = seed(database)
    before = snapshot(database, fixture)
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as owner:
        hold_advisory(owner, database, "lifecycle")
        with waiting_initial_writer(database, fixture, owner) as (_, future):
            for table in (
                "tenants",
                "sessions",
                "identity_providers",
                "principals",
                "access_projects",
                "commands",
            ):
                # A savepoint keeps the held lifecycle lock after each NOWAIT
                # refusal. The real writer already owns every earlier row.
                with pytest.raises(psycopg.errors.LockNotAvailable), owner.transaction():
                    owner.execute(
                        sql.SQL(
                            "SELECT tenant_id FROM aep.{} WHERE tenant_id=%s FOR UPDATE NOWAIT"
                        ).format(sql.Identifier(table)),
                        (fixture["scope"]["tenant_id"],),
                    )
            assert owner.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                (ordered_advisory_key(database, "local"),),
            ).fetchone() == (True,)
            assert snapshot(database, fixture) == before
            owner.commit()
            result = future.result(timeout=10)
    assert json.loads(result)["status"] == "applied"


def prepare_short_session_expiry(database, fixture, expires, kind):
    """Pretrial fixture bytes only; every expiry is fixed before writer entry."""
    tenant = fixture["scope"]["tenant_id"]
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        if kind == "current":
            connection.execute(
                "UPDATE aep.sessions SET expires_at=%s WHERE tenant_id=%s", (expires, tenant)
            )
            connection.execute(
                "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s",
                (expires, tenant),
            )
            return
        payload = copy.deepcopy(fixture["rows"][3]["record"])
        payload["initiating_authority"]["original_session_expires_at"] = expires.isoformat()
        command = copy.deepcopy(fixture["rows"][2]["record"])
        command["payload_digest"] = digest(payload)
        connection.execute(
            "UPDATE aep.command_inputs SET record=%s,canonical_bytes=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(payload), canonical_json(payload), tenant, command["command_id"]),
        )
        connection.execute(
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(command), tenant, command["command_id"]),
        )
        fixture["body"]["decision_digest"] = digest(
            {
                "schema_version": 1,
                "operation": "commit_initial_create",
                **fixture["scope"],
                **fixture["identity"],
                "generation": 1,
                "input_digest": command["payload_digest"],
                "transition_sequence": 1,
            }
        )


@pytest.mark.parametrize("expiry", ["current", "original"])
@pytest.mark.parametrize("waiting_on", ["foundation", "lifecycle", "session"])
def test_session_expiry_is_rechecked_after_actual_lock_wait(database, expiry, waiting_on):
    fixture = seed(database)
    expires = datetime.now(UTC) + timedelta(seconds=1)
    prepare_short_session_expiry(database, fixture, expires, expiry)
    before = snapshot(database, fixture)
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as owner:
        if waiting_on == "session":
            owner.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
                (fixture["scope"]["tenant_id"],),
            )
            owner.execute(
                "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s FOR UPDATE",
                (fixture["scope"]["tenant_id"],),
            )
        else:
            hold_advisory(owner, database, waiting_on)
        with waiting_initial_writer(database, fixture, owner) as (_, future):
            remaining = owner.execute(
                "SELECT extract(epoch FROM (%s-clock_timestamp()))", (expires,)
            ).fetchone()[0]
            assert 0 < remaining < 1
            Event().wait(float(remaining) + 0.01)
            assert owner.execute("SELECT clock_timestamp()>=%s", (expires,)).fetchone() == (True,)
            owner.commit()
            result = future.result(timeout=10)
    assert json.loads(result)["status"] == "expired"
    after = snapshot(database, fixture)
    assert len(after["case_application_heads"]) == len(after["case_transitions"]) == 1
    assert after["case_projections"] == after["case_events"] == []
    assert after["workflow_bindings"] == before["workflow_bindings"]
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == result
    assert snapshot(database, fixture) == after


@pytest.mark.parametrize("first", ["admission", "initial"])
def test_competing_later_admission_preserves_both_arrival_orders(database, first):
    fixture = seed(database)
    if first == "admission":
        with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as owner:
            later = admit_later_fixture(owner, fixture)
            with waiting_initial_writer(database, fixture, owner) as (_, future):
                owner.commit()
                result = future.result(timeout=10)
    else:
        ready = Event()
        pid = []

        def admit_competing():
            with psycopg.connect(
                make_conninfo(database.admin_url, dbname="application_db")
            ) as connection:
                pid.append(connection.info.backend_pid)
                ready.set()
                return admit_later_fixture(connection, fixture)

        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            result = call(connection, fixture)
            with ThreadPoolExecutor(max_workers=1) as jobs:
                future = jobs.submit(admit_competing)
                try:
                    assert ready.wait(2)
                    wait_for_block(database, pid[0], connection.info.backend_pid)
                    connection.commit()
                finally:
                    connection.rollback()
                later = future.result(timeout=10)
    assert json.loads(result)["status"] == "applied"
    before = snapshot(database, fixture)
    assert len(before["case_transitions"]) == len(before["case_events"]) == 1
    assert database.observe(
        "SELECT c.sequence,r.record->>'status',b.record->>'next_sequence' "
        "FROM aep.commands c JOIN aep.command_receipts r USING(tenant_id,application_project_id,command_id) "
        "JOIN aep.workflow_bindings b USING(tenant_id,application_project_id,workflow_binding_id) "
        "WHERE c.command_id=%s",
        (later["command_id"],),
    ) == [(2, "received", "3")]
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == result
    assert snapshot(database, fixture) == before


def test_committed_result_is_recovered_after_discarded_acknowledgment(database):
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        call(connection, fixture)  # Deliberately discard the returned bytes.
    before = snapshot(database, fixture)
    original = database.observe(
        "SELECT canonical_bytes FROM aep.case_transitions WHERE tenant_id=%s AND command_id=%s",
        (fixture["scope"]["tenant_id"], fixture["identity"]["command_id"]),
    )
    assert len(original) == 1
    with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
        assert call(connection, fixture) == bytes(original[0][0])
    assert snapshot(database, fixture) == before


def test_existing_wrong_order_body_is_refused_without_automatic_repair(database):
    """Schema ownership validates installed bytes; editing Python is no upgrade."""
    signature = "aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz)"
    with database.connect() as connection:
        definition = connection.execute(
            "SELECT pg_get_functiondef(to_regprocedure(%s))", (signature,)
        ).fetchone()[0]
        foundation = (
            "  PERFORM pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0));\n"
        )
        assert definition.count(foundation) == 1
        marker = "  -- Tenant/session/project and command precede lifecycle, then platform."
        assert definition.count(marker) == 1
        altered = definition.replace(foundation, "").replace(marker, foundation + marker)
        connection.execute(altered)
        for verify in (verify_schema, install_schema):
            with pytest.raises(ValueError, match="Initial Case schema"):
                verify(
                    connection,
                    database.bindings,
                    database.service,
                    deployment_id=database.service["deployment_id"],
                    environment_id=database.service["environment_id"],
                )
            assert connection.execute(
                "SELECT pg_get_functiondef(to_regprocedure(%s))", (signature,)
            ).fetchone() == (altered,)
        connection.rollback()
    with database.connect() as connection:
        verify_schema(
            connection,
            database.bindings,
            database.service,
            deployment_id=database.service["deployment_id"],
            environment_id=database.service["environment_id"],
        )
