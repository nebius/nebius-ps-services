"""Match a Responses stream to a retained, independently verified Run dispatch.

This is a comparison at the gateway boundary. The transaction owner verifies
signatures, admission, the single slot claim and current rights. It provides
the protected originals and a transport associated with that exact attempt.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.model_policy import admit_response
from ai_support.response_stream import ResponseBatch, _pinned, check_response_stream

_CONTRACTS = ContractRegistry()


@dataclass(frozen=True, slots=True, repr=False)
class RequestArtifact:
    artifact_id: str
    body: bytes


@dataclass(frozen=True, slots=True, repr=False)
class ResponseTransport:
    request_id: str
    upstream_sha256: str
    chunks: Iterable[bytes]
    closed: Callable[[], bool]


def _match_artifact(record: dict, side: str, artifact: RequestArtifact, maximum: int) -> None:
    if (
        type(artifact) is not RequestArtifact
        or type(artifact.artifact_id) is not str
        or artifact.artifact_id != record[side + "_artifact_id"]
        or type(artifact.body) is not bytes
        or not 0 < len(artifact.body) <= maximum
        or sha256(artifact.body).hexdigest() != record[side + "_sha256"]
    ):
        raise ValueError


def check_dispatched_stream(
    *,
    prepared: bytes,
    verified_preparation_sha256: str,
    dispatch: bytes,
    verified_dispatch_sha256: str,
    policy: dict,
    observation: dict,
    wire: bytes,
    event_schema: bytes,
    event_schema_artifact_id: str,
    received: RequestArtifact,
    upstream: RequestArtifact,
    transport: ResponseTransport,
) -> ResponseBatch:
    """Return an untrusted proposal batch without deriving any execution grant.

    Both requests must be the exact retained bytes at their respective
    boundaries. Only approved JSON syntax may differ between them. A failure
    leaves spend and execution disposition with their respective owners.
    """
    try:
        prep = _pinned(prepared, verified_preparation_sha256)
        _CONTRACTS.validate("PreparedModelInput", prep)
        record = _pinned(dispatch, verified_dispatch_sha256)
        _CONTRACTS.validate("ModelDispatchEvidence", record)
        profile = _pinned(wire, prep["wire_contract_digest"])
        _CONTRACTS.validate("ModelWireContract", profile)
        if (
            any(
                record[key] != prep[key]
                for key in (
                    "request_id",
                    "preparation_id",
                    "plan_sha256",
                    "binding",
                    "model_binding",
                    "coordinator",
                    "reservation_id",
                )
            )
            or record["actual_input_tokens"] != prep["input_tokens"]
            or datetime.fromisoformat(record["claimed_at"])
            >= datetime.fromisoformat(prep["expires_at"])
            or profile["execution_policy_sha256"] != prep["execution_policy_digest"]
            or type(transport) is not ResponseTransport
            or type(transport.request_id) is not str
            or transport.request_id != record["request_id"]
            or type(transport.upstream_sha256) is not str
            or transport.upstream_sha256 != record["upstream_sha256"]
        ):
            raise ValueError
        _match_artifact(record, "received", received, profile["max_request_bytes"])
        _match_artifact(record, "upstream", upstream, profile["max_request_bytes"])
        if record["actual_request_bytes"] != len(upstream.body) or (
            received.artifact_id == upstream.artifact_id and received.body != upstream.body
        ):
            raise ValueError
        admit_response(policy, profile, received.body, observation)
        body = admit_response(policy, profile, upstream.body, observation)
        plan = {"protocol": "responses", "body": body, "normalization": "json_syntax_only"}
        if (
            body.get("stream") is not True
            or sha256(canonical_json(plan)).hexdigest() != prep["plan_sha256"]
            or len(canonical_json(body)) != prep["planned_request_bytes"]
            or not 0 < body["max_output_tokens"] <= prep["reserved_output_tokens"]
            or policy["client_tool_manifest_sha256"] != prep["tool_manifest_digest"]
        ):
            raise ValueError
        return check_response_stream(
            request_id=record["request_id"],
            model=body["model"],
            wire=wire,
            verified_wire_sha256=prep["wire_contract_digest"],
            event_schema=event_schema,
            event_schema_artifact_id=event_schema_artifact_id,
            tool_manifest=canonical_json(body["tools"]),
            tool_manifest_sha256=prep["tool_manifest_digest"],
            chunks=transport.chunks,
            transport_closed=transport.closed,
        )
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError, OSError):
        raise ValueError("Response dispatch rejected") from None
