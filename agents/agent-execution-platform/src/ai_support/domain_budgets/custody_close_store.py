"""Bounded local binding/denial mechanics, never original-owner authority."""

from ai_support.deployment_control import allocation_current_custody_records as gate

from .enrollment_guard import _assert_held
from .enrollment_records import (
    DOMAINS,
    EnrollmentCommand,
    closed,
    decode,
    digest,
    encode,
    require,
    sha,
)

LIMIT = 32768
LOCAL_ALLOWANCE = 131072
BINDING_FIELDS = (
    "format",
    "domain",
    "authority_sha256",
    "reservation_operation_id",
    "identity",
    "domain_original",
    "publisher_authority_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
    "assembly_intent_sha256",
    "bootstrap_intent_sha256",
)


def prepare_binding(raw_authority, raw_intent, domain):
    """Detached immutable original; no file, SQL, approval or permission effect."""
    authority = gate.authority(raw_authority)
    intent = gate.record(raw_intent, "intent")
    require(type(domain) is str and domain in DOMAINS)
    require(intent["authority_sha256"] == digest(raw_authority))
    require(intent["reservation_operation_id"] == authority["reservation_operation_id"])
    return encode(
        dict(
            format="aep.domain-current-binding.v1",
            domain=domain,
            authority_sha256=digest(raw_authority),
            reservation_operation_id=authority["reservation_operation_id"],
            identity=authority["identity"],
            domain_original=authority["domains"][domain],
            publisher_authority_sha256=authority["publisher_authority_sha256"],
            global_policy_sha256=authority["global_policy_sha256"],
            window_id=authority["window_id"],
            window_start=authority["window_start"],
            window_end=authority["window_end"],
            assembly_intent_sha256=authority["assembly"]["intent_sha256"],
            bootstrap_intent_sha256=digest(raw_intent),
        ),
        LIMIT,
    )


def parse_binding(raw):
    value = closed(decode(raw, LIMIT), BINDING_FIELDS)
    require(value["format"] == "aep.domain-current-binding.v1")
    require(type(value["domain"]) is str and value["domain"] in DOMAINS)
    gate.operation_id(value["reservation_operation_id"])
    for item in closed(
        value["identity"], ("deployment_id", "environment_id", "recovery_generation")
    ).values():
        gate.text(item)
    original = closed(value["domain_original"], gate.DOMAIN_FIELDS)
    for key, item in original.items():
        if key.endswith("_sha256"):
            sha(item)
    gate.text(original["enrollment_id"])
    # Reuse the exact authority grammar for the nine-field DomainOriginal,
    # including installation UUID validation, without accepting a second shape.
    import uuid

    try:
        require(
            str(uuid.UUID(original["installation_operation_id"]))
            == original["installation_operation_id"]
        )
    except (ValueError, AttributeError, TypeError):
        require(False)
    for key, item in value.items():
        if key.endswith("_sha256"):
            sha(item)
    gate.text(value["window_id"])
    require(gate.utc6(value["window_start"]) < gate.utc6(value["window_end"]))
    return value


def acknowledgment(raw_binding):
    value = parse_binding(raw_binding)
    return gate.make(
        "binding",
        value["authority_sha256"],
        intent_sha256=value["bootstrap_intent_sha256"],
        domain=value["domain"],
        domain_original_sha256=digest(encode(value["domain_original"])),
        local_binding_sha256=digest(raw_binding),
    )


def prepare_seal(raw_binding, raw_reservation):
    value = parse_binding(raw_binding)
    reservation = gate.record(raw_reservation, "reservation")
    require(reservation["authority_sha256"] == value["authority_sha256"])
    require(reservation["intent_sha256"] == value["bootstrap_intent_sha256"])
    require(reservation["bindings"][value["domain"]] == digest(acknowledgment(raw_binding)))
    return encode(
        dict(
            format="aep.domain-current-seal.v1",
            local_binding_sha256=digest(raw_binding),
            reservation=reservation,
        ),
        LIMIT,
    )


