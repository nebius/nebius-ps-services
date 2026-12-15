"""Fixed Pod credential ceremonies over authenticated Kubernetes v5 exec.

These observations do not enroll a registry identity or grant application rights.
Closing a socket never establishes remote cancellation or key-custody quiescence.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Never
from urllib.parse import urlencode

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK, WebSocketException
from websockets.typing import Subprotocol

from ai_support.contracts import strict_json
from ai_support.deployment_control import current_worker_credential_contract as contract
from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.deployment_control import kubernetes_worker_ownership as worker
from ai_support.deployment_control.current_worker_inputs import WorkerInputs, read_worker_inputs
from ai_support.deployment_control.inputs import protected_read
from ai_support.login_credentials import KubernetesRuntime

SUBPROTOCOL = Subprotocol("v5.channel.k8s.io")
HANDSHAKE_SECONDS = 5.0
EXEC_SECONDS = 10.0
STATUS_BYTES = STDERR_BYTES = 8192
AGGREGATE_BYTES = 65536
MAX_MESSAGES = 128
FRAME_BYTES = contract.MAX_RESPONSE_BYTES + 1
IDENTITY_VOLUME = "aep-worker-identity"


class WorkerEnrollmentError(ValueError):
    """Static refusal with conservative uncertainty after an exec attempt."""

    def __init__(self, code: str, *, outcome_unknown: bool = False):
        super().__init__(code)
        self.outcome_unknown = outcome_unknown


class WorkerEnrollmentCancelled(asyncio.CancelledError):
    """Preserve cancellation; the caller must reconcile any attempted ceremony."""

    def __init__(self, *, outcome_unknown: bool):
        super().__init__("worker_enrollment_cancelled")
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True, slots=True, repr=False)
class WorkerEnrollmentObservation:
    response: contract.CredentialResponse
    before: worker.KubernetesWorkerObservation
    after: worker.KubernetesWorkerObservation


def _fail(code: str = "invalid_worker_mount") -> Never:
    raise WorkerEnrollmentError(code)


def _rows(value: Any, maximum: int = 128, *, unique: bool = True) -> list[dict[str, Any]]:
    if type(value) is not list or len(value) > maximum or any(type(r) is not dict for r in value):
        _fail()
    names = [r.get("name") for r in value]
    if any(type(n) is not str or not n for n in names) or (
        unique and len(set(names)) != len(names)
    ):
        _fail()
    return value


def _overlaps(left: str, right: str) -> bool:
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def _mount_profile(spec: Any, expected: WorkerInputs) -> None:
    """Check the fixed profile on authenticated controller templates and Pod."""
    if type(spec) is not dict:
        _fail()
    volumes = _rows(spec.get("volumes"))
    identity = [v for v in volumes if v["name"] == IDENTITY_VOLUME]
    if identity != [
        {"name": IDENTITY_VOLUME, "emptyDir": {"medium": "Memory", "sizeLimit": "1Mi"}}
    ]:
        _fail()
    containers = _rows(spec.get("containers"))
    others = _rows(spec.get("initContainers", [])) + _rows(spec.get("ephemeralContainers", []))
    if len({r["name"] for r in containers + others}) != len(containers + others):
        _fail()
    selected = [c for c in containers if c["name"] == expected.container_name]
    if len(selected) != 1:
        _fail()
    target = selected[0]
    for container in containers + others:
        mounts = _rows(container.get("volumeMounts", []), unique=False)
        if container is not target:
            if any(m["name"] == IDENTITY_VOLUME for m in mounts):
                _fail()
            continue
        local = [m for m in mounts if m["name"] == IDENTITY_VOLUME]
        trust = [m for m in mounts if m.get("mountPath") == contract.ISSUER_BUNDLE]
        if len(local) != 1 or len(trust) != 1 or trust[0]["name"] == IDENTITY_VOLUME:
            _fail()
        if (
            local[0].get("mountPath") != contract.IDENTITY_MOUNT
            or local[0].get("readOnly", False) is not False
        ):
            _fail()
        if trust[0].get("readOnly") is not True:
            _fail()
        for mount in mounts:
            path = mount.get("mountPath")
            if (
                type(path) is not str
                or not path.startswith("/")
                or any(p in (".", "..") for p in path.split("/"))
                or "//" in path
                or "\x00" in path
            ):
                _fail()
            if mount is local[0] or mount is trust[0]:
                if (
                    (mount is local[0] and "subPath" in mount)
                    or (mount is trust[0] and mount.get("subPath", "issuer.pem") != "issuer.pem")
                    or "subPathExpr" in mount
                    or mount.get("mountPropagation", "None") != "None"
                ):
                    _fail()
            elif _overlaps(path.rstrip("/"), contract.IDENTITY_MOUNT) or _overlaps(
                path.rstrip("/"), contract.ISSUER_BUNDLE
            ):
                _fail()
        if any(m["name"] not in {v["name"] for v in volumes} for m in mounts):
            _fail()
    pod_security, security = spec.get("securityContext", {}), target.get("securityContext", {})
    if type(pod_security) is not dict or type(security) is not dict:
        _fail()
    for name, number in (("runAsUser", contract.WORKER_UID), ("runAsGroup", contract.WORKER_GID)):
        value = security.get(name, pod_security.get(name))
        if type(value) is not int or value != number:
            _fail()
    environment = _rows(target.get("env", []))
    uid = [row for row in environment if row["name"] == contract.POD_UID_ENV]
    if len(uid) != 1 or set(uid[0]) != {"name", "valueFrom"}:
        _fail()
    value_from = uid[0]["valueFrom"]
    if type(value_from) is not dict or set(value_from) != {"fieldRef"}:
        _fail()
    field = value_from["fieldRef"]
    if (
        type(field) is not dict
        or set(field) - {"apiVersion", "fieldPath"}
        or field.get("apiVersion", "v1") != "v1"
        or field.get("fieldPath") != "metadata.uid"
    ):
        _fail()


class _EnrollmentReader(kube._Reader):
    def __init__(self, *args: Any, expected: WorkerInputs, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.expected = expected

    async def get(self, path: str) -> Any:
        if self.count >= 16:
            _fail("enrollment_read_limit")
        value = await super().get(path)
        if "/pods/" in path:
            _mount_profile(kube._mapping(value).get("spec"), self.expected)
        elif "/deployments/" in path or "/replicasets/" in path:
            template = kube._mapping(kube._mapping(value).get("spec")).get("template")
            _mount_profile(kube._mapping(template).get("spec"), self.expected)
        return value


class _NoRedirect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # The pinned client calls this before another HTTP request, including same-origin redirects.
        return WorkerEnrollmentError("exec_handshake_refused", outcome_unknown=True)


def _quiet_logger() -> logging.Logger:
    logger = logging.Logger("aep.worker-enrollment.transport")
    logger.disabled = True
    logger.propagate = False
    logger.addHandler(logging.NullHandler())
    return logger


def _exec_url(runtime: KubernetesRuntime, expected: WorkerInputs, operation: str) -> str:
    command = [contract.PYTHON_EXECUTABLE, "-I", "-B", "-m", contract.MODULE, operation]
    query = [
        ("container", expected.container_name),
        ("stdin", "true"),
        ("stdout", "true"),
        ("stderr", "true"),
        ("tty", "false"),
    ]
    query.extend(("command", part) for part in command)
    return (
        "wss"
        + runtime.api_origin[5:]
        + f"/api/v1/namespaces/{expected.namespace.name}/pods/{expected.pod.name}/exec?"
        + urlencode(query)
    )


async def _exchange(connection: Any, raw: bytes) -> bytes:
    if connection.subprotocol != SUBPROTOCOL:
        _fail("exec_subprotocol_refused")
    for offset in range(0, len(raw), 16384):
        await connection.send(b"\x00" + raw[offset : offset + 16384])
    await connection.send(bytes([255, 0]))
    streams = {1: bytearray(), 2: bytearray(), 3: bytearray()}
    limits = {1: contract.MAX_RESPONSE_BYTES, 2: STDERR_BYTES, 3: STATUS_BYTES}
    closed: set[int] = set()
    total = count = 0
    while True:
        try:
            frame = await connection.recv()
        except ConnectionClosedOK:
            if connection.close_code != 1000:
                _fail("exec_incomplete")
            break
        count += 1
        if type(frame) is not bytes or not frame or len(frame) > FRAME_BYTES:
            _fail("exec_invalid_frame")
        total += len(frame)
        if count > MAX_MESSAGES or total > AGGREGATE_BYTES:
            _fail("exec_output_limit")
        channel = frame[0]
        if channel == 255:
            if len(frame) != 2 or frame[1] not in streams or frame[1] in closed:
                _fail("exec_invalid_close")
            closed.add(frame[1])
            continue
        if channel not in streams or channel in closed:
            _fail("exec_invalid_channel")
        if len(streams[channel]) + len(frame) - 1 > limits[channel]:
            _fail("exec_output_limit")
        streams[channel].extend(frame[1:])
    if streams[2]:
        _fail("exec_stderr")
    status = strict_json(bytes(streams[3]), max_bytes=STATUS_BYTES)
    if type(status) is not dict or status.get("status") != "Success":
        _fail("exec_command_failed")
    return bytes(streams[1])


async def _ceremony(
    runtime: KubernetesRuntime,
    expected_file: Path | str,
    issuer_trust_file: Path | str,
    *,
    certificate_chain_pem: bytes | None = None,
    csr_sha256: str | None = None,
) -> WorkerEnrollmentObservation:
    attempted = False
    try:
        expected = read_worker_inputs(expected_file)
        if runtime.namespace != expected.namespace.name:
            _fail("invalid_worker_expectations")
        trust = contract.certificate_chain_digest(
            protected_read(issuer_trust_file, contract.MAX_CHAIN_BYTES)
        )
        if certificate_chain_pem is None:
            request = contract.prepare_request(expected, trust)
        else:
            if csr_sha256 is None:
                _fail("invalid_certificate_input")
            request = contract.install_request(expected, trust, csr_sha256, certificate_chain_pem)
        raw = contract.encode_request(request)
        started, monotonic_start = kube._now(), kube.monotonic()
        duration = min(kube.MAX_SECONDS, (expected.expires_at - started).total_seconds())
        if duration <= 0:
            _fail("enrollment_expired")
        context = kube._tls(runtime)
        async with asyncio.timeout(duration):
            async with kube.AsyncClient(
                verify=context, timeout=kube.GET_SECONDS, follow_redirects=False, trust_env=False
            ) as client:
                reader = _EnrollmentReader(
                    client,
                    runtime,
                    expected.expires_at,
                    monotonic_start + duration,
                    expected=expected,
                )
                before = await worker._observe(reader, expected, started, monotonic_start)
                seconds = min(EXEC_SECONDS, reader.remaining())
                token = kube._token(runtime)
                attempted = True
                async with asyncio.timeout(seconds):
                    async with _NoRedirect(
                        _exec_url(runtime, expected, request.operation),
                        ssl=context,
                        additional_headers={"Authorization": "Bearer " + token},
                        subprotocols=[SUBPROTOCOL],
                        proxy=None,
                        compression=None,
                        extensions=None,
                        open_timeout=min(HANDSHAKE_SECONDS, seconds),
                        close_timeout=1,
                        ping_interval=None,
                        ping_timeout=None,
                        max_size=(FRAME_BYTES, FRAME_BYTES),
                        max_queue=4,
                        write_limit=32768,
                        user_agent_header=None,
                        logger=_quiet_logger(),
                    ) as connection:
                        del token
                        response = contract.parse_response(
                            await _exchange(connection, raw), request
                        )
                reader.remaining()
                after = await worker._observe(reader, expected, started, monotonic_start)
                if (
                    before.deployment_generation,
                    before.replica_set_generation,
                    before.observed_image_id,
                ) != (
                    after.deployment_generation,
                    after.replica_set_generation,
                    after.observed_image_id,
                ):
                    _fail("worker_replaced")
                return WorkerEnrollmentObservation(response, before, after)
    except asyncio.CancelledError:
        raise WorkerEnrollmentCancelled(outcome_unknown=attempted) from None
    except WorkerEnrollmentError as error:
        raise WorkerEnrollmentError(
            str(error), outcome_unknown=attempted or error.outcome_unknown
        ) from None
    except TimeoutError:
        raise WorkerEnrollmentError("enrollment_timeout", outcome_unknown=attempted) from None
    except (ValueError, TypeError, KeyError, OSError, httpx.HTTPError, WebSocketException):
        raise WorkerEnrollmentError("enrollment_refused", outcome_unknown=attempted) from None


async def prepare_worker_csr(
    runtime: KubernetesRuntime, expected_file: Path | str, issuer_trust_file: Path | str
) -> WorkerEnrollmentObservation:
    """Prepare only; authenticated observations and public CSR are not registration."""
    return await _ceremony(runtime, expected_file, issuer_trust_file)


async def install_worker_certificate(
    runtime: KubernetesRuntime,
    expected_file: Path | str,
    issuer_trust_file: Path | str,
    csr_sha256: str,
    certificate_chain_pem: bytes,
) -> WorkerEnrollmentObservation:
    """Install public material only. Unknown delivery requires exact-intent reconciliation."""
    if type(certificate_chain_pem) is not bytes:
        raise WorkerEnrollmentError("invalid_certificate_input")
    return await _ceremony(
        runtime,
        expected_file,
        issuer_trust_file,
        csr_sha256=csr_sha256,
        certificate_chain_pem=certificate_chain_pem,
    )
