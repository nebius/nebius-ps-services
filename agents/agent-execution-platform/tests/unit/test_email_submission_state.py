"""Pure journal controls; no SMTP, persistence, current authority or cleanup proof."""

import copy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo

import pytest

from ai_support.email_effects.submission_state import (
    Observation,
    RecipientState,
    SmtpLimits,
    SmtpState,
    _smtp_transition,
)

NOW = datetime(2026, 12, 12, 5, 0, 0, 123456, tzinfo=UTC)
TICK = timedelta(microseconds=1)
LIMITS = SmtpLimits(10, 20, 60)
ERROR = "^email_submission_state_invalid$"
PHASES = (
    "prepared",
    "connecting",
    "authenticating",
    "mail_pending",
    "rcpt_pending",
    "recipients_validated",
    "submission_started",
    "body_pending",
)
TERMINAL = ("accepted_by_server", "rejected_before_acceptance", "outcome_unknown")


def prepared(count=3):
    return SmtpState(
        effect_id="private-effect",
        proposal_id="private-proposal",
        attempt_id="private-attempt",
        dispatch_generation=7,
        journal_revision=0,
        state="prepared",
        recipients=tuple(
            RecipientState(format(index, "064x"), "pending") for index in range(count)
        ),
        mail_accepted=False,
        next_recipient_index=0,
        attempt_started_at=None,
        phase_started_at=None,
        phase_deadline=None,
        final_reply_class=None,
    )


def event_for(state, kind, *, reply_code=None, recipient_digest=None, **changes):
    event = Observation(
        state.attempt_id,
        state.dispatch_generation,
        state.journal_revision,
        kind,
        reply_code,
        recipient_digest,
    )
    return replace(event, **changes)


def step(state, kind, *, now=None, reply_code=None, recipient_digest=None, limits=LIMITS):
    now = (state.phase_started_at or NOW) + TICK if now is None else now
    return _smtp_transition(
        state,
        event_for(state, kind, reply_code=reply_code, recipient_digest=recipient_digest),
        limits=limits,
        now=now,
    )


def success_events(state):
    yield "begin", None, None
    yield "tls_verified", None, None
    yield "authenticated", 235, None
    yield "mail_reply", 250, None
    for recipient in state.recipients:
        yield "recipient_reply", 250, recipient.digest
    yield "begin_data", None, None
    yield "data_ready", 354, None
    yield "final_data_reply", 250, None


def walk_to(phase, *, count=3, limits=LIMITS):
    state = prepared(count)
    if phase == "prepared":
        return state
    for kind, reply, recipient in success_events(state):
        result = step(state, kind, reply_code=reply, recipient_digest=recipient, limits=limits)
        assert result.code in {"transition", "accepted"}
        state = result.next_state
        if state.state == phase:
            return state
    raise AssertionError("test requested an unreachable happy-path phase")


def assert_no_command(result, code):
    assert result.code == code
    assert result.next_state is None
    assert result.next_command == "none"
    assert result.journal_before_command is False
    assert result.may_retry is result.qualified_for_runtime is False


@pytest.mark.parametrize("count", [1, 3, 100])
def test_every_command_requires_new_journal_revision_and_all_recipients_before_data(count):
    state = prepared(count)
    commands = []
    for kind, reply, recipient in success_events(state):
        before = copy.deepcopy(state)
        result = step(state, kind, reply_code=reply, recipient_digest=recipient)
        assert state == before
        assert result.next_state.journal_revision == state.journal_revision + 1
        assert result.next_state.attempt_id == state.attempt_id
        assert result.next_state.dispatch_generation == state.dispatch_generation
        assert result.next_state.effect_id == state.effect_id
        assert result.next_state.proposal_id == state.proposal_id
        assert result.journal_before_command is (result.next_command != "none")
        assert result.may_retry is result.qualified_for_runtime is False
        if result.next_command in {"data", "body"}:
            assert result.next_state.mail_accepted
            assert result.next_state.next_recipient_index == count
            assert all(row.reply == "2xx" for row in result.next_state.recipients)
        if result.next_command == "data":
            assert result.next_state.state == "submission_started"
        if result.next_command == "body":
            assert kind == "data_ready" and reply == 354
        commands.append(result.next_command)
        state = result.next_state
    assert commands == [
        "connect",
        "authenticate",
        "mail",
        *(["rcpt"] * count),
        "none",
        "data",
        "body",
        "quit",
    ]
    assert state.state == "accepted_by_server"
    assert state.final_reply_class == "2xx"
    assert state.phase_deadline is None