def parse_seal(raw_binding, raw):
    value = closed(decode(raw, LIMIT), ("format", "local_binding_sha256", "reservation"))
    require(value["format"] == "aep.domain-current-seal.v1")
    require(prepare_seal(raw_binding, encode(value["reservation"], LIMIT)) == raw)
    return value


def validate_denial(raw_binding, raw_seal, raw_denial):
    binding = parse_binding(raw_binding)
    seal = parse_seal(raw_binding, raw_seal)
    denial = gate.record(raw_denial, "denial")
    require(
        denial["authority_sha256"] == binding["authority_sha256"]
        and denial["domain"] == binding["domain"]
    )
    require(denial["reservation_sha256"] == digest(encode(seal["reservation"], LIMIT)))
    command = EnrollmentCommand(encode(denial["command"])).record
    require(command["enrollment_id"] == binding["domain_original"]["enrollment_id"])
    require(
        command["authority_sha256"] == binding["domain_original"]["enrollment_authority_sha256"]
    )
    return denial


def read_local(connection, binding):
    """Read only under the real pre-acquired guard; no detached custody claim."""
    from ai_support.db.domain_current_custody_schema import verify_catalog

    _assert_held(connection)
    verify_catalog(connection, binding)
    rows = connection.execute(
        "SELECT original,original_sha256,seal,seal_sha256 FROM aep.domain_current_binding WHERE singleton"
    ).fetchall()
    denied = connection.execute(
        "SELECT record,record_sha256 FROM aep.domain_current_denial WHERE singleton"
    ).fetchall()
    require(len(rows) <= 1 and len(denied) <= 1)
    if not rows:
        require(not denied)
        return None
    raw, hashed, seal, sealed = rows[0]
    value = parse_binding(raw)
    require(value["domain"] == binding["database_name"] and digest(raw) == hashed)
    require((seal is None) == (sealed is None))
    if seal is not None:
        parse_seal(raw, seal)
        require(digest(seal) == sealed)
    denial = None
    if denied:
        denial, hashed = denied[0]
        require(digest(denial) == hashed)
        validate_denial(raw, seal, denial)
    return raw, seal, denial


def bind_local(connection, binding, raw):
    """Controlled SQL mechanics only; packet3 must authenticate original custody."""
    value = parse_binding(raw)
    require(value["domain"] == binding["database_name"])
    current = read_local(connection, binding)
    if current is not None:
        require(current[0] == raw, "domain_current_conflict")
        return acknowledgment(raw)
    connection.execute(
        "INSERT INTO aep.domain_current_binding VALUES (true,%s,%s,NULL,NULL)", (raw, digest(raw))
    )
    require(read_local(connection, binding) == (raw, None, None))
    return acknowledgment(raw)


def seal_local(connection, binding, raw_reservation):
    current = read_local(connection, binding)
    require(current is not None)
    raw, seal, denial = current
    candidate = prepare_seal(raw, raw_reservation)
    if seal is not None:
        require(seal == candidate, "domain_current_conflict")
        return seal
    require(denial is None)
    connection.execute(
        "UPDATE aep.domain_current_binding SET seal=%s,seal_sha256=%s WHERE singleton",
        (candidate, digest(candidate)),
    )
    require(read_local(connection, binding) == (raw, candidate, None))
    return candidate


def retain_denial(connection, binding, raw_denial):
    current = read_local(connection, binding)
    require(current is not None)
    raw, seal, denial = current
    validate_denial(raw, seal, raw_denial)
    if denial is not None:
        require(denial == raw_denial, "domain_current_conflict")
        return denial
    connection.execute(
        "INSERT INTO aep.domain_current_denial VALUES (true,%s,%s)",
        (raw_denial, digest(raw_denial)),
    )
    require(read_local(connection, binding) == (raw, seal, raw_denial))
    return raw_denial
