"""Pure restriction derivation from a complete, exactly identified frozen cut."""

import copy
from dataclasses import FrozenInstanceError, asdict, replace

import pytest
from tests.unit.test_local_journal import binding_for, entry_for, genesis_for, pin_for
from tests.unit.test_local_journal import inputs as inputs

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import ZERO, ObjectVersion, digest, full_scope
from ai_support.local_operators.replay import derive_denials


def fact(kind, enrollment="e1", operator="o1", **values):
    return dict(kind=kind, operator_id=operator, enrollment_id=enrollment, **values)


def commit(enrollment="e1", revision=2, predecessor=None, counter=10, operator="o1"):
    return [
        fact(
            "enrollment_committed",
            enrollment,
            operator,
            account_revision=revision,
            predecessor_enrollment_id=predecessor,
        ),
        fact("totp_consumed", enrollment, operator, counter=counter),
    ]


def disable(enrollment="e1", revision=3, operator="o1"):
    return fact("operator_disabled", enrollment, operator, account_revision=revision)


def chain(inputs, events, mutate=None):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    head = genesis_for(scope, binding)
    previous, previous_hash, rows = None, ZERO, []
    operations = {
        "bootstrap_consumed": "enrollment.prepare",
        "disclosure_claimed": "enrollment.disclosure_claim",
        "enrollment_abandoned": "enrollment.abandon",
        "enrollment_committed": "enrollment.confirm",
        "totp_consumed": "session.login",
        "recovery_slot_consumed": "session.recovery",
        "operator_disabled": "operator.disable",
    }
    for sequence, event in enumerate(events, 1):
        facts = event if type(event) is list else [event]
        entry = entry_for(scope)
        record = entry["record"]
        operation = operations[facts[0]["kind"]] if facts else "factor.result"
        resource = (
            (
                facts[0]["enrollment_id"]
                if operation.startswith("enrollment.")
                else facts[0]["operator_id"]
            )
            if facts
            else "no-facts"
        )
        record.update(
            sequence=sequence,
            operation=operation,
            resource_id=resource,
            replay_facts=copy.deepcopy(facts),
        )
        entry.update(sequence=sequence, previous_entry=previous, previous_sha256=previous_hash)
        if mutate:
            mutate(entry)
        entry["event_sha256"] = digest(canonical_json([entry["previous_sha256"], record]))
        raw = canonical_json(entry)
        ref = ObjectVersion(
            binding.entry_key(scope, sequence), f"v{sequence}", digest(raw), len(raw)
        )
        rows.append((ref, raw))
        previous, previous_hash = asdict(ref), entry["event_sha256"]
    head.update(
        phase="frozen",
        freeze_id="cut",
        revision=len(rows) + 2,
        sequence=len(rows),
        entry=previous,
        event_sha256=previous_hash,
    )
    raw = canonical_json(head)
    return dict(
        scope=scope,
        binding=binding,
        pin=canonical_json(pin_for(scope, binding)),
        head=raw,
        head_version=ObjectVersion(binding.head_key(scope), "frozen", digest(raw), len(raw)),
        entries_descending=list(reversed(rows)),
        max_entries=len(rows),
        max_bytes=max(1, sum(len(row[1]) for row in rows)),
    )


def run(inputs, events, mutate=None):
    return derive_denials(**chain(inputs, events, mutate)).values()


@pytest.mark.parametrize("events", [[], [[]], [[], [], []]])
def test_empty_restrictions_still_bind_exact_frozen_cut(inputs, events):
    case = chain(inputs, events)
    result = derive_denials(**case)
    values = result.values()
    assert values["scope"] == full_scope(case["scope"])
    assert values["frozen_head"] == asdict(case["head_version"])
    assert values["initialization_pin_sha256"] == digest(case["pin"])
    assert values["sequence"] == len(events)
    assert values["bootstrap_associations"] == values["enrollments"] == values["operators"] == []
    assert values["source_history_complete"] is False and values["recovery_authorized"] is False
    values["scope"]["deployment_id"] = "changed"
    assert result.values()["scope"] == full_scope(case["scope"])
    with pytest.raises(FrozenInstanceError):
        result.raw = b"changed"


