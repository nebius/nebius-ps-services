"""Declared native message mechanics; no enrollment, installation or transport proof.

The isolated fixture installs the accepted current purpose CHECK declarations
and restores both exact originals. Data setup precedes each declared invocation.
The product entrypoint receives actual service login and peer scalar arguments;
no authority callback, outcome or principal is supplied to the writer.
"""

import copy
import hashlib
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.integration.backend import test_case_initial_application as original
from tests.unit.test_case_message_application_sql import wire_samples

from ai_support.cases.message_application_records import decision_digest
from ai_support.cases.message_application_schema import install_schema, verify_schema
from ai_support.contracts import canonical_json
from ai_support.deployment_control.worker_registration_purpose_schema import CONSTRAINTS

initial_database = original.database
pytestmark = pytest.mark.local_network


def audit(value):
    path = os.environ.get("AEP_MESSAGE_FIXTURE_EVIDENCE")
    if path:
        with Path(path).open("a") as stream:
            stream.write(json.dumps(value, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def database(initial_database):
    with initial_database.connect() as connection:
        install_schema(
            connection,
            initial_database.bindings,
            initial_database.service,
            deployment_id=initial_database.service["deployment_id"],
            environment_id=initial_database.service["environment_id"],
        )
    yield initial_database


def constraints(connection):
    return dict(
        connection.execute(
            "SELECT conname,pg_get_constraintdef(oid) FROM pg_catalog.pg_constraint "
            "WHERE conrelid='aep.case_worker_bindings'::regclass AND conname=ANY(%s)",
            ([name for name, _ in CONSTRAINTS],),
        ).fetchall()
    )


@pytest.fixture
def purpose_database(database):
    """Root-selected pretrial prerequisite; never a product enrollment transition."""
    url = make_conninfo(database.admin_url, dbname="application_db")
    with psycopg.connect(url) as connection:
        before = constraints(connection)
        assert set(before) == {name for name, _ in CONSTRAINTS}
        for name, definition in CONSTRAINTS:
            connection.execute(
                sql.SQL("ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT {}").format(
                    sql.Identifier(name)
                )
            )
            connection.execute(
                sql.SQL("ALTER TABLE aep.case_worker_bindings ADD CONSTRAINT {} ").format(
                    sql.Identifier(name)
                )
                + sql.SQL(definition)
            )
        changed = constraints(connection)
        audit(
            {
                "phase": "fixture-purpose-selected",
                "before": before,
                "after": changed,
                "before_sha256": hashlib.sha256(canonical_json(before)).hexdigest(),
                "after_sha256": hashlib.sha256(canonical_json(changed)).hexdigest(),
            }
        )
    try:
        yield database
    finally:
        with psycopg.connect(url) as connection:
            connection.execute("SET LOCAL session_replication_role=replica")
            connection.execute(
                "DELETE FROM aep.case_worker_bindings WHERE enrollment_record->>'operation'='commit_case_message'"
            )
            for name, definition in before.items():
                connection.execute(
                    sql.SQL("ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT {}").format(
                        sql.Identifier(name)
                    )
                )
                connection.execute(
                    sql.SQL("ALTER TABLE aep.case_worker_bindings ADD CONSTRAINT {} ").format(
                        sql.Identifier(name)
                    )
                    + sql.SQL(definition)
                )
        with psycopg.connect(url) as observer:
            assert constraints(observer) == before
            assert observer.execute(
                "SELECT count(*) FROM aep.case_worker_bindings WHERE enrollment_record->>'operation'='commit_case_message'"
            ).fetchone() == (0,)
        audit(
            {
                "phase": "fixture-purpose-restored",
                "sha256": hashlib.sha256(canonical_json(before)).hexdigest(),
                "message_rows": 0,
            }
        )


def call(connection, fixture, *, body=None):
    original.prologue(connection)
    return bytes(
        connection.execute(
            "SELECT aep.commit_case_message(%s,%s,%s,%s,%s)",
            (
                fixture["identity"]["case_id"],
                canonical_json(body or fixture["message_body"]),
                fixture["evidence"]["certificate_sha256"],
                fixture["peer_start"],
                fixture["peer_end"],
            ),
        ).fetchone()[0]
    )


def append_message(database, fixture, *, text="Exact human message", sequence=2):
    command = {
        **fixture["rows"][2]["record"],
        "command_id": "message-" + uuid.uuid4().hex,
        "sequence": sequence,
        "kind": "message",
    }
    payload = copy.deepcopy(fixture["rows"][3]["record"])
    request = {"generation": 1, "expected_objective_revision": 1, "message": text}
    payload.update(
        source_operation="messages_case",
        request=request,
        request_digest=original.digest(
            {
                "operation": "messages_case",
                "target": "/v1/cases/" + command["case_id"] + "/messages",
                "body": request,
            }
        ),
    )
    command.update(payload_ref=command["command_id"], payload_digest=original.digest(payload))
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        connection.execute(
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}',%s) WHERE tenant_id=%s AND workflow_binding_id=%s",
            (Jsonb(sequence + 1), fixture["scope"]["tenant_id"], command["workflow_binding_id"]),
        )
        original.insert(
            connection,
            "commands",
            {
                **fixture["scope"],
                "command_id": command["command_id"],
                "workflow_binding_id": command["workflow_binding_id"],
                "sequence": sequence,
                "record": command,
            },
        )
        original.insert(
            connection,
            "command_inputs",
            {
                **fixture["scope"],
                "command_id": command["command_id"],
                "input_kind": "case_message",
                "approval_id": None,
                "expected_version": None,
                "record": payload,
                "canonical_bytes": canonical_json(payload),
            },
        )
        original.insert(
            connection,
            "command_receipts",
            {
                **fixture["scope"],
                "command_id": command["command_id"],
                "record": {
                    **fixture["rows"][5]["record"],
                    "command_id": command["command_id"],
                    "sequence": sequence,
                    "status": "received",
                    "projection_version": 0,
                },
            },
        )
    fixture.update(
        message_command=command,
        message_payload=payload,
        message_body={
            "schema_version": 1,
            "command_id": command["command_id"],
            "workflow_binding_id": command["workflow_binding_id"],
            "transition_sequence": sequence,
            "decision_digest": decision_digest(command, sequence),
        },
    )
    return fixture


def seed(
    database, *, source_bound=False, initialize=True, message_purpose=True, initial_status="applied"
):
    fixture = original.seed(database, source_bound=source_bound)
    if initialize:
        if initial_status == "rejected":
            original.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
        elif initial_status == "expired":
            original.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{start_expires_at}',to_jsonb('2000-01-01T00:00:00Z'::text)) WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
        with psycopg.connect(database.service_urls["case_initial_writer"]) as connection:
            assert json.loads(original.call(connection, fixture))["status"] == initial_status
        if initial_status == "rejected":
            original.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.sessions SET revoked=false WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
    if message_purpose:
        enrollment = {**fixture["enrollment"], "operation": "commit_case_message"}
        evidence = copy.deepcopy(fixture["evidence"])
        evidence["enrollment_sha256"] = original.digest(enrollment)
        response = evidence["install_response"]
        response["credential_purpose"] = "commit_case_message"
        response["enrollment_digest"] = evidence["enrollment_sha256"]
        response["request_digest"] = original.digest(
            {
                "schema_version": 1,
                "operation": "install",
                "credential_purpose": "commit_case_message",
                "registration_id": enrollment["registration_id"],
                "pod_uid": enrollment["pod"]["uid"],
                "enrollment_digest": evidence["enrollment_sha256"],
                "issuer_trust_digest": evidence["issuer_trust_digest"],
                "expires_at": enrollment["expires_at"],
                "csr_sha256": evidence["csr_sha256"],
                "certificate_chain_digest": evidence["certificate_chain_digest"],
            }
        )
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_worker_bindings SET enrollment_record=%s,enrollment_bytes=%s,enrollment_sha256=%s,evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
            (
                Jsonb(enrollment),
                canonical_json(enrollment),
                original.digest(enrollment),
                Jsonb(evidence),
                canonical_json(evidence),
                original.digest(evidence),
                enrollment["registration_id"],
            ),
        )
        fixture.update(enrollment=enrollment, evidence=evidence)
    return append_message(database, fixture)


