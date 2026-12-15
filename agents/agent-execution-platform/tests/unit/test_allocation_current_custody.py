"""Inert mechanics tests; synthetic originals are not approved custody."""

from dataclasses import replace

import pytest

from ai_support.deployment_control import allocation_current_custody_records as r
from ai_support.domain_budgets.enrollment_records import CLOSE_BYTES, CLOSE_ROWS, EnrollmentError


def authority():
    fields = {k: "a" * 64 for k in r.DOMAIN_FIELDS if k.endswith("_sha256")}
    fields.update(
        enrollment_id="enrollment", installation_operation_id="11111111-1111-1111-1111-111111111111"
    )
    return r.encode(
        dict(
            format="aep.installation-allocation-current-custody.v1",
            purpose="allocation-current-custody-v1",
            authority_id="authority",
            reservation_operation_id="reserve",
            identity=dict(
                deployment_id="deployment",
                environment_id="environment",
                recovery_generation="recovery",
            ),
            publisher_authority_sha256="b" * 64,
            global_policy_sha256="c" * 64,
            window_id="window",
            window_start="2020-01-01T00:00:00.000000Z",
            window_end="2020-01-02T00:00:00.000000Z",
            assembly=dict(
                authority_sha256="d" * 64,
                intent_sha256="e" * 64,
                journal_binding_sha256="f" * 64,
                installation_locator_sha256="0" * 64,
                journal_pin_sha256="1" * 64,
                genesis_object_reference=dict(
                    key="journal/head", version_id="version-1", sha256="2" * 64, bytes=256
                ),
            ),
            domains={d: dict(fields) for d in r.DOMAINS},
        ),
        r.LIMIT,
    )


def bound():
    current = r.reserve(authority())
    for domain in r.DOMAINS:
        raw = r.make(
            "binding",
            r.digest(current.authority),
            domain=domain,
            intent_sha256=r.digest(current.intent),
            domain_original_sha256=r.digest(
                r.encode(r.authority(current.authority)["domains"][domain])
            ),
            local_binding_sha256="3" * 64,
        )
        current = r.append(current, "binding/" + domain, raw)
    raw = r.make(
        "reservation",
        r.digest(current.authority),
        intent_sha256=r.digest(current.intent),
        bindings={d: r.digest(dict(current.entries)["binding/" + d]) for d in r.DOMAINS},
    )
    return r.append(current, "reservation", raw)


def opened(current=None):
    current = bound() if current is None else current
    raw = r.make(
        "activation",
        r.digest(current.authority),
        reservation_sha256=r.digest(dict(current.entries)["reservation"]),
        assembly_head_sha256="4" * 64,
        readbacks={d: "5" * 64 for d in r.DOMAINS},
    )
    return r.append(current, "activation", raw)


def command(domain="application_db", revision=1):
    return r.encode(
        dict(
            schema_version=1,
            action="close",
            operation_id="close-" + domain,
            enrollment_id="enrollment",
            expected_revision=revision,
            expected_fence=1,
            authority_sha256="a" * 64,
        )
    )


def denied(current, domain="application_db"):
    raw = r.make(
        "denial",
        r.digest(current.authority),
        reservation_sha256=r.digest(dict(current.entries)["reservation"]),
        domain=domain,
        command=r.EnrollmentCommand(command(domain)).record,
    )
    return r.append(current, "denial/" + domain, raw)


def completed(current, domain="application_db"):
    raw = r.make(
        "completion",
        r.digest(current.authority),
        domain=domain,
        denial_sha256=r.digest(dict(current.entries)["denial/" + domain]),
        command_sha256=r.digest(command(domain)),
        receipt_sha256="6" * 64,
        head_sha256="7" * 64,
        tail_sha256="8" * 64,
    )
    return r.append(current, "completion/" + domain, raw)


