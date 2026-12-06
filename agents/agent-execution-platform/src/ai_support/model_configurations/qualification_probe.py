"""One fixed synthetic Responses transport and independent bounded evidence checks.

The transport does not grant itself a send: the protected C10 parent must commit
the one-send claim before starting its fixed executor child. No ordinary model
admission flags, agent Run or provider SDK are used here.
"""

from __future__ import annotations

import hashlib
import socket
import ssl
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry

from ai_support.configuration_model_artifacts import _schema_object
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations.qualification import (
    MAX_EXECUTION_SECONDS,
    PROFILE,
    _hash,
    _integer,
    _object,
    _text,
    _time,
    execution_remaining,
)
from ai_support.model_policy import _validate_policy, _validate_request_policy, _walk_json

REQUEST_LIMIT = 65536
RESPONSE_LIMIT = 1048576
HEADER_LIMIT = 16384


@dataclass(frozen=True, repr=False)
class ProbeExecution:
    response_bytes: bytes | None
    transcript_bytes: bytes


def _endpoint(value):
    if type(value) is not str or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError("Qualification endpoint rejected")
    target = urlsplit(value)
    if (
        target.scheme != "https"
        or target.hostname != "127.0.0.1"
        or target.port is None
        or not 1 <= target.port <= 65535
        or target.username is not None
        or target.password is not None
        or target.path != "/v1/responses"
        or target.query
        or target.fragment
        or target.netloc != f"127.0.0.1:{target.port}"
    ):
        raise ValueError("Qualification endpoint rejected")
    return target