def snapshot(database, fixture):
    result = original.snapshot(database, fixture)
    result["case_messages"] = database.observe(
        "SELECT to_jsonb(t) FROM aep.case_messages t WHERE tenant_id=%s AND application_project_id=%s ORDER BY conversation_sequence",
        tuple(fixture["scope"].values()),
    )
    return result


@pytest.mark.parametrize(
    "login", ["runtime", "case_jira_producer", "effect_control", "case_initial_writer"]
)
def test_other_actual_logins_cannot_execute(database, login):
    url = (
        database.runtime_urls["application_db"]
        if login == "runtime"
        else database.service_urls[login]
    )
    with psycopg.connect(url) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT aep.commit_case_message('x','{}',repeat('a',64),now(),now())")


@pytest.mark.parametrize(
    "query",
    ["DELETE FROM aep.command_receipts", "SELECT aep.case_message_canonical('receipt','{}')"],
)
def test_command_control_has_no_direct_or_helper_privileges(database, query):
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(query)


def test_unchanged_catalog_initial_purpose_is_not_message_authority(database):
    fixture = seed(database, message_purpose=False)
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403"
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize("kind", tuple(wire_samples()))
@pytest.mark.parametrize("text", ["plain", 'quote"slash\\control\n', "é中😀\u2028\u2029"])
def test_closed_sql_bytes_match_python_oracle(database, kind, text):
    value = copy.deepcopy(wire_samples()[kind])
    for field in ("command_id", "case_id", "workflow_binding_id", "message"):
        if field in value:
            value[field] = text
    with database.connect() as connection:
        result = connection.execute(
            "SELECT aep.case_message_canonical(%s,%s)", (kind, Jsonb(value))
        ).fetchone()[0]
    assert bytes(result) == canonical_json(value)


def test_exact_catalog_and_acl_drift_refusal(database):
    with database.connect() as connection:
        verify_schema(
            connection,
            database.bindings,
            database.service,
            deployment_id=database.service["deployment_id"],
            environment_id=database.service["environment_id"],
        )
        connection.execute(
            "GRANT EXECUTE ON FUNCTION aep.case_message_canonical(text,jsonb) TO PUBLIC"
        )
        with pytest.raises(ValueError, match="Case message schema"):
            verify_schema(
                connection,
                database.bindings,
                database.service,
                deployment_id=database.service["deployment_id"],
                environment_id=database.service["environment_id"],
            )
        connection.rollback()


