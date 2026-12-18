"""Protected inputs are synthetic. No Slack event or session is authenticated here."""

from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest

from ai_support.cases.contracts import CaseIntakeError
from ai_support.cases.slack_selection import PendingDirectMessage, SelectionContext
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import CurrentProjectAuthority
from ai_support.human_lease_records import _snapshot_from_fields
from ai_support.login_freshness import CurrentSession

NOW = datetime(2026, 1, 1, tzinfo=UTC)
END = NOW + timedelta(hours=1)
PROJECT = "picked"
COMMAND = canonical_json({"application_project_id": PROJECT, "expected_revision": 1})
LINK = {
    "id": "link",
    "tenant_id": "tenant",
    "user_id": "person",
    "channel": "slack",
    "installation_id": "workspace",
    "channel_user_id": "subject",
    "state": "active",
    "revision": 2,
    "verified_at": NOW.isoformat(),
    "expires_at": END.isoformat(),
}


@pytest.fixture(scope="module")
def context():
    original = canonical_json(
        {
            "tenant_id": "tenant",
            "user_id": "person",
            "lease_id": "c" * 32,
            "identity_provider_id": "provider",
            "provider_revision": 3,
            "authorization_revision": 4,
            "recovery_generation": "current",
            "validated_at": "2026-01-01T00:00:00.000000Z",
            "expires_at": "2026-01-01T01:00:00.000000Z",
        }
    )
    lease = _snapshot_from_fields(
        (
            1,
            original,
            sha256(original).hexdigest(),
            NOW,
            4,
            "active",
            "active",
            3,
            "current",
            0,
            None,
            "current",
            None,
        ),
        registry=ContractRegistry(),
    )
    pending = PendingDirectMessage("tenant", "workspace", "subject", "channel", "event", "d" * 64)
    return SelectionContext(pending, canonical_json(LINK), lease, NOW, NOW)


@pytest.fixture
def actor():
    session = CurrentSession(
        "tenant", "person", "a" * 64, "provider", 3, 4, "current", "issuer", "oidc", END
    )
    return CurrentProjectAuthority(
        session,
        1,
        1,
        PROJECT,
        "active",
        frozenset(),
        frozenset({"chat.use"}),
        frozenset({PROJECT, "other"}),
        "display",
        "tenant",
        "test",
        NOW,
    )


@pytest.fixture
def issued(context):
    row = context.issue()
    return row, strict_json(row)["selection_id"]


def changed(raw, **updates):
    return canonical_json({**strict_json(raw), **updates})


def test_private_issue_and_explicit_choice_without_investigation_right(context, actor, issued):
    row, key = issued
    assert len(bytes.fromhex(key)) == 32
    assert context.issue() != row
    assert key not in repr(context) and "subject" not in repr(context.pending)
    assert strict_json(row) == {
        "tenant_id": "tenant",
        "user_id": "person",
        "installation_id": "workspace",
        "channel_user_id": "subject",
        "channel_id": "channel",
        "provider_event_id": "event",
        "message_digest": "d" * 64,
        "revision": 1,
        "application_project_id": None,
        "selection_id": key,
        "state": "awaiting_selection",
        "expires_at": "2026-01-01T00:05:00Z",
    }
    view = context.view(row, key, replace(actor, application_project_id="other"))
    assert strict_json(view) == {
        "selection_id": key,
        "revision": 1,
        "state": "awaiting_selection",
        "application_project_id": None,
        "expires_at": "2026-01-01T00:05:00Z",
    }
    chosen = context.propose(row, key, actor, COMMAND)
    changes = {"revision": 2, "state": "selected", "application_project_id": PROJECT}
    assert chosen == changed(row, **changes)
    assert context.view(chosen, key, actor) == changed(view, **changes)
    assert context.replay(row, key, actor, COMMAND, chosen) == changed(view, **changes)
    with pytest.raises(CaseIntakeError):
        context.propose(chosen, key, actor, COMMAND)


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "installation_id",
        "channel_user_id",
        "channel_id",
        "provider_event_id",
        "message_digest",
    ],
)
def test_pending_substitutions_never_recover_a_receipt(context, actor, issued, field):
    row, key = issued
    selected = context.propose(row, key, actor, COMMAND)
    other = replace(context, pending=replace(context.pending, **{field: "e" * 64}))
    with pytest.raises(CaseIntakeError):
        other.view(row, key, actor)
    with pytest.raises(CaseIntakeError):
        other.replay(row, key, actor, COMMAND, selected)


@pytest.mark.parametrize(
    "updates",
    [
        {"user_id": "other"},
        {"tenant_id": "other"},
        {"channel_user_id": "other"},
        {"installation_id": "other"},
        {"verified_at": None},
        {"verified_at": END.isoformat()},
        {"expires_at": NOW.isoformat()},
        {"state": "awaiting_channel_confirmation"},
        {"state": "revoked"},
        {"revision": True},
        {"injected": "forbidden"},
    ],
)
def test_link_rechecked_at_each_step(context, actor, issued, updates):
    row, key = issued
    selected = context.propose(row, key, actor, COMMAND)
    other = replace(context, link=changed(context.link, **updates))
    with pytest.raises(CaseIntakeError):
        other.issue()
    with pytest.raises(CaseIntakeError):
        other.view(selected, key, actor)
    with pytest.raises(CaseIntakeError):
        other.propose(row, key, actor, COMMAND)