def execute_fixed_probe(
    request_bytes: bytes,
    *,
    endpoint: str,
    tls_ca_pem: bytes,
    deadline: datetime,
    claimed_at: datetime,
    execution_seconds: int,
    attempt_bytes: bytes,
    wire_bytes: bytes,
) -> ProbeExecution:
    """Perform at most one POST to the exact controlled target; never retry."""
    attempt = _object(
        strict_json(attempt_bytes, max_bytes=8192),
        "attempt_id operation_id verification_id reservation_id request_id fixture_manifest_id target_binding_id request_sha256",
    )
    for value in attempt.values():
        _text(value)
    if canonical_json(attempt) != attempt_bytes:
        raise ValueError("Qualification attempt rejected")
    wire = strict_json(wire_bytes)
    ContractRegistry().validate("ModelWireContract", wire)
    if wire["protocol"] != "responses" or canonical_json(wire) != wire_bytes:
        raise ValueError("Qualification wire rejected")
    for key, value in wire.items():
        if key.startswith("max_"):
            _integer(value)
    if (
        type(request_bytes) is not bytes
        or not 0 < len(request_bytes) <= min(REQUEST_LIMIT, wire["max_request_bytes"])
        or type(tls_ca_pem) is not bytes
        or not 0 < len(tls_ca_pem) <= 1048576
    ):
        raise ValueError("Qualification input rejected")
    if attempt["request_sha256"] != hashlib.sha256(request_bytes).hexdigest():
        raise ValueError("Qualification request identity differs")
    request = strict_json(request_bytes, max_bytes=REQUEST_LIMIT)
    ContractRegistry().validate("ResponsesWireRequest", request)
    _validate_request_policy(request, [])
    for _ in _walk_json(request, wire["max_json_depth"]):
        pass
    if canonical_json(request) != request_bytes:
        raise ValueError("Qualification request rejected")
    target = _endpoint(endpoint)
    remaining = execution_remaining(
        deadline=deadline, claimed_at=claimed_at, execution_seconds=execution_seconds
    )
    until = time.monotonic() + remaining
    started = datetime.now(UTC).isoformat()
    sent, status, response, outcome, code = 0, None, None, "definite_no_send", None
    channel = None

    def budget():
        left = min(until - time.monotonic(), (deadline - datetime.now(UTC)).total_seconds())
        if left <= 0:
            raise TimeoutError("Qualification deadline expired")
        return left

    try:
        context = ssl.create_default_context(cadata=tls_ca_pem.decode("ascii"))
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        raw_socket = socket.create_connection(("127.0.0.1", target.port), timeout=budget())
        try:
            raw_socket.settimeout(budget())
            channel = context.wrap_socket(
                raw_socket, server_hostname="127.0.0.1", suppress_ragged_eofs=False
            )
        except BaseException:
            raw_socket.close()
            raise
        headers = (
            f"POST /v1/responses HTTP/1.1\r\nHost: {target.netloc}\r\n"
            "Content-Type: application/json\r\nAccept: text/event-stream\r\n"
            f"Content-Length: {len(request_bytes)}\r\nConnection: close\r\n\r\n"
        ).encode("ascii")
        channel.settimeout(budget())
        sent, outcome = 1, "unknown"  # before sendall: a partial write is ambiguous.
        channel.sendall(headers + request_bytes)
        received = bytearray()
        while b"\r\n\r\n" not in received:
            channel.settimeout(budget())
            block = channel.recv(min(4096, HEADER_LIMIT + 1 - len(received)))
            if not block:
                raise ValueError("Qualification response incomplete")
            received.extend(block)
            if len(received) > HEADER_LIMIT:
                raise ValueError("Qualification headers exceed limit")
        head, body = bytes(received).split(b"\r\n\r\n", 1)
        lines = head.decode("ascii").split("\r\n")
        status_line = lines.pop(0).split(" ", 2)
        if (
            len(status_line) < 2
            or status_line[0] not in ("HTTP/1.0", "HTTP/1.1")
            or not status_line[1].isdigit()
        ):
            raise ValueError("Qualification status rejected")
        status = int(status_line[1])
        fields = {}
        for line in lines:
            name, separator, value = line.partition(":")
            if not separator or name.lower() in fields or name != name.strip():
                raise ValueError("Qualification headers rejected")
            fields[name.lower()] = value.strip()
        if (
            "transfer-encoding" in fields
            or "content-encoding" in fields
            or fields.get("content-type", "").split(";", 1)[0] != "text/event-stream"
            or not fields.get("content-length", "").isascii()
            or not fields.get("content-length", "").isdigit()
        ):
            raise ValueError("Qualification framing rejected")
        size = int(fields["content-length"])
        if not 0 < size <= min(RESPONSE_LIMIT, wire["max_response_bytes"]) or len(body) > size:
            raise ValueError("Qualification response exceeds limit")
        chunks = [body]
        count = len(body)
        while count < size:
            channel.settimeout(budget())
            block = channel.recv(min(65536, size - count))
            if not block:
                raise ValueError("Qualification response incomplete")
            chunks.append(block)
            count += len(block)
        response = b"".join(chunks)
        # Initiate orderly TLS shutdown after the finite body. The target first
        # observes close_notify, then answers it. Extra application data, ragged
        # EOF or timeout is an unknown outcome, never a completed observation.
        channel.settimeout(budget())
        plain_socket = channel.unwrap()
        channel = None
        plain_socket.close()  # No plaintext exchange after TLS shutdown.
        outcome = "completed"
    except (OSError, ValueError, UnicodeError, OverflowError):
        code = "qualification_transport_failed"
    finally:
        if channel is not None:
            channel.close()
    transcript = {
        "schema_version": 1,
        **{
            key: attempt[key]
            for key in (
                "operation_id",
                "verification_id",
                "reservation_id",
                "request_id",
                "fixture_manifest_id",
                "target_binding_id",
            )
        },
        "executor_implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "method": "POST",
        "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
        "response_sha256": hashlib.sha256(response).hexdigest() if response is not None else None,
        "attempted_sends": sent,
        "outcome": outcome,
        "http_status": status,
        "request_bytes": len(request_bytes),
        "response_bytes": len(response) if response is not None else 0,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "usage": None,
        "failure_code": code,
    }
    return ProbeExecution(response, canonical_json(transcript))


def response_events(raw: bytes, wire: dict) -> tuple[dict, ...]:
    """Closed finite SSE framing; no partial events or ignored event types."""
    if type(raw) is not bytes or not 0 < len(raw) <= min(
        RESPONSE_LIMIT, wire["max_response_bytes"]
    ):
        raise ValueError("Qualification event bytes rejected")
    if not raw.endswith(b"\n\n") or b"\r" in raw:
        raise ValueError("Qualification event framing rejected")
    frames = raw[:-2].split(b"\n\n")
    if len(frames) > wire["max_response_events"]:
        raise ValueError("Qualification event count rejected")
    events = []
    for frame in frames:
        if len(frame) > wire["max_event_bytes"]:
            raise ValueError("Qualification event exceeds limit")
        lines = frame.split(b"\n")
        if len(lines) == 2 and lines[0].startswith(b"event: "):
            name = lines.pop(0)[7:].decode("utf-8")
        elif len(lines) == 1:
            name = None
        else:
            raise ValueError("Qualification event framing rejected")
        if not lines[0].startswith(b"data: "):
            raise ValueError("Qualification event data rejected")
        event = strict_json(lines[0][6:], max_bytes=wire["max_event_bytes"])
        if type(event) is not dict or name is not None and event.get("type") != name:
            raise ValueError("Qualification event identity rejected")
        for _ in _walk_json(event, wire["max_json_depth"]):
            pass
        events.append(event)
    return tuple(events)


