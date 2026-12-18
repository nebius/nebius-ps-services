"""Detached canonical records and synthetic plans, never original custody."""

import pytest
from tests.fixtures.domain_enrollment import authority, command
from tests.unit.test_allocation_current_custody import authority as joint_authority

from ai_support.deployment_control import allocation_current_custody_records as gate
from ai_support.domain_budgets import custody_close_store as store
from ai_support.domain_budgets.c10_tail_transitions import plan_close, plan_enroll
from ai_support.domain_budgets.enrollment_records import (
    Capacity,
    EnrollmentError,
    decode,
    digest,
    encode,
)
from ai_support.domain_budgets.enrollment_transitions import plan_transition


def synthetic_records(domain):
    purposes = {d: authority(d) for d in gate.DOMAINS}
    joint = gate.authority(joint_authority())
    first = purposes[domain].record
    for key in ("identity", "global_policy_sha256", "window_id", "window_start", "window_end"):
        joint[key] = first[key]
    for d, purpose in purposes.items():
        joint["domains"][d] = {
            k: purpose.record[k]
            for k in gate.DOMAIN_FIELDS
            if k not in ("enrollment_authority_sha256", "enrollment_command_sha256")
        }
        joint["domains"][d].update(
            enrollment_authority_sha256=purpose.digest,
            enrollment_command_sha256=command(purpose).digest,
        )
    raw = encode(joint, gate.LIMIT)
    state = gate.reserve(raw)
    originals = {d: store.prepare_binding(raw, state.intent, d) for d in gate.DOMAINS}
    for d in gate.DOMAINS:
        state = gate.append(state, "binding/" + d, store.acknowledgment(originals[d]))
    reservation = gate.make(
        "reservation",
        digest(raw),
        intent_sha256=digest(state.intent),
        bindings={d: digest(dict(state.entries)["binding/" + d]) for d in gate.DOMAINS},
    )
    state = gate.append(state, "reservation", reservation)
    denial = gate.make(
        "denial",
        digest(raw),
        reservation_sha256=digest(reservation),
        domain=domain,
        command=command(purposes[domain], "close").record,
    )
    return purposes[domain], originals[domain], reservation, denial


def plans(domain):
    purpose, *_ = synthetic_records(domain)
    if domain == "application_db":
        first = plan_enroll(
            authority=purpose,
            command=command(purpose),
            source_footprint=dict(sha256="f" * 64, rows=10, bytes=1000),
            bindings=(),
        )
        last = plan_close(
            authority=purpose,
            command=command(purpose, "close"),
            head=first.head,
            tail_anchor=first.appended_tails[-1],
            operations=(first.operation_or_none,),
            tails=first.appended_tails,
        )
    else:
        first = plan_transition(
            authority=purpose,
            command=command(purpose),
            capacity=Capacity(10, 1000),
            inventory_sha256="f" * 64,
        )
        last = plan_transition(
            authority=purpose,
            command=command(purpose, "close"),
            capacity=first.capacity,
            head=first.head,
            history=((first.operation, first.tail),),
        )
    return first, last


@pytest.mark.parametrize("domain", gate.DOMAINS)
def test_seal_preserves_original_and_acknowledgment(domain):
    _, raw, reservation, denial = synthetic_records(domain)
    before = store.acknowledgment(raw)
    seal = store.prepare_seal(raw, reservation)
    assert store.parse_seal(raw, seal)["local_binding_sha256"] == digest(raw)
    assert store.acknowledgment(raw) == before
    assert store.validate_denial(raw, seal, denial)["reservation_sha256"] == digest(reservation)
    assert len(raw) + len(seal) + 129 < 65536
    assert len(denial) + 65 < 65536
    assert store.LOCAL_ALLOWANCE == 2 * 65536


@pytest.mark.parametrize("domain", gate.DOMAINS)
@pytest.mark.parametrize("kind", ("original", "seal", "denial"))
@pytest.mark.parametrize("change", ("whitespace", "extra", "hash"))
def test_noncanonical_and_foreign_records_refused(domain, kind, change):
    _, raw, reservation, denial = synthetic_records(domain)
    seal = store.prepare_seal(raw, reservation)
    selected = dict(original=raw, seal=seal, denial=denial)[kind]
    value = decode(selected, store.LIMIT)
    if change == "extra":
        value["untrusted"] = True
    elif change == "hash":
        field = dict(
            original="authority_sha256", seal="local_binding_sha256", denial="reservation_sha256"
        )[kind]
        value[field] = "0" * 64 if kind != "original" else "invalid"
    candidate = b" " + selected if change == "whitespace" else encode(value, store.LIMIT)
    with pytest.raises(EnrollmentError):
        if kind == "original":
            store.parse_binding(candidate)
        elif kind == "seal":
            store.parse_seal(raw, candidate)
        else:
            store.validate_denial(raw, seal, candidate)


@pytest.mark.parametrize("domain", gate.DOMAINS)
def test_foreign_reservation_and_command_refused(domain):
    _, raw, reservation, denial = synthetic_records(domain)
    value = decode(reservation, store.LIMIT)
    value["bindings"][domain] = "0" * 64
    with pytest.raises(EnrollmentError):
        store.prepare_seal(raw, encode(value, store.LIMIT))
    value = decode(denial, store.LIMIT)
    value["command"]["enrollment_id"] = "foreign"
    with pytest.raises(EnrollmentError):
        store.validate_denial(raw, store.prepare_seal(raw, reservation), encode(value, store.LIMIT))


@pytest.mark.parametrize("domain", gate.DOMAINS)
def test_distinct_existing_record_grammars_remain(domain):
    first, last = plans(domain)
    assert decode(first.head, 32768)["schema_version"] == (3 if domain == "application_db" else 1)
    assert decode(last.head, 32768)["state"] == "closed"
