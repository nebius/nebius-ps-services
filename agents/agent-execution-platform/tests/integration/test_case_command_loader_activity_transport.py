"""Built Go SDK loader -> local mTLS -> protected loader SQL component proof.

Pretrial C10/configuration/Case records and Kubernetes responder are synthetic
prerequisites. Protected loader preparation/installation/registration, actual
peer, service login, SQL checks/locks and cleanup are real. This is not genuine
current-original issuance, installed-product startup or server cancellation proof.
"""

import asyncio
import copy
import fcntl
import hashlib
import json
import os
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.fixtures.lifecycle_identity import protected
from tests.integration import test_case_command_loader_transport as mounted
from tests.integration import test_case_message_application_transport as transport
from tests.integration.backend import test_case_command_loader as backend
from tests.integration.backend import test_case_initial_application as initial
from tests.integration.backend import test_case_message_application as message

from ai_support.cases import command_loader_records as records
from ai_support.cases.contracts import CaseIntakeSettings, CaseWorkflowRegistration
from ai_support.cases.service import Cases
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import Domain

pytestmark = pytest.mark.local_network
database = backend.database


def pin(path):
    return {"Path": str(path), "SHA256": hashlib.sha256(path.read_bytes()).hexdigest()}


@pytest.fixture
def component(database):
    binary = os.environ.get("AEP_CASE_LOADER_ACTIVITY_BINARY")
    if not binary:
        pytest.skip("requires declared compiled Go SDK loader component")
    assert Path(binary).is_file()
    predecessor = initial.predecessor_records

    def configured(**kwargs):
        value = predecessor(**kwargs)
        value["settings"]["registrations"][0]["temporal_namespace"] = "default-test-namespace"
        return value

    with patch.object(initial, "predecessor_records", configured):
        fixture = message.seed(database, message_purpose=False)
    with backend.enrolled(database, fixture) as protocol:
        original = {
            "Enrollment": pin(protocol.worker_file),
            "IssuerCA": pin(protocol.issuer.path),
            "BackendCA": pin(protocol.issuer.path),
            "CredentialDirectory": str(protocol.private),
            "PodUID": protocol.expected["pod"]["uid"],
        }
        activity_input = {
            "schema_version": 1,
            **fixture["scope"],
            "case_id": fixture["identity"]["case_id"],
            "workflow_binding_id": fixture["identity"]["workflow_binding_id"],
            "generation": 1,
            "temporal_namespace": protocol.expected["temporal_namespace"],
            "workflow_id": fixture["rows"][6]["record"]["workflow_id"],
            "after_sequence": 0,
            "limit": 100,
        }
        yield SimpleNamespace(
            fixture=fixture,
            protocol=protocol,
            original=original,
            input=activity_input,
            binary=binary,
            root=protocol.private.parent,
        )


def invoke(component, listener, *, activity_input=None, signal=None, before=False):
    stem = uuid.uuid4().hex
    endpoint = protected(
        component.root / (stem + "-endpoint.json"),
        canonical_json(
            {
                "schema_version": 1,
                "origin": f"https://localhost:{listener.port}",
                "server_name": "localhost",
            }
        ),
    )
    output, cancel = (component.root / (stem + suffix) for suffix in (".result", ".cancel"))
    manifest = protected(
        component.root / (stem + ".json"),
        canonical_json(
            {
                "Original": {**component.original, "Endpoint": pin(endpoint)},
                "Input": activity_input or component.input,
                "Output": str(output),
                "Cancel": str(cancel),
                "CancelBefore": before,
            }
        ),
    )
    child = subprocess.Popen(
        [component.binary, "-test.run=^TestLoaderActivityTransportComponent$", "-test.timeout=30s"],
        env=dict(os.environ, AEP_CASE_LOADER_ACTIVITY_FIXTURE=str(manifest)),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    transport.evidence({"phase": "loader_activity_child", "pid": child.pid})
    try:
        if signal is not None:
            assert signal.wait(8), "declared SQL boundary not reached"
            protected(cancel, b"cancel\n")
        log, _ = child.communicate(timeout=35)
        assert child.returncode == 0, log.decode(errors="replace")
        result = json.loads(output.read_bytes())
        assert result["CustodyReleased"] and result["HeartbeatDetails"] == 0
        return result
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=10)
        transport.evidence(
            {
                "phase": "loader_activity_child_joined",
                "pid": child.pid,
                "returncode": child.returncode,
            }
        )