@pytest.mark.parametrize("position", range(100))
@pytest.mark.parametrize("reply_code", [450, 550])
def test_refusal_at_every_recipient_position_closes_without_data_or_partial_send(
    position, reply_code
):
    state = walk_to("rcpt_pending", count=100)
    commands = []
    for index in range(position + 1):
        reply = reply_code if index == position else 250
        result = step(
            state,
            "recipient_reply",
            reply_code=reply,
            recipient_digest=state.recipients[index].digest,
        )
        commands.append(result.next_command)
        state = result.next_state
    assert result.code == "recipient_refused"
    assert commands == [*(["rcpt"] * position), "rset_close"]
    assert result.journal_before_command is True
    assert state.state == "rejected_before_acceptance"
    assert state.next_recipient_index == position + 1
    assert tuple(row.reply for row in state.recipients) == (
        *("2xx" for _ in range(position)),
        str(reply_code // 100) + "xx",
        *("pending" for _ in range(99 - position)),
    )
    stopped = step(state, "begin_data")
    assert stopped.code == "terminal_unchanged"
    assert stopped.next_state == state
    assert stopped.next_command == "none"
    assert stopped.may_retry is False


@pytest.mark.parametrize(
    "phase,kind",
    [
        ("authenticating", "authenticated"),
        ("mail_pending", "mail_reply"),
        ("submission_started", "data_ready"),
        ("body_pending", "final_data_reply"),
    ],
)
@pytest.mark.parametrize("reply_code", [421, 450, 499, 500, 550, 599])
def test_explicit_auth_mail_data_refusals_are_known_and_never_authorize_retry(
    phase, kind, reply_code
):
    state = walk_to(phase)
    result = step(state, kind, reply_code=reply_code)
    assert result.code == "server_refused"
    assert result.next_state.state == "rejected_before_acceptance"
    assert result.next_state.final_reply_class == str(reply_code // 100) + "xx"
    assert result.next_command == "rset_close"
    assert result.journal_before_command is True
    assert result.may_retry is result.qualified_for_runtime is False


@pytest.mark.parametrize("phase", PHASES)
def test_authentication_and_data_events_cannot_skip_a_command_boundary(phase):
    state = walk_to(phase)
    expected = {
        "prepared": "begin",
        "connecting": "tls_verified",
        "authenticating": "authenticated",
        "mail_pending": "mail_reply",
        "rcpt_pending": "recipient_reply",
        "recipients_validated": "begin_data",
        "submission_started": "data_ready",
        "body_pending": "final_data_reply",
    }
    for kind, reply, recipient in success_events(prepared()):
        if kind == expected[phase]:
            continue
        result = step(state, kind, reply_code=reply, recipient_digest=recipient)
        assert_no_command(result, "invalid_transition")


def test_duplicate_observations_do_not_reissue_commands_with_old_or_current_revision():
    state = prepared()
    for kind, reply, recipient in success_events(state):
        event = event_for(state, kind, reply_code=reply, recipient_digest=recipient)
        now = (state.phase_started_at or NOW) + TICK
        result = _smtp_transition(state, event, limits=LIMITS, now=now)
        after = result.next_state
        stale = _smtp_transition(after, event, limits=LIMITS, now=now)
        assert_no_command(stale, "stale_journal")
        duplicate = _smtp_transition(
            after,
            replace(event, expected_journal_revision=after.journal_revision),
            limits=LIMITS,
            now=now,
        )
        if after.state in TERMINAL:
            assert duplicate.code == "terminal_unchanged"
            assert duplicate.next_state == after
            assert duplicate.next_command == "none"
        else:
            assert_no_command(duplicate, "invalid_transition")
        state = after


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("attempt_id", "another-attempt", "stale_attempt"),
        ("dispatch_generation", 6, "stale_generation"),
        ("dispatch_generation", 8, "stale_generation"),
        ("expected_journal_revision", 0, "stale_journal"),
        ("expected_journal_revision", 10**100, "stale_journal"),
    ],
)
def test_stale_fences_reject_even_late_positive_final_reply(field, value, code):
    state = walk_to("body_pending")
    event = event_for(state, "final_data_reply", reply_code=250, **{field: value})
    result = _smtp_transition(state, event, limits=LIMITS, now=state.phase_deadline + TICK)
    assert_no_command(result, code)


