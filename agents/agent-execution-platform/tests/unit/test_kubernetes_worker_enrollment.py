"""Transport and mount boundary controls; mocked sockets are not Kubernetes proof."""

import asyncio
import copy
import dataclasses
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_current_worker_credential_contract import prepared
from tests.unit.test_kubernetes_ownership import protected
from tests.unit.test_kubernetes_worker_ownership import Harness, expectations
from tests.unit.test_worker_credential_contract import csr, issue, issuer, pem
from websockets.client import ClientProtocol
from websockets.exceptions import ConnectionClosedOK
from websockets.uri import parse_uri

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as contract
from ai_support.deployment_control import kubernetes_worker_enrollment as enrollment
from ai_support.deployment_control.current_worker_inputs import parse_worker_inputs
from ai_support.login_credentials import KubernetesRuntime


def mount_spec():
    return {
        "volumes": [
            {"name": "aep-worker-identity", "emptyDir": {"medium": "Memory", "sizeLimit": "1Mi"}},
            {"name": "approved-worker-trust", "configMap": {"name": "approved-worker-trust"}},
        ],
        "securityContext": {"runAsUser": 65532, "runAsGroup": 65532},
        "containers": [
            {
                "name": "worker",
                "volumeMounts": [
                    {"name": "aep-worker-identity", "mountPath": contract.IDENTITY_MOUNT},
                    {
                        "name": "approved-worker-trust",
                        "mountPath": contract.ISSUER_BUNDLE,
                        "readOnly": True,
                    },
                ],
                "env": [
                    {
                        "name": contract.POD_UID_ENV,
                        "valueFrom": {
                            "fieldRef": {"fieldPath": "metadata.uid", "apiVersion": "v1"}
                        },
                    }
                ],
            }
        ],
    }


def expected():
    return parse_worker_inputs(canonical_json(expectations()))


def test_fixed_mount_and_inherited_uid_group():
    enrollment._mount_profile(mount_spec(), expected())


def test_fixed_issuer_file_subpath_is_supported():
    spec = mount_spec()
    spec["containers"][0]["volumeMounts"][1]["subPath"] = "issuer.pem"
    enrollment._mount_profile(spec, expected())


@pytest.mark.parametrize(
    "change",
    [
        {"subPath": "other.pem"},
        {"subPathExpr": "$(TRUST)"},
        {"mountPropagation": "Bidirectional"},
    ],
)
def test_public_trust_mount_rejects_other_paths_or_propagation(change):
    spec = mount_spec()
    spec["containers"][0]["volumeMounts"][1].update(change)
    with pytest.raises(enrollment.WorkerEnrollmentError):
        enrollment._mount_profile(spec, expected())


