"""Actual loader SQL over declared synthetic prerequisite C10/Case records.

The protected registrar and credential owner issue the loader credential. This
does not qualify genuine prerequisite issuance, installation or Kubernetes.
"""

import asyncio
import copy
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from cryptography.hazmat.primitives.serialization import Encoding
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.fixtures.lifecycle_identity import protected
from tests.fixtures.worker_registration import evidence, installer_objects
from tests.integration.backend import test_case_initial_application as initial
from tests.integration.backend import test_case_message_application as message
from tests.integration.backend.test_worker_loader_purpose import ObservedWorker
from tests.integration.test_worker_registration import revoke

from ai_support.cases import command_loader_records as records
from ai_support.cases import command_loader_schema as schema
from ai_support.cases import message_application_schema
from ai_support.cases.contracts import CaseIntakeSettings, CaseWorkflowRegistration
from ai_support.cases.service import Cases
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import worker_loader_purpose_migration as loader_purpose
from ai_support.deployment_control import worker_registration_purpose_migration as purpose
from ai_support.deployment_control.current_worker_purposes import purpose_from_operation
from ai_support.deployment_control.inputs import leaf
from ai_support.domain import Domain

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    generator = initial.database.__wrapped__()
    resource = next(generator)
    try:
        with resource.connect() as connection:
            message_application_schema.install_schema(
                connection,
                resource.bindings,
                resource.service,
                deployment_id=resource.service["deployment_id"],
                environment_id=resource.service["environment_id"],
            )
        with resource.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            runtime = resource.bindings["application"]["runtime_role"]
            purpose.migrate_case_worker_purposes(connection, runtime)
            loader_purpose.migrate_case_worker_loader(connection, runtime)
            schema.install_schema(
                connection,
                resource.bindings,
                resource.service,
                deployment_id=resource.service["deployment_id"],
                environment_id=resource.service["environment_id"],
            )
        evidence(
            {
                "kind": "loader_prerequisite_setup",
                "synthetic_originals": True,
                "genuine_installation": False,
            }
        )
        yield resource
    finally:
        generator.close()


@contextmanager
def enrolled(database, fixture, operation="load_case_commands", *, issuer=None):
    """Real credential ceremony; only external issuer/cluster facts are fixtures."""
    directory = None
    try:
        # The Go worker refuses symlinks in every ancestor of a protected file.
        # Choose the physical parent before creating any fixture material.
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="aep-loader-service-", dir=parent) as temporary:
            directory = Path(temporary)
            directory.chmod(0o700)
            source = fixture["enrollment"]
            overrides = {
                name: source[name]
                for name in (
                    "tenant_id",
                    "application_project_id",
                    "deployment_id",
                    "environment_id",
                    "cluster_binding",
                    "temporal_namespace",
                    "worker_deployment_name",
                    "worker_build_id",
                    "release_manifest_digest",
                    "configuration_digest",
                    "recovery_generation",
                )
            }
            overrides["operation"] = operation
            protocol = ObservedWorker(directory, database, overrides)
            if issuer is not None:
                protocol.issuer = issuer
            protocol.private = directory / purpose_from_operation(operation).directory_name
            protocol.installer["release_manifest_digest"] = (
                "sha256:" + source["release_manifest_digest"]
            )
            protocol.installer_objects = installer_objects.api_objects(protocol.installer)
            protected(protocol.installer_file, canonical_json(protocol.installer))
            evidence({"kind": "protocol", "directory": str(directory)})

            async def register():
                async with protocol.running():
                    prepared = await protocol.prepare()
                    assert prepared.get("credential_purpose", "commit_initial_create") == operation
                    receipt = await protocol.register()
                    assert await protocol.register() == receipt
                    assert protocol.counts() == (1, 1, 1)

            try:
                asyncio.run(register())
                protocol.peer = leaf(protocol.certificate.public_bytes(Encoding.DER))
                yield protocol
            finally:
                assert protocol.server is None or protocol.closed
    finally:
        if directory is not None:
            evidence(
                {
                    "kind": "protocol_closed",
                    "directory": str(directory),
                    "absent": not directory.exists(),
                }
            )


