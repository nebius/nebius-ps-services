"""Real SDK Activity/client/mTLS/SQL composition over declared local fixtures.

The test-only SDK workflow has one attempt and no poller or command loader.
Pretrial SQL originals and disposable issuer are fixtures, not genuine startup,
publication, enrollment or signed installation evidence. Fault barriers affect
only the explicitly named trial; independent SQL reads verify durable outcomes.
"""

import asyncio
import copy
import fcntl
import hashlib
import json
import os
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import psycopg
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from psycopg.types.json import Jsonb
from tests.fixtures.lifecycle_identity import protected
from tests.integration import test_case_message_application_transport as transport
from tests.integration.backend import test_case_initial_application as initial
from tests.integration.backend import test_case_message_application as message
from tests.unit.test_worker_credential_contract import issue, pem

from ai_support.cases import command_control as service
from ai_support.cases.private_application import PrivateCaseASGIApplication
from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as wire
from ai_support.deployment_control import worker_credentials as local
from ai_support.deployment_control.current_worker_inputs import parse_worker_inputs
from ai_support.deployment_control.current_worker_purposes import CASE_MESSAGE
from ai_support.deployment_control.current_worker_registration_records import parse_evidence
from ai_support.deployment_control.inputs import leaf

pytestmark = pytest.mark.local_network
initial_database = transport.initial_database
initial_material = transport.initial_material
database = transport.database
material = transport.material


def pin(path, raw):
    protected(path, raw)
    return {"Path": str(path), "SHA256": hashlib.sha256(raw).hexdigest()}


@pytest.fixture
def component(database, material, tmp_path):
    binary = os.environ.get("AEP_CASE_MESSAGE_ACTIVITY_BINARY")
    if not binary:
        pytest.skip("requires the declared compiled Go SDK component test")
    assert Path(binary).is_file()
    issuer, certificate, paths = material
    root = tmp_path / "activity-custody"
    root.mkdir(mode=0o700)
    try:
        # SDK 1.44.0's workflow harness fixes this namespace. Configure the
        # pretrial producer before it derives the bound registration records.
        predecessor = initial.predecessor_records

        def records(**kwargs):
            value = predecessor(**kwargs)
            value["settings"]["registrations"][0]["temporal_namespace"] = "default-test-namespace"
            return value

        with patch.object(initial, "predecessor_records", records):
            fixture = transport.enrolled(database, certificate)
        enrollment = canonical_json(fixture["enrollment"])
        expected = parse_worker_inputs(enrollment)
        trust = pin(root / "issuer.pem", pem(issuer.certificate))
        original = {
            "IssuerCA": trust,
            "BackendCA": trust,
            "Enrollment": pin(root / "enrollment.json", enrollment),
            "CredentialDirectory": str(root / CASE_MESSAGE.directory_name),
            "PodUID": expected.pod.uid,
        }

        def command():
            return local._Command(
                Path(original["CredentialDirectory"]),
                Path(trust["Path"]),
                expected.pod.uid,
                os.geteuid(),
                os.getegid(),
                os.geteuid(),
            )

        prepare = wire.prepare_request(
            expected, wire.certificate_chain_digest(pem(issuer.certificate))
        )
        prepared = command().execute(prepare)
        prepared_value = wire.parse_response(prepared, prepare).as_dict()
        csr = x509.load_pem_x509_csr(prepared_value["csr_pem"].encode())
        certificate = issue(csr, (issuer.key, issuer.certificate))
        install = wire.install_request(
            expected,
            prepare.issuer_trust_digest,
            prepared_value["csr_sha256"],
            pem(certificate) + pem(issuer.certificate),
        )
        installed = command().execute(install)
        response = wire.parse_response(installed, install).as_dict()
        assert command().execute(prepare) == prepared
        assert command().execute(install) == installed
        proof = copy.deepcopy(fixture["evidence"])
        proof.update(
            issuer_trust_digest=prepare.issuer_trust_digest,
            install_response=response,
            **{
                name: response[name]
                for name in (
                    "csr_sha256",
                    "spki_sha256",
                    "certificate_sha256",
                    "certificate_chain_digest",
                )
            },
        )
        parse_evidence(canonical_json(proof), enrollment=enrollment)
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.case_worker_bindings SET evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
            (Jsonb(proof), canonical_json(proof), initial.digest(proof), expected.registration_id),
        )
        peer = leaf(certificate.public_bytes(serialization.Encoding.DER))
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET certificate_sha256=%s,certificate_not_before=%s,certificate_not_after=%s WHERE registration_id=%s",
            (peer.fingerprint, peer.not_before, peer.not_after, expected.registration_id),
        )
        fixture["evidence"] = proof
        record = fixture["message_command"]
        activity_input = {
            "schema_version": 1,
            **fixture["scope"],
            "case_id": record["case_id"],
            "workflow_binding_id": record["workflow_binding_id"],
            "command_id": record["command_id"],
            "input_digest": record["payload_digest"],
            "generation": 1,
            "transition_sequence": fixture["message_body"]["transition_sequence"],
            "temporal_namespace": expected.temporal_namespace,
            "workflow_id": fixture["rows"][6]["record"]["workflow_id"],
            "expected_objective_revision": 1,
        }
        transport.evidence(
            {
                "phase": "activity_fixture_prepared",
                "credential_producer": "worker_credentials._Command",
                "purpose": CASE_MESSAGE.operation,
                "sdk_namespace": expected.temporal_namespace,
            }
        )
        yield fixture, issuer, paths, original, activity_input, root, binary
    finally:
        for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
        root.rmdir()
        transport.evidence({"phase": "protected_material_removed", "directory": str(root)})