def test_all_restrictions_survive_replacement_disable_and_denied_labels(inputs):
    events = [
        fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid"),
        fact("disclosure_claimed"),
        commit(),
        fact("totp_consumed", counter=11),
        fact("recovery_slot_consumed", slot=2),
        disable(),
        fact("disclosure_claimed", "e2"),
        commit("e2", 4, "e1", 1),
        fact("recovery_slot_consumed", "e2", slot=2),
        fact("enrollment_abandoned", "pending"),
    ]

    def denied(entry):
        entry["record"]["outcome"] = "denied"
        # Deliberately identical timestamps: only journal sequence orders facts.
        entry["record"]["occurred_at"] = "2026-12-01T00:00:00+00:00"

    result = run(inputs, events, denied)
    assert result["bootstrap_associations"] == [
        dict(bootstrap_id="boot", secret_uid="uid", operator_id="o1", enrollment_id="e1")
    ]
    e1, e2, pending = result["enrollments"]
    assert (
        e1["enrollment_id"],
        e1["disclosed"],
        e1["revoked_predecessor"],
        e1["committed_revision"],
        e1["totp_counter_floor"],
        e1["consumed_recovery_slots"],
    ) == ("e1", True, True, 2, 11, [2])
    assert e2["totp_counter_floor"] == 1 and e2["consumed_recovery_slots"] == [2]
    assert pending["abandoned"]
    assert result["operators"] == [
        dict(
            operator_id="o1",
            revision_floor=4,
            latest_committed_enrollment="e2",
            disable_revision_floor=3,
        )
    ]


def test_unknown_subjects_retain_restrictions_without_missing_lifecycle_invention(inputs):
    result = run(
        inputs,
        [
            fact("totp_consumed", "unknown", counter=0),
            fact("recovery_slot_consumed", "unknown", slot=9),
            disable(None),
            fact("disclosure_claimed", "new"),
            commit("new", 4, None, 0),
        ],
    )
    unknown = next(e for e in result["enrollments"] if e["enrollment_id"] == "unknown")
    assert unknown["committed_revision"] is None and unknown["totp_counter_floor"] == 0
    assert unknown["consumed_recovery_slots"] == [9]
    assert result["operators"][0]["disable_revision_floor"] == 3


def test_unknown_predecessor_is_permanently_revoked_and_owned(inputs):
    result = run(inputs, [commit("new", predecessor="unknown")])
    old = next(e for e in result["enrollments"] if e["enrollment_id"] == "unknown")
    assert old["revoked_predecessor"] and old["operator_id"] == "o1"
    assert old["committed_revision"] is None


@pytest.mark.parametrize(
    "events",
    [
        [fact("disclosure_claimed"), fact("disclosure_claimed")],
        [fact("enrollment_abandoned"), fact("enrollment_abandoned")],
        [fact("enrollment_abandoned"), commit()],
        [commit(), fact("enrollment_abandoned")],
        [commit(), commit(revision=4)],
        [commit(), fact("disclosure_claimed")],
        [commit(), fact("bootstrap_consumed", bootstrap_id="b", secret_uid="u")],
        [fact("enrollment_abandoned"), fact("disclosure_claimed")],
        [
            fact("enrollment_abandoned"),
            fact("bootstrap_consumed", bootstrap_id="b", secret_uid="u"),
        ],
        [fact("enrollment_abandoned"), fact("totp_consumed", counter=10)],
        [fact("totp_consumed", counter=10), fact("totp_consumed", counter=10)],
        [fact("totp_consumed", counter=10), fact("totp_consumed", counter=9)],
        [fact("recovery_slot_consumed", slot=0), fact("recovery_slot_consumed", slot=0)],
        [commit(), disable(revision=2)],
        [disable(), disable(revision=4)],
        [commit(), disable(), fact("totp_consumed", counter=11)],
        [commit(), disable(), fact("recovery_slot_consumed", slot=1)],
        [commit(), commit("e2", 3, "e1"), fact("totp_consumed", counter=11)],
        [commit("new", predecessor="e1"), commit("e1", 4, "new")],
        [commit("new", predecessor="e1"), fact("disclosure_claimed")],
        [commit(), commit("e2", 3, None)],
        [commit(), commit("e2", 3, "foreign")],
        [commit(), disable("foreign")],
        [disable(None), commit("e2", 4, "unknown")],
        [commit(predecessor="e1")],
        [fact("totp_consumed", "e1", "other", counter=0), commit("e2", predecessor="e1")],
        [fact("disclosure_claimed"), fact("totp_consumed", operator="other", counter=0)],
        [commit(), fact("totp_consumed", "foreign", counter=0)],
        [commit(), fact("recovery_slot_consumed", "foreign", slot=0)],
    ],
)
def test_observed_contradictions_refuse_whole_projection(inputs, events):
    with pytest.raises(LocalOperatorError):
        run(inputs, events)