def _validate_probe_request(*, request_bytes, request_schema, wire, policy, model_id):
    _validate_policy(policy, wire)
    _schema_object(request_schema)
    request = strict_json(request_bytes, max_bytes=min(REQUEST_LIMIT, wire["max_request_bytes"]))
    ContractRegistry().validate("ResponsesWireRequest", request)
    _validate_request_policy(request, [])
    for _ in _walk_json(request, wire["max_json_depth"]):
        pass
    if request["model"] != model_id or canonical_json(request) != request_bytes:
        raise ValueError("Qualification model differs")
    Draft202012Validator(
        request_schema, registry=Registry(), format_checker=FormatChecker()
    ).validate(request)
    return request


def validate_probe_structure(
    *, request_bytes, response_bytes, request_schema, event_schema, wire, policy, model_id
):
    """Structural comparison only; actual ownership/accounting is checked separately."""
    request = _validate_probe_request(
        request_bytes=request_bytes,
        request_schema=request_schema,
        wire=wire,
        policy=policy,
        model_id=model_id,
    )
    _schema_object(event_schema)
    events = response_events(response_bytes, wire)
    if tuple(event.get("type") for event in events) != ("response.created", "response.completed"):
        raise ValueError("Qualification terminal sequence rejected")
    validator = Draft202012Validator(
        event_schema, registry=Registry(), format_checker=FormatChecker()
    )
    for event in events:
        validator.validate(event)
    first, final = (event["response"] for event in events)
    if (
        first["id"] != final["id"]
        or first["model"] != model_id
        or final["model"] != model_id
        or final["status"] != "completed"
        or final.get("error") is not None
    ):
        raise ValueError("Qualification response identity differs")
    return request, final


def _one(rows, field, identity):
    matched = [row for row in rows if row[field] == identity]
    if len(matched) != 1:
        raise ValueError("Qualification selected declaration unavailable")
    return matched[0]