def released(component, listener, database):
    transport.wait_for(lambda: not listener.app._command_control._active)
    transport.settled(database)
    with (component.protocol.private / ".lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(lock, fcntl.LOCK_UN)


def batch(result, component, *, request=None):
    assert not result["OpenRefused"] and not result["Unavailable"] and not result["Canceled"]
    assert result["Heartbeats"] >= 1
    return records.decode_response(
        canonical_json(result["Batch"]),
        request or backend.request_for(component.fixture),
        component.fixture["identity"]["case_id"],
    )


def unavailable(result):
    assert result["Unavailable"] and not result["Canceled"]
    assert result["Batch"]["schema_version"] == 0 and result["Batch"]["commands"] is None


def test_sdk_loader_real_sql_replay_shared_message_pool_and_no_writes(database, component):
    fixture = component.fixture
    with backend.enrolled(
        database, fixture, "commit_case_message", issuer=component.protocol.issuer
    ) as writer:
        configuration = transport.configuration_state(database)
        before = backend.snapshot(database, fixture)
        with mounted.mounted(database, component.protocol, writer) as listener:
            first = batch(invoke(component, listener), component)
            assert [item["sequence"] for item in first["commands"]] == [1, 2]
            assert batch(invoke(component, listener), component) == first
            assert backend.snapshot(database, fixture) == before
            with listener.client(mounted.certificate(writer)) as client:
                assert transport.request(client, fixture)[0] == 200
            committed = backend.snapshot(database, fixture)
            assert batch(invoke(component, listener), component) == first
            empty_input = {**component.input, "after_sequence": 2}
            empty = batch(
                invoke(component, listener, activity_input=empty_input),
                component,
                request=backend.request_for(fixture, after_sequence=2),
            )
            assert (
                empty["commands"] == []
                and empty["high_watermark"] == empty["through_sequence"] == 2
            )
            assert backend.snapshot(database, fixture) == committed
            assert transport.configuration_state(database) == configuration
            released(component, listener, database)


@pytest.mark.parametrize("size", ["count", "bytes"])
def test_sdk_loader_python_go_full_page_parity_and_byte_cutoff(database, component, size):
    fixture = component.fixture
    for sequence in range(3, 101):
        if size == "bytes":
            identifier = str(sequence).zfill(4) + "x" * 500
            with patch.object(message.uuid, "uuid4", return_value=SimpleNamespace(hex=identifier)):
                message.append_message(database, fixture, sequence=sequence)
        else:
            message.append_message(database, fixture, sequence=sequence)
    # An expired reference is still returned unchanged; it is not filtered.
    command = copy.deepcopy(fixture["message_command"])
    command["deadline"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    initial.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
        (Jsonb(command), fixture["scope"]["tenant_id"], command["command_id"]),
    )
    before = backend.snapshot(database, fixture)
    with mounted.mounted(database, component.protocol) as listener:
        value = batch(invoke(component, listener), component)
        with listener.client(mounted.certificate(component.protocol)) as client:
            status, raw, _ = mounted.request(client, fixture)
            assert status == 200 and canonical_json(value) == raw and len(raw) > 4096
        assert value["high_watermark"] == 100
        if size == "count":
            assert len(value["commands"]) == 100 and not value["has_more"]
            assert value["commands"][-1]["deadline"] == command["deadline"]
        else:
            assert 2 < len(value["commands"]) < 100 and value["has_more"] and len(raw) <= 65536
        one_input = {**component.input, "limit": 1}
        one = batch(
            invoke(component, listener, activity_input=one_input),
            component,
            request=backend.request_for(fixture, limit=1),
        )
        assert one["commands"] == value["commands"][:1] and one["has_more"]
        released(component, listener, database)
    assert backend.snapshot(database, fixture) == before


@pytest.mark.parametrize("change", ["cursor", "gap", "unsupported"])
def test_sdk_loader_refusals_never_become_empty_success(database, component, change):
    fixture = component.fixture
    activity_input = dict(component.input)
    if change == "cursor":
        activity_input["after_sequence"] = 2
    elif change == "gap":
        message.append_message(database, fixture, sequence=4)
    else:
        command = {**fixture["message_command"], "kind": "cancel"}
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.commands SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(command), fixture["scope"]["tenant_id"], command["command_id"]),
        )
    before = backend.snapshot(database, fixture)
    with mounted.mounted(database, component.protocol) as listener:
        unavailable(invoke(component, listener, activity_input=activity_input))
        released(component, listener, database)
    assert backend.snapshot(database, fixture) == before


