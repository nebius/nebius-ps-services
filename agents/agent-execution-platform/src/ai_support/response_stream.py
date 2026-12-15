"""Bounded Responses function-call stream comparison for the trusted gateway.

Only a completed, independently closed transport can return a batch. No event
authorizes execution, SDK resumption, settlement or a retry. The gateway owns
deadlines, current authorization, persistence and unknown-spend reconciliation.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, SchemaError, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_policy import _reject_constant, _same_json, _unique_members

_CONTRACTS = ContractRegistry()


@dataclass(frozen=True, slots=True, repr=False)
class FunctionProposal:
    item_id: str
    call_id: str
    name: str
    arguments: bytes


@dataclass(frozen=True, slots=True, repr=False)
class ResponseBatch:
    request_id: str
    response_id: str
    calls: tuple[FunctionProposal, ...]
    usage: bytes | None
    stream_sha256: str


def _identifier(value: Any) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError
    return value


def _pinned(raw: bytes, expected: str) -> Any:
    if type(raw) is not bytes or type(expected) is not str or sha256(raw).hexdigest() != expected:
        raise ValueError
    value = strict_json(raw, max_bytes=2097152)
    if canonical_json(value) != raw:
        raise ValueError
    return value


def _validator(schema: dict) -> Draft202012Validator:
    dialect = "https://json-schema.org/draft/2020-12/schema"
    if type(schema) is not dict or schema.get("$schema", dialect) != dialect:
        raise ValueError
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=Registry(), format_checker=FormatChecker())


def _object(raw: bytes, maximum_depth: int) -> dict:
    # The wire counts nested containers, including the outer object, not leaves.
    root = json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique_members, parse_constant=_reject_constant
    )
    if type(root) is not dict:
        raise ValueError
    pending = [(root, 1)]
    while pending:
        node, depth = pending.pop()
        if depth > maximum_depth:
            raise ValueError
        children = node.values() if type(node) is dict else node
        pending.extend((child, depth + 1) for child in children if type(child) in (dict, list))
    # Reject invalid Unicode, unsafe integers and exponent overflow.
    canonical_json(root)
    return root


def _event(frame: bytes, depth: int) -> dict:
    lines = frame[:-2].split(b"\n", 2)
    label = None
    if len(lines) == 2 and lines[0].startswith(b"event:"):
        label = lines.pop(0)[6:].removeprefix(b" ").decode("utf-8")
    if len(lines) != 1 or not lines[0].startswith(b"data:"):
        raise ValueError
    event = _object(lines[0][5:], depth)
    if label is not None and label != event["type"]:
        raise ValueError
    return event


def _frames(chunks: Iterable[bytes], wire: dict, update: Callable[[bytes], None]) -> Iterator[dict]:
    remaining = wire["max_response_bytes"]
    maximum = wire["max_event_bytes"]
    count = wire["max_response_events"]
    buf = bytearray()
    for chunk in chunks:
        if type(chunk) is not bytes or not chunk or len(chunk) > remaining or b"\r" in chunk:
            raise ValueError
        remaining -= len(chunk)
        update(chunk)
        for byte in chunk:
            if not count or len(buf) >= maximum:
                raise ValueError
            buf.append(byte)
            if byte == 10 and buf.endswith(b"\n\n"):
                count -= 1
                yield _event(bytes(buf), wire["max_json_depth"])
                buf.clear()
    if buf:
        raise ValueError


@dataclass(slots=True, repr=False)
class _Call:
    initial: dict
    index: int
    pieces: bytearray = field(default_factory=bytearray)
    closed: bool = False
    final: dict | None = None

    def accept(self, event: dict, wire: dict, validator: Draft202012Validator) -> None:
        kind = event["type"]
        if self.final is not None:
            raise ValueError
        if kind == "response.output_item.done":
            item = event["item"]
            if (
                not self.closed
                or item["type"] != "function_call"
                or item["status"] != "completed"
                or any(item[key] != self.initial[key] for key in ("id", "name", "call_id"))
                or item["arguments"] != self.pieces.decode()
            ):
                raise ValueError
            validator.validate(_object(bytes(self.pieces), wire["max_json_depth"]))
            self.final = item
        elif self.closed:
            raise ValueError
        elif kind == "response.function_call_arguments.delta":
            if type(event["delta"]) is not str:
                raise ValueError
            delta = event["delta"].encode()
            if len(delta) > wire["max_argument_bytes"] - len(self.pieces):
                raise ValueError
            self.pieces.extend(delta)
        elif kind == "response.function_call_arguments.done":
            if event["arguments"] != self.pieces.decode():
                raise ValueError
            self.closed = True
        else:
            raise ValueError

    def proposal(self) -> FunctionProposal:
        return FunctionProposal(
            self.initial["id"], self.initial["call_id"], self.initial["name"], bytes(self.pieces)
        )


def _tools(manifest: Any) -> dict[str, Draft202012Validator]:
    if type(manifest) is not list:
        raise ValueError
    validators = {}
    for tool in manifest:
        name = _identifier(tool["name"])
        if tool["type"] != "function" or name in validators:
            raise ValueError
        validators[name] = _validator(tool["parameters"])
    return validators


def _response(event: dict, model: str) -> dict:
    response = event["response"]
    if (
        type(response) is not dict
        or response.get("model", model) != model
        or response.get("store", False) is not False
        or response.get("background", False) is not False
        or response.get("truncation", "disabled") != "disabled"
        or any(
            response.get(key) is not None
            for key in (
                "error",
                "incomplete_details",
                "refusal",
                "previous_response_id",
                "conversation",
            )
        )
    ):
        raise ValueError
    return response


def _complete(response: dict, calls: dict[str, _Call]) -> bytes | None:
    if (
        response["status"] != "completed"
        or not calls
        or any(call.final is None for call in calls.values())
        or not _same_json(response["output"], [call.final for call in calls.values()])
    ):
        raise ValueError
    usage = response.get("usage")
    if usage is None:
        return None
    if type(usage) is not dict or any(
        type(usage.get(k)) is not int or usage[k] < 0 for k in ("input_tokens", "output_tokens")
    ):
        raise ValueError
    return canonical_json(usage)


def check_response_stream(
    *,
    request_id: str,
    model: str,
    wire: bytes,
    verified_wire_sha256: str,
    event_schema: bytes,
    event_schema_artifact_id: str,
    tool_manifest: bytes,
    tool_manifest_sha256: str,
    chunks: Iterable[bytes],
    transport_closed: Callable[[], bool],
) -> ResponseBatch:
    """Validate one admitted request's LF-framed function-call response.

    Supply original signed-profile pins and the complete decoded transport,
    including framing. The transport owner confirms the end independently.
    No partial return, transport retry or tool execution occurs here.
    """
    try:
        _identifier(request_id)
        _identifier(model)
        profile = _pinned(wire, verified_wire_sha256)
        _CONTRACTS.validate("ModelWireContract", profile)
        if (
            profile["protocol"] != "responses"
            or type(event_schema_artifact_id) is not str
            or profile["event_schema_artifact_id"] != event_schema_artifact_id
        ):
            raise ValueError
        schema = _validator(_pinned(event_schema, profile["event_schema_sha256"]))
        tools = _tools(_pinned(tool_manifest, tool_manifest_sha256))
        digest = sha256()
        identity = None
        sequence = None
        usage = None
        progressed = False
        complete = False
        calls: dict[str, _Call] = {}
        call_ids: set[str] = set()
        for event in _frames(chunks, profile, digest.update):
            if complete:
                raise ValueError
            schema.validate(event)
            kind = event["type"]
            if "sequence_number" in event:
                number = event["sequence_number"]
                if (
                    type(number) is not int
                    or number < 0
                    or (identity is not None and number != sequence)
                ):
                    raise ValueError
                sequence = number + 1
            elif sequence is not None:
                raise ValueError
            if identity is None:
                if kind != "response.created":
                    raise ValueError
                start = _response(event, model)
                if (
                    start.get("status", "in_progress") != "in_progress"
                    or start.get("output", []) != []
                ):
                    raise ValueError
                identity = _identifier(start["id"])
                if event.get("response_id", identity) != identity:
                    raise ValueError
                continue
            if event.get("response_id", identity) != identity:
                raise ValueError
            if kind == "response.in_progress":
                progress = _response(event, model)
                if (
                    progressed
                    or calls
                    or progress["id"] != identity
                    or progress["status"] != "in_progress"
                    or progress.get("output", []) != []
                ):
                    raise ValueError
                progressed = True
                continue
            if kind == "response.completed":
                final = _response(event, model)
                if final["id"] != identity:
                    raise ValueError
                usage = _complete(final, calls)
                complete = True
                continue
            if kind == "response.output_item.added":
                item = event["item"]
                key = _identifier(item["id"])
                call_id = _identifier(item["call_id"])
                if (
                    item["type"] != "function_call"
                    or item["name"] not in tools
                    or key in calls
                    or call_id in call_ids
                    or item["arguments"] != ""
                    or item.get("status", "in_progress") != "in_progress"
                ):
                    raise ValueError
                calls[key] = _Call(item, len(calls))
                call_ids.add(call_id)
            else:
                key = (
                    event["item"]["id"] if kind == "response.output_item.done" else event["item_id"]
                )
            call = calls[key]
            index = event.get("output_index", call.index)
            if (
                type(index) is not int
                or index != call.index
                or event.get("item_id", key) != key
                or any(
                    event.get(field, call.initial[field]) != call.initial[field]
                    for field in ("name", "call_id")
                )
            ):
                raise ValueError
            if kind != "response.output_item.added":
                call.accept(event, profile, tools[call.initial["name"]])
        if not complete or identity is None or transport_closed() is not True:
            raise ValueError
        return ResponseBatch(
            request_id,
            identity,
            tuple(call.proposal() for call in calls.values()),
            usage,
            digest.hexdigest(),
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        OSError,
        SchemaError,
        ValidationError,
        Unresolvable,
    ):
        raise ValueError("Responses stream rejected") from None
