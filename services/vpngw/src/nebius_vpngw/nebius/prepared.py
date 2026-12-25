"""Exact provider mutations prepared inside the adapter.

A feature holds a ``PreparedRequest``: the registered request type, the SHA-256
of its deterministic serialization and the few identity facts a workflow
reviews. The generated message stays private. It is kept as its exact bytes and
decoded again only to submit it, to journal it or to compare it with a fresh
observation from the same read. Unknown fields, explicit defaults and extension
bytes therefore survive unchanged, and no feature can edit, clone or
reserialize a provider message.

A value is built only from a generated message inside the adapter. Its type
comes from the message class, and its bytes, digest and facts are derived
together; nothing can be replaced afterwards. Some request types share a wire
shape and the digest covers bytes only, so the type is never accepted apart
from the message that defines it, except when decoding a journal that records
both.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from .errors import sanitize_cause
from .mutations import MUTATIONS, Mutation, mutation_for_class
from .observations import Observed


class PreparedRequestError(ValueError):
    """Recorded request evidence cannot reproduce one exact provider request."""


@dataclass(frozen=True)
class InterfaceRequest:
    """One requested Compute network interface and its address bindings."""

    name: str
    subnet_id: str
    allocation_id: str
    public_allocation_id: str


@dataclass(frozen=True)
class RequestFacts:
    """Identity facts a workflow reviews before admitting a submission."""

    resource_id: str
    parent_id: str
    name: str
    labels: tuple[tuple[str, str], ...]
    network_id: str
    route_table_id: str
    cidrs: tuple[str, ...]
    interfaces: tuple[InterfaceRequest, ...]
    member_id: str
    grant: tuple[str, str]
    resource_version: int
    spec_sha256: str
    destination: str = ""
    next_hop_allocation_id: str | None = None


class PreparedRequest:
    """One exact registered mutation; only immutable workflow facts are public."""

    __slots__ = ("_facts", "_payload", "_request_type", "_sha256")

    _facts: RequestFacts
    _payload: bytes
    _request_type: str
    _sha256: str

    def __init__(self, request: Any) -> None:
        request_type = mutation_for_class(type(request)).request_name
        payload = _encode(request)
        decoded = _decode(request_type, payload)
        if _encode(decoded) != payload:
            raise PreparedRequestError("Nebius request has no reproducible serialization")
        object.__setattr__(self, "_request_type", request_type)
        object.__setattr__(self, "_payload", payload)
        object.__setattr__(self, "_sha256", hashlib.sha256(payload).hexdigest())
        object.__setattr__(self, "_facts", _facts(decoded))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("PreparedRequest is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("PreparedRequest is immutable")

    def __copy__(self) -> PreparedRequest:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> PreparedRequest:
        return self

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PreparedRequest):
            return NotImplemented
        return (self._request_type, self._payload) == (other._request_type, other._payload)

    def __hash__(self) -> int:
        return hash((self._request_type, self._sha256))

    def __repr__(self) -> str:
        return f"PreparedRequest({self._request_type}, sha256={self._sha256})"

    @property
    def request_type(self) -> str:
        return self._request_type

    @property
    def sha256(self) -> str:
        return self._sha256

    @property
    def facts(self) -> RequestFacts:
        return self._facts

    @property
    def method(self) -> str:
        return MUTATIONS[self._request_type].method

    @property
    def resource_id(self) -> str:
        return self._facts.resource_id

    @property
    def parent_id(self) -> str:
        return self._facts.parent_id

    @property
    def name(self) -> str:
        return self._facts.name

    @property
    def protobuf(self) -> str:
        """The exact persisted encoding used by approved plans."""
        return base64.b64encode(self._payload).decode()


def _mutation(request_type: str) -> Mutation:
    mutation = MUTATIONS.get(request_type) if isinstance(request_type, str) else None
    if mutation is None:
        raise PreparedRequestError("Unknown Nebius mutation request")
    return mutation


def _decode(request_type: str, payload: bytes) -> Any:
    from google.protobuf.message import DecodeError  # type: ignore[import-untyped]

    request = _mutation(request_type).new_request()
    try:
        request.__pb2_message__.ParseFromString(payload)
    except (DecodeError, TypeError) as error:
        raise PreparedRequestError("Recorded request cannot be decoded") from error
    return request


def _encode(message: Any) -> bytes:
    protobuf = getattr(message, "__pb2_message__", None)
    if protobuf is None:
        raise TypeError("Nebius mutations require generated protobuf messages")
    return bytes(protobuf.SerializeToString(deterministic=True))


def _text(value: Any) -> str:
    return str(value) if value else ""


def _has(message: Any, name: str) -> bool:
    protobuf = getattr(message, "__pb2_message__", None)
    return protobuf is not None and name in protobuf.DESCRIPTOR.fields_by_name


def _interfaces(spec: Any) -> tuple[InterfaceRequest, ...]:
    if not _has(spec, "network_interfaces"):
        return ()
    return tuple(
        InterfaceRequest(
            _text(nic.name),
            _text(nic.subnet_id),
            _text(getattr(nic.ip_address, "allocation_id", None)),
            _text(getattr(nic.public_ip_address, "allocation_id", None)),
        )
        for nic in spec.network_interfaces
    )


def _cidrs(spec: Any) -> tuple[str, ...]:
    if _has(spec, "cidrs"):
        return tuple(_text(item.cidr) for item in spec.cidrs)
    pools = getattr(spec, "ipv4_private_pools", None) if _has(spec, "ipv4_private_pools") else None
    if pools is not None:
        cidrs = []
        for pool in pools.pools:
            for item in pool.cidrs:
                cidrs.append(_text(item.cidr))
        return tuple(cidrs)
    return ()


def _facts(request: Any) -> RequestFacts:
    metadata: Any = request.metadata if _has(request, "metadata") else None
    spec: Any = request.spec if _has(request, "spec") else None
    direct = _text(request.id) if _has(request, "id") else ""
    return RequestFacts(
        resource_id=direct or _text(getattr(metadata, "id", None)),
        parent_id=_text(getattr(metadata, "parent_id", None)),
        name=_text(getattr(metadata, "name", None)),
        labels=tuple(sorted(dict(metadata.labels).items())) if metadata is not None else (),
        network_id=_text(spec.network_id) if _has(spec, "network_id") else "",
        route_table_id=_text(spec.route_table_id) if _has(spec, "route_table_id") else "",
        cidrs=_cidrs(spec) if spec is not None else (),
        interfaces=_interfaces(spec) if spec is not None else (),
        member_id=_text(spec.member_id) if _has(spec, "member_id") else "",
        grant=(_text(spec.resource_id), _text(spec.role)) if _has(spec, "role") else ("", ""),
        resource_version=int(getattr(metadata, "resource_version", 0) or 0),
        spec_sha256=(hashlib.sha256(_encode(spec)).hexdigest() if spec is not None else ""),
        destination=_text(spec.destination.cidr) if _has(spec, "destination") else "",
        next_hop_allocation_id=(
            getattr(spec.next_hop.allocation, "id", None) if _has(spec, "next_hop") else None
        ),
    )


def readback_matches(observed: Observed, request: PreparedRequest) -> bool:
    """True when a read shows exactly the request's identity, labels and spec."""
    if not isinstance(observed, Observed) or not isinstance(request, PreparedRequest):
        raise TypeError("Readback compares an observation with a prepared request")
    facts = request.facts
    return bool(
        observed.parent_id == facts.parent_id
        and observed.name == facts.name
        and observed.labels == facts.labels
        and observed.fingerprint.spec_sha256 == facts.spec_sha256
    )