def selected_probe_inputs(plan):
    """Derive exact declarations from the authenticated original import only."""
    from ai_support.model_configurations.qualification_fixture import parse_fixture_manifest

    manifest = parse_fixture_manifest(plan.fixture_manifest_bytes)
    imported = plan.imported
    profile = strict_json(imported.profile_bytes)
    registry = strict_json(imported.registry_bytes)
    settings = strict_json(plan.selected_settings_bytes)
    contracts = ContractRegistry()
    contracts.validate("ProjectModelSettings", settings)
    if (
        type(settings["deadline_seconds"]) is not int
        or not 1 <= settings["deadline_seconds"] <= MAX_EXECUTION_SECONDS
    ):
        raise ValueError("Qualification execution deadline exceeds the fixed profile")
    if canonical_json(settings) != plan.selected_settings_bytes:
        raise ValueError("Qualification settings differ")
    model = _one(profile["spec"]["model_profiles"], "profile_id", settings["model_profile_id"])
    service = _one(profile["spec"]["services"], "binding_id", model["binding_id"])
    wire = _one(registry["model_wire_contracts"], "wire_contract_id", model["wire_contract_id"])
    auth = _one(
        registry["authentication_profiles"], "profile_id", manifest["authentication_profile_id"]
    )
    if (
        manifest["profile"] != PROFILE
        or manifest["model_profile_id"] != model["profile_id"]
        or manifest["provider_profile_id"] != settings["provider_profile_id"]
        or manifest["target_binding_id"] != service["binding_id"]
        or service["kind"] != "model"
        or service["secret_refs"]
        or "workload_identity_binding_id" in service
        or manifest["endpoint"] != service["endpoint"]
        or model["protocol"] != "responses"
        or wire["protocol"] != "responses"
        or settings["provider_revision"] != model["provider_revision"]
        or wire["provider_revision"] != model["provider_revision"]
        or settings["connection_grant_id"] is not None
        or auth["auth_profile"] != "none"
        or auth["credential_scheme"] != "none"
        or auth["target"]["kind"] != "model_provider"
        or canonical_json(auth["target"]) != canonical_json(manifest["authentication_target"])
        or _hash(auth) != manifest["authentication_profile_sha256"]
        or service["binding_id"] not in auth["allowed_destination_binding_ids"]
        or _hash(wire) != manifest["wire_contract_sha256"]
    ):
        raise ValueError("Qualification selected declaration differs")
    _endpoint(service["endpoint"])
    artifacts = dict(imported.artifact_bytes_by_id)

    def artifact(identity, expected):
        raw = artifacts.get(identity)
        if type(raw) is not bytes or hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Qualification original artifact unavailable")
        value = strict_json(raw)
        if canonical_json(value) != raw:
            raise ValueError("Qualification original artifact differs")
        return value

    request_schema = artifact(wire["request_schema_artifact_id"], wire["request_schema_sha256"])
    event_schema = artifact(wire["event_schema_artifact_id"], wire["event_schema_sha256"])
    policy = artifact(wire["execution_policy_artifact_id"], wire["execution_policy_sha256"])
    tools = artifact(
        policy["client_tool_manifest_artifact_id"], policy["client_tool_manifest_sha256"]
    )
    _validate_policy(policy, wire)
    if (
        tools != []
        or policy["runtime_digest"] != wire["runtime_digest"]
        or policy["sdk_policy"]["dependency_closure_sha256"] != imported.runtime_lock_sha256
    ):
        raise ValueError("Qualification runtime or tools differ")
    for name in ("max_output_tokens", "max_cost_microunits", "deadline_seconds"):
        _integer(settings[name], 0 if name == "max_cost_microunits" else 1)
        if settings[name] > model[name]:
            raise ValueError("Qualification settings exceed original ceiling")
    selected = {
        "model_profile_digest": _hash(model),
        "provider_binding_digest": _hash(service),
        "authentication_profile_id": auth["profile_id"],
        "authentication_profile_digest": _hash(auth),
        "auth_profile": "none",
        "credential_generation": None,
        "connection_grant_id": None,
        "connection_grant_revision": None,
        "wire_contract_id": wire["wire_contract_id"],
        "wire_contract_digest": _hash(wire),
        "execution_policy_sha256": wire["execution_policy_sha256"],
        "request_schema_sha256": wire["request_schema_sha256"],
        "event_schema_sha256": wire["event_schema_sha256"],
        "client_tool_manifest_sha256": policy["client_tool_manifest_sha256"],
        "runtime_digest": wire["runtime_digest"],
        "runtime_lock_sha256": imported.runtime_lock_sha256,
    }
    return {
        "manifest": manifest,
        "settings": settings,
        "model": model,
        "service": service,
        "wire": wire,
        "policy": policy,
        "request_schema": request_schema,
        "event_schema": event_schema,
        "selected": selected,
    }


def validate_probe_plan(plan):
    """Pre-dispatch pure checks; a valid plan does not authorize a send."""
    chosen = selected_probe_inputs(plan)
    request = _validate_probe_request(
        request_bytes=plan.request_bytes,
        request_schema=chosen["request_schema"],
        wire=chosen["wire"],
        policy=chosen["policy"],
        model_id=chosen["model"]["model_id"],
    )
    if (
        hashlib.sha256(plan.request_bytes).hexdigest() != chosen["manifest"]["request_sha256"]
        or type(request.get("max_output_tokens")) is not int
        or request["max_output_tokens"] != chosen["settings"]["max_output_tokens"]
    ):
        raise ValueError("Qualification original request or settings differs")
    return chosen


def _complete_usage(value, *, max_tokens, max_output_tokens, max_cost):
    ContractRegistry().validate("ModelUsage", value)
    if value["availability"] != "complete" or value["billing_basis"] != "token":
        raise ValueError("Qualification usage unavailable")
    for name in (
        "total_input_tokens",
        "uncached_input_tokens",
        "cache_read_input_tokens",
        "cache_write_input_tokens",
        "output_tokens",
        "billed_cost_microunits",
    ):
        _integer(value[name], 0)
    if (
        value["total_input_tokens"]
        != value["uncached_input_tokens"]
        + value["cache_read_input_tokens"]
        + value["cache_write_input_tokens"]
        or value["cache_write_input_tokens"] != 0
        or value["cache_write_breakdown"] != []
        or value["total_input_tokens"] + value["output_tokens"] > max_tokens
        or value["output_tokens"] > max_output_tokens
        or value["billed_cost_microunits"] != 0
        or value["billed_cost_microunits"] > max_cost
    ):
        raise ValueError("Qualification usage exceeds the fixed profile")
    return value