@pytest.mark.parametrize("category", ["containers", "initContainers", "ephemeralContainers"])
def test_other_container_cannot_mount_identity_volume_at_any_path(category):
    spec = mount_spec()
    spec.setdefault(category, []).append(
        {
            "name": "other",
            "volumeMounts": [{"name": "aep-worker-identity", "mountPath": "/elsewhere"}],
        }
    )
    with pytest.raises(enrollment.WorkerEnrollmentError, match="invalid_worker_mount"):
        enrollment._mount_profile(spec, expected())


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["volumes"][0].update(emptyDir={"medium": "", "sizeLimit": "1Mi"}),
        lambda s: s["volumes"][0].update(emptyDir={"medium": "Memory", "sizeLimit": "2Mi"}),
        lambda s: s["volumes"][0].update(hostPath={"path": "/tmp"}),
        lambda s: s["volumes"].append(copy.deepcopy(s["volumes"][0])),
        lambda s: s["containers"].append(copy.deepcopy(s["containers"][0])),
        lambda s: s["securityContext"].update(runAsUser=True),
        lambda s: s["securityContext"].update(runAsGroup=65532.0),
        lambda s: s["containers"][0].update(securityContext={"runAsUser": 0}),
        lambda s: s["containers"][0]["volumeMounts"][0].update(readOnly=True),
        lambda s: s["containers"][0]["volumeMounts"][0].update(subPath="private"),
        lambda s: s["containers"][0]["volumeMounts"][0].update(subPathExpr="$(POD)"),
        lambda s: s["containers"][0]["volumeMounts"][0].update(mountPropagation="Bidirectional"),
        lambda s: s["containers"][0]["volumeMounts"][1].update(readOnly=False),
        lambda s: s["containers"][0]["volumeMounts"][1].update(name="missing-volume"),
        lambda s: s["containers"][0]["volumeMounts"].append(
            {"name": "approved-worker-trust", "mountPath": "/run/aep"}
        ),
        lambda s: s["containers"][0]["volumeMounts"].append(
            {"name": "approved-worker-trust", "mountPath": "/run/aep/worker-identity/private"}
        ),
        lambda s: s["containers"][0]["volumeMounts"].append(
            {"name": "approved-worker-trust", "mountPath": "/run/aep/../"}
        ),
        lambda s: s["containers"][0]["env"][0].update(value="copied-pod-uid"),
        lambda s: s["containers"][0]["env"][0]["valueFrom"]["fieldRef"].update(
            fieldPath="metadata.name"
        ),
        lambda s: s["containers"][0]["env"].append(copy.deepcopy(s["containers"][0]["env"][0])),
    ],
)
def test_mount_profile_refuses_ambiguity(change):
    spec = mount_spec()
    change(spec)
    with pytest.raises(enrollment.WorkerEnrollmentError):
        enrollment._mount_profile(spec, expected())


class Socket:
    def __init__(self, frames, *, subprotocol=enrollment.SUBPROTOCOL, close_code=1000):
        self.frames = iter(frames)
        self.subprotocol, self.close_code = subprotocol, close_code
        self.sent = []

    async def send(self, frame):
        self.sent.append(frame)

    async def recv(self):
        try:
            return next(self.frames)
        except StopIteration:
            raise ConnectionClosedOK(None, None) from None


def exchange(frames, **kwargs):
    socket = Socket(frames, **kwargs)
    result = asyncio.run(enrollment._exchange(socket, b"request"))
    return socket, result


def test_v5_sends_bounded_stdin_and_explicit_half_close():
    socket = Socket(
        [
            b'\x01{"result":',
            b'\x01"public"}',
            b'\x03{"status":"Success"}',
            bytes([255, 1]),
            bytes([255, 3]),
        ]
    )
    raw = b"x" * contract.MAX_REQUEST_BYTES
    result = asyncio.run(enrollment._exchange(socket, raw))
    assert result == b'{"result":"public"}'
    assert socket.sent[-1] == bytes([255, 0])
    assert all(frame[0] == 0 and len(frame) <= 16385 for frame in socket.sent[:-1])
    assert b"".join(frame[1:] for frame in socket.sent[:-1]) == raw


@pytest.mark.parametrize(
    "frames,kwargs",
    [
        ([b"\x01{}"], {}),
        ([b'\x03{"status":"Success"}'], {"subprotocol": "v4.channel.k8s.io"}),
        ([b'\x03{"status":"Success"}'], {"subprotocol": None}),
        ([b'\x03{"status":"Success"}'], {"close_code": 1001}),
        (
            [
                b'\x03{"status":"Failure","reason":"NonZeroExitCode","details":{"causes":[{"reason":"ExitCode","message":"1"}]}}'
            ],
            {},
        ),
        ([b'\x03{"status":"Success","status":"Failure"}'], {}),
        ([b'\x03{"status":"Success"}{}'], {}),
        ([b"\x02fixed-error", b'\x03{"status":"Success"}'], {}),
        (["text"], {}),
        ([b""], {}),
        ([b"\x04resize"], {}),
        ([b"\x00input"], {}),
        ([bytes([255, 0])], {}),
        ([bytes([255, 1, 0])], {}),
        ([bytes([255, 1]), bytes([255, 1])], {}),
        ([bytes([255, 1]), b"\x01late"], {}),
        ([b"\x01" + b"x" * (contract.MAX_RESPONSE_BYTES + 1)], {}),
        ([b"\x01" + b"x" * contract.MAX_RESPONSE_BYTES, b"\x01x"], {}),
        ([b"\x02" + b"x" * (enrollment.STDERR_BYTES + 1)], {}),
        ([b"\x03" + b"x" * (enrollment.STATUS_BYTES + 1)], {}),
        ([b"\x01"] * (enrollment.MAX_MESSAGES + 1), {}),
    ],
)
def test_stream_refusals_preserve_no_success(frames, kwargs):
    with pytest.raises(ValueError):
        exchange(frames, **kwargs)


