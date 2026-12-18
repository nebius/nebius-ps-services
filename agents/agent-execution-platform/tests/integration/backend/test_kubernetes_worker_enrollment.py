"""Actual local TLS/HTTP/WSS transport; no Kubernetes or remote key-custody claim."""

import asyncio
import hashlib
import hmac
import json
import secrets
import ssl
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_current_worker_credential_contract import prepared
from tests.unit.test_kubernetes_ownership import protected
from tests.unit.test_kubernetes_worker_enrollment import mount_spec
from tests.unit.test_kubernetes_worker_ownership import api_objects, expectations, response_object
from tests.unit.test_worker_credential_contract import csr, issue, issuer, pem
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as contract
from ai_support.deployment_control import kubernetes_worker_enrollment as enrollment
from ai_support.deployment_control.current_worker_purposes import INITIAL_CREATE, PURPOSES
from ai_support.login_credentials import KubernetesRuntime

pytestmark = pytest.mark.local_network


class ControlledAPI:
    """Single owned TLS listener, fixed objects and bounded exec responder."""

    def __init__(self, directory, behavior="success", purpose=INITIAL_CREATE):
        self.directory, self.behavior = directory, behavior
        self.expected = expectations(datetime.now(UTC))
        self.expected.update(
            service_role=purpose.service_role,
            audience=purpose.audience,
            operation=purpose.operation,
        )
        self.objects = api_objects(self.expected)
        for name in ("deployment", "replica_set", "pod"):
            spec = self.objects[name]["spec"]
            if name != "pod":
                spec = spec["template"]["spec"]
            fixed = mount_spec()
            fixed["containers"][0]["volumeMounts"][1]["subPath"] = "issuer.pem"
            fixed["containers"][0]["image"] = self.expected["pod"]["image"]
            spec.update(fixed)
        self.expected_file = protected(directory / "expected.json", canonical_json(self.expected))
        self.token = secrets.token_urlsafe(32)
        self.token_file = protected(directory / "token", self.token.encode())
        ca, key = certificate_material()
        self.ca_file = protected(directory / "ca.pem", ca)
        self.key_file = protected(directory / "server-key.pem", key)
        self.authority = issuer()
        self.trust_file = protected(directory / "issuer.pem", pem(self.authority[1]))
        self.key, self.csr = csr()
        self.requests, self.stdin, self.exec_requests = [], [], []
        self.exec_started = asyncio.Event()
        self.exec_branch: str | None = None
        self.fault_stage: str | None = None
        self.server = None
        self.closed = False

    def request(self, connection, request):
        path = urlsplit(request.path).path
        authorized = hmac.compare_digest(
            request.headers.get("Authorization", ""), "Bearer " + self.token
        )
        self.requests.append((path, authorized))
        if not authorized:
            return connection.respond(401, "denied")
        if path.endswith("/exec"):
            assert parse_qs(urlsplit(request.path).query) == {
                "container": ["worker"],
                "stdin": ["true"],
                "stdout": ["true"],
                "stderr": ["true"],
                "tty": ["false"],
                "command": [
                    contract.PYTHON_EXECUTABLE,
                    "-I",
                    "-B",
                    "-m",
                    contract.MODULE,
                    "install" if self.behavior == "install" else "prepare",
                ],
            }
            assert "Sec-WebSocket-Extensions" not in request.headers
            if self.behavior == "redirect":
                response = connection.respond(307, "refused redirect")
                response.headers["Location"] = self.origin + "/unexpected"
                self.exec_branch = "redirect"
                return response
            self.exec_branch = "upgrade"
            return None
        allowed = {
            "/api/v1/namespaces/control",
            "/apis/apps/v1/namespaces/control/deployments/workers-build-one",
            "/apis/apps/v1/namespaces/control/replicasets/workers-build-one-abcd",
            "/api/v1/namespaces/control/pods/workers-build-one-abcd-1234",
        }
        assert path in allowed and not urlsplit(request.path).query
        response = connection.respond(200, json.dumps(response_object(path, self.objects)))
        del response.headers["Content-Type"]
        response.headers["Content-Type"] = "application/json"
        return response

    async def handler(self, connection):
        self.exec_started.set()
        if self.behavior == "wrong-subprotocol":
            await connection.wait_closed()
            return
        try:
            data = bytearray()
            async with asyncio.timeout(5):
                while True:
                    frame = await connection.recv()
                    assert type(frame) is bytes and len(frame) <= 16385
                    self.stdin.append(frame)
                    if frame == bytes([255, 0]):
                        break
                    assert frame and frame[0] == 0
                    data.extend(frame[1:])
                    assert len(data) <= contract.MAX_REQUEST_BYTES
            request = contract.parse_request(bytes(data))
            self.exec_requests.append(request)
            if self.behavior == "wait":
                await connection.wait_closed()
                return
            if request.operation == "prepare":
                document = prepared(request, self.csr)
            else:
                document = json.loads(contract.encode_request(request))
                document.pop("issuer_trust_digest")
                document.pop("certificate_chain_pem")
                certificate = x509.load_pem_x509_certificates(request.certificate_chain_pem)[0]
                document.update(
                    request_digest=request.request_digest,
                    spki_sha256=hashlib.sha256(
                        certificate.public_key().public_bytes(
                            Encoding.DER, PublicFormat.SubjectPublicKeyInfo
                        )
                    ).hexdigest(),
                    certificate_sha256=hashlib.sha256(
                        certificate.public_bytes(Encoding.DER)
                    ).hexdigest(),
                    certificate_chain_digest=contract.certificate_chain_digest(
                        request.certificate_chain_pem
                    ),
                )
            output = contract.encode_response(document, request)
            if self.behavior == "text":
                await connection.send("not a binary channel")
                self.fault_stage = "text"
            elif self.behavior == "oversized":
                await connection.send(b"\x01" + b"x" * (contract.MAX_RESPONSE_BYTES + 1))
                self.fault_stage = "oversized"
            else:
                await connection.send(b"\x01" + output)
            if self.behavior == "stderr":
                await connection.send(b"\x02fixed command failure")
                self.fault_stage = "stderr"
            if self.behavior != "missing-status":
                status = "Failure" if self.behavior == "nonzero" else "Success"
                await connection.send(b"\x03" + canonical_json({"status": status}))
                if self.behavior == "nonzero":
                    self.fault_stage = "nonzero"
            if self.behavior == "replacement":
                self.objects["pod"]["metadata"]["uid"] = "replacement-pod"
                self.fault_stage = "replacement"
            await connection.close(code=1001 if self.behavior == "abnormal-close" else 1000)
            if self.behavior in ("missing-status", "abnormal-close"):
                self.fault_stage = self.behavior
        except ConnectionClosed:
            # Expected when the product refuses a malformed response or is canceled.
            return

    @asynccontextmanager
    async def running(self):
        def decline_subprotocol(connection, offered):
            assert offered == [enrollment.SUBPROTOCOL]
            self.fault_stage = "wrong-subprotocol"
            return None

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.ca_file, self.key_file)
        try:
            async with serve(
                self.handler,
                "127.0.0.1",
                0,
                ssl=context,
                process_request=self.request,
                subprotocols=[enrollment.SUBPROTOCOL],
                select_subprotocol=decline_subprotocol
                if self.behavior == "wrong-subprotocol"
                else None,
                compression=None,
                open_timeout=5,
                close_timeout=1,
                ping_interval=None,
                max_size=16385,
                max_queue=4,
                logger=enrollment._quiet_logger(),
            ) as server:
                self.server = server
                self.port = server.sockets[0].getsockname()[1]
                self.origin = f"https://127.0.0.1:{self.port}"
                self.runtime = KubernetesRuntime(
                    self.origin, "control", self.ca_file, self.token_file
                )
                yield self
            assert not server.handlers and not server.sockets
            self.closed = True
        finally:
            # Socket/handler cleanup precedes removal of protected runtime inputs.
            if self.server is not None:
                self.server.close()
                await self.server.wait_closed()
                assert not self.server.handlers and not self.server.sockets
                self.closed = True
            for path in (self.token_file, self.key_file):
                path.unlink(missing_ok=True)