def test_actual_writer_commits_exact_original_and_replays(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        result = call(connection, fixture)
    assert json.loads(result)["status"] == "applied"
    before = snapshot(database, fixture)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        assert call(connection, fixture) == result
    assert snapshot(database, fixture) == before
    head = before["case_application_heads"][0][0]
    assert head["command_id"] == fixture["identity"]["command_id"]
    assert head["last_applied_sequence"] == 2 and head["projection_version"] == 2
    assert len(before["case_messages"]) == 2


def install_intent(fixture):
    enrollment, evidence = fixture["enrollment"], fixture["evidence"]
    return {
        "schema_version": 1,
        "operation": "install",
        "credential_purpose": "commit_case_message",
        "registration_id": enrollment["registration_id"],
        "pod_uid": enrollment["pod"]["uid"],
        "enrollment_digest": original.digest(enrollment),
        "issuer_trust_digest": evidence["issuer_trust_digest"],
        "expires_at": enrollment["expires_at"],
        "csr_sha256": evidence["csr_sha256"],
        "certificate_chain_digest": evidence["certificate_chain_digest"],
    }


def test_current_worker_bytes_and_install_preimage_are_exact(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with database.connect() as connection:
        for kind in ("enrollment", "evidence"):
            raw = bytes(
                connection.execute(
                    "SELECT aep.case_message_worker_bytes(%s,%s)", (kind, Jsonb(fixture[kind]))
                ).fetchone()[0]
            )
            assert raw == canonical_json(fixture[kind])
        raw = bytes(
            connection.execute(
                "SELECT aep.case_message_canonical('worker_install_intent',%s)",
                (Jsonb(install_intent(fixture)),),
            ).fetchone()[0]
        )
    assert raw == canonical_json(install_intent(fixture))
    assert (
        hashlib.sha256(raw).hexdigest() == fixture["evidence"]["install_response"]["request_digest"]
    )


@pytest.mark.parametrize("fault", ["missing", "initial", "unknown", "extra", "wrong_type"])
def test_current_worker_response_is_closed_and_purpose_exact(purpose_database, fault):
    database = purpose_database
    fixture = seed(database)
    evidence = copy.deepcopy(fixture["evidence"])
    response = evidence["install_response"]
    if fault == "missing":
        del response["credential_purpose"]
    elif fault == "extra":
        response["extra"] = True
    else:
        response["credential_purpose"] = {
            "initial": "commit_initial_create",
            "unknown": "arbitrary",
            "wrong_type": None,
        }[fault]
    before = snapshot(database, fixture)
    with database.connect() as connection, pytest.raises(psycopg.Error) as error:
        connection.execute(
            "SELECT aep.case_message_worker_bytes('evidence',%s)", (Jsonb(evidence),)
        )
    assert error.value.sqlstate == "P0403"
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize("fault", ["missing", "initial", "unknown", "extra"])
def test_install_preimage_cannot_drop_or_swap_purpose(purpose_database, fault):
    database = purpose_database
    fixture = seed(database)
    intent = install_intent(fixture)
    if fault == "missing":
        del intent["credential_purpose"]
    elif fault == "extra":
        intent["extra"] = True
    else:
        intent["credential_purpose"] = (
            "commit_initial_create" if fault == "initial" else "arbitrary"
        )
    before = snapshot(database, fixture)
    with database.connect() as connection, pytest.raises(psycopg.Error) as error:
        connection.execute(
            "SELECT aep.case_message_canonical('worker_install_intent',%s)", (Jsonb(intent),)
        )
    assert error.value.sqlstate == "P0503"
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing_response",
        "initial_response",
        "extra_response",
        "purpose_free_digest",
        "recomputed_initial_digest",
        "initial_enrollment",
    ],
)
def test_current_message_predicates_reject_recomputed_or_swapped_purpose(purpose_database, fault):
    from ai_support.cases.message_application_authority_sql import worker_record_checks

    database = purpose_database
    fixture = seed(database)
    enrollment, evidence = copy.deepcopy((fixture["enrollment"], fixture["evidence"]))
    intent = install_intent(fixture)
    if fault == "missing_response":
        del evidence["install_response"]["credential_purpose"]
    elif fault == "initial_response":
        evidence["install_response"]["credential_purpose"] = "commit_initial_create"
    elif fault == "extra_response":
        evidence["install_response"]["extra"] = True
    elif fault == "purpose_free_digest":
        del intent["credential_purpose"]
        evidence["install_response"]["request_digest"] = original.digest(intent)
    elif fault == "recomputed_initial_digest":
        intent["credential_purpose"] = "commit_initial_create"
        evidence["install_response"]["credential_purpose"] = "commit_initial_create"
        evidence["install_response"]["request_digest"] = original.digest(intent)
    elif fault == "initial_enrollment":
        enrollment["operation"] = "commit_initial_create"
        digest = original.digest(enrollment)
        evidence["enrollment_sha256"] = evidence["install_response"]["enrollment_digest"] = digest
        intent["enrollment_digest"] = digest
        evidence["install_response"]["request_digest"] = original.digest(intent)
    before = snapshot(database, fixture)
    # Evaluate the actual immutable SQL predicates on a declared tuple, without
    # writing a corrupted row or disabling any database constraint.
    with database.connect() as connection:
        predicate = connection.execute(
            sql.SQL(
                "SELECT ({}) IS TRUE FROM (SELECT %s::text registration_id,%s::text tenant_id,%s::text application_project_id,%s::jsonb enrollment_record,%s::text enrollment_sha256,%s::jsonb evidence_record) w"
            ).format(sql.SQL(worker_record_checks())),
            (
                enrollment["registration_id"],
                enrollment["tenant_id"],
                enrollment["application_project_id"],
                Jsonb(enrollment),
                original.digest(enrollment),
                Jsonb(evidence),
            ),
        ).fetchone()[0]
    assert predicate is (fault is None)
    if fault is not None:
        with pytest.raises(psycopg.errors.CheckViolation):
            original.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.case_worker_bindings SET enrollment_record=%s,enrollment_bytes=%s,enrollment_sha256=%s,evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
                (
                    Jsonb(enrollment),
                    canonical_json(enrollment),
                    original.digest(enrollment),
                    Jsonb(evidence),
                    canonical_json(evidence),
                    original.digest(evidence),
                    enrollment["registration_id"],
                ),
            )
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize("record", ["enrollment", "evidence"])
def test_current_writer_rejects_rehashed_noncanonical_worker_bytes(purpose_database, record):
    database = purpose_database
    fixture = seed(database)
    enrollment, evidence = copy.deepcopy((fixture["enrollment"], fixture["evidence"]))
    enrollment_raw = canonical_json(enrollment)
    if record == "enrollment":
        enrollment_raw = b" " + enrollment_raw
        digest = hashlib.sha256(enrollment_raw).hexdigest()
        evidence["enrollment_sha256"] = evidence["install_response"]["enrollment_digest"] = digest
        intent = install_intent(fixture)
        intent["enrollment_digest"] = digest
        evidence["install_response"]["request_digest"] = original.digest(intent)
    evidence_raw = canonical_json(evidence)
    if record == "evidence":
        evidence_raw = b" " + evidence_raw
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_worker_bindings SET enrollment_bytes=%s,enrollment_sha256=%s,evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
        (
            enrollment_raw,
            hashlib.sha256(enrollment_raw).hexdigest(),
            Jsonb(evidence),
            evidence_raw,
            hashlib.sha256(evidence_raw).hexdigest(),
            enrollment["registration_id"],
        ),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403"
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change,status",
    [
        ("revoked", "rejected"),
        ("expired", "expired"),
        ("no_chat", "rejected"),
        ("no_contribute", "rejected"),
        ("session_substitution", "rejected"),
        ("missing_session", "unavailable"),
    ],
)
def test_current_contributor_authority(purpose_database, change, status):
    database = purpose_database
    fixture = seed(database)
    tenant = fixture["scope"]["tenant_id"]
    session = fixture["message_payload"]["initiating_authority"]["session_hash"]
    if change in {"revoked", "expired", "session_substitution"}:
        if change == "session_substitution":
            with psycopg.connect(
                make_conninfo(database.admin_url, dbname="application_db")
            ) as connection:
                person = connection.execute(
                    "SELECT to_jsonb(p) FROM aep.principals p WHERE tenant_id=%s", (tenant,)
                ).fetchone()[0]
                person.update(principal_id="different-person", subject="different-subject")
                original.insert(connection, "principals", person)
        statement = {
            "revoked": "revoked=true",
            "expired": "expires_at=now()-interval '1 second'",
            "session_substitution": "principal_id='different-person'",
        }[change]
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.sessions SET " + statement + " WHERE tenant_id=%s AND session_hash=%s",
            (tenant, session),
        )
    elif change == "missing_session":
        original.fixture_mutation(
            database,
            fixture,
            "DELETE FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
            (tenant, session),
        )
    else:
        role = {
            "tenant_id": tenant,
            "role_id": "custom-" + change,
            "name": "Fixture restricted",
            "kind": "custom",
            "scope": "project",
            "revision": 1,
            "permissions": ["chat.use" if change == "no_contribute" else "case.contribute"],
        }
        with psycopg.connect(
            make_conninfo(database.admin_url, dbname="application_db")
        ) as connection:
            connection.execute("SET LOCAL session_replication_role=replica")
            original.insert(
                connection,
                "custom_access_roles",
                {
                    "tenant_id": tenant,
                    "role_id": role["role_id"],
                    "record": role,
                    "deleted": False,
                    "scope": "project",
                    "revision": 1,
                    "page_key": hashlib.sha256(role["role_id"].encode()).digest(),
                },
            )
            connection.execute(
                "UPDATE aep.role_assignments SET role_id=%s WHERE tenant_id=%s",
                (role["role_id"], tenant),
            )
    before = snapshot(database, fixture)
    if status == "unavailable":
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before
    else:
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            result = json.loads(call(connection, fixture))
        assert result["status"] == status
        assert result["reason_code"] == (
            "original_authority_expired" if status == "expired" else "original_authority_denied"
        )
        after = snapshot(database, fixture)
        for table in ("case_messages", "case_projections", "case_events"):
            assert after[table] == before[table]