def _verify_observations(*, plan, attempt, raw, lifecycle, target_bytes, accounting):
    """Pure independent comparison; only verify_model_probe supplies real owners."""
    chosen = validate_probe_plan(plan)
    manifest, wire, settings = (chosen[name] for name in ("manifest", "wire", "settings"))
    grant, reservation = accounting["grant"], accounting["reservation"]
    ContractRegistry().validate("ConfigurationVerificationGrant", grant)
    if (
        accounting["state"] not in ("claimed", "unknown")
        or accounting["settled_cost_microunits"] is not None
        or attempt["verification_id"] != grant["verification_id"]
        or attempt["reservation_id"] != grant["budget"]["reservation_id"]
        or grant["fixture_manifest_id"] != manifest["fixture_manifest_id"]
        or manifest["tenant_id"] not in grant["allowed_tenant_ids"]
        or manifest["target_scope_id"] not in grant["allowed_target_scope_ids"]
        or grant["configuration_digest"]
        != plan.imported.reference["desired_revision"]["configuration_digest"]
        or grant["desired_generation"] != plan.imported.reference["desired_revision"]["generation"]
        or grant["release_manifest_digest"] != plan.imported.reference["release_manifest_digest"]
        or reservation["grant_sha256"] != _hash(grant)
        or reservation["reservation_id"] != attempt["reservation_id"]
    ):
        raise ValueError("Qualification accounting differs")
    transcript = _object(
        strict_json(raw.executor_transcript_bytes, max_bytes=65536),
        "schema_version operation_id verification_id reservation_id request_id fixture_manifest_id target_binding_id executor_implementation_sha256 method request_sha256 response_sha256 attempted_sends outcome http_status request_bytes response_bytes started_at finished_at usage failure_code",
    )
    target = _object(
        strict_json(raw.target_observation_bytes, max_bytes=65536),
        "schema_version attempt_id operation_id verification_id reservation_id request_id fixture_manifest_id target_binding_id implementation_sha256 requests emitted_usage",
    )
    if (
        canonical_json(transcript) != raw.executor_transcript_bytes
        or canonical_json(target) != raw.target_observation_bytes
        or type(transcript["schema_version"]) is not int
        or transcript["schema_version"] != 1
        or type(target["schema_version"]) is not int
        or target["schema_version"] != 1
    ):
        raise ValueError("Qualification observation encoding differs")
    for key in (
        "operation_id",
        "verification_id",
        "reservation_id",
        "request_id",
        "fixture_manifest_id",
        "target_binding_id",
    ):
        if transcript[key] != attempt[key] or target[key] != attempt[key]:
            raise ValueError("Qualification observation identity differs")
    if (
        target["attempt_id"] != attempt["attempt_id"]
        or target["implementation_sha256"] != manifest["implementation_sha256"]
        or transcript["executor_implementation_sha256"] != manifest["executor_sha256"]
        or transcript["method"] != "POST"
        or transcript["attempted_sends"] != 1
        or type(transcript["attempted_sends"]) is not int
        or transcript["outcome"] != "completed"
        or transcript["http_status"] != 200
        or transcript["failure_code"] is not None
        or transcript["usage"] is not None
        or raw.request_bytes != plan.request_bytes
        or raw.response_bytes is None
    ):
        raise ValueError("Qualification executor evidence differs")
    for name in ("target_pid", "target_pgid", "executor_pid", "executor_pgid"):
        _integer(getattr(lifecycle, name))
    if not all(
        getattr(lifecycle, key) is True
        for key in ("target_quiescent", "executor_quiescent", "listener_closed", "observation_eof")
    ):
        raise ValueError("Qualification cleanup unresolved")
    request_digest, response_digest = (
        hashlib.sha256(raw.request_bytes).hexdigest(),
        hashlib.sha256(raw.response_bytes).hexdigest(),
    )
    if (
        request_digest != manifest["request_sha256"]
        or request_digest != attempt["request_sha256"]
        or response_digest != manifest["response_sha256"]
        or transcript["request_sha256"] != request_digest
        or transcript["response_sha256"] != response_digest
        or type(transcript["request_bytes"]) is not int
        or transcript["request_bytes"] != len(raw.request_bytes)
        or type(transcript["response_bytes"]) is not int
        or transcript["response_bytes"] != len(raw.response_bytes)
        or type(target["requests"]) is not list
        or len(target["requests"]) != 1
        or target_bytes != ((raw.request_bytes, raw.response_bytes),)
    ):
        raise ValueError("Qualification observed effects differ")
    request_observation = {
        "method": "POST",
        "path": "/v1/responses",
        "request_sha256": request_digest,
        "request_bytes": len(raw.request_bytes),
        "response_sha256": response_digest,
        "response_bytes": len(raw.response_bytes),
        "http_status": 200,
    }
    if canonical_json(target["requests"][0]) != canonical_json(request_observation):
        raise ValueError("Qualification target evidence differs")
    request, response = validate_probe_structure(
        request_bytes=raw.request_bytes,
        response_bytes=raw.response_bytes,
        request_schema=chosen["request_schema"],
        event_schema=chosen["event_schema"],
        wire=wire,
        policy=chosen["policy"],
        model_id=chosen["model"]["model_id"],
    )
    if (
        type(request.get("max_output_tokens")) is not int
        or request["max_output_tokens"] != settings["max_output_tokens"]
        or canonical_json(response.get("usage")) != canonical_json(target["emitted_usage"])
    ):
        raise ValueError("Qualification request or usage differs")
    usage = _complete_usage(
        response["usage"],
        max_tokens=grant["budget"]["max_tokens"],
        max_output_tokens=settings["max_output_tokens"],
        max_cost=min(settings["max_cost_microunits"], grant["budget"]["max_cost_microunits"]),
    )
    started, finished = _time(transcript["started_at"]), _time(transcript["finished_at"])
    observed_at = datetime.now(UTC)
    if (
        not started <= finished <= observed_at
        or finished >= min(_time(grant["expires_at"]), _time(grant["budget"]["deadline"]))
        or (finished - started).total_seconds() > settings["deadline_seconds"]
    ):
        raise ValueError("Qualification deadline exceeded")
    observations = canonical_json({"target": target, "lifecycle": asdict(lifecycle)})
    report = {
        "schema_version": 1,
        "profile": PROFILE,
        **{
            key: attempt[key]
            for key in (
                "operation_id",
                "verification_id",
                "reservation_id",
                "request_id",
                "fixture_manifest_id",
            )
        },
        "status": "succeeded",
        "blocking_codes": [],
        "cleanup_status": "quiescent",
        "request_sha256": request_digest,
        "response_sha256": response_digest,
        "executor_transcript_sha256": hashlib.sha256(raw.executor_transcript_bytes).hexdigest(),
        "independent_observations_sha256": hashlib.sha256(observations).hexdigest(),
        "model_profile_digest": _hash(chosen["model"]),
        "wire_contract_digest": _hash(wire),
        "usage": usage,
        "observed_request_count": 1,
        "observed_effect_count": 0,
        "observed_at": observed_at.isoformat(),
    }
    encoded = canonical_json(report)
    if len(encoded) > 65536 or len(observations) > 65536:
        raise ValueError("Qualification report exceeds limit")
    return encoded


