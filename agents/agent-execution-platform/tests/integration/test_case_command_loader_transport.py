"""Actual mTLS loader/SQL/pool mechanics over declared synthetic prerequisites.

Credential preparation, installation and registration are actual protected-owner
operations against a controlled Kubernetes responder. No genuine cluster or
ordinary installed-product qualification is asserted.
"""

import asyncio
import json
import ssl
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from tests.fixtures.lifecycle_identity import protected
from tests.fixtures.worker_registration import evidence
from tests.integration import test_case_message_application_transport as transport
from tests.integration.backend import test_case_command_loader as backend
from tests.integration.backend import test_case_message_application as message

from ai_support.cases import command_loader_app as endpoint
from ai_support.cases import command_loader_records as records
from ai_support.cases.private_application import PrivateCaseASGIApplication
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
database = backend.database


def certificate(protocol):
    return protocol.private / "installed/chain.pem", protocol.private / "prepared/key.pem"


@contextmanager
def mounted(database, *protocols):
    directory = None
    try:
        with tempfile.TemporaryDirectory(prefix="aep-loader-transport-") as temporary:
            directory = Path(temporary)
            directory.chmod(0o700)
            evidence({"kind": "protocol", "directory": str(directory)})

            class ServiceIssuer:
                path = protected(
                    directory / "trust.pem",
                    b"".join(dict.fromkeys(p.issuer.path.read_bytes() for p in protocols)),
                )

                @staticmethod
                def issue(**values):
                    return protocols[0].issuer.issue(**values)

            paths = {
                "bindings_file": protected(
                    directory / "domains.json", canonical_json(database.bindings)
                ),
                "service_binding_file": protected(
                    directory / "service.json", canonical_json(database.service)
                ),
                "deployment_id": database.service["deployment_id"],
                "environment_id": database.service["environment_id"],
            }
            for prefix, key in (
                ("case_initial_writer", "initial_connection_file"),
                ("case_command_control", "command_connection_file"),
            ):
                paths[key] = protected(
                    directory / (prefix + ".json"),
                    canonical_json(
                        {
                            "secret_ref": database.service[prefix + "_secret_ref"],
                            "conninfo": database.service_urls[prefix],
                        }
                    ),
                )
            app = PrivateCaseASGIApplication(**paths)
            assert app._loader._owner is app._message._owner is app._command_control
            with transport.Listener(ServiceIssuer(), app) as listener:
                yield listener
    finally:
        if directory is not None:
            evidence(
                {
                    "kind": "protocol_closed",
                    "directory": str(directory),
                    "absent": not directory.exists(),
                }
            )


def path_for(fixture):
    return "/internal/v1/cases/" + fixture["identity"]["case_id"] + "/commands/load"


def request(client, fixture, *, body=None, path=None, method="POST", headers=None):
    client.request(
        method,
        path or path_for(fixture),
        body=canonical_json(backend.request_for(fixture)) if body is None else body,
        headers={"content-type": "application/json", **(headers or {})},
    )
    response = client.getresponse()
    return response.status, response.read(), dict(response.getheaders())