def request_for(fixture, **changes):
    return {
        "schema_version": 1,
        "workflow_binding_id": fixture["identity"]["workflow_binding_id"],
        "after_sequence": 0,
        "limit": 100,
        **changes,
    }


def call(connection, fixture, protocol, request=None, case_id=None):
    request = request_for(fixture) if request is None else request
    initial.prologue(connection)
    result = bytes(
        connection.execute(
            records.SQL,
            (
                case_id or fixture["identity"]["case_id"],
                canonical_json(request),
                protocol.peer.fingerprint,
                protocol.peer.not_before,
                protocol.peer.not_after,
            ),
        ).fetchone()[0]
    )
    records.decode_response(result, request, case_id or fixture["identity"]["case_id"])
    return result


def snapshot(database, fixture):
    result = message.snapshot(database, fixture)
    for table in ("commands", "command_inputs", "case_fences", "command_handoffs"):
        result[table] = database.observe(
            sql.SQL(
                "SELECT to_jsonb(t) FROM aep.{} t WHERE tenant_id=%s AND application_project_id=%s ORDER BY to_jsonb(t)::text"
            )
            .format(sql.Identifier(table))
            .as_string(),
            tuple(fixture["scope"].values()),
        )
    return result


def test_genuine_loader_registration_reads_ordered_references_without_business_writes(database):
    fixture = message.seed(database)
    with enrolled(database, fixture) as protocol:
        before = snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            raw = call(connection, fixture, protocol)
            assert call(connection, fixture, protocol) == raw
        value = json.loads(raw)
        assert [item["sequence"] for item in value["commands"]] == [1, 2]
        assert value["through_sequence"] == value["high_watermark"] == 2 and not value["has_more"]
        assert {item["command_id"] for item in value["commands"]} == {
            fixture["identity"]["command_id"],
            fixture["message_command"]["command_id"],
        }
        assert value["tenant_id"] == fixture["scope"]["tenant_id"]
        assert (
            value["workflow_id"]
            == database.observe(
                "SELECT record->>'workflow_id' FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
                (fixture["scope"]["tenant_id"], fixture["identity"]["workflow_binding_id"]),
            )[0][0]
        )
        assert snapshot(database, fixture) == before


@pytest.mark.parametrize("operation", ["commit_initial_create", "commit_case_message"])
def test_actual_other_purpose_credentials_cannot_disclose(database, operation):
    fixture = message.seed(database)
    with enrolled(database, fixture, operation) as protocol:
        before = snapshot(database, fixture)
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture, protocol)
        assert error.value.sqlstate == "P0403"
        assert snapshot(database, fixture) == before