@pytest.mark.parametrize(
    "change,status",
    [("revoked", "rejected"), ("expired", "unavailable"), ("retargeted", "unavailable")],
)
def test_current_original_source_grants(purpose_database, change, status):
    database = purpose_database
    fixture = seed(database, source_bound=True)
    records = fixture["records"]
    grant = copy.deepcopy(records["principal_grant"])
    if change == "revoked":
        grant["revoked_at"] = fixture["rows"][2]["record"]["received_at"]
    elif change == "expired":
        grant["expires_at"] = fixture["rows"][2]["record"]["received_at"]
    else:
        grant["source_reference_digest"] = "f" * 64
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_source_grants SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND subject_kind='principal'",
        (
            Jsonb(grant),
            canonical_json(grant),
            original.digest(grant),
            fixture["scope"]["tenant_id"],
        ),
    )
    before = snapshot(database, fixture)
    if status == "unavailable":
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before
    else:
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            assert json.loads(call(connection, fixture))["status"] == status
        assert snapshot(database, fixture)["case_messages"] == before["case_messages"]


def test_start_expiry_is_not_message_expiry(purpose_database):
    database = purpose_database
    fixture = seed(database)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{start_expires_at}',to_jsonb('2000-01-01T00:00:00Z'::text)) WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        assert json.loads(call(connection, fixture))["status"] == "applied"


def test_late_rollback_preserves_received_tuple(purpose_database):
    database = purpose_database
    fixture = seed(database)
    before = snapshot(database, fixture)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        assert json.loads(call(connection, fixture))["status"] == "applied"
        connection.rollback()
    assert snapshot(database, fixture) == before


def test_concurrent_cas_returns_one_original(purpose_database):
    database = purpose_database
    fixture = seed(database)

    def commit():
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            return call(connection, fixture)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: commit(), range(2)))
    assert results[0] == results[1]
    assert len(snapshot(database, fixture)["case_messages"]) == 2


