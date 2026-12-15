"""Closed joint-custody records. Detached bytes never confer original authority."""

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

from .allocation_assembly_records import reference

LIMIT = 32768
SLOT_BYTES = 65536
SLOTS = 16
ALLOWANCE = SLOTS * SLOT_BYTES
DOMAIN_FIELDS = (
    "enrollment_id",
    "enrollment_authority_sha256",
    "enrollment_command_sha256",
    "installation_operation_id",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "binding_sha256",
    "journal_pin_sha256",
)
COMMON = (
    "identity",
    "authority_id",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
)
RECORD_SLOTS = (
    "authority",
    "intent",
    "reservation",
    "activation",
    *("binding/" + d for d in DOMAINS),
    *("denial/" + d for d in DOMAINS),
    *("completion/" + d for d in DOMAINS),
)


def authority(raw):
    value = closed(
        decode(raw, LIMIT),
        (
            "format",
            "purpose",
            "authority_id",
            "reservation_operation_id",
            "identity",
            "publisher_authority_sha256",
            "global_policy_sha256",
            "window_id",
            "window_start",
            "window_end",
            "assembly",
            "domains",
        ),
    )
    require(value["format"] == "aep.installation-allocation-current-custody.v1")
    require(value["purpose"] == "allocation-current-custody-v1")
    operation_id(value["reservation_operation_id"])
    for item in closed(
        value["identity"], ("deployment_id", "environment_id", "recovery_generation")
    ).values():
        text(item)
    text(value["authority_id"])
    text(value["window_id"])
    sha(value["publisher_authority_sha256"])
    sha(value["global_policy_sha256"])
    require(utc6(value["window_start"]) < utc6(value["window_end"]))
    assembly = closed(
        value["assembly"],
        (
            "authority_sha256",
            "intent_sha256",
            "journal_binding_sha256",
            "installation_locator_sha256",
            "journal_pin_sha256",
            "genesis_object_reference",
        ),
    )
    for key, item in assembly.items():
        if key.endswith("_sha256"):
            sha(item)
    original = closed(
        assembly["genesis_object_reference"], ("key", "version_id", "sha256", "bytes")
    )
    require(type(original["key"]) is str and len(original["key"].encode()) <= 1024)
    reference({key: original[key] for key in ("version_id", "sha256", "bytes")})
    for item in closed(value["domains"], DOMAINS).values():
        closed(item, DOMAIN_FIELDS)
        text(item["enrollment_id"])
        for key in DOMAIN_FIELDS:
            if key.endswith("_sha256"):
                sha(item[key])
        selected = item["installation_operation_id"]
        require(type(selected) is str)
        try:
            require(str(uuid.UUID(selected)) == selected)
        except (ValueError, AttributeError):
            require(False)
    return value


FIELDS = {
    "intent": ("reservation_operation_id", "metadata_bytes", "metadata_slots", "slot_bytes"),
    "head": ("state", "revision"),
    "binding": ("intent_sha256", "domain", "domain_original_sha256", "local_binding_sha256"),
    "reservation": ("intent_sha256", "bindings"),
    "activation": ("reservation_sha256", "assembly_head_sha256", "readbacks"),
    "denial": ("reservation_sha256", "domain", "command"),
    "completion": (
        "domain",
        "denial_sha256",
        "command_sha256",
        "receipt_sha256",
        "head_sha256",
        "tail_sha256",
    ),
}


def record(raw, kind):
    require(type(kind) is str and kind in FIELDS)
    value = closed(decode(raw, LIMIT), ("format", "authority_sha256", *FIELDS[kind]))
    require(value["format"] == "aep.allocation-current-" + kind + ".v1")
    for key, item in value.items():
        if key.endswith("_sha256"):
            sha(item)
    if "domain" in value:
        require(type(value["domain"]) is str and value["domain"] in DOMAINS)
    if kind == "intent":
        operation_id(value["reservation_operation_id"])
        require(
            all(type(value[k]) is int for k in ("metadata_bytes", "metadata_slots", "slot_bytes"))
        )
        require(
            (value["metadata_bytes"], value["metadata_slots"], value["slot_bytes"])
            == (ALLOWANCE, SLOTS, SLOT_BYTES)
        )
    elif kind == "head":
        require(type(value["state"]) is str and value["state"] in ("reserved", "open", "closed"))
        revision = natural(value["revision"], 2)
        require(
            (value["state"], revision)
            in (("reserved", 0), ("open", 1), ("closed", 1), ("closed", 2))
        )
    elif kind in ("reservation", "activation"):
        for item in closed(
            value["bindings" if kind == "reservation" else "readbacks"], DOMAINS
        ).values():
            sha(item)
    elif kind == "denial":
        command = EnrollmentCommand(encode(value["command"])).record
        require(command["action"] == "close")
    return value