def test_fixed_non_shell_command_exact_url_and_no_tty(tmp_path):
    runtime = KubernetesRuntime(
        "https://api.example.invalid:6443", "control", tmp_path / "ca", tmp_path / "token"
    )
    url = urlsplit(enrollment._exec_url(runtime, expected(), "prepare"))
    assert url.scheme == "wss" and url.netloc == "api.example.invalid:6443"
    assert url.path == "/api/v1/namespaces/control/pods/workers-build-one-abcd-1234/exec"
    assert parse_qs(url.query) == {
        "container": ["worker"],
        "stdin": ["true"],
        "stdout": ["true"],
        "stderr": ["true"],
        "tty": ["false"],
        "command": [contract.PYTHON_EXECUTABLE, "-I", "-B", "-m", contract.MODULE, "prepare"],
    }


def test_redirect_hook_refuses_before_second_request_and_never_leaks_error():
    async def scenario():
        connection = enrollment._NoRedirect("wss://api.example.invalid", proxy=None)
        result = connection.process_redirect(ValueError("private-value"))
        assert isinstance(result, enrollment.WorkerEnrollmentError)
        assert result.outcome_unknown and "private-value" not in str(result)

    asyncio.run(scenario())


def test_private_logger_cannot_propagate_credential_or_frame_debug(caplog):
    logger = enrollment._quiet_logger()
    logger.error("synthetic-private-frame")
    assert logger.disabled and not logger.propagate and not caplog.records


@pytest.fixture
def ceremony(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch, certificate_material()[0])
    for name in ("deployment", "replica_set", "pod"):
        spec = (
            harness.data[name]["spec"]
            if name == "pod"
            else harness.data[name]["spec"]["template"]["spec"]
        )
        fixed = mount_spec()
        fixed["containers"][0]["image"] = harness.expected["pod"]["image"]
        spec.update(fixed)
    harness.trust = protected(tmp_path / "issuer.pem", pem(issuer()[1]))
    harness.key, harness.csr = csr()
    harness.connections = []
    harness.connect_options = []
    harness.frames = lambda value: value
    harness.after_exec = lambda: None
    harness.wait_forever = False

    class CeremonySocket(Socket):
        def __init__(self):
            super().__init__([])
            self.closed = False

        async def send(self, frame):
            await super().send(frame)
            if frame == bytes([255, 0]):
                request = contract.parse_request(b"".join(f[1:] for f in self.sent[:-1]))
                if request.operation == "prepare":
                    document = prepared(request, harness.csr)
                else:
                    document = json.loads(contract.encode_request(request))
                    document.pop("issuer_trust_digest")
                    document.pop("certificate_chain_pem")
                    cert = x509.load_pem_x509_certificates(request.certificate_chain_pem)[0]
                    document.update(
                        request_digest=request.request_digest,
                        spki_sha256=hashlib.sha256(
                            cert.public_key().public_bytes(
                                Encoding.DER, PublicFormat.SubjectPublicKeyInfo
                            )
                        ).hexdigest(),
                        certificate_sha256=hashlib.sha256(
                            cert.public_bytes(Encoding.DER)
                        ).hexdigest(),
                        certificate_chain_digest=contract.certificate_chain_digest(
                            request.certificate_chain_pem
                        ),
                    )
                self.frames = iter(
                    harness.frames(
                        [
                            b"\x01" + contract.encode_response(document, request),
                            b'\x03{"status":"Success"}',
                        ]
                    )
                )

        async def recv(self):
            if harness.wait_forever:
                await asyncio.Event().wait()
            return await super().recv()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.closed = True
            harness.after_exec()

    def connect(url, **kwargs):
        assert len(harness.calls) == 8
        harness.connect_options.append((url, kwargs))
        value = CeremonySocket()
        harness.connections.append(value)
        return value

    monkeypatch.setattr(enrollment, "_NoRedirect", connect)
    return harness