def test_sdk_loader_lost_reply_has_one_attempt_and_immutable_retry(
    database, component, monkeypatch
):
    execute, calls = psycopg.AsyncConnection.execute, []

    async def lose_reply(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == records.SQL:
            calls.append(connection)
        if query == "COMMIT":
            raise psycopg.OperationalError("declared lost loader reply")
        return result

    before = backend.snapshot(database, component.fixture)
    with mounted.mounted(database, component.protocol) as listener:
        with monkeypatch.context() as fault:
            fault.setattr(psycopg.AsyncConnection, "execute", lose_reply)
            unavailable(invoke(component, listener))
            released(component, listener, database)
        assert len(calls) == 1
        first = batch(invoke(component, listener), component)
        assert batch(invoke(component, listener), component) == first
        released(component, listener, database)
    assert backend.snapshot(database, component.fixture) == before


@pytest.mark.parametrize("phase", ["before", "sql"])
def test_sdk_loader_local_cancellation_joins_heartbeat_connection_and_sql(
    database, component, monkeypatch, phase
):
    execute, reached, calls = psycopg.AsyncConnection.execute, threading.Event(), []

    async def barrier(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == records.SQL:
            calls.append(connection)
            reached.set()
            await asyncio.sleep(60)
        return result

    before = backend.snapshot(database, component.fixture)
    with mounted.mounted(database, component.protocol) as listener:
        with monkeypatch.context() as fault:
            fault.setattr(psycopg.AsyncConnection, "execute", barrier)
            result = invoke(
                component,
                listener,
                before=phase == "before",
                signal=reached if phase == "sql" else None,
            )
            assert (
                result["Canceled"]
                and not result["Unavailable"]
                and result["Batch"]["commands"] is None
            )
            released(component, listener, database)
        assert len(calls) == (phase == "sql")
    assert backend.snapshot(database, component.fixture) == before


def admit(database, fixture, writer_pid):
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


def test_sdk_loader_concurrent_admission_captures_watermark_and_retry_overlap(
    database, component, monkeypatch
):
    execute, reached, release = (
        psycopg.AsyncConnection.execute,
        threading.Event(),
        threading.Event(),
    )

    async def barrier(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == records.SQL:
            reached.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        return result

    with (
        mounted.mounted(database, component.protocol) as listener,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        with monkeypatch.context() as fault:
            fault.setattr(psycopg.AsyncConnection, "execute", barrier)
            load = pool.submit(invoke, component, listener)
            writer_pid = []
            try:
                assert reached.wait(8)
                writer = pool.submit(admit, database, component.fixture, writer_pid)
                deadline, blocked = time.monotonic() + 2, False
                while time.monotonic() < deadline and not writer.done():
                    if writer_pid:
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
                assert blocked and not writer.done()
            finally:
                release.set()
            first = batch(load.result(timeout=35), component)
            assert writer.result(timeout=5)[0] == 202
        before = backend.snapshot(database, component.fixture)
        second = batch(invoke(component, listener), component)
        assert first["high_watermark"] == 2 and second["high_watermark"] == 3
        assert second["commands"][:2] == first["commands"]
        assert backend.snapshot(database, component.fixture) == before
        released(component, listener, database)