def decode(request_type: str, protobuf: str) -> PreparedRequest:
    """Reopen an approved base64 template without changing one byte."""
    if not isinstance(protobuf, str):
        raise PreparedRequestError("Recorded request is not base64 text")
    try:
        payload = base64.b64decode(protobuf, validate=True)
    except binascii.Error as error:
        raise PreparedRequestError("Recorded request cannot be decoded") from error
    prepared = PreparedRequest(_decode(request_type, payload))
    if prepared._payload != payload:
        raise PreparedRequestError("Recorded request has no reproducible serialization")
    return prepared


def message(request: PreparedRequest) -> Any:
    """Decode a fresh generated request; callers inside the adapter own it."""
    if not isinstance(request, PreparedRequest):
        raise TypeError("Nebius mutations require a prepared request")
    return _decode(request._request_type, request._payload)


def review(request: PreparedRequest) -> dict[str, Any]:
    """The known request fields as JSON with protobuf field names, for an approved plan.

    Unknown fields are absent; the exact bytes remain in :attr:`PreparedRequest.protobuf`.
    """
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

    return dict(MessageToDict(message(request).__pb2_message__, preserving_proto_field_name=True))


def plan_record(request: PreparedRequest) -> dict[str, Any]:
    """The exact persisted plan record of one request, in its approved key order."""
    return {
        "type": request.request_type,
        "sha256": request.sha256,
        "protobuf": request.protobuf,
        "request": review(request),
    }