def run_ceremony(harness):
    return asyncio.run(enrollment.prepare_worker_csr(harness.runtime, harness.path, harness.trust))


def test_authenticated_observations_bracket_real_contract_response(ceremony):
    result = run_ceremony(ceremony)
    assert len(ceremony.calls) == 16
    assert result.before.pod.uid == result.after.pod.uid == "pod-uid"
    assert result.response.as_dict()["csr_pem"] == pem(ceremony.csr).decode()
    assert ceremony.connections[0].closed
    _, options = ceremony.connect_options[0]
    assert options["proxy"] is None and options["compression"] is None
    assert options["extensions"] is None and options["subprotocols"] == [enrollment.SUBPROTOCOL]
    assert options["open_timeout"] == 5 and options["close_timeout"] == 1
    assert options["max_size"] == (32769, 32769) and options["max_queue"] == 4
    assert options["ping_interval"] is None and options["logger"].disabled
    assert options["ssl"].check_hostname and options["ssl"].keylog_filename is None
    assert not any(
        field.name in ("authorized", "verified", "registered")
        for field in dataclasses.fields(result)
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.after = None


def test_pinned_client_serializes_no_extension_offer(ceremony):
    run_ceremony(ceremony)
    url, options = ceremony.connect_options[0]
    assert options["compression"] is None
    client = ClientProtocol(
        parse_uri(url),
        extensions=options["extensions"],
        subprotocols=options["subprotocols"],
    )
    request = client.connect()
    assert request.headers.get_all("Sec-WebSocket-Extensions") == []
    assert b"Sec-WebSocket-Extensions:" not in request.serialize()
    assert request.headers["Sec-WebSocket-Protocol"] == "v5.channel.k8s.io"


@pytest.mark.parametrize("name", ["deployment", "replica_set", "pod"])
def test_mount_check_precedes_any_exec(ceremony, name):
    spec = (
        ceremony.data[name]["spec"]
        if name == "pod"
        else ceremony.data[name]["spec"]["template"]["spec"]
    )
    spec["containers"][0]["volumeMounts"][0]["readOnly"] = True
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert not caught.value.outcome_unknown and not ceremony.connections


@pytest.mark.parametrize("field", ["uid", "deletionTimestamp"])
def test_replacement_or_deletion_after_exec_is_unknown(ceremony, field):
    ceremony.after_exec = lambda: ceremony.data["pod"]["metadata"].update({field: "replacement"})
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_mount_changes_after_exec_are_not_a_success(ceremony):
    ceremony.after_exec = lambda: ceremony.data["pod"]["spec"]["containers"][0]["volumeMounts"][
        0
    ].update(subPath="replacement")
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_complete_socket_without_status_still_unknown(ceremony):
    ceremony.frames = lambda frames: frames[:1]
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_timeout_keeps_remote_outcome_unknown_and_closes_client(ceremony, monkeypatch):
    monkeypatch.setattr(enrollment, "EXEC_SECONDS", 0.001)
    ceremony.wait_forever = True
    with pytest.raises(enrollment.WorkerEnrollmentError, match="enrollment_timeout") as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_cancellation_preserves_type_unknown_and_client_close(ceremony):
    async def cancelled():
        task = asyncio.create_task(
            enrollment.prepare_worker_csr(ceremony.runtime, ceremony.path, ceremony.trust)
        )
        ceremony.wait_forever = True
        while not ceremony.connections:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(enrollment.WorkerEnrollmentCancelled) as caught:
            await task
        assert caught.value.outcome_unknown and isinstance(caught.value, asyncio.CancelledError)

    asyncio.run(cancelled())
    assert ceremony.connections[0].closed


def test_install_sends_only_exact_public_chain_and_intent(ceremony):
    authority = issuer()
    chain = pem(issue(ceremony.csr, authority)) + pem(authority[1])
    digest = hashlib.sha256(ceremony.csr.public_bytes(Encoding.DER)).hexdigest()
    result = asyncio.run(
        enrollment.install_worker_certificate(
            ceremony.runtime, ceremony.path, ceremony.trust, digest, chain
        )
    )
    assert len(ceremony.calls) == 16 and ceremony.connections[0].closed
    request = contract.parse_request(b"".join(f[1:] for f in ceremony.connections[0].sent[:-1]))
    assert request.operation == "install" and request.certificate_chain_pem == chain
    assert request.csr_sha256 == digest
    assert result.response.as_dict()[
        "certificate_chain_digest"
    ] == contract.certificate_chain_digest(chain)
    assert parse_qs(urlsplit(ceremony.connect_options[0][0]).query)["command"][-1] == "install"


def test_invalid_install_chain_fails_before_read_or_exec(ceremony):
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        asyncio.run(
            enrollment.install_worker_certificate(
                ceremony.runtime, ceremony.path, ceremony.trust, "a" * 64, b"not a certificate"
            )
        )
    assert not caught.value.outcome_unknown and not ceremony.connections and not ceremony.calls


def test_closed_response_rejects_foreign_pod_after_success_status(ceremony):
    def changed(frames):
        document = json.loads(frames[0][1:])
        document["pod_uid"] = "foreign-pod"
        return [b"\x01" + canonical_json(document), frames[1]]

    ceremony.frames = changed
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_expired_protected_intent_is_refused_before_http_or_exec(ceremony):
    ceremony.elapsed = 121
    with pytest.raises(enrollment.WorkerEnrollmentError, match="enrollment_expired") as caught:
        run_ceremony(ceremony)
    assert not caught.value.outcome_unknown and not ceremony.connections and not ceremony.calls


def test_expiry_after_exec_does_not_return_success(ceremony):
    ceremony.after_exec = lambda: setattr(ceremony, "elapsed", 121)
    with pytest.raises(enrollment.WorkerEnrollmentError) as caught:
        run_ceremony(ceremony)
    assert caught.value.outcome_unknown and ceremony.connections[0].closed


def test_controlled_api_response_has_one_json_content_type():
    # Import lazily because the integration fixture reuses mount_spec from this module.
    from types import SimpleNamespace

    from tests.integration.backend.test_kubernetes_worker_enrollment import ControlledAPI
    from websockets.server import ServerProtocol

    fixture = object.__new__(ControlledAPI)
    fixture.token = "<REDACTED>"
    fixture.requests = []
    document = {"kind": "Namespace", "metadata": {"name": "control"}}
    fixture.objects = {"namespace": document}
    request = SimpleNamespace(
        path="/api/v1/namespaces/control",
        headers={"Authorization": "Bearer <REDACTED>"},
    )
    response = fixture.request(SimpleNamespace(respond=ServerProtocol().reject), request)
    assert response.status_code == 200
    assert response.headers.get_all("Content-Type") == ["application/json"]
    assert json.loads(response.body) == document
    assert int(response.headers["Content-Length"]) == len(response.body)
    assert fixture.requests == [("/api/v1/namespaces/control", True)]