def test_recipient_observations_bind_the_exact_next_digest():
    state = walk_to("rcpt_pending")
    for recipient in (state.recipients[1].digest, "f" * 64):
        result = step(state, "recipient_reply", reply_code=550, recipient_digest=recipient)
        assert_no_command(result, "invalid_transition")


@pytest.mark.parametrize("reply_code", [200, 250, 300, 334, 350, 355, 399])
def test_only_exact_354_authorizes_body(reply_code):
    result = step(walk_to("submission_started"), "data_ready", reply_code=reply_code)
    assert_no_command(result, "invalid_transition")


@pytest.mark.parametrize(
    "phase,kind",
    [
        ("authenticating", "authenticated"),
        ("mail_pending", "mail_reply"),
        ("rcpt_pending", "recipient_reply"),
        ("body_pending", "final_data_reply"),
    ],
)
def test_unfinished_intermediate_replies_never_advance(phase, kind):
    state = walk_to(phase)
    recipient = state.recipients[0].digest if kind == "recipient_reply" else None
    result = step(state, kind, reply_code=354, recipient_digest=recipient)
    assert_no_command(result, "invalid_transition")


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("kind", ["cancelled", "transport_failed"])
def test_interruption_before_data_is_known_but_after_submission_start_is_unknown(phase, kind):
    state = walk_to(phase)
    result = step(state, kind)
    unknown = phase in {"submission_started", "body_pending"}
    assert result.code == (
        "outcome_unknown"
        if unknown
        else {"cancelled": "cancelled_before_data", "transport_failed": "transport_before_data"}[
            kind
        ]
    )
    assert result.next_state.state == (
        "outcome_unknown" if unknown else "rejected_before_acceptance"
    )
    assert result.next_state.final_reply_class is None
    assert result.next_state.recipients == state.recipients
    assert result.next_command == ("rset_close" if phase == "recipients_validated" else "none")
    assert result.journal_before_command is (phase == "recipients_validated")
    assert result.may_retry is False


@pytest.mark.parametrize("phase", PHASES[1:])
@pytest.mark.parametrize("delay", [timedelta(0), TICK, timedelta(hours=1)])
def test_exact_and_late_deadlines_in_each_command_phase(phase, delay):
    state = walk_to(phase)
    result = step(state, "deadline", now=state.phase_deadline + delay)
    unknown = phase in {"submission_started", "body_pending"}
    assert result.code == ("outcome_unknown" if unknown else "deadline_before_data")
    assert result.next_state.state == (
        "outcome_unknown" if unknown else "rejected_before_acceptance"
    )
    assert result.next_command == ("rset_close" if phase == "recipients_validated" else "none")
    assert result.journal_before_command is (phase == "recipients_validated")
    assert result.may_retry is False


def test_deadline_requires_an_actual_expired_attempt_phase():
    assert_no_command(step(prepared(), "deadline"), "invalid_transition")
    state = walk_to("connecting")
    assert_no_command(
        step(state, "deadline", now=state.phase_deadline - TICK), "invalid_transition"
    )


@pytest.mark.parametrize(
    "phase,kind,reply",
    [
        ("connecting", "tls_verified", None),
        ("authenticating", "authenticated", 235),
        ("mail_pending", "mail_reply", 250),
        ("rcpt_pending", "recipient_reply", 250),
        ("recipients_validated", "begin_data", None),
        ("submission_started", "data_ready", 354),
    ],
)
def test_elapsed_deadline_prevents_every_further_effectful_command(phase, kind, reply):
    state = walk_to(phase)
    result = step(
        state,
        kind,
        reply_code=reply,
        recipient_digest=state.recipients[0].digest if kind == "recipient_reply" else None,
        now=state.phase_deadline,
    )
    assert result.code == (
        "outcome_unknown" if phase == "submission_started" else "deadline_before_data"
    )
    assert result.next_command not in {"connect", "authenticate", "mail", "rcpt", "data", "body"}