def prepare(api):
    return enrollment.prepare_worker_csr(api.runtime, api.expected_file, api.trust_file)


@pytest.mark.parametrize("operation", ["prepare", "install"])
@pytest.mark.parametrize("purpose", PURPOSES, ids=lambda purpose: purpose.operation)
def test_real_tls_v5_fixed_command_and_before_after_observations(
    tmp_path, monkeypatch, operation, purpose
):
    # Both the HTTPS owner reader and WSS exec must ignore ambient proxy settings.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("WSS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")

    async def scenario():
        api = ControlledAPI(tmp_path, operation if operation == "install" else "success", purpose)
        async with api.running():
            if operation == "prepare":
                result = await prepare(api)
                assert result.response.as_dict()["csr_pem"] == pem(api.csr).decode()
            else:
                chain = pem(issue(api.csr, api.authority)) + pem(api.authority[1])
                digest = hashlib.sha256(api.csr.public_bytes(Encoding.DER)).hexdigest()
                result = await enrollment.install_worker_certificate(
                    api.runtime, api.expected_file, api.trust_file, digest, chain
                )
                assert result.response.as_dict()[
                    "certificate_chain_digest"
                ] == contract.certificate_chain_digest(chain)
            assert result.before.pod.uid == result.after.pod.uid == "pod-uid"
            assert len(api.requests) == 17 and api.requests[8][0].endswith("/exec")
            assert all(authorized for _, authorized in api.requests)
            assert len(api.exec_requests) == 1 and api.stdin[-1] == bytes([255, 0])
            assert api.exec_requests[0].purpose is purpose
        assert api.closed and not api.token_file.exists() and not api.key_file.exists()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "behavior",
    [
        "redirect",
        "wrong-subprotocol",
        "missing-status",
        "nonzero",
        "stderr",
        "text",
        "oversized",
        "abnormal-close",
        "replacement",
    ],
)
def test_real_wss_refusals_preserve_unknown_and_no_retry(tmp_path, behavior):
    async def scenario():
        api = ControlledAPI(tmp_path, behavior)
        async with api.running():
            with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
                await prepare(api)
            assert caught.value.outcome_unknown
            assert sum(path.endswith("/exec") for path, _ in api.requests) == 1
            assert not any(path == "/unexpected" for path, _ in api.requests)
        assert api.closed
        if behavior == "redirect":
            assert api.exec_branch == "redirect"
            assert not api.exec_started.is_set() and not api.exec_requests
        else:
            assert api.exec_branch == "upgrade" and api.fault_stage == behavior
            if behavior == "wrong-subprotocol":
                assert not api.exec_requests and not api.stdin
            else:
                assert api.exec_started.is_set() and len(api.exec_requests) == 1
                assert api.stdin[-1] == bytes([255, 0])
                if behavior == "replacement":
                    exec_index = next(
                        i for i, (path, _) in enumerate(api.requests) if path.endswith("/exec")
                    )
                    assert any(
                        not path.endswith("/exec") for path, _ in api.requests[exec_index + 1 :]
                    )

    asyncio.run(scenario())