def describe(request: PreparedRequest) -> dict[str, Any]:
    """A JSON review of the known fields; unknown fields stay in the exact bytes."""
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

    return dict(MessageToDict(message(request).__pb2_message__))


@dataclass(frozen=True)
class JournalSummary:
    """The fields a replacement receipt records about its request.

    ``request_metadata`` holds the known request fields with private Compute
    user-data and public key text removed. ``record_fields`` returns a fresh
    mutable copy in the existing receipt key order.
    """

    request_type: str | None
    request_metadata: Mapping[str, Any] | None = field(repr=False)
    public_key_sha256: str | None = None
    user_data_source: str | None = None

    def record_fields(self) -> dict[str, Any]:
        if self.request_type is None or self.request_metadata is None:
            return {}
        fields: dict[str, Any] = {}
        if self.public_key_sha256 is not None:
            fields["public_key_sha256"] = self.public_key_sha256
        if self.user_data_source is not None:
            fields["user_data_source"] = self.user_data_source
        fields.update(
            request_type=self.request_type,
            request_metadata=_thaw(self.request_metadata),
        )
        return fields


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def journal_summary(request: PreparedRequest) -> JournalSummary:
    """Summarize a request for its receipt without journaling private bytes.

    Compute creation user-data contains the pinned host private key; it is
    reconstructed by the guarded prepare path and never summarized. Other
    requests drop user-data and public key text but retain their provenance.
    """
    if request.request_type == "CreateInstanceRequest":
        return JournalSummary(None, None)
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

    decoded = message(request)
    metadata = MessageToDict(decoded.__pb2_message__, preserving_proto_field_name=True)
    specification = metadata.get("spec", {})
    public_key_sha256 = None
    if request.request_type == "CreateAuthPublicKeyRequest":
        public_key = specification.pop("data")
        public_key_sha256 = hashlib.sha256(public_key.encode()).hexdigest()
    user_data = specification.pop("cloud_init_user_data", None)
    return JournalSummary(
        request.request_type,
        _freeze(metadata),
        public_key_sha256,
        decoded.metadata.id if user_data else None,
    )


def restore_summary(
    request_type: str, request_metadata: Mapping[str, Any], *, public_key: str | None = None
) -> PreparedRequest:
    """Rebuild a request from its receipt summary; the caller checks the digest.

    An authorized-key summary omits its public key text; ``public_key`` supplies
    it again, as :func:`journal_summary` removed it.
    """
    if not isinstance(request_metadata, Mapping):
        raise PreparedRequestError("Recorded request summary must be a mapping")

    # Guest journal readers import this module without protobuf installed.
    from google.protobuf.json_format import ParseDict, ParseError  # type: ignore[import-untyped]

    request = _mutation(request_type).new_request()
    try:
        ParseDict(_thaw(request_metadata), request.__pb2_message__)
    except ParseError as error:
        # The parser includes field names and values from the original receipt.
        sanitize_cause(error)
        raise PreparedRequestError("Recorded request summary cannot be decoded") from error

    if public_key is not None:
        if request_type != "CreateAuthPublicKeyRequest":
            raise PreparedRequestError("Only an authorized-key request carries public key text")
        request.spec.data = public_key
    return PreparedRequest(request)


def user_data(request: PreparedRequest) -> str | None:
    """Return Compute bootstrap text the approved owner originally supplied."""
    decoded = message(request)
    spec: Any = decoded.spec if _has(decoded, "spec") else None
    if not _has(spec, "cloud_init_user_data"):
        return None
    return _text(spec.cloud_init_user_data) or None