@pytest.mark.parametrize("activate", [False, True])
def test_bounded_terminal_capacity_and_separate_completion(activate):
    state = opened() if activate else bound()
    assert r.record(state.head, "head")["state"] == ("open" if activate else "reserved")
    for domain in r.DOMAINS:
        before = dict(state.entries)
        state = denied(state, domain)
        denial = dict(state.entries)["denial/" + domain]
        assert "completion/" + domain not in dict(state.entries)
        state = completed(state, domain)
        assert dict(state.entries)["denial/" + domain] == denial
        assert all(dict(state.entries)[k] == v for k, v in before.items())
    assert r.record(state.head, "head") == r.record(
        r.make("head", r.digest(state.authority), state="closed", revision=2 if activate else 1),
        "head",
    )
    assert 3 + len(state.entries) == (14 if activate else 13)
    assert r.ALLOWANCE == 1048576 and r.SLOTS == 16 and r.SLOT_BYTES == 65536
    assert (CLOSE_ROWS, CLOSE_BYTES) == (2, 98304)


@pytest.mark.parametrize("domain", r.DOMAINS)
def test_exact_terminal_replay_conflict_and_no_reopen(domain):
    state = denied(bound(), domain)
    raw = dict(state.entries)["denial/" + domain]
    assert r.append(state, "denial/" + domain, raw) is state
    value = r.record(raw, "denial")
    value["command"]["expected_revision"] += 1
    with pytest.raises(EnrollmentError, match="allocation_current_conflict"):
        r.append(state, "denial/" + domain, r.encode(value))
    with pytest.raises(EnrollmentError, match="allocation_current_closed"):
        opened(state)


def test_partial_bootstrap_is_reserved_and_replays_only_same_intent():
    state = r.reserve(authority())
    assert r.reserve(state.authority) == state
    assert r.record(state.head, "head")["state"] == "reserved"
    final = bound()
    for domain in reversed(r.DOMAINS[1:]):
        with pytest.raises(EnrollmentError):
            r.append(state, "binding/" + domain, dict(final.entries)["binding/" + domain])
    with pytest.raises(EnrollmentError):
        r.append(state, "reservation", dict(final.entries)["reservation"])
    with pytest.raises(EnrollmentError):
        r.append(state, "activation", dict(opened().entries)["activation"])
    with pytest.raises(EnrollmentError):
        r.append(
            state, "denial/application_db", dict(denied(final).entries)["denial/application_db"]
        )


@pytest.mark.parametrize("field", ["authority", "intent", "head"])
def test_snapshot_original_bytes_and_canonical_encoding_are_required(field):
    state = bound()
    with pytest.raises(EnrollmentError):
        r.validate(replace(state, **{field: getattr(state, field) + b" "}))


@pytest.mark.parametrize(
    "slot",
    [
        "authority",
        "intent",
        "reservation",
        "binding/application_db",
        "activation",
        "denial/application_db",
        "completion/application_db",
    ],
)
def test_missing_correspondence_refuses(slot):
    state = completed(denied(opened()))
    if slot in ("authority", "intent"):
        with pytest.raises(EnrollmentError):
            r.validate(replace(state, **{slot: b"{}"}))
    else:
        with pytest.raises(EnrollmentError):
            selected = replace(state, entries=tuple((k, v) for k, v in state.entries if k != slot))
            if slot == "completion/application_db":
                # Completion absence is legal: the retained denial makes no claim.
                selected = replace(
                    selected,
                    entries=selected.entries
                    + (("completion/knowledge_db", dict(state.entries)[slot]),),
                )
            r.validate(selected)


@pytest.mark.parametrize("kind", tuple(r.FIELDS))
def test_closed_records_reject_extra_fields(kind):
    state = completed(denied(opened()))
    raw = (
        state.intent
        if kind == "intent"
        else state.head
        if kind == "head"
        else dict(state.entries)[
            kind + "/application_db" if kind in ("binding", "denial", "completion") else kind
        ]
    )
    value = r.record(raw, kind)
    value["authority"] = True
    with pytest.raises(EnrollmentError):
        r.record(r.encode(value), kind)


def test_terminal_denial_is_not_blocked_by_financial_window_expiry():
    state = denied(bound())
    assert r.authority(state.authority)["window_end"].startswith("2020-")
    assert r.record(state.head, "head")["state"] == "closed"
    # This verifies only the absence of a financial-expiry check in mechanics.
    # Genuine owner expiry is still mandatory at the separate participant.