@pytest.mark.parametrize("reply_code", [200, 250, 299, 421, 450, 500, 599])
@pytest.mark.parametrize("delay", [timedelta(0), TICK, timedelta(hours=1)])
def test_late_correctly_fenced_final_reply_keeps_known_outcome_without_another_command(
    reply_code, delay
):
    state = walk_to("body_pending")
    result = step(
        state, "final_data_reply", reply_code=reply_code, now=state.phase_deadline + delay
    )
    accepted = reply_code < 300
    assert result.code == ("accepted" if accepted else "server_refused")
    assert result.next_state.state == (
        "accepted_by_server" if accepted else "rejected_before_acceptance"
    )
    assert result.next_state.final_reply_class == str(reply_code // 100) + "xx"
    assert result.next_command == "none"
    assert result.journal_before_command is False
    assert result.next_state.journal_revision == state.journal_revision + 1
    assert result.may_retry is False


@pytest.mark.parametrize("kind", ["transport_failed", "cancelled", "deadline"])
def test_late_ambiguous_observation_never_invents_server_refusal(kind):
    state = walk_to("body_pending")
    result = step(state, kind, now=state.phase_deadline + TICK)
    assert result.code == "outcome_unknown"
    assert result.next_state.state == "outcome_unknown"
    assert result.next_state.final_reply_class is None
    assert result.next_command == "none"
    assert result.journal_before_command is False


@pytest.mark.parametrize("terminal", TERMINAL)
def test_terminal_outcomes_are_sticky_through_quit_failure_cancellation_and_late_replies(terminal):
    state = walk_to("body_pending")
    if terminal == "accepted_by_server":
        state = step(state, "final_data_reply", reply_code=250).next_state
    elif terminal == "rejected_before_acceptance":
        state = step(state, "final_data_reply", reply_code=550).next_state
    else:
        state = step(state, "transport_failed").next_state
    for kind, reply in (
        ("quit_reply", 221),
        ("quit_reply", 500),
        ("cancelled", None),
        ("transport_failed", None),
        ("deadline", None),
        ("begin", None),
        ("final_data_reply", 250),
        ("final_data_reply", 550),
    ):
        result = step(
            state, kind, reply_code=reply, now=state.phase_started_at + timedelta(hours=1)
        )
        assert result.code == "terminal_unchanged"
        assert result.next_state is state
        assert result.next_command == "none"
        assert (
            result.journal_before_command
            is result.may_retry
            is result.qualified_for_runtime
            is False
        )


def test_total_attempt_deadline_is_never_refilled_by_new_commands():
    limits = SmtpLimits(5, 8, 10)
    state = prepared(1)
    script = [
        (0, "begin", None),
        (4_000_000, "tls_verified", None),
        (7_000_000, "authenticated", 235),
        (9_000_000, "mail_reply", 250),
        (9_500_000, "recipient_reply", 250),
        (9_750_000, "begin_data", None),
        (9_900_000, "data_ready", 354),
    ]
    for elapsed, kind, reply in script:
        now = NOW + timedelta(microseconds=elapsed)
        result = step(
            state,
            kind,
            reply_code=reply,
            recipient_digest=state.recipients[0].digest if kind == "recipient_reply" else None,
            now=now,
            limits=limits,
        )
        state = result.next_state
        assert state.attempt_started_at == NOW
        assert state.phase_started_at == now
        duration = 5 if kind == "begin" else 8
        assert state.phase_deadline == min(
            now + timedelta(seconds=duration), NOW + timedelta(seconds=10)
        )
    result = step(
        state, "final_data_reply", reply_code=250, now=NOW + timedelta(seconds=10), limits=limits
    )
    assert result.code == "accepted" and result.next_command == "none"
    unknown = step(state, "deadline", now=NOW + timedelta(seconds=10), limits=limits)
    assert unknown.code == "outcome_unknown"


def test_time_cannot_regress_but_equal_timestamp_is_supported():
    state = walk_to("connecting")
    assert_no_command(
        step(state, "tls_verified", now=state.phase_started_at - TICK), "invalid_transition"
    )
    result = step(state, "tls_verified", now=state.phase_started_at)
    assert result.next_command == "authenticate"
    assert result.next_state.phase_started_at == state.phase_started_at


@pytest.mark.parametrize(
    "field,values",
    [
        ("connection_seconds", [0, -1, 61, True, 1.0, "1", None]),
        ("phase_seconds", [0, -1, 121, False, 1.0, "1", None]),
        ("attempt_seconds", [0, -1, 601, True, 1.0, "1", None]),
    ],
)
def test_limit_types_and_bounds_are_validated_even_for_stale_events(field, values):
    state = prepared()
    event = event_for(state, "begin", attempt_id="stale")
    for value in values:
        with pytest.raises(ValueError, match=ERROR):
            _smtp_transition(state, event, limits=replace(LIMITS, **{field: value}), now=NOW)


@pytest.mark.parametrize("limits", [SmtpLimits(1, 1, 1), SmtpLimits(60, 120, 600)])
def test_inclusive_limit_bounds(limits):
    assert walk_to("accepted_by_server", count=1, limits=limits).state == "accepted_by_server"


@pytest.mark.parametrize(
    "field,value",
    [
        ("effect_id", ""),
        ("proposal_id", "x" * 513),
        ("attempt_id", "\ud800"),
        ("dispatch_generation", True),
        ("dispatch_generation", -1),
        ("journal_revision", False),
        ("journal_revision", -1),
        ("state", "delivered"),
        ("state", []),
        ("recipients", ()),
        ("recipients", []),
        ("mail_accepted", 0),
        ("next_recipient_index", True),
        ("next_recipient_index", -1),
        ("next_recipient_index", 4),
        ("final_reply_class", "3xx"),
        ("attempt_started_at", NOW),
        ("phase_started_at", NOW),
        ("phase_deadline", NOW),
    ],
)
def test_every_initial_state_field_has_closed_validation(field, value):
    state = replace(prepared(), **{field: value})
    with pytest.raises(ValueError, match=ERROR):
        _smtp_transition(state, event_for(prepared(), "begin"), limits=LIMITS, now=NOW)


@pytest.mark.parametrize(
    "recipient",
    [
        None,
        {"digest": "a" * 64, "reply": "pending"},
        RecipientState("A" * 64, "pending"),
        RecipientState("a" * 63, "pending"),
        RecipientState("a" * 64, "accepted"),
        RecipientState("a" * 64, []),
    ],
)
def test_recipient_records_are_exact_immutable_typed_digest_dispositions(recipient):
    state = replace(prepared(), recipients=(recipient,))
    with pytest.raises(ValueError, match=ERROR):
        step(state, "begin")


def test_recipient_set_has_one_to_one_hundred_unique_digests():
    for state in (prepared(101), replace(prepared(), recipients=(prepared().recipients[0],) * 2)):
        with pytest.raises(ValueError, match=ERROR):
            step(state, "begin")


@pytest.mark.parametrize(
    "field,value",
    [
        ("attempt_id", ""),
        ("attempt_id", "x" * 513),
        ("attempt_id", "\ud800"),
        ("dispatch_generation", True),
        ("dispatch_generation", -1),
        ("expected_journal_revision", 0.0),
        ("expected_journal_revision", -1),
        ("kind", "AUTH"),
        ("kind", []),
        ("reply_code", 250),
        ("recipient_digest", "a" * 64),
    ],
)
def test_all_observation_fields_are_checked_before_fence_denials(field, value):
    state = prepared()
    event = replace(event_for(state, "begin", attempt_id="stale"), **{field: value})
    with pytest.raises(ValueError, match=ERROR):
        _smtp_transition(state, event, limits=LIMITS, now=NOW)


@pytest.mark.parametrize("reply", [None, True, 250.0, "250", 199, 600])
def test_reply_codes_are_actual_bounded_integers(reply):
    with pytest.raises(ValueError, match=ERROR):
        step(walk_to("mail_pending"), "mail_reply", reply_code=reply)


def test_recipient_reply_requires_its_digest_and_other_events_cannot_carry_one():
    with pytest.raises(ValueError, match=ERROR):
        step(walk_to("rcpt_pending"), "recipient_reply", reply_code=250)
    with pytest.raises(ValueError, match=ERROR):
        step(walk_to("body_pending"), "final_data_reply", reply_code=250, recipient_digest="a" * 64)


def test_journal_invariants_reject_impossible_or_fabricated_phase_snapshots():
    rcpt = walk_to("rcpt_pending")
    body = walk_to("body_pending")
    accepted = step(body, "final_data_reply", reply_code=250).next_state
    malformed = [
        replace(rcpt, state="body_pending"),
        replace(body, mail_accepted=False),
        replace(body, next_recipient_index=2),
        replace(body, final_reply_class="2xx"),
        replace(
            body, recipients=(replace(body.recipients[0], reply="pending"), *body.recipients[1:])
        ),
        replace(body, phase_deadline=body.phase_deadline + TICK),
        replace(body, phase_started_at=body.attempt_started_at - TICK),
        replace(body, attempt_started_at=None),
        replace(body, phase_started_at=None),
        replace(accepted, final_reply_class="5xx"),
        replace(accepted, phase_deadline=NOW),
        replace(accepted, state="outcome_unknown"),
        replace(accepted, state="rejected_before_acceptance"),
        replace(rcpt, next_recipient_index=1),
    ]
    for state in malformed:
        with pytest.raises(ValueError, match=ERROR):
            step(state, "cancelled")


class DateAdapter(datetime):
    pass


class ZoneAdapter(tzinfo):
    def utcoffset(self, value):
        raise AssertionError("untrusted timezone adapter must never run")


@pytest.mark.parametrize(
    "now",
    [
        None,
        "2026-12-12T05:00:00Z",
        NOW.replace(tzinfo=None),
        NOW.replace(tzinfo=timezone(timedelta(hours=1))),
        NOW.replace(fold=1),
        NOW.replace(tzinfo=ZoneAdapter()),
        DateAdapter(2026, 12, 12, tzinfo=UTC),
    ],
)
def test_now_requires_exact_utc_microsecond_round_trip_without_adapters(now):
    with pytest.raises(ValueError, match=ERROR):
        _smtp_transition(prepared(), event_for(prepared(), "begin"), limits=LIMITS, now=now)


def test_timestamp_overflow_is_fixed_diagnostic_not_raw_datetime_error():
    with pytest.raises(ValueError, match=ERROR):
        step(prepared(), "begin", now=datetime.max.replace(tzinfo=UTC))


def test_exact_utc_microseconds_unicode_ids_and_unbounded_integer_fences_are_preserved():
    state = replace(
        prepared(),
        effect_id="e\u0301",
        proposal_id="é",
        dispatch_generation=10**100,
        journal_revision=10**100,
    )
    result = step(state, "begin", now=NOW)
    assert result.next_state.effect_id == "e\u0301"
    assert result.next_state.proposal_id == "é"
    assert result.next_state.dispatch_generation == 10**100
    assert result.next_state.journal_revision == 10**100 + 1
    assert result.next_state.attempt_started_at == NOW
    assert result.next_state.phase_deadline.microsecond == NOW.microsecond


def test_records_are_frozen_slotted_and_reprs_omit_private_values():
    state = prepared()
    result = step(state, "begin")
    for value, field in (
        (state, "effect_id"),
        (state.recipients[0], "digest"),
        (LIMITS, "connection_seconds"),
        (event_for(state, "begin"), "attempt_id"),
        (result, "code"),
    ):
        assert not hasattr(value, "__dict__")
        assert "private-" not in repr(value)
        assert state.recipients[0].digest not in repr(value)
        with pytest.raises(FrozenInstanceError):
            setattr(value, field, None)


def test_record_and_field_subclasses_are_not_implicitly_coerced():
    class Text(str):
        pass

    class State(SmtpState):
        pass

    class Event(Observation):
        pass

    state = prepared()
    for candidate, event, limits in (
        (replace(state, effect_id=Text("effect")), event_for(state, "begin"), LIMITS),
        (
            State(*(getattr(state, name) for name in state.__dataclass_fields__)),
            event_for(state, "begin"),
            LIMITS,
        ),
        (
            state,
            Event(state.attempt_id, state.dispatch_generation, state.journal_revision, "begin"),
            LIMITS,
        ),
        (
            state,
            event_for(state, "begin"),
            {"connection_seconds": 10, "phase_seconds": 20, "attempt_seconds": 60},
        ),
    ):
        with pytest.raises(ValueError, match=ERROR):
            _smtp_transition(candidate, event, limits=limits, now=NOW)


def test_malformed_input_diagnostics_never_echo_private_content():
    state = replace(prepared(), effect_id="private-content-" * 100)
    with pytest.raises(ValueError) as caught:
        step(state, "begin")
    assert str(caught.value) == "email_submission_state_invalid"
    assert caught.value.__cause__ is None


@pytest.fixture(params=["docs/contracts", "src/ai_support/data"])
def current_receipt_registry(request):
    from pathlib import Path

    from ai_support.contracts import ContractRegistry

    return ContractRegistry(Path(__file__).resolve().parents[2] / request.param)


def public_receipt_fixture(state, reply_class):
    """Independent public metadata fixture, not an adapter for SmtpState."""
    return {
        "effect_id": "private-effect",
        "proposal_id": "private-proposal",
        "attempt_id": "private-attempt",
        "dispatch_generation": 7,
        "state": state,
        "smtp_reply_class": reply_class,
        "recipient_dispositions": [
            {"recipient_digest": format(index, "064x"), "accepted_before_data": True}
            for index in range(2)
        ],
        "provider_receipt_ref": None,
        "updated_at": "2026-12-12T05:00:01.123456Z",
        "reason_code": None,
    }


@pytest.mark.parametrize(
    "kind,reply_code,terminal,reply_class",
    [
        ("final_data_reply", 250, "accepted_by_server", "2xx"),
        ("final_data_reply", 450, "rejected_before_acceptance", "4xx"),
        ("final_data_reply", 550, "rejected_before_acceptance", "5xx"),
        ("transport_failed", None, "outcome_unknown", None),
    ],
)
def test_real_terminal_transitions_correspond_to_current_public_receipt(
    current_receipt_registry, kind, reply_code, terminal, reply_class
):
    pending = walk_to("body_pending", count=2)
    result = step(pending, kind, reply_code=reply_code, now=NOW + timedelta(seconds=1))
    assert result.next_state.state == terminal
    assert result.next_state.final_reply_class == reply_class
    assert result.may_retry is result.qualified_for_runtime is False
    public = public_receipt_fixture(terminal, reply_class)
    current_receipt_registry.validate("EmailSubmissionReceipt", public)
    for name in ("effect_id", "proposal_id", "attempt_id", "dispatch_generation"):
        assert getattr(result.next_state, name) == public[name]
    assert tuple(row.digest for row in result.next_state.recipients) == tuple(
        row["recipient_digest"] for row in public["recipient_dispositions"]
    )
    assert all(row.reply == "2xx" for row in result.next_state.recipients)
    assert all(row["accepted_before_data"] for row in public["recipient_dispositions"])
    with pytest.raises(ValueError, match="^Contract rejected$"):
        current_receipt_registry.validate(
            "EmailSubmissionReceipt",
            {**public, "journal_revision": result.next_state.journal_revision},
        )


@pytest.mark.parametrize(
    "phase", ["authenticating", "mail_pending", "rcpt_pending", "body_pending"]
)
def test_private_phase_labels_are_not_public_receipt_states(current_receipt_registry, phase):
    public = public_receipt_fixture("accepted_by_server", "2xx")
    current_receipt_registry.validate("EmailSubmissionReceipt", public)
    with pytest.raises(ValueError, match="^Contract rejected$"):
        current_receipt_registry.validate("EmailSubmissionReceipt", {**public, "state": phase})