@pytest.mark.parametrize("change", ["case", "binding", "cursor", "build", "recovery", "revoked"])
def test_scope_cursor_and_current_checks_fail_closed(database, change):
    fixture = message.seed(database)
    with enrolled(database, fixture) as protocol:
        request = request_for(fixture)
        case_id = None
        if change == "case":
            case_id = "invisible-case"
        elif change == "binding":
            request["workflow_binding_id"] = "invisible-binding"
        elif change == "cursor":
            request["after_sequence"] = 2
        elif change == "build":
            initial.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{worker_build_id}','\"other\"') WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
        elif change == "recovery":
            initial.fixture_mutation(
                database,
                fixture,
                "UPDATE aep.local_platforms SET recovery_generation='other' WHERE deployment_id=%s AND environment_id=%s",
                (database.service["deployment_id"], database.service["environment_id"]),
            )
        else:
            assert revoke(protocol)["revision"] == 2
        before = snapshot(database, fixture)
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture, protocol, request=request, case_id=case_id)
        assert error.value.sqlstate in {"P0403", "P0404", "P0409", "P0503"}
        assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "login", ["runtime", "case_initial_writer", "case_jira_producer", "effect_control"]
)
def test_actual_unselected_logins_cannot_execute_loader(database, login):
    url = (
        database.runtime_urls["application_db"]
        if login == "runtime"
        else database.service_urls[login]
    )
    with psycopg.connect(url) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT aep.load_case_commands('x','{}',repeat('a',64),now(),now())")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM aep.commands",
        "DELETE FROM aep.command_receipts",
        "SELECT aep.case_loader_canonical('request','{}')",
    ],
)
def test_actual_service_has_no_direct_table_or_helper_privilege(database, query):
    with (
        psycopg.connect(database.service_urls["case_command_control"]) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(query)


def test_exact_catalog_replay_and_public_execute_drift_refusal(database):
    with database.connect() as connection:
        values = dict(
            deployment_id=database.service["deployment_id"],
            environment_id=database.service["environment_id"],
        )
        schema.install_schema(connection, database.bindings, database.service, **values)
        connection.execute(
            "GRANT EXECUTE ON FUNCTION aep.load_case_commands(text,bytea,text,timestamptz,timestamptz) TO PUBLIC"
        )
        with pytest.raises(ValueError, match="loader schema"):
            schema.verify_schema(connection, database.bindings, database.service, **values)
        connection.rollback()


@pytest.mark.parametrize("change", ["suspended_human", "expired_human", "expired_command"])
def test_expired_or_suspended_originals_remain_ordered_for_commit_resolution(database, change):
    fixture = message.seed(database)
    tenant = fixture["scope"]["tenant_id"]
    if change == "suspended_human":
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s",
            (tenant,),
        )
    elif change == "expired_human":
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE tenant_id=%s",
            (tenant,),
        )
    else:
        command = copy.deepcopy(fixture["message_command"])
        command["deadline"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(command), tenant, command["command_id"]),
        )
    with enrolled(database, fixture) as protocol:
        before = snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            value = json.loads(call(connection, fixture, protocol))
        assert [item["sequence"] for item in value["commands"]] == [1, 2]
        assert value["commands"][1]["command_id"] == fixture["message_command"]["command_id"]
        assert snapshot(database, fixture) == before


@pytest.mark.parametrize("change", ["gap", "unsupported", "digest"])
def test_missing_unsupported_or_malformed_commands_never_become_empty_success(database, change):
    fixture = message.seed(database)
    if change == "gap":
        message.append_message(database, fixture, sequence=4)
    else:
        item = copy.deepcopy(fixture["message_command"])
        item["kind" if change == "unsupported" else "payload_digest"] = (
            "cancel" if change == "unsupported" else "0" * 64
        )
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(item), fixture["scope"]["tenant_id"], item["command_id"]),
        )
    with enrolled(database, fixture) as protocol:
        before = snapshot(database, fixture)
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(connection, fixture, protocol)
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before


def test_count_and_encoded_byte_pages_preserve_immutable_prefix(database):
    fixture = message.seed(database)
    # Declared pretrial size boundary, not product admission or changed limits.
    for sequence in range(3, 101):
        identifier = str(sequence).zfill(4) + "x" * 500
        with patch.object(message.uuid, "uuid4", return_value=SimpleNamespace(hex=identifier)):
            message.append_message(database, fixture, sequence=sequence)
    with enrolled(database, fixture) as protocol:
        before = snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as connection:
            raw = call(connection, fixture, protocol)
            value = json.loads(raw)
            assert len(raw) <= 65536 and 2 < len(value["commands"]) < 100 and value["has_more"]
            assert (
                value["through_sequence"] == len(value["commands"])
                and value["high_watermark"] == 100
            )
            assert call(connection, fixture, protocol) == raw
            one = json.loads(call(connection, fixture, protocol, request_for(fixture, limit=1)))
            assert (
                one["commands"] == value["commands"][:1]
                and one["through_sequence"] == 1
                and one["has_more"]
            )
        assert snapshot(database, fixture) == before