def verify_model_probe(
    owner, *, deployment_id, environment_id, verification_id, reservation_id, operation_id
) -> bytes:
    """Grade genuine live target/executor evidence independently of their claims."""
    from ai_support.deployment_control.configuration_verification import VerificationAttemptOwner
    from ai_support.model_configurations.qualification_fixture import (
        ParentLifecycleEvidence,
        RawProbeEvidence,
    )

    if type(owner) is not VerificationAttemptOwner:
        raise ValueError("Qualification observation owner unavailable")
    identities = dict(
        deployment_id=deployment_id,
        environment_id=environment_id,
        verification_id=verification_id,
        reservation_id=reservation_id,
        operation_id=operation_id,
    )
    attempt = owner.read_model_probe_attempt(**identities)
    plan = owner.read_model_probe_plan(**identities)
    raw, lifecycle = owner.read_model_probe_evidence(**identities)
    if type(raw) is not RawProbeEvidence or type(lifecycle) is not ParentLifecycleEvidence:
        raise ValueError("Qualification observation owner differs")
    target_bytes = owner.read_model_probe_target_bytes(**identities)
    accounting = owner.read_accounting(**identities)
    return _verify_observations(
        plan=plan,
        attempt=attempt,
        raw=raw,
        lifecycle=lifecycle,
        target_bytes=target_bytes,
        accounting=accounting,
    )