def test_lost_reply_replay_does_not_redecide_human_but_cancellation_refuses(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        saved = call(connection, fixture)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET revoked=true,expires_at=now()-interval '1 second' WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    before = snapshot(database, fixture)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        assert call(connection, fixture) == saved
    assert snapshot(database, fixture) == before
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_fences SET record=jsonb_set(record,'{cancel_requested}','true') WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403"
    assert snapshot(database, fixture) == before


def test_applied_negative_applied_cursors_and_historical_replay(purpose_database):
    database = purpose_database
    fixture = seed(database)
    first = copy.deepcopy(fixture)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        saved = call(connection, fixture)
    append_message(database, fixture, sequence=3)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        middle = json.loads(call(connection, fixture))
    assert middle["status"] == "rejected" and middle["projection_version"] == 2
    append_message(database, fixture, sequence=4)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET revoked=false WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        final = json.loads(call(connection, fixture))
    assert final["status"] == "applied" and final["projection_version"] == 3
    before = snapshot(database, fixture)
    assert len(before["case_transitions"]) == 4 and len(before["case_messages"]) == 3
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        assert call(connection, first) == saved
    assert snapshot(database, fixture) == before


def rewrite_message(database, fixture):
    command = fixture["message_command"]
    payload = fixture["message_payload"]
    command["payload_digest"] = original.digest(payload)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.command_inputs SET record=%s,canonical_bytes=%s WHERE tenant_id=%s AND command_id=%s",
        (
            Jsonb(payload),
            canonical_json(payload),
            fixture["scope"]["tenant_id"],
            command["command_id"],
        ),
    )
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
        (Jsonb(command), fixture["scope"]["tenant_id"], command["command_id"]),
    )
    fixture["message_body"]["decision_digest"] = decision_digest(
        command, fixture["message_body"]["transition_sequence"]
    )


@pytest.mark.parametrize(
    "initial_status,human,status,reason",
    [
        ("rejected", "applied", "rejected", "initial_create_rejected"),
        ("expired", "applied", "expired", "initial_create_expired"),
        ("rejected", "expired", "expired", "original_authority_expired"),
        ("expired", "rejected", "rejected", "original_authority_denied"),
        ("rejected", "unavailable", None, None),
    ],
)
def test_negative_initial_outcome_precedence(
    purpose_database, initial_status, human, status, reason
):
    database = purpose_database
    fixture = seed(database, initial_status=initial_status)
    statement = {
        "rejected": "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s",
        "expired": "UPDATE aep.sessions SET expires_at=now()-interval '1 second' WHERE tenant_id=%s",
        "unavailable": "DELETE FROM aep.sessions WHERE tenant_id=%s",
    }.get(human)
    if statement:
        original.fixture_mutation(database, fixture, statement, (fixture["scope"]["tenant_id"],))
    before = snapshot(database, fixture)
    if status is None:
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before
    else:
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            result = json.loads(call(connection, fixture))
        assert (result["status"], result["reason_code"], result["projection_version"]) == (
            status,
            reason,
            0,
        )
        after = snapshot(database, fixture)
        for table in ("case_messages", "case_projections", "case_events"):
            assert after[table] == before[table]


def test_unresolved_initial_does_not_transition(purpose_database):
    database = purpose_database
    fixture = seed(database, initialize=False)
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503"
    assert snapshot(database, fixture) == before


@contextmanager
def waiting_writer(database, fixture, blocker):
    ready = Event()
    pids = []

    def write():
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            pids.append(connection.info.backend_pid)
            ready.set()
            try:
                return call(connection, fixture)
            except psycopg.Error as error:
                return error.sqlstate

    with ThreadPoolExecutor(max_workers=1) as jobs:
        future = jobs.submit(write)
        try:
            assert ready.wait(2)
            original.wait_for_block(database, pids[0], blocker.info.backend_pid)
            yield future
        finally:
            blocker.rollback()
            future.result(timeout=10)


@pytest.mark.parametrize("expiry", ["current", "original", "idle"])
@pytest.mark.parametrize("waiting_on", ["foundation", "lifecycle"])
def test_deadlines_rechecked_after_actual_wait(purpose_database, expiry, waiting_on):
    database = purpose_database
    fixture = seed(database)
    expires = datetime.now(UTC) + timedelta(seconds=1)
    if expiry == "current":
        original.prepare_short_session_expiry(database, fixture, expires, "current")
    elif expiry == "idle":
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s",
            (expires, fixture["scope"]["tenant_id"]),
        )
    else:
        fixture["message_payload"]["initiating_authority"]["original_session_expires_at"] = (
            expires.isoformat()
        )
        fixture["message_payload"]["expires_at"] = expires.isoformat()
        fixture["message_command"]["deadline"] = expires.isoformat()
        rewrite_message(database, fixture)
    before = snapshot(database, fixture)
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as owner:
        original.hold_advisory(owner, database, waiting_on)
        with waiting_writer(database, fixture, owner) as future:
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
    for table in ("case_messages", "case_projections", "case_events"):
        assert after[table] == before[table]