@pytest.mark.parametrize(
    "updates",
    [
        {"principal_id": "other"},
        {"tenant_id": "other"},
        {"provider_id": "other"},
        {"provider_revision": 5},
        {"authorization_revision": 5},
        {"recovery_generation": "other"},
        {"expires_at": NOW},
    ],
)
def test_forwarded_or_stale_browser_session(context, actor, issued, updates):
    row, key = issued
    invalid = replace(actor, current_session=replace(actor.current_session, **updates))
    with pytest.raises(CaseIntakeError):
        context.view(row, key, invalid)
    with pytest.raises(CaseIntakeError):
        context.propose(row, key, invalid, COMMAND)


@pytest.mark.parametrize(
    "updates",
    [
        {"application_project_id": "other"},
        {"application_project_id": None},
        {"access_state": "suspended"},
        {"project_permissions": frozenset({"task.start"})},
        {"visible_projects": frozenset({"other"})},
    ],
)
def test_choice_and_committed_replay_need_project_access(context, actor, issued, updates):
    row, key = issued
    selected = context.propose(row, key, actor, COMMAND)
    other = replace(actor, **updates)
    with pytest.raises(CaseIntakeError):
        context.propose(row, key, other, COMMAND)
    with pytest.raises(CaseIntakeError):
        context.replay(row, key, other, COMMAND, selected)
    with pytest.raises(CaseIntakeError):
        context.view(selected, key, other)


@pytest.mark.parametrize(
    "command",
    [
        b'{"application_project_id":"picked","expected_revision":1.0}',
        b'{"application_project_id":"picked","expected_revision":1,"expected_revision":1}',
        b'{"application_project_id":"picked","expected_revision":true}',
        b'{"expected_revision":1}',
        b"{}",
        b"null",
        b"\xff",
        changed(COMMAND, expected_revision=2),
        changed(COMMAND, application_project_id="other"),
        changed(COMMAND, tenant_id="tenant"),
    ],
)
def test_no_coercion_or_implicit_browser_default(context, actor, issued, command):
    row, key = issued
    with pytest.raises(CaseIntakeError):
        context.propose(row, key, actor, command)


@pytest.mark.parametrize(
    "updates",
    [
        {"state": "canceled"},
        {"state": "expired"},
        {"state": "selected"},
        {"application_project_id": "other"},
        {"user_id": "other"},
        {"selection_id": "f" * 64},
        {"expires_at": END.isoformat()},
        {"revision": True},
        {"message": "sensitive"},
    ],
)
def test_malformed_or_substituted_records_fail_closed(context, actor, issued, updates):
    row, key = issued
    with pytest.raises(CaseIntakeError) as exc:
        context.view(changed(row, **updates), key, actor)
    assert key not in str(exc.value) and "sensitive" not in str(exc.value)


def test_deadline_equality_and_altered_receipt(context, actor, issued):
    row, key = issued
    last = replace(context, now=NOW + timedelta(minutes=5, microseconds=-1))
    selected = last.propose(row, key, actor, COMMAND)
    expired = replace(context, now=NOW + timedelta(minutes=5))
    with pytest.raises(CaseIntakeError):
        expired.propose(row, key, actor, COMMAND)
    with pytest.raises(CaseIntakeError):
        expired.replay(row, key, actor, COMMAND, selected)
    with pytest.raises(CaseIntakeError):
        last.replay(row, key, actor, COMMAND, changed(selected, provider_event_id="substituted"))
    with pytest.raises(CaseIntakeError):
        last.replay(
            row,
            key,
            replace(actor, application_project_id="other"),
            changed(COMMAND, application_project_id="other"),
            selected,
        )
    with pytest.raises(CaseIntakeError):
        context.view(row, "wrong", actor)


def snapshot(context, **updates):
    values = tuple(
        updates.get(f.name, getattr(context.lease, f.name)) for f in fields(context.lease)
    )
    return _snapshot_from_fields(values, registry=ContractRegistry())


@pytest.mark.parametrize(
    "updates",
    [
        {"current_principal_authorization_revision": 3},
        {
            "minimum_authorization_revision": 5,
            "current_principal_authorization_revision": 5,
            "revocation_event_id": "applied",
        },
        {"sql_status": "revoked", "reason_code": "identity_suspended"},
        {"principal_access_state": "awaiting_assignment"},
        {"provider_state": "disabled"},
        {"current_recovery_generation": "new"},
        {"current_provider_revision": 4},
        {"observed_at": NOW + timedelta(microseconds=1)},
    ],
)
def test_inconsistent_sql_facts_cannot_issue(context, updates):
    other = replace(context, lease=snapshot(context, **updates))
    with pytest.raises(CaseIntakeError):
        other.issue()


def test_expiry_bounds_and_no_reissue(context):
    for now in [END, datetime.max.replace(tzinfo=UTC)]:
        with pytest.raises(CaseIntakeError):
            replace(context, now=now, issued_at=now).issue()
    with pytest.raises(CaseIntakeError):
        replace(context, now=NOW + timedelta(microseconds=1)).issue()
    same = changed(context.link, verified_at="2026-01-01T01:00:00+01:00")
    assert strict_json(replace(context, link=same).issue())["state"] == "awaiting_selection"
    with pytest.raises(CaseIntakeError):
        replace(
            context, link=changed(context.link, verified_at="0001-01-01T00:00:00+01:00")
        ).issue()


def test_inexact_timestamp_cannot_move_verification_before_issue(context):
    link = changed(context.link, verified_at="2026-01-01T00:00:00.0000009Z")
    with pytest.raises(CaseIntakeError):
        replace(context, link=link).issue()
