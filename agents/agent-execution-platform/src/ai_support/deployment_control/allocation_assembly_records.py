"""Closed historical assembly records. Parsed data never supplies authority."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    EnrollmentCommand,
    closed,
    decode,
    digest,
    encode,
    natural,
    operation_id,
    require,
    sha,
    text,
    utc6,
)
from ai_support.local_operators.journal_storage import key, version

LIMIT = 16_384
AUTHORITY_LIMIT = 32_768
IDENTITY = ("deployment_id", "environment_id", "recovery_generation")
COMMON = (
    "identity",
    "global_policy_sha256",
    "authority_id",
    "window_id",
    "window_start",
    "window_end",
)
DOMAIN_FIELDS = (
    "enrollment_authority_sha256",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "journal_pin_sha256",
    "binding_sha256",
    "database_payload_sha256",
    "installation_operation_id",
    "command",
)
ACK_FIELDS = (
    "format",
    "intent_sha256",
    "domain",
    "authority_sha256",
    "command_sha256",
    "operation_sha256",
    "receipt_sha256",
    "head_sha256",
    "revision",
    "fence",
    "state",
    "inventory_sha256",
    "tail_sequence",
    "tail_sha256",
)
HEAD_FIELDS = (
    "format",
    "intent_sha256",
    "revision",
    "phase",
    "pending_domain",
    "intent_ref",
    "acknowledgments",
    "previous",
)


def reference(value):
    closed(value, ("version_id", "sha256", "bytes"))
    version(value["version_id"])
    sha(value["sha256"])
    require(natural(value["bytes"], LIMIT) >= 1)
    return value


def object_reference(raw, version_id):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return reference({"version_id": version_id, "sha256": digest(raw), "bytes": len(raw)})


def intent(value):
    closed(value, ("format", "assembly_id", "allocation_purpose_sha256", *COMMON, "domains"))
    require(value["format"] == "aep.allocation-assembly-intent.v1")
    operation_id(value["assembly_id"])
    sha(value["allocation_purpose_sha256"])
    for item in closed(value["identity"], IDENTITY).values():
        text(item)
    sha(value["global_policy_sha256"])
    text(value["authority_id"])
    text(value["window_id"])
    require(utc6(value["window_start"]) < utc6(value["window_end"]))
    domains = closed(value["domains"], DOMAINS)
    operations = {value["assembly_id"]}
    for selected in domains.values():
        closed(selected, DOMAIN_FIELDS)
        for name in DOMAIN_FIELDS:
            if name.endswith("_sha256"):
                sha(selected[name])
        original = selected["installation_operation_id"]
        require(
            type(original) is str
            and re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", original
            )
            is not None
        )
        require(str(uuid.UUID(original)) == original)
        command = EnrollmentCommand(encode(selected["command"])).record
        require(
            command["action"] == "enroll"
            and command["expected_revision"] == command["expected_fence"] == 0
        )
        require(command["authority_sha256"] == selected["enrollment_authority_sha256"])
        require(command["operation_id"] not in operations)
        operations.add(command["operation_id"])
    encode(value)
    return value


def acknowledgment(value):
    closed(value, ACK_FIELDS)
    require(value["format"] == "aep.allocation-assembly-ack.v1")
    require(type(value["domain"]) is str and value["domain"] in DOMAINS)
    require(value["state"] == "enrolled")
    for name in ACK_FIELDS:
        if name.endswith("_sha256"):
            sha(value[name])
    for name in ("revision", "fence", "tail_sequence"):
        require(natural(value[name]) > 0)
    encode(value)
    return value


def head(value):
    closed(value, HEAD_FIELDS)
    require(value["format"] == "aep.allocation-assembly-head.v1")
    sha(value["intent_sha256"])
    revision = natural(value["revision"], 8)
    phase = (
        "genesis"
        if revision == 0
        else "prepared"
        if revision == 1
        else "complete"
        if revision == 8
        else "pending"
        if revision % 2 == 0
        else "acknowledged"
    )
    require(value["phase"] == phase)
    pending = DOMAINS[(revision - 2) // 2] if phase == "pending" else None
    require(value["pending_domain"] == pending)
    if revision == 0:
        require(value["intent_ref"] is None and value["previous"] is None)
    else:
        reference(value["intent_ref"])
        reference(value["previous"])
    count = 3 if revision == 8 else max(0, (revision - 1) // 2)
    for index, domain in enumerate(DOMAINS):
        selected = closed(value["acknowledgments"], DOMAINS)[domain]
        if index < count:
            reference(selected)
        else:
            require(selected is None)
    encode(value)
    return value


def genesis(intent_sha256):
    return head(
        {
            "format": "aep.allocation-assembly-head.v1",
            "intent_sha256": intent_sha256,
            "revision": 0,
            "phase": "genesis",
            "pending_domain": None,
            "intent_ref": None,
            "acknowledgments": dict.fromkeys(DOMAINS),
            "previous": None,
        }
    )


def successor(previous, previous_ref, *, intent_ref=None, ack_ref=None):
    old = head(previous)
    reference(previous_ref)
    require(old["revision"] < 8)
    revision = old["revision"] + 1
    value = {
        **old,
        "acknowledgments": dict(old["acknowledgments"]),
        "revision": revision,
        "previous": previous_ref,
    }
    if revision == 1:
        value.update(phase="prepared", intent_ref=reference(intent_ref))
        require(ack_ref is None)
    elif revision == 8:
        value.update(phase="complete", pending_domain=None)
        require(intent_ref is None and ack_ref is None)
    elif revision % 2 == 0:
        value.update(phase="pending", pending_domain=DOMAINS[(revision - 2) // 2])
        require(intent_ref is None and ack_ref is None)
    else:
        value.update(phase="acknowledged", pending_domain=None)
        value["acknowledgments"][DOMAINS[(revision - 3) // 2]] = reference(ack_ref)
        require(intent_ref is None)
    return head(value)


def keys(namespace, purpose_sha256):
    sha(purpose_sha256)
    suffix = digest(encode(["aep.allocation-assembly.v1", purpose_sha256]))
    prefix = namespace + "/allocation-assemblies/" + suffix
    return {
        "intent": key(prefix + "/intent", namespace),
        "head": key(prefix + "/head", namespace),
        **{domain: key(prefix + "/ack/" + domain, namespace) for domain in DOMAINS},
    }


def authority(raw):
    value = closed(
        decode(raw, AUTHORITY_LIMIT),
        (
            "format",
            "purpose",
            "intent",
            "journal_binding_sha256",
            "installation_locator_sha256",
            "journal_pin_sha256",
            "genesis_head",
        ),
    )
    require(value["format"] == "aep.allocation-assembly-authority.v1")
    require(value["purpose"] == "configuration-verification-allocation-v1")
    intent(value["intent"])
    for name in ("journal_binding_sha256", "installation_locator_sha256", "journal_pin_sha256"):
        sha(value[name])
    original = closed(value["genesis_head"], ("key", "version_id", "sha256", "bytes"))
    require(type(original["key"]) is str and len(original["key"].encode()) <= 1024)
    reference({k: original[k] for k in ("version_id", "sha256", "bytes")})
    return value


@dataclass(frozen=True, slots=True, repr=False)
class AssemblyObservation:
    """Last confirmed historical phase, never current allocation permission."""

    assembly_id: str
    head_bytes: bytes | None
    qualified_for_runtime: bool = False
    state: str = "unknown"

    def __post_init__(self):
        operation_id(self.assembly_id)
        require(self.qualified_for_runtime is False)
        require(type(self.state) is str and self.state in ("unknown", "complete"))
        if self.head_bytes is not None:
            head(decode(self.head_bytes))
        if self.state == "complete":
            require(self.head_bytes is not None and head(decode(self.head_bytes))["revision"] == 8)

    @property
    def complete(self):
        return self.state == "complete"