def make(kind, authority_sha256, **fields):
    raw = encode(
        {
            "format": "aep.allocation-current-" + kind + ".v1",
            "authority_sha256": authority_sha256,
            **fields,
        },
        LIMIT,
    )
    record(raw, kind)
    return raw


@dataclass(frozen=True, slots=True, repr=False)
class CustodySnapshot:
    """At most fourteen bounded logical rows; an inert snapshot, never custody."""

    authority: bytes
    intent: bytes
    head: bytes
    entries: tuple = ()


def validate(snapshot):
    require(type(snapshot) is CustodySnapshot)
    purpose = authority(snapshot.authority)
    hashed = digest(snapshot.authority)
    intent, head = record(snapshot.intent, "intent"), record(snapshot.head, "head")
    require(intent["authority_sha256"] == head["authority_sha256"] == hashed)
    require(intent["reservation_operation_id"] == purpose["reservation_operation_id"])
    require(type(snapshot.entries) is tuple and len(snapshot.entries) <= 11)
    entries = {}
    for pair in snapshot.entries:
        require(type(pair) is tuple and len(pair) == 2)
        slot, raw = pair
        require(
            type(slot) is str
            and slot in RECORD_SLOTS
            and slot not in ("authority", "intent")
            and slot not in entries
        )
        kind, _, domain = slot.partition("/")
        value = record(raw, kind)
        require(value["authority_sha256"] == hashed)
        if domain:
            require(value["domain"] == domain)
        entries[slot] = raw
    for index, domain in enumerate(DOMAINS):
        slot = "binding/" + domain
        if slot in entries:
            ack = record(entries[slot], "binding")
            require(all("binding/" + prior in entries for prior in DOMAINS[:index]))
            require(ack["intent_sha256"] == digest(snapshot.intent))
            require(ack["domain_original_sha256"] == digest(encode(purpose["domains"][domain])))
    reservation = entries.get("reservation")
    if reservation:
        sealed = record(reservation, "reservation")
        require(sealed["intent_sha256"] == digest(snapshot.intent))
        require(
            all(
                "binding/" + domain in entries
                and sealed["bindings"][domain] == digest(entries["binding/" + domain])
                for domain in DOMAINS
            )
        )
    activation = entries.get("activation")
    if activation:
        require(reservation is not None)
        require(record(activation, "activation")["reservation_sha256"] == digest(reservation))
    denials = []
    for domain in DOMAINS:
        denial = entries.get("denial/" + domain)
        completion = entries.get("completion/" + domain)
        if denial:
            require(reservation is not None)
            value = record(denial, "denial")
            command = value["command"]
            require(value["reservation_sha256"] == digest(reservation))
            require(command["enrollment_id"] == purpose["domains"][domain]["enrollment_id"])
            require(
                command["authority_sha256"]
                == purpose["domains"][domain]["enrollment_authority_sha256"]
            )
            denials.append(denial)
        if completion:
            require(denial is not None)
            value = record(completion, "completion")
            require(value["denial_sha256"] == digest(denial))
            require(value["command_sha256"] == digest(encode(record(denial, "denial")["command"])))
    expected_state = "closed" if denials else "open" if activation else "reserved"
    require(head["state"] == expected_state)
    require(head["revision"] == int(bool(activation)) + int(bool(denials)))
    require(3 + len(entries) <= 14 and (3 + len(entries)) * SLOT_BYTES <= ALLOWANCE)
    return snapshot


def reserve(raw):
    purpose = authority(raw)
    hashed = digest(raw)
    return validate(
        CustodySnapshot(
            raw,
            make(
                "intent",
                hashed,
                reservation_operation_id=purpose["reservation_operation_id"],
                metadata_bytes=ALLOWANCE,
                metadata_slots=SLOTS,
                slot_bytes=SLOT_BYTES,
            ),
            make("head", hashed, state="reserved", revision=0),
        )
    )


def append(snapshot, slot, raw):
    """Pure transition; only original-bound integration may authorize persistence."""
    validate(snapshot)
    entries = dict(snapshot.entries)
    if slot in entries:
        require(entries[slot] == raw, "allocation_current_conflict")
        return snapshot
    require(slot not in ("authority", "intent"))
    old = record(snapshot.head, "head")
    require(slot != "activation" or old["state"] == "reserved", "allocation_current_closed")
    entries[slot] = raw
    state, revision = old["state"], old["revision"]
    if slot == "activation":
        state, revision = "open", revision + 1
    elif slot.startswith("denial/") and state != "closed":
        state, revision = "closed", revision + 1
    return validate(
        CustodySnapshot(
            snapshot.authority,
            snapshot.intent,
            make("head", digest(snapshot.authority), state=state, revision=revision),
            tuple(sorted(entries.items())),
        )
    )