@pytest.mark.parametrize("fault", ["token", "ca"])
def test_real_tls_or_token_denial_precedes_exec(tmp_path, fault):
    async def scenario():
        api = ControlledAPI(tmp_path)
        async with api.running():
            if fault == "token":
                api.token_file.write_bytes(secrets.token_urlsafe(32).encode())
            else:
                api.ca_file.write_bytes(certificate_material()[0])
            with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
                await prepare(api)
            assert not caught.value.outcome_unknown
            assert not api.exec_requests and not api.exec_started.is_set()
        assert api.closed

    asyncio.run(scenario())


def test_real_cancellation_closes_owned_socket_without_claiming_remote_rollback(tmp_path):
    async def scenario():
        api = ControlledAPI(tmp_path, "wait")
        async with api.running():
            task = asyncio.create_task(prepare(api))
            try:
                await asyncio.wait_for(api.exec_started.wait(), timeout=10)
                task.cancel()
                with pytest.raises(enrollment.WorkerEnrollmentCancelled) as caught:
                    await task
                assert caught.value.outcome_unknown
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        assert api.closed

    asyncio.run(scenario())


def test_real_exec_deadline_leaves_remote_outcome_unknown(tmp_path):
    async def scenario():
        api = ControlledAPI(tmp_path, "wait")
        async with api.running():
            with pytest.raises(
                enrollment.WorkerEnrollmentError, match="enrollment_timeout"
            ) as caught:
                await prepare(api)
            assert caught.value.outcome_unknown and api.exec_started.is_set()
            assert sum(path.endswith("/exec") for path, _ in api.requests) == 1
        assert api.closed

    asyncio.run(scenario())