@pytest.mark.parametrize("remove", [False, True])
def test_shared_contributor_requires_current_audience_membership(purpose_database, remove):
    database = purpose_database
    fixture = seed(database)
    tenant = fixture["scope"]["tenant_id"]
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        person = connection.execute(
            "SELECT to_jsonb(p) FROM aep.principals p WHERE tenant_id=%s", (tenant,)
        ).fetchone()[0]
        person.update(principal_id="contributor", subject="contributor-subject")
        original.insert(connection, "principals", person)
        session = connection.execute(
            "SELECT to_jsonb(s) FROM aep.sessions s WHERE tenant_id=%s", (tenant,)
        ).fetchone()[0]
        session.update(
            principal_id="contributor", session_hash=original.digest("contributor-" + tenant)
        )
        original.insert(connection, "sessions", session)
        original.insert(
            connection,
            "session_activity",
            {
                "tenant_id": tenant,
                "session_hash": session["session_hash"],
                "idle_expires_at": session["expires_at"],
            },
        )
        group = "permissions-" + tenant
        original.insert(
            connection,
            "groups",
            {
                "tenant_id": tenant,
                "group_id": group,
                "name": "Permissions",
                "application_project_id": fixture["scope"]["application_project_id"],
                "revision": 1,
            },
        )
        original.insert(
            connection,
            "group_memberships",
            {"tenant_id": tenant, "group_id": group, "user_id": "contributor", "revision": 1},
        )
        assignment = connection.execute(
            "SELECT to_jsonb(a) FROM aep.role_assignments a WHERE tenant_id=%s", (tenant,)
        ).fetchone()[0]
        assignment.update(assignment_id="contributor-assignment", group_id=group)
        original.insert(connection, "role_assignments", assignment)
        if not remove:
            original.insert(
                connection,
                "group_memberships",
                {
                    "tenant_id": tenant,
                    "group_id": fixture["message_command"]["audience_id"],
                    "user_id": "contributor",
                    "revision": 1,
                },
            )
    fixture["message_command"]["principal_id"] = "contributor"
    fixture["message_payload"]["actor_principal_id"] = "contributor"
    fixture["message_payload"]["source_context"]["principal_id"] = "contributor"
    fixture["message_payload"]["initiating_authority"].update(
        principal_id="contributor", session_hash=session["session_hash"]
    )
    rewrite_message(database, fixture)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        result = json.loads(call(connection, fixture))
    assert result["status"] == ("rejected" if remove else "applied")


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
def test_admission_refusals_preserve_all_journal_rows(purpose_database, change, state):
    database = purpose_database
    fixture = seed(database)
    tenant = fixture["scope"]["tenant_id"]
    if change == "worker_revoked":
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=clock_timestamp() WHERE registration_id=%s",
            (fixture["enrollment"]["registration_id"],),
        )
    elif change == "wrong_digest":
        fixture["message_body"]["decision_digest"] = "f" * 64
    elif change == "wrong_case":
        fixture["identity"]["case_id"] = "invisible-case"
    elif change == "unknown_peer":
        fixture["evidence"]["certificate_sha256"] = "f" * 64
    elif change == "canceled":
        original.fixture_mutation(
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
        original.fixture_mutation(
            database, fixture, "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (tenant,)
        )
    elif change == "missing_c10":
        original.fixture_mutation(
            database,
            fixture,
            "DELETE FROM aep.case_registration_heads WHERE tenant_id=%s",
            (tenant,),
        )
    elif change == "missing_active":
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.configuration_publication_heads SET active_generation=NULL WHERE deployment_id=%s",
            (database.service["deployment_id"],),
        )
    elif change == "wrong_service":
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET service_role='model-gateway' WHERE registration_id=%s",
            (fixture["enrollment"]["registration_id"],),
        )
    elif change == "wrong_recovery":
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.local_platforms SET recovery_generation='changed-recovery' WHERE deployment_id=%s AND environment_id=%s",
            (database.service["deployment_id"], database.service["environment_id"]),
        )
    elif change == "wrong_build":
        observation = copy.deepcopy(fixture["records"]["observation"])
        observation["registration"]["worker_build_id"] = "different-qualified-build"
        observation["registration_digest"] = original.digest(observation["registration"])
        head = {**fixture["records"]["head"], "observation_digest": original.digest(observation)}
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_registration_observations SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
            (Jsonb(observation), canonical_json(observation), original.digest(observation), tenant),
        )
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_registration_heads SET observation_digest=%s,record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s",
            (
                original.digest(observation),
                Jsonb(head),
                canonical_json(head),
                original.digest(head),
                tenant,
            ),
        )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == state
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize("which", ["initial", "message"])
def test_each_original_source_identity_is_revalidated(purpose_database, which):
    database = purpose_database
    fixture = seed(database, source_bound=True)
    if which == "message":
        fixture["message_payload"]["source_context"]["source_binding"]["source_profile_id"] = (
            "retargeted"
        )
        rewrite_message(database, fixture)
    else:
        payload = copy.deepcopy(fixture["rows"][3]["record"])
        payload["source_context"]["source_binding"]["source_profile_id"] = "retargeted"
        command = {**fixture["rows"][2]["record"], "payload_digest": original.digest(payload)}
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.command_inputs SET record=%s,canonical_bytes=%s WHERE tenant_id=%s AND command_id=%s",
            (
                Jsonb(payload),
                canonical_json(payload),
                fixture["scope"]["tenant_id"],
                command["command_id"],
            ),
        )
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(command), fixture["scope"]["tenant_id"], command["command_id"]),
        )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503"
    assert snapshot(database, fixture) == before


def test_current_worker_revocation_precedes_saved_replay(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        call(connection, fixture)
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=now() WHERE registration_id=%s",
        (fixture["enrollment"]["registration_id"],),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0403"
    assert snapshot(database, fixture) == before


def test_incoming_scope_is_not_authority(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id','forged',true),set_config('aep.project_id','forged',true),set_config('aep.principal_id','forged',true)"
        )
        assert json.loads(call(connection, fixture))["status"] == "applied"


def test_predecessor_cannot_be_skipped(purpose_database):
    database = purpose_database
    fixture = seed(database)
    append_message(database, fixture, sequence=3)
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0409"
    assert snapshot(database, fixture) == before


def test_noncanonical_historical_receipt_refuses(purpose_database):
    database = purpose_database
    fixture = seed(database)
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        saved = call(connection, fixture)
    altered = json.dumps(json.loads(saved), indent=1).encode()
    original.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_transitions SET canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND command_id=%s",
        (
            altered,
            hashlib.sha256(altered).hexdigest(),
            fixture["scope"]["tenant_id"],
            fixture["message_command"]["command_id"],
        ),
    )
    before = snapshot(database, fixture)
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.Error) as error,
    ):
        call(connection, fixture)
    assert error.value.sqlstate == "P0503"
    assert snapshot(database, fixture) == before