def invoke(component, listener, *, signal=None, before=False, original=None, activity_input=None):
    _, _, _, expected, in_value, root, binary = component
    original = dict(original or expected)
    original["Endpoint"] = pin(
        root / (uuid.uuid4().hex + "-endpoint.json"),
        canonical_json(
            {
                "schema_version": 1,
                "origin": f"https://localhost:{listener.port}",
                "server_name": "localhost",
            }
        ),
    )
    stem = uuid.uuid4().hex
    manifest, output, cancel = (
        root / (stem + suffix) for suffix in (".json", ".result", ".cancel")
    )
    protected(
        manifest,
        canonical_json(
            {
                "Original": original,
                "Input": activity_input or in_value,
                "Output": str(output),
                "Cancel": str(cancel),
                "CancelBefore": before,
            }
        ),
    )
    env = dict(os.environ, AEP_CASE_MESSAGE_ACTIVITY_FIXTURE=str(manifest))
    child = subprocess.Popen(
        [binary, "-test.run=^TestMessageActivityTransportComponent$", "-test.timeout=30s"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        if signal is not None:
            assert signal.wait(8), "declared SQL boundary was not reached"
            protected(cancel, b"cancel\n")
        log, _ = child.communicate(timeout=35)
        assert child.returncode == 0, log.decode(errors="replace")
        result = json.loads(output.read_bytes())
        assert result["CustodyReleased"]
        transport.evidence(
            {
                "phase": "activity_child_joined",
                "pid": child.pid,
                "returncode": child.returncode,
                "delivery_unknown": result["DeliveryUnknown"],
                "open_refused": result["OpenRefused"],
            }
        )
        return result
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=10)


def released(component, listener, database):
    transport.wait_for(lambda: not listener.app._command_control._active)
    transport.settled(database)
    with (Path(component[3]["CredentialDirectory"]) / ".lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(lock, fcntl.LOCK_UN)


def applied(result):
    assert not result["OpenRefused"] and not result["DeliveryUnknown"]
    assert result["Receipt"]["status"] == "applied"


def unknown(result):
    assert result["OpenRefused"] or result["DeliveryUnknown"]
    assert result["Receipt"]["schema_version"] == 0
    assert result["Receipt"]["status"] == ""


def test_sdk_activity_real_sql_mtls_and_exact_replay(database, component):
    fixture, issuer, paths, *_ = component
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        first = invoke(component, listener)
        applied(first)
        state = message.snapshot(database, fixture)
        assert invoke(component, listener) == first
        assert message.snapshot(database, fixture) == state
        released(component, listener, database)
    assert len(transport.message_originals(database, fixture)) == 1
    assert len(state["case_transitions"]) == 2
    assert len(state["case_messages"]) == len(fixture["initial_message_rows"]) + 1


def test_sdk_activity_concurrent_duplicates(database, component):
    fixture, issuer, paths, *_ = component
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(invoke, component, listener) for _ in range(2)]
            results = [call.result(timeout=40) for call in calls]
        for result in results:
            applied(result)
        assert results[0] == results[1]
        state = message.snapshot(database, fixture)
        assert invoke(component, listener) == results[0]
        assert message.snapshot(database, fixture) == state
        released(component, listener, database)
    assert len(transport.message_originals(database, fixture)) == 1
    assert len(state["case_transitions"]) == 2


def test_sdk_activity_lost_postcommit_reply_identical_retry(database, component, monkeypatch):
    fixture, issuer, paths, *_ = component
    execute = psycopg.AsyncConnection.execute
    calls = []

    async def lose_ack(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == service.SQL:
            calls.append(connection)
        if query == "COMMIT":
            raise psycopg.OperationalError("declared lost postcommit reply")
        return result

    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as fault:
            fault.setattr(psycopg.AsyncConnection, "execute", lose_ack)
            unknown(invoke(component, listener))
            released(component, listener, database)
        assert len(calls) == 1
        assert len(transport.message_originals(database, fixture)) == 1
        state = message.snapshot(database, fixture)
        first = invoke(component, listener)
        applied(first)
        assert invoke(component, listener) == first
        assert message.snapshot(database, fixture) == state


@pytest.mark.parametrize("kind,status", [("revoked", "rejected"), ("expired", "expired")])
def test_sdk_activity_saved_negative_is_exact_receipt(database, component, kind, status):
    fixture, issuer, paths, *_ = component
    clause = "revoked=true" if kind == "revoked" else "expires_at=now()-interval '1 second'"
    initial.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET " + clause + " WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    before = message.snapshot(database, fixture)
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        first = invoke(component, listener)
        assert not first["OpenRefused"] and not first["DeliveryUnknown"]
        assert first["Receipt"]["status"] == status and first["Receipt"]["reason_code"]
        state = message.snapshot(database, fixture)
        assert invoke(component, listener) == first
        assert message.snapshot(database, fixture) == state
        released(component, listener, database)
    assert state["case_messages"] == before["case_messages"]
    assert not transport.message_originals(database, fixture)
    saved = [
        row[0]["record"]
        for row in state["command_receipts"]
        if row[0]["command_id"] == fixture["message_body"]["command_id"]
    ]
    assert saved == [first["Receipt"]]
    assert len(state["case_transitions"]) == 2


def test_sdk_activity_retained_receipt_after_later_projection(database, component):
    fixture, issuer, paths, _, first_input, *_ = component
    # Both authenticated-command fixture originals are staged before either
    # Activity. No journal or authority fixture changes occur during the trial.
    later = copy.deepcopy(fixture)
    message.append_message(database, later, sequence=3)
    later_input = {
        **first_input,
        "command_id": later["message_command"]["command_id"],
        "input_digest": later["message_command"]["payload_digest"],
        "transition_sequence": 3,
    }
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        first = invoke(component, listener)
        applied(first)
        second = invoke(component, listener, activity_input=later_input)
        applied(second)
        assert first["Receipt"]["projection_version"] == 2
        assert second["Receipt"]["projection_version"] == 3
        state = message.snapshot(database, fixture)
        assert invoke(component, listener) == first
        assert message.snapshot(database, fixture) == state
        released(component, listener, database)
    assert len(state["case_transitions"]) == 3
    assert len(state["case_messages"]) == len(fixture["initial_message_rows"]) + 2


@pytest.mark.parametrize("kind", ["purpose", "original", "peer"])
def test_sdk_activity_substitutions_refuse_without_effect(database, component, kind):
    fixture, issuer, paths, original, activity_input, root, _ = component
    selected = copy.deepcopy(original)
    selected_input = dict(activity_input)
    if kind == "purpose":
        enrollment = json.loads(Path(original["Enrollment"]["Path"]).read_bytes())
        enrollment["operation"] = "commit_initial_create"
        selected["Enrollment"] = pin(root / "other-enrollment.json", canonical_json(enrollment))
    elif kind == "original":
        selected_input["input_digest"] = "f" * 64
    else:
        initial.fixture_mutation(
            database,
            fixture,
            "UPDATE aep.lifecycle_registrations SET certificate_sha256=%s WHERE registration_id=%s",
            ("f" * 64, fixture["enrollment"]["registration_id"]),
        )
    before = message.snapshot(database, fixture)
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        unknown(invoke(component, listener, original=selected, activity_input=selected_input))
        released(component, listener, database)
    assert message.snapshot(database, fixture) == before
    assert not transport.message_originals(database, fixture)


@pytest.mark.parametrize("phase", ["before_send", "before_commit", "after_commit"])
def test_sdk_activity_cancellation_joins_and_preserves_uncertainty(
    database, component, monkeypatch, phase
):
    fixture, issuer, paths, *_ = component
    execute = psycopg.AsyncConnection.execute
    reached = threading.Event()
    calls = []

    async def barrier(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == service.SQL:
            calls.append(connection)
        if query == (service.SQL if phase == "before_commit" else "COMMIT"):
            reached.set()
            await asyncio.sleep(60)
        return result

    before = message.snapshot(database, fixture)
    with transport.Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as fault:
            if phase != "before_send":
                fault.setattr(psycopg.AsyncConnection, "execute", barrier)
            result = invoke(
                component,
                listener,
                before=phase == "before_send",
                signal=None if phase == "before_send" else reached,
            )
            unknown(result)
            released(component, listener, database)
        assert len(calls) == (phase != "before_send")
        assert len(transport.message_originals(database, fixture)) == (phase == "after_commit")
        state = message.snapshot(database, fixture)
        if phase != "after_commit":
            assert state == before
        retry = invoke(component, listener)
        applied(retry)
        committed = message.snapshot(database, fixture)
        assert invoke(component, listener) == retry
        assert message.snapshot(database, fixture) == committed
    assert len(transport.message_originals(database, fixture)) == 1