def test_concurrent_actual_message_admission_waits_for_captured_watermark(database):
    fixture = message.seed(database)
    registration = fixture["rows"][3]["record"]["registration"]
    settings = CaseIntakeSettings(
        (CaseWorkflowRegistration.from_mapping(registration),),
        registration["deployment_id"],
        registration["environment_id"],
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
    case = Cases(domain, settings)
    writer_pid = []

    def admit():
        with database.connect(runtime=True) as connection:
            writer_pid.append(connection.info.backend_pid)
            scope = fixture["scope"]
            connection.execute(
                "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
                tuple(scope.values()),
            )
            authority = domain.current_project_authority(
                connection,
                scope["tenant_id"],
                fixture["rows"][3]["record"]["initiating_authority"]["session_hash"],
                scope["application_project_id"],
                content=True,
            )
            session = {
                "tenant_id": authority.current_session.tenant_id,
                "principal_id": authority.current_session.principal_id,
                "access_state": authority.access_state,
                "authorization_revision": authority.tenant_authorization_revision,
                "project_permissions": {
                    "application_project_id": authority.application_project_id,
                    "permissions": sorted(authority.project_permissions),
                },
                "expires_at": authority.current_session.expires_at.isoformat(),
            }
            value = {
                "generation": 1,
                "expected_objective_revision": 1,
                "message": "Concurrent actual admission",
            }
            return case.produce_message(
                connection,
                session,
                fixture["identity"]["case_id"],
                value,
                initial.digest(value),
                current_authority=authority,
            )

    with enrolled(database, fixture) as protocol:
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as reader,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            first = json.loads(call(reader, fixture, protocol))
            future = pool.submit(admit)
            deadline = time.monotonic() + 2
            blocked = False
            try:
                while time.monotonic() < deadline and not future.done():
                    if writer_pid:
                        # The ordinary table observer cannot inspect another
                        # login's wait event. This exact-PID stats observation
                        # uses fixture-admin read-only custody, never its writer.
                        with psycopg.connect(
                            make_conninfo(database.admin_url, dbname="application_db")
                        ) as observer:
                            observer.execute("SET TRANSACTION READ ONLY")
                            blocked = observer.execute(
                                "SELECT wait_event_type='Lock' FROM pg_stat_activity WHERE pid=%s",
                                (writer_pid[0],),
                            ).fetchone() == (True,)
                        if blocked:
                            break
                    time.sleep(0.01)
                if future.done():
                    future.result()
                assert blocked and not future.done()
            finally:
                reader.commit()
            produced = future.result(timeout=5)
            assert produced[0] == 202 and produced[1]["command_id"]
        before = snapshot(database, fixture)
        with psycopg.connect(database.service_urls["case_command_control"]) as reader:
            second = json.loads(call(reader, fixture, protocol))
        assert first["high_watermark"] == 2 and second["high_watermark"] == 3
        assert second["commands"][:2] == first["commands"]
        assert snapshot(database, fixture) == before


def test_actual_other_tenant_case_is_invisible_to_loader(database):
    other = message.seed(database)
    fixture = message.seed(database)
    with enrolled(database, fixture) as protocol:
        before = (snapshot(database, fixture), snapshot(database, other))
        assert database.observe(
            "SELECT count(*) FROM aep.case_fences WHERE case_id=%s", (other["identity"]["case_id"],)
        ) == [(1,)]
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            call(
                connection,
                fixture,
                protocol,
                request=request_for(other),
                case_id=other["identity"]["case_id"],
            )
        assert error.value.sqlstate == "P0404"
        assert (snapshot(database, fixture), snapshot(database, other)) == before


@pytest.mark.parametrize("form", ["relative", "second60"])
def test_sql_refuses_non_wire_deadline_before_disclosing_reference(database, form):
    fixture = message.seed(database)
    command = copy.deepcopy(fixture["message_command"])
    # PostgreSQL accepts this relative timestamp; the closed wire does not.
    command["deadline"] = (
        "now" if form == "relative" else datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:60Z")
    )
    initial.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
        (Jsonb(command), fixture["scope"]["tenant_id"], command["command_id"]),
    )
    with enrolled(database, fixture) as protocol:
        before = snapshot(database, fixture)
        with (
            psycopg.connect(database.service_urls["case_command_control"]) as connection,
            pytest.raises(psycopg.Error) as error,
        ):
            # Direct SQL proves refusal at its owner, without the Python decoder.
            initial.prologue(connection)
            connection.execute(
                records.SQL,
                (
                    fixture["identity"]["case_id"],
                    canonical_json(request_for(fixture)),
                    protocol.peer.fingerprint,
                    protocol.peer.not_before,
                    protocol.peer.not_after,
                ),
            ).fetchone()
        assert error.value.sqlstate == "P0503"
        assert snapshot(database, fixture) == before