@pytest.mark.parametrize(
    "second",
    [
        fact("bootstrap_consumed", bootstrap_id="b", secret_uid="u"),
        fact("bootstrap_consumed", "e2", bootstrap_id="b", secret_uid="v"),
        fact("bootstrap_consumed", "e2", bootstrap_id="c", secret_uid="u"),
        fact("bootstrap_consumed", bootstrap_id="c", secret_uid="v"),
    ],
)
def test_bootstrap_associations_cannot_repeat_or_rebind(inputs, second):
    with pytest.raises(LocalOperatorError):
        run(inputs, [fact("bootstrap_consumed", bootstrap_id="b", secret_uid="u"), second])


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "extra",
        "reorder",
        "version",
        "key",
        "hash",
        "size",
        "raw",
        "ref-type",
        "pair-type",
    ],
)
def test_exact_chain_and_exhaustion_are_required(inputs, fault):
    case = chain(inputs, [fact("totp_consumed", counter=n) for n in (1, 2, 3)])
    rows = case["entries_descending"]
    ref, raw = rows[1]
    if fault == "missing":
        rows.pop()
    elif fault == "extra":
        rows.append(rows[-1])
    elif fault == "reorder":
        rows.reverse()
    elif fault == "raw":
        rows[1] = (ref, raw.replace(b'"succeeded"', b'"denied"'))
    elif fault == "ref-type":
        rows[1] = (asdict(ref), raw)
    elif fault == "pair-type":
        rows[1] = (ref, raw, None)
    else:
        key = {"version": "version_id", "hash": "sha256", "size": "bytes"}.get(fault, fault)
        value = {"version": "other", "key": "other/key", "hash": "f" * 64, "size": len(raw) + 1}[
            fault
        ]
        rows[1] = (replace(ref, **{key: value}), raw)
    with pytest.raises(LocalOperatorError):
        derive_denials(**case)


@pytest.mark.parametrize(
    "fault",
    [
        "scope",
        "sequence",
        "hash-link",
        "unknown-fact",
        "bool",
        "slot",
        "paired-enrollment",
        "operation",
        "root",
    ],
)
def test_canonical_but_invalid_records_are_rejected(inputs, fault):
    def mutate(entry):
        if entry["sequence"] != 1:
            return
        record = entry["record"]
        if fault == "scope":
            entry["scope"]["recovery_generation"] = "other"
        elif fault == "sequence":
            record["sequence"] = 2
        elif fault in {"hash-link", "root"}:
            entry["previous_sha256"] = "f" * 64
        elif fault == "unknown-fact":
            record["replay_facts"][0]["kind"] = "grant"
        elif fault == "bool":
            record["replay_facts"][0]["account_revision"] = True
        elif fault == "slot":
            record.update(
                operation="session.recovery",
                resource_id="o1",
                replay_facts=[fact("recovery_slot_consumed", slot=10)],
            )
        elif fault == "paired-enrollment":
            record["replay_facts"][1]["enrollment_id"] = "other"
        else:
            record["operation"] = "session.login"

    with pytest.raises(LocalOperatorError):
        run(inputs, [commit()], mutate)


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_entries", True),
        ("max_entries", -1),
        ("max_entries", 4097),
        ("max_entries", "1"),
        ("max_bytes", False),
        ("max_bytes", 0),
        ("max_bytes", 16 * 1024 * 1024 + 1),
        ("max_bytes", 1.5),
    ],
)
def test_invalid_limits_do_not_consume_iterable(inputs, field, value):
    case = chain(inputs, [])

    def forbidden():
        raise AssertionError("Input must not be consumed")
        yield

    case.update(entries_descending=forbidden(), **{field: value})
    with pytest.raises(LocalOperatorError):
        derive_denials(**case)