def test_expiry_during_write_rolls_back_before_return(purpose_database):
    """A fixture-only delay observes the real final recheck; it supplies no result."""
    database = purpose_database
    fixture = seed(database)
    expires = datetime.now(UTC) + timedelta(seconds=0.5)
    original.prepare_short_session_expiry(database, fixture, expires, "current")
    name = "fixture_message_delay_" + uuid.uuid4().hex
    url = make_conninfo(database.admin_url, dbname="application_db")
    with psycopg.connect(url) as setup:
        setup.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN PERFORM pg_catalog.pg_sleep(0.8); RETURN NEW; END'"
            ).format(sql.Identifier(name))
        )
        setup.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
        setup.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE INSERT ON aep.case_messages FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(name), sql.Identifier(name))
        )
    audit({"phase": "fixture-delay-created", "name": name, "seconds": 0.8})
    before = snapshot(database, fixture)
    try:
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture)
        assert error.value.sqlstate == "P0503"
        assert error.value.diag.message_primary == "case_message_recheck"
        assert snapshot(database, fixture) == before
    finally:
        with psycopg.connect(url) as cleanup:
            cleanup.execute(
                sql.SQL("DROP TRIGGER {} ON aep.case_messages").format(sql.Identifier(name))
            )
            cleanup.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(name)))
        with psycopg.connect(url) as observer:
            assert observer.execute(
                "SELECT to_regprocedure(%s)", ("aep." + name + "()",)
            ).fetchone() == (None,)
            assert observer.execute(
                "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgname=%s", (name,)
            ).fetchone() == (0,)
        audit({"phase": "fixture-delay-absent", "name": name})


def test_exact_body_drift_is_refused_and_initial_catalog_is_preserved(database):
    with database.connect() as connection:
        original.verify_schema(
            connection,
            database.bindings,
            database.service,
            deployment_id=database.service["deployment_id"],
            environment_id=database.service["environment_id"],
        )
        body = connection.execute(
            "SELECT prosrc FROM pg_catalog.pg_proc WHERE oid='aep.case_message_canonical(text,jsonb)'::regprocedure"
        ).fetchone()[0]
        connection.execute(
            sql.SQL(
                "CREATE OR REPLACE FUNCTION aep.case_message_canonical(kind text,value jsonb) RETURNS bytea LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS {}"
            ).format(sql.Literal(body + "\n"))
        )
        with pytest.raises(ValueError, match="Case message schema"):
            verify_schema(
                connection,
                database.bindings,
                database.service,
                deployment_id=database.service["deployment_id"],
                environment_id=database.service["environment_id"],
            )
        connection.rollback()


def test_service_cannot_install_or_repair_catalog(database):
    with psycopg.connect(database.service_urls["case_command_control"]) as connection:
        connection.execute("SELECT 1")
        with pytest.raises(ValueError, match="Case message schema"):
            install_schema(
                connection,
                database.bindings,
                database.service,
                deployment_id=database.service["deployment_id"],
                environment_id=database.service["environment_id"],
            )


def distinct_message_source(database, fixture):
    """Two pretrial source originals make all four grant deadlines independent."""
    records = fixture["records"]
    binding = copy.deepcopy(records["binding"])
    binding["source_binding_id"] += "-message"
    principal = copy.deepcopy(records["principal_grant"])
    audience = copy.deepcopy(records["audience_grant"])
    for grant in (principal, audience):
        grant.update(
            source_binding_id=binding["source_binding_id"],
            source_binding_digest=original.digest(binding),
        )
    audience["member_grants"][0]["projection_digest"] = original.digest(principal)
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        for table, value in (
            ("case_source_bindings", binding),
            ("case_source_grants", principal),
            ("case_source_grants", audience),
        ):
            original.publish_record(connection, table, value)
    fixture["message_payload"]["source_context"].update(
        source_binding=binding, principal_grant=principal, audience_grant=audience
    )
    rewrite_message(database, fixture)
    return {
        (context, subject): grant
        for context, pair in (
            ("initial", (records["audience_grant"], records["principal_grant"])),
            ("message", (audience, principal)),
        )
        for subject, grant in zip(("audience", "principal"), pair, strict=True)
    }