def test_real_loader_tls_and_message_commit_share_one_pool_and_configuration(database):
    fixture = message.seed(database, message_purpose=False)
    with (
        backend.enrolled(database, fixture) as loader,
        backend.enrolled(database, fixture, "commit_case_message", issuer=loader.issuer) as writer,
    ):
        configuration = transport.configuration_state(database)
        before = backend.snapshot(database, fixture)
        with mounted(database, loader, writer) as listener:
            with listener.client(certificate(loader)) as client:
                first = request(client, fixture)
                assert first[0] == 200
                records.decode_response(
                    first[1], backend.request_for(fixture), fixture["identity"]["case_id"]
                )
                assert request(client, fixture)[1] == first[1]
            assert backend.snapshot(database, fixture) == before
            with listener.client(certificate(writer)) as client:
                transport.assert_problem(request(client, fixture), 403)
                status, raw, _ = transport.request(client, fixture)
                assert status == 200 and json.loads(raw)["status"] == "applied"
                assert transport.request(client, fixture)[1] == raw
            final = backend.snapshot(database, fixture)
            with listener.client(certificate(loader)) as client:
                assert request(client, fixture)[1] == first[1]
                cursor = backend.request_for(fixture, after_sequence=2)
                status, raw, _ = request(client, fixture, body=canonical_json(cursor))
                assert status == 200
                value = records.decode_response(raw, cursor, fixture["identity"]["case_id"])
                assert (
                    value["commands"] == []
                    and value["through_sequence"] == value["high_watermark"] == 2
                )
                transport.assert_problem(transport.request(client, fixture), 403)
            assert backend.snapshot(database, fixture) == final
            assert transport.configuration_state(database) == configuration
            transport.settled(database)


def test_mandatory_tls_rejects_missing_and_unregistered_peer(database):
    fixture = message.seed(database)
    with backend.enrolled(database, fixture) as loader, mounted(database, loader) as listener:
        before = backend.snapshot(database, fixture)
        with listener.client() as client, pytest.raises((ssl.SSLError, ConnectionError, OSError)):
            request(client, fixture)
        unrelated = loader.issuer.issue()
        with listener.client(unrelated) as client:
            transport.assert_problem(request(client, fixture), 403)
        assert backend.snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change,status", [("get", 405), ("query", 404), ("extra", 422), ("large", 413), ("proxy", 403)]
)
def test_loader_closed_route_and_wire_refuse_before_disclosure(database, change, status):
    fixture = message.seed(database)
    with backend.enrolled(database, fixture) as loader, mounted(database, loader) as listener:
        arguments = {}
        if change == "get":
            arguments["method"] = "GET"
        elif change == "query":
            arguments["path"] = path_for(fixture) + "?tenant=other"
        elif change == "extra":
            arguments["body"] = canonical_json(
                {**backend.request_for(fixture), "tenant_id": "other"}
            )
        elif change == "large":
            arguments["body"] = b" " * 4097
        elif change == "proxy":
            arguments["headers"] = {"x-peer-certificate": "forged"}
        before = backend.snapshot(database, fixture)
        with listener.client(certificate(loader)) as client:
            transport.assert_problem(request(client, fixture, **arguments), status)
        assert backend.snapshot(database, fixture) == before


@pytest.mark.parametrize("boundary", ["disconnect", "deadline"])
def test_loader_real_sql_cancellation_joins_lease_without_writes(database, monkeypatch, boundary):
    fixture = message.seed(database)
    reached = threading.Event()
    original = psycopg.AsyncConnection.execute

    async def delayed(connection, query, *args, **kwargs):
        result = await original(connection, query, *args, **kwargs)
        if query == records.SQL:
            reached.set()
            await asyncio.sleep(60)
        return result

    with backend.enrolled(database, fixture) as loader, mounted(database, loader) as listener:
        before = backend.snapshot(database, fixture)
        with monkeypatch.context() as fault:
            fault.setattr(psycopg.AsyncConnection, "execute", delayed)
            if boundary == "deadline":
                fault.setattr(endpoint, "REQUEST_SECONDS", 0.2)
            with listener.client(certificate(loader)) as client:
                if boundary == "disconnect":
                    client.request(
                        "POST",
                        path_for(fixture),
                        canonical_json(backend.request_for(fixture)),
                        {"content-type": "application/json"},
                    )
                    assert reached.wait(5)
                    client.close()
                    transport.wait_for(lambda: not listener.app._command_control._active)
                else:
                    transport.assert_problem(request(client, fixture), 503)
                    assert reached.is_set()
            transport.settled(database)
        assert not listener.app._command_control._active
        assert backend.snapshot(database, fixture) == before
        with listener.client(certificate(loader)) as client:
            assert request(client, fixture)[0] == 200