def test_entry_byte_limit_and_lookahead_are_bounded(inputs):
    case = chain(inputs, [fact("totp_consumed", counter=0)])
    assert derive_denials(**case).values()["verified_entry_bytes"] == case["max_bytes"]
    with pytest.raises(LocalOperatorError):
        derive_denials(**{**case, "max_bytes": case["max_bytes"] - 1})
    with pytest.raises(LocalOperatorError):
        derive_denials(**{**case, "max_entries": 0})
    consumed = []

    def endless():
        while True:
            consumed.append(1)
            yield case["entries_descending"][0]

    with pytest.raises(LocalOperatorError):
        derive_denials(**{**case, "entries_descending": endless()})
    assert len(consumed) == 2


@pytest.mark.parametrize("field", ["head", "head_version", "pin", "scope"])
def test_cut_inputs_cannot_be_substituted(inputs, field):
    case = chain(inputs, [])
    if field == "head":
        case[field] += b" "
        case["head_version"] = replace(
            case["head_version"], sha256=digest(case[field]), bytes=len(case[field])
        )
    elif field == "head_version":
        case[field] = replace(case[field], version_id="null")
    elif field == "pin":
        case[field] = case[field].replace(b"original-installation", b"other-installation")
    else:
        case[field] = replace(case[field], profile_sha256="f" * 64)
    with pytest.raises(LocalOperatorError):
        derive_denials(**case)


def test_noncanonical_entry_refuses_after_all_exact_references_match(inputs):
    case = chain(inputs, [fact("totp_consumed", counter=0)])
    ref, raw = case["entries_descending"][0]
    raw += b" "
    ref = replace(ref, sha256=digest(raw), bytes=len(raw))
    case["entries_descending"] = [(ref, raw)]
    head = strict_json(case["head"])
    head["entry"] = asdict(ref)
    case["head"] = canonical_json(head)
    case["head_version"] = replace(
        case["head_version"], sha256=digest(case["head"]), bytes=len(case["head"])
    )
    case["max_bytes"] = len(raw)
    with pytest.raises(LocalOperatorError):
        derive_denials(**case)


def test_valid_publishing_head_cannot_be_used_as_a_frozen_cut(inputs):
    case = chain(inputs, [])
    head = strict_json(case["head"])
    head.update(phase="publishing", revision=1, freeze_id=None)
    case["head"] = canonical_json(head)
    case["head_version"] = replace(
        case["head_version"], sha256=digest(case["head"]), bytes=len(case["head"])
    )
    with pytest.raises(LocalOperatorError):
        derive_denials(**case)


@pytest.mark.parametrize("identifier_profile", ["ascii", "utf8"])
def test_maximum_entry_count_with_large_identifiers_has_a_readable_projection(
    inputs, identifier_profile
):
    events = [
        fact(
            "bootstrap_consumed",
            f"e{n:05d}" + "e" * 506,
            f"o{n:05d}" + "o" * 506,
            bootstrap_id=f"b{n:05d}" + "b" * 506,
            secret_uid=f"u{n:05d}" + "u" * 506,
        )
        for n in range(4096)
    ]
    if identifier_profile == "utf8":
        events = [
            fact(
                "bootstrap_consumed",
                f"e{n}",
                "\U0001f680" * 508 + f"{n:04d}",
                bootstrap_id=f"b{n}",
                secret_uid=f"u{n}",
            )
            for n in range(4096)
        ]
    case = chain(inputs, events)
    assert case["max_bytes"] <= 16 * 1024 * 1024
    result = derive_denials(**case)
    if identifier_profile == "utf8":
        assert len(result.raw) > 16 * 1024 * 1024
    values = result.values()
    assert len(values["enrollments"]) == len(values["operators"]) == 4096
    assert len(values["bootstrap_associations"]) == 4096