@contextmanager
def delayed_later_source_check(database, *, delay_index):
    """Fixture-only timing, never an authority result or product state transition.

    A real message transition INSERT marks the post-write phase. Calls 2/3/4 delay a
    later grant after an earlier deadline was checked. Index 5 delays the
    final human-helper return after all four grants. Exact definitions are
    pinned, restored and independently verified before the fixture releases.
    """
    url = make_conninfo(database.admin_url, dbname="application_db")
    trigger = "fixture_source_expiry_" + uuid.uuid4().hex
    target = (
        "aep.case_message_human(jsonb,jsonb,jsonb,jsonb,jsonb,jsonb,text)"
        if delay_index == 5
        else "aep.case_message_authority_bytes(text,jsonb)"
    )
    wait = """
      IF clock_timestamp()>=current_setting('fixture.source_deadline')::timestamptz THEN
        RAISE EXCEPTION 'fixture_source_expired_before_delay'; END IF;
      RAISE NOTICE 'fixture_source_delay_started';
      PERFORM pg_sleep(extract(epoch FROM (current_setting('fixture.source_deadline')::timestamptz-clock_timestamp()))+0.02);
      RAISE NOTICE 'fixture_source_delay_completed';
    """
    with psycopg.connect(url) as setup:
        definition, body = setup.execute(
            "SELECT pg_get_functiondef(oid),prosrc FROM pg_catalog.pg_proc WHERE oid=to_regprocedure(%s)",
            (target,),
        ).fetchone()
        if delay_index == 5:
            before_exception, after_exception = body.rsplit("EXCEPTION", 1)
            prefix, suffix = before_exception.rsplit("\n  RETURN ", 1)
            changed_body = (
                prefix
                + "\n  IF current_setting('fixture.source_post_write',true)='1' THEN "
                + wait
                + " END IF;\n  RETURN "
                + suffix
                + "EXCEPTION"
                + after_exception
            )
        else:
            injected = (
                """
              IF kind='reference' AND current_setting('fixture.source_post_write',true)='1' THEN
                PERFORM set_config('fixture.source_check',((current_setting('fixture.source_check'))::integer+1)::text,true);
                IF current_setting('fixture.source_check')::integer="""
                + str(delay_index)
                + " THEN "
                + wait
                + " END IF; END IF;\n"
            )
            changed_body = body.replace("BEGIN", "BEGIN\n" + injected, 1)
        assert definition.count(body) == 1 and changed_body != body
        setup.execute(sql.SQL(definition.replace(body, changed_body, 1)))
        changed_definition = setup.execute(
            "SELECT pg_get_functiondef(to_regprocedure(%s))", (target,)
        ).fetchone()[0]
        setup.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN PERFORM set_config('fixture.source_post_write','1',true),set_config('fixture.source_check','0',true); RAISE NOTICE 'fixture_source_post_write'; RETURN NEW; END$$"
            ).format(sql.Identifier(trigger))
        )
        setup.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(trigger))
        )
        setup.execute(
            sql.SQL(
                "CREATE TRIGGER {} AFTER INSERT ON aep.case_transitions FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(trigger), sql.Identifier(trigger))
        )
    audit(
        {
            "phase": "fixture-source-delay-created",
            "target": target,
            "trigger": trigger,
            "before": definition,
            "after": changed_definition,
            "before_sha256": hashlib.sha256(definition.encode()).hexdigest(),
            "after_sha256": hashlib.sha256(changed_definition.encode()).hexdigest(),
            "delay_index": delay_index,
        }
    )
    try:
        yield
    finally:
        with psycopg.connect(url) as cleanup:
            cleanup.execute(sql.SQL(definition))
            cleanup.execute(
                sql.SQL("DROP TRIGGER {} ON aep.case_transitions").format(sql.Identifier(trigger))
            )
            cleanup.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(trigger)))
        with psycopg.connect(url) as observer:
            assert observer.execute(
                "SELECT pg_get_functiondef(to_regprocedure(%s))", (target,)
            ).fetchone() == (definition,)
            assert observer.execute(
                "SELECT to_regprocedure(%s)", ("aep." + trigger + "()",)
            ).fetchone() == (None,)
            assert observer.execute(
                "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgname=%s", (trigger,)
            ).fetchone() == (0,)
        audit(
            {
                "phase": "fixture-source-delay-restored",
                "target": target,
                "trigger": trigger,
                "sha256": hashlib.sha256(definition.encode()).hexdigest(),
            }
        )


@pytest.mark.parametrize("bound", ["expires_at", "max_age"])
@pytest.mark.parametrize("initial_status", ["applied", "rejected", "expired"])
@pytest.mark.parametrize(
    "context,subject,delay_index",
    [
        ("initial", "audience", 2),
        ("initial", "principal", 3),
        ("message", "audience", 4),
        ("message", "principal", 5),
    ],
)
def test_source_deadline_survives_later_post_write_check(
    purpose_database, context, subject, delay_index, initial_status, bound
):
    database = purpose_database
    fixture = seed(database, source_bound=True, initial_status=initial_status)
    grants = distinct_message_source(database, fixture)
    grant = copy.deepcopy(grants[context, subject])
    before = snapshot(database, fixture)
    notices = []
    with delayed_later_source_check(database, delay_index=delay_index):
        deadline = datetime.now(UTC) + timedelta(seconds=1.2)
        if bound == "expires_at":
            grant["expires_at"] = deadline.isoformat()
        else:
            age = min(
                fixture["records"]["source"]["max_acl_age_seconds"],
                fixture["records"]["policy"]["max_entitlement_age_seconds"],
            )
            grant["checked_at"] = (deadline - timedelta(seconds=age)).isoformat()
        original.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_source_grants SET record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND source_binding_id=%s AND subject_kind=%s",
            (
                Jsonb(grant),
                canonical_json(grant),
                original.digest(grant),
                fixture["scope"]["tenant_id"],
                grant["source_binding_id"],
                subject,
            ),
        )
        state = None
        observed = None
        try:
            with psycopg.connect(database.service_urls["case_command_control"]) as connection:
                connection.add_notice_handler(
                    lambda notice: (
                        notices.append(notice.message_primary)
                        if notice.message_primary.startswith("fixture_source_")
                        else None
                    )
                )
                connection.execute(
                    "SELECT set_config('fixture.source_deadline',%s,true)", (deadline.isoformat(),)
                )
                observed = json.loads(call(connection, fixture))["status"]
        except psycopg.Error as error:
            state = error.sqlstate
        after = snapshot(database, fixture)
        audit(
            {
                "phase": "fixture-source-expiry-observed",
                "context": context,
                "subject": subject,
                "bound": bound,
                "initial_status": initial_status,
                "delay_index": delay_index,
                "sqlstate": state,
                "returned_status": observed,
                "journal_unchanged": after == before,
                "notices": notices,
            }
        )
        assert notices == [
            "fixture_source_post_write",
            "fixture_source_delay_started",
            "fixture_source_delay_completed",
        ]
        assert state == "P0503", (state, observed)
        assert after == before
