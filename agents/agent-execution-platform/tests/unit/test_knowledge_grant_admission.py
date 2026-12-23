"""Inert wire and transaction controls. No principal or database authority is issued."""

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.knowledge import grant_admission_records as records
from ai_support.knowledge.corpus_grant_records import SCOPE_FIELDS, CorpusGrantError

ROOT = Path(__file__).resolve().parents[2]
RECOVERY = "application_recovery_generation"
REVISION = "tenant_authorization_revision"
DENIALS = (
    "session_revoked",
    "principal_denied",
    "permission_denied",
    "provider_changed",
    "expired",
    "recovery_changed",
    "admission_fenced",
)
OUTAGES = (
    "missing_original",
    "inconsistent_original",
    "incomplete_tail",
    "recovery_unavailable",
    "source_changed",
    "capacity_unavailable",
    "authority_unavailable",
)


def hashed(value):
    return sha256(canonical_json(value)).hexdigest()


@pytest.fixture(scope="module")
def samples():
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    return {
        row["definition"].removeprefix("CorpusGrant"): row["value"]
        for row in reversed(rows)
        if row["expected_valid"] and row["definition"].startswith("CorpusGrant")
    }


@pytest.fixture
def admission(samples):
    return deepcopy(samples["AdmissionOriginal"])


def observation_of(admission):
    return dict(
        admission,
        admission_id="0" * 32,
        purpose="observe",
        command=None,
        target_apply_admission_id=admission["admission_id"],
        target_apply_admission_sha256=hashed(admission),
    )


@pytest.fixture
def decision(samples, admission):
    value = deepcopy(samples["DecisionOriginal"])
    value.update(admission_sha256=hashed(admission), command_sha256=admission["command_sha256"])
    value["author_reference"]["admission_sha256"] = hashed(admission)
    return value


@pytest.fixture
def page(samples, admission):
    value = deepcopy(samples["TailPage"])
    value["admission_sha256"] = hashed(admission)
    value["admission_observation"]["original_human_sha256"] = admission["human_lease_sha256"]
    return value


@pytest.fixture
def delivery(samples):
    return deepcopy(samples["AuthorizationDelivery"])


def test_exact_admission_and_observe(admission):
    wire = canonical_json(admission)
    assert records.parse_admission(wire) == admission
    observe = observation_of(admission)
    assert records.parse_admission(canonical_json(observe), target_apply_bytes=wire) == observe
    for args in ({}, {"target_apply_bytes": canonical_json(observe)}):
        with pytest.raises(CorpusGrantError):
            records.parse_admission(canonical_json(observe), **args)
    with pytest.raises(CorpusGrantError):
        records.parse_admission(wire, target_apply_bytes=wire)


@pytest.mark.parametrize(
    "field",
    [
        *SCOPE_FIELDS,
        "actor_user_id",
        "operation_id",
        "command_sha256",
        "target_apply_admission_id",
        "target_apply_admission_sha256",
        "admission_id",
    ],
)
def test_substituted_observe_reference(admission, field):
    observe = observation_of(admission)
    observe[field] = (
        admission["admission_id"] if field == "admission_id" else "a" * len(observe[field])
    )
    with pytest.raises(CorpusGrantError):
        records.parse_admission(
            canonical_json(observe), target_apply_bytes=canonical_json(admission)
        )


@pytest.mark.parametrize("field", [*SCOPE_FIELDS, "operation_id", "command_sha256"])
def test_command_correspondence(admission, field):
    admission[field] = "f" * 64
    with pytest.raises(CorpusGrantError):
        records.parse_admission(canonical_json(admission))


@pytest.mark.parametrize(
    "field,bad",
    [
        ("admitted_at", "2026-02-30T00:00:00.000000Z"),
        ("admitted_at", "2026-01-01T00:00:00Z"),
        ("expires_at", "2026-01-01T00:00:00.000000Z"),
        ("expires_at", "2026-01-01T00:00:01.000000Z"),
        ("schema_version", True),
        ("provider_revision", False),
        ("provider_revision", -1),
        ("admission_id", "A" * 32),
        ("tenant_id", "s" * 513),
        ("source_profile_id", "x\x00z"),
        ("actor_user_id", ""),
        ("purpose", "read"),
        ("extra", "private-data"),
    ],
)
def test_strict_grammar_and_deadlines(admission, field, bad):
    with pytest.raises(CorpusGrantError) as caught:
        records.parse_admission(canonical_json({**admission, field: bad}))
    assert "private-data" not in str(caught.value)


def test_envelope_rejects_hostile_and_ambiguous_encodings(admission):
    wire = canonical_json(admission)
    for bad in (
        None,
        {},
        bytearray(wire),
        b"\xff",
        wire + b" ",
        b'{"schema_version":1,' + wire[1:],
        wire.replace(b'"schema_version":1', b'"schema_version":1.0'),
        b"[" * 17 + b"0" + b"]" * 17,
        b"[" + b"0," * 8192 + b"0]",
        b" " * 131073,
        wire.replace(b'"provider_revision":0', b'"provider_revision":9007199254740992'),
    ):
        with pytest.raises(CorpusGrantError):
            records.parse_admission(bad)


@pytest.mark.parametrize(
    "key", ["human_expires_at", "request_expires_at", "idle_expires_at", "expires_at"]
)
def test_minimum_of_all_deadlines(admission, key):
    admission.update(
        dict.fromkeys(
            ("human_expires_at", "request_expires_at", "idle_expires_at"),
            "2026-01-01T00:01:00.000000Z",
        )
    )
    admission["expires_at"] = "2026-01-01T00:00:30.000000Z"
    if key != "expires_at":
        admission[key] = admission["expires_at"] = "2026-01-01T00:00:29.999999Z"
    assert records.parse_admission(canonical_json(admission)) == admission
    admission["expires_at"] = "2026-01-01T00:00:30.000001Z"
    with pytest.raises(CorpusGrantError):
        records.parse_admission(canonical_json(admission))


def _negative(value, reason):
    value.update(outcome="denied" if reason in DENIALS else "unavailable", reason=reason)


@pytest.mark.parametrize("reason", [*DENIALS, *OUTAGES])
def test_negative_decisions_and_observations(admission, decision, page, reason):
    obs = page["admission_observation"]
    _negative(obs, reason)
    if reason == "recovery_changed":
        obs[RECOVERY] = "changed"
    _negative(decision, reason)
    decision.update(
        required_tail_cursor=None,
        author_reference=None,
        source_binding=None,
        expires_at=decision["created_at"],
    )
    wire = canonical_json(admission)
    assert records.parse_decision(canonical_json(decision), wire) == decision
    assert records.parse_observation(canonical_json(obs), wire) == obs
    decision["expires_at"] = admission["expires_at"]
    with pytest.raises(CorpusGrantError):
        records.parse_decision(canonical_json(decision), wire)
    obs["reason"] = "unrecognized"
    with pytest.raises(CorpusGrantError):
        records.parse_observation(canonical_json(obs), wire)


@pytest.mark.parametrize(
    "field",
    [
        "session_projection_sha256",
        "principal_projection_sha256",
        "provider_projection_sha256",
        "activity_projection_sha256",
        REVISION,
        "project_authorization_revision",
        RECOVERY,
    ],
)
def test_missing_facts_can_only_be_unavailable(admission, page, field):
    obs = page["admission_observation"]
    wire = canonical_json(admission)
    obs[field] = None
    for state, reason in [("allowed", None), ("denied", "principal_denied")]:
        obs.update(outcome=state, reason=reason)
        with pytest.raises(CorpusGrantError):
            records.parse_observation(canonical_json(obs), wire)
    _negative(obs, "missing_original")
    assert records.parse_observation(canonical_json(obs), wire) == obs


@pytest.mark.parametrize(
    "part,field",
    [
        (None, "admission_id"),
        (None, "admission_sha256"),
        (None, "command_sha256"),
        (None, RECOVERY),
        ("source_binding", RECOVERY),
        ("author_reference", RECOVERY),
        ("author_reference", "admission_id"),
        ("author_reference", "admission_sha256"),
        ("author_reference", "actor_user_id"),
        ("author_reference", "human_lease_id"),
        ("author_reference", "human_lease_sha256"),
        ("author_reference", "identity_provider_id"),
        ("required_tail_cursor", "admission_id"),
        ("required_tail_cursor", RECOVERY),
        ("required_tail_cursor", "event_sha256"),
    ],
)
def test_allowed_decision_correspondence(admission, decision, part, field):
    wire = canonical_json(admission)
    assert records.parse_decision(canonical_json(decision), wire) == decision
    obj = decision if part is None else decision[part]
    obj[field] = "f" * len(obj[field] or "0" * 64)
    with pytest.raises(CorpusGrantError):
        records.parse_decision(canonical_json(decision), wire)


@pytest.mark.parametrize("expires", ["2026-01-01T00:00:00.000000Z", "2026-01-01T00:00:02.000001Z"])
def test_positive_window_open_and_bounded(admission, decision, expires):
    decision["author_reference"]["expires_at"] = decision["expires_at"] = expires
    with pytest.raises(CorpusGrantError):
        records.parse_decision(canonical_json(decision), canonical_json(admission))


@pytest.mark.parametrize(
    "effect,project,actor,suspend",
    [
        ("retain", "project", None, False),
        ("retain", "project", None, True),
        ("fence_project", "project", None, False),
        ("fence_principal", None, "actor", False),
        ("fence_tenant", None, None, False),
    ],
)
def test_delivery_branches(delivery, effect, project, actor, suspend):
    delivery.update(
        effect=effect,
        application_project_id=project,
        affected_user_id=actor,
        family="tenant" if not project else "project",
        denial_sha256="0" * 64 if effect != "retain" or suspend else None,
    )
    if suspend:
        delivery.update(suspension_receipt_id="receipt", suspension_receipt_sha256="e" * 64)
    assert records.parse_delivery(canonical_json(delivery)) == delivery
    for key, value in [
        (REVISION, 2),
        ("denial_sha256", None if delivery["denial_sha256"] else "d" * 64),
        ("extra", False),
    ]:
        with pytest.raises(CorpusGrantError):
            records.parse_delivery(canonical_json({**delivery, key: value}))


def _advance(page, delivery, n):
    for revision in range(1, n + 1):
        event = {
            **delivery,
            "event_id": f"{revision:032x}",
            REVISION: revision,
            "previous_tenant_authorization_revision": revision - 1,
        }
        page["entries"].append(event)
        page["end_cursor"].update(tenant_revision=revision, event_sha256=hashed(event))
    page["admission_observation"][REVISION] = page["observed_tenant_revision"] = n
    return tuple(map(canonical_json, page["entries"]))


@pytest.mark.parametrize("count", [0, 1, 32, 33])
def test_tail_page_exact_bound(admission, page, delivery, count):
    wire = canonical_json(admission)
    originals = _advance(page, delivery, count)
    if count == 33:
        with pytest.raises(CorpusGrantError):
            records.parse_tail_page(canonical_json(page), wire, delivery_bytes=originals)
        return
    assert records.parse_tail_page(canonical_json(page), wire, delivery_bytes=originals) == page
    page["complete"] = False
    with pytest.raises(CorpusGrantError):
        records.parse_tail_page(canonical_json(page), wire, delivery_bytes=originals)
    page["admission_observation"][REVISION] = page["observed_tenant_revision"] = count + 1
    assert records.parse_tail_page(canonical_json(page), wire, delivery_bytes=originals) == page


@pytest.mark.parametrize(
    "fault",
    [
        "tenant",
        "substitution",
        "start",
        "end",
        "missing",
        "reversed",
        "duplicate",
        "observation",
        "human",
        "recovery",
        "unknown",
        "head",
    ],
)
def test_tail_original_joins(admission, page, delivery, fault):
    entries = _advance(page, delivery, 2)
    if fault == "tenant":
        page["entries"][0]["tenant_id"] = "foreign"
        entries = tuple(map(canonical_json, page["entries"]))
    elif fault == "substitution":
        page["entries"][0]["metadata_sha256"] = "3" * 64
    elif fault == "start":
        page["start_cursor"]["tenant_revision"] = 1
    elif fault == "end":
        page["end_cursor"]["event_sha256"] = "4" * 64
    elif fault == "missing":
        entries = entries[1:]
    elif fault == "reversed":
        entries = entries[::-1]
    elif fault == "duplicate":
        page["entries"][0]["event_id"] = page["entries"][1]["event_id"]
        entries = tuple(map(canonical_json, page["entries"]))
    elif fault == "observation":
        page["admission_observation"]["observed_at"] = "2026-01-01T00:00:00.000001Z"
    elif fault == "human":
        page["admission_observation"]["original_human_sha256"] = "1" * 64
    elif fault == "recovery":
        _negative(page["admission_observation"], "recovery_changed")
    elif fault == "unknown":
        page["extra"] = None
    else:
        page["observed_tenant_revision"] = 1
    with pytest.raises(CorpusGrantError):
        records.parse_tail_page(
            canonical_json(page), canonical_json(admission), delivery_bytes=entries
        )


def test_catalog_and_migration_reject_non_connections_without_effects():
    from ai_support.knowledge import grant_admission_sql as sql_owner

    class Foreign:
        def __getattr__(self, name):
            pytest.fail("foreign connection touched")

    for method in (
        sql_owner.verify_knowledge_grant_admission_schema,
        sql_owner.migrate_knowledge_grant_admission,
    ):
        for role in ("runtime", "unsafe role", "", None):
            with pytest.raises(ValueError, match="knowledge_grant_schema"):
                method(Foreign(), role)


def test_capture_requires_actual_domain():
    from ai_support.knowledge.grant_admission import GrantAdmissionOwner

    with pytest.raises(ValueError):
        GrantAdmissionOwner(object())


@pytest.fixture
def boundary(monkeypatch, admission):
    """Exercise the real capture control flow with mocked SQL and Human boundaries."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from starlette.requests import Request

    from ai_support.contracts import ContractRegistry
    from ai_support.domain import Domain
    from ai_support.knowledge import grant_admission as capture
    from ai_support.login_freshness import CurrentSession

    state = SimpleNamespace(
        calls=[],
        elapsed=0,
        now=datetime(2026, 1, 1, tzinfo=UTC),
        idle=5,
        retained=None,
        writes=[],
        aborted=0,
        committed=0,
        permissions={"project.knowledge.manage"},
    )
    expires = state.now + timedelta(seconds=60)
    domain = object.__new__(Domain)
    domain.pool = SimpleNamespace(binding={"runtime_role": "runtime", "owner_role": "owner"})
    domain.registry = ContractRegistry()
    domain.recovery = SimpleNamespace(recovery_generation=admission[RECOVERY])
    state.human = dict(
        tenant_id=admission["tenant_id"],
        user_id=admission["actor_user_id"],
        lease_id=admission["human_lease_id"],
        identity_provider_id=admission["identity_provider_id"],
        provider_revision=0,
        authorization_revision=0,
        recovery_generation=admission[RECOVERY],
        validated_at=admission["admitted_at"],
        expires_at="2026-01-01T00:01:00.000000Z",
    )
    state.user = admission["actor_user_id"]
    state.tenant = admission["tenant_id"]
    state.project = admission["application_project_id"]

    def authority():
        current = CurrentSession(
            state.tenant,
            state.user,
            admission["source_session_sha256"],
            admission["identity_provider_id"],
            0,
            1,
            admission[RECOVERY],
            "issuer",
            "subject",
            expires,
        )
        return SimpleNamespace(
            current_session=current,
            access_state="active",
            project_permissions=frozenset(state.permissions),
            application_project_id=state.project,
            tenant_authorization_revision=3,
            project_authorization_revision=2,
        )

    db = object()

    @contextmanager
    def checkout(request, project, tenant, **options):
        assert (tenant, project) == (state.tenant, state.project)
        assert options == dict(
            content=False,
            activity=False,
            _bounded=True,
            authorization_write=True,
            session_write=True,
        )
        state.calls.append("checkout")
        try:
            yield SimpleNamespace(db=db, authority=authority())
        except BaseException:
            state.aborted += 1
            raise
        state.committed += 1

    def current(connection, tenant, session, project, *, content):
        assert connection is db and content is False
        assert (tenant, session, project) == (
            state.tenant,
            admission["source_session_sha256"],
            state.project,
        )
        state.calls.append("current")
        return authority()

    def human(connection, owner, *, original_session_hash, application_project_id):
        assert connection is db and owner is domain
        assert original_session_hash == admission["source_session_sha256"]
        assert application_project_id == state.project
        state.calls.append("human")
        return canonical_json(state.human)

    def read(connection, tenant, session, absolute, *, lock):
        assert connection is db and absolute == expires and lock is True
        assert (tenant, session) == (state.tenant, admission["source_session_sha256"])
        state.calls.append("idle")
        return state.now + timedelta(seconds=state.idle), state.now + timedelta(
            seconds=state.elapsed
        )

    def previous(connection, scope, operation):
        assert connection is db and scope == {k: admission[k] for k in SCOPE_FIELDS}
        assert operation == admission["operation_id"]
        state.calls.append("previous")
        state.wait("read")
        return state.retained

    def insert(connection, wire):
        assert connection is db
        state.calls.append("insert")
        state.writes.append(wire)
        state.wait("insert")
        return wire

    def catalog(connection, binding):
        assert connection is db and binding == domain.pool.binding
        state.calls.append("catalog")
        state.wait("catalog")

    state.wait = lambda point: None
    monkeypatch.setattr(capture, "monotonic_ns", lambda: state.elapsed * 10**9)
    monkeypatch.setattr(capture, "_runtime_catalog", catalog)
    monkeypatch.setattr(capture, "_retained_apply", previous)
    monkeypatch.setattr(capture, "_insert", insert)
    monkeypatch.setattr(capture, "read_activity", read)
    monkeypatch.setattr(capture, "read_corpus_grant_admin_original", human)
    monkeypatch.setattr(domain, "session_context", checkout)
    monkeypatch.setattr(domain, "current_project_authority", current)
    state.owner = capture.GrantAdmissionOwner(domain)
    state.args = (Request({"type": "http", "headers": []}), *(admission[k] for k in SCOPE_FIELDS))
    state.command = canonical_json(admission["command"])
    return state


def test_capture_exact_replay_and_observe(boundary, admission):
    b = boundary
    b.wait = lambda point: setattr(b, "elapsed", 2) if point == "read" else None
    wire = b.owner.capture_apply(*b.args, b.command)
    value = records.parse_admission(wire)
    assert value["admitted_at"] == "2026-01-01T00:00:02.000000Z"
    assert value["request_expires_at"] == "2026-01-01T00:00:10.000000Z"
    assert value["expires_at"] == value["idle_expires_at"] == "2026-01-01T00:00:05.000000Z"
    assert value["principal_authorization_revision"] == 1 and value[REVISION] == 3
    assert value["human_lease_sha256"] == hashed(b.human)
    assert b.calls.count("human") >= 3 and b.calls[-1] == "idle"
    b.retained = wire
    b.elapsed = 3
    b.wait = lambda point: None
    assert b.owner.capture_apply(*b.args, b.command) == wire
    b.elapsed = 6
    b.idle = 10
    assert b.owner.capture_apply(*b.args, b.command) == wire
    observe = b.owner.capture_observe(*b.args, admission["operation_id"])
    assert records.parse_admission(observe, target_apply_bytes=wire)["purpose"] == "observe"
    assert b.writes == [wire, observe] and b.committed == 4


@pytest.mark.parametrize("point", ["catalog", "read", "insert"])
@pytest.mark.parametrize("fault", ["permission", "budget", "idle", "human"])
def test_capture_rechecks_after_wait(boundary, point, fault):
    from fastapi import HTTPException

    b = boundary

    def wait(at):
        if at != point:
            return
        if fault == "permission":
            b.permissions.clear()
        elif fault == "budget":
            b.elapsed = 10
        elif fault == "idle":
            b.elapsed = b.idle
        else:
            b.human["user_id"] = "foreign"

    b.wait = wait
    with pytest.raises(HTTPException):
        b.owner.capture_apply(*b.args, b.command)
    assert b.committed == 0 and b.aborted == 1
    assert len(b.writes) == int(point == "insert")


def test_capture_conflict_and_other_actor_are_distinct(boundary, admission):
    from fastapi import HTTPException

    b = boundary
    b.retained = b.owner.capture_apply(*b.args, b.command)
    changed = canonical_json(dict(admission["command"], action="deny"))
    with pytest.raises(HTTPException) as conflict:
        b.owner.capture_apply(*b.args, changed)
    assert conflict.value.status_code == 409
    b.user = b.human["user_id"] = "other"
    for method, arg in [
        (b.owner.capture_apply, changed),
        (b.owner.capture_apply, b.command),
        (b.owner.capture_observe, admission["operation_id"]),
    ]:
        with pytest.raises(HTTPException) as hidden:
            method(*b.args, arg)
        assert hidden.value.status_code == 404
    b.retained = None
    with pytest.raises(HTTPException) as missing:
        b.owner.capture_observe(*b.args, admission["operation_id"])
    assert missing.value.status_code == 404 and len(b.writes) == 1


def test_capture_rejects_bad_input_before_checkout(boundary):
    from fastapi import HTTPException

    b = boundary
    for method, arg in [(b.owner.capture_apply, b"{}"), (b.owner.capture_observe, "bad op")]:
        with pytest.raises((ValueError, HTTPException)):
            method(*b.args, arg)
    with pytest.raises((ValueError, HTTPException)):
        b.owner.capture_apply(*b.args[:-1], "wrong", b.command)
    for key in ("connection", "time", "deadline", "human", "actor", "permission", "callback"):
        with pytest.raises(TypeError):
            b.owner.capture_apply(*b.args, b.command, **{key: object()})
    assert b.calls == []


def test_pagination_rejoins_noninitial_cursor(admission, page, decision, delivery):
    wire = canonical_json(admission)
    originals = _advance(page, delivery, 2)
    page["start_cursor"].update(tenant_revision=1, event_sha256=sha256(originals[0]).hexdigest())
    page["entries"] = page["entries"][1:]
    decision["required_tail_cursor"] = page["end_cursor"]
    decision["author_reference"][REVISION] = 2
    assert (
        records.parse_tail_page(
            canonical_json(page),
            wire,
            start_delivery_bytes=originals[0],
            delivery_bytes=originals[1:],
        )
        == page
    )
    assert (
        records.parse_decision(canonical_json(decision), wire, cursor_delivery_bytes=originals[1])
        == decision
    )
    for stale in (None, originals[1]):
        with pytest.raises(CorpusGrantError):
            records.parse_tail_page(
                canonical_json(page), wire, start_delivery_bytes=stale, delivery_bytes=originals[1:]
            )
    with pytest.raises(CorpusGrantError):
        records.parse_decision(canonical_json(decision), wire, cursor_delivery_bytes=originals[0])


def test_only_negative_decision_may_be_created_after_expiry(admission, decision):
    wire = canonical_json(admission)
    decision.update(
        created_at="2026-01-01T00:00:04.000000Z", expires_at="2026-01-01T00:00:05.000000Z"
    )
    decision["author_reference"].update(
        authorized_at=decision["created_at"], expires_at=decision["expires_at"]
    )
    with pytest.raises(CorpusGrantError):
        records.parse_decision(canonical_json(decision), wire)
    decision.update(
        outcome="denied",
        reason="expired",
        required_tail_cursor=None,
        source_binding=None,
        author_reference=None,
        expires_at=admission["expires_at"],
    )
    assert records.parse_decision(canonical_json(decision), wire) == decision


def test_command_exact_byte_limit_nested_within_admission(admission):
    command = admission["command"]
    members = [f"{n:03d}" + "x" * 509 for n in range(126)]
    command.update(reader_principal_ids=members[:64], importer_principal_ids=members[64:] + ["zz"])
    amount = 65536 - len(canonical_json(command))
    command["importer_principal_ids"][-1] += "x" * amount
    assert len(canonical_json(command)) == 65536
    admission["command_sha256"] = hashed(command)
    assert records.parse_admission(canonical_json(admission)) == admission
    command["importer_principal_ids"][-1] += "x"
    admission["command_sha256"] = hashed(command)
    with pytest.raises(CorpusGrantError, match="record_too_large"):
        records.parse_admission(canonical_json(admission))


def test_tail_exact_byte_limit(admission, page, delivery):
    delivery.update(effect="fence_principal", denial_sha256="e" * 64, affected_user_id="x")
    _advance(page, delivery, 32)
    remaining = 131072 - len(canonical_json(page))
    # U+0001 occupies six UTF-8 wire bytes in canonical JSON.
    for item in page["entries"]:
        for key in ("application_project_id", "affected_user_id"):
            count = min(remaining // 6, 480)
            item[key] += "\x01" * count
            remaining -= count * 6
    page["entries"][-1]["affected_user_id"] += "q" * remaining
    page["end_cursor"]["event_sha256"] = hashed(page["entries"][-1])
    originals = tuple(map(canonical_json, page["entries"]))
    wire = canonical_json(page)
    assert len(wire) == 131072
    assert (
        records.parse_tail_page(wire, canonical_json(admission), delivery_bytes=originals) == page
    )
    page["entries"][-1]["affected_user_id"] += "q"
    page["end_cursor"]["event_sha256"] = hashed(page["entries"][-1])
    with pytest.raises(CorpusGrantError, match="record_too_large"):
        records.parse_tail_page(
            canonical_json(page),
            canonical_json(admission),
            delivery_bytes=tuple(map(canonical_json, page["entries"])),
        )


def test_original_read_and_insert_use_bound_values(admission):
    from unittest.mock import Mock

    from fastapi import HTTPException

    from ai_support.knowledge.grant_admission import _insert, _retained_apply

    db = Mock()
    wire = canonical_json(admission)
    row = (
        wire,
        hashed(admission),
        admission["admission_id"],
        admission["actor_user_id"],
        admission["command_sha256"],
        admission["human_lease_sha256"],
        admission["source_session_sha256"],
        admission["human_lease_id"],
        admission["actor_user_id"],
    )
    scope = {k: admission[k] for k in SCOPE_FIELDS}
    operation = admission["operation_id"]
    db.execute.return_value.fetchone.return_value = None
    assert _retained_apply(db, scope, operation) is None
    db.execute.return_value.fetchone.return_value = row
    assert _retained_apply(db, scope, operation) == wire
    assert db.execute.call_args.args[1] == (*scope.values(), operation)
    for i in range(1, len(row)):
        db.execute.return_value.fetchone.return_value = (*row[:i], None, *row[i + 1 :])
        with pytest.raises(HTTPException):
            _retained_apply(db, scope, operation)
    db.execute.return_value.fetchone.return_value = (wire,)
    assert _insert(db, wire) == wire
    statement, params = db.execute.call_args.args
    assert statement.count("%s") == len(params) == 15 and operation not in statement
    assert params[-3:] == (hashed(list(scope.values())), wire, hashed(admission))


def test_capture_no_durable_or_foreign_authority(boundary):
    from fastapi import HTTPException

    b = boundary
    with pytest.raises(TypeError):
        b.owner.__reduce_ex__(5)
    with pytest.raises(HTTPException):
        b.owner.capture_apply(object(), *b.args[1:], b.command)
    b.human["lease_id"] = "malformed"
    with pytest.raises(HTTPException) as invalid:
        b.owner.capture_apply(*b.args, b.command)
    assert invalid.value.status_code == 503 and not b.writes


def test_accounting_and_runtime_are_narrow_ddl_only():
    from ai_support.knowledge import grant_admission_sql as owner

    functions = owner._functions("runtime")
    assert [name for name, (_, _, can_execute, _) in functions.items() if can_execute] == [
        "knowledge_grant_totals()"
    ]
    retain = functions["knowledge_grant_retain()"][-1]
    assert "session_user<>'runtime'" in retain and "project.knowledge.manage" in retain
    assert "octet_length(convert_to(to_jsonb(NEW)::text,'UTF8'))" in retain
    assert "aep.knowledge_grant_totals() IS NOT TRUE" in retain
    assert "WHERE admission_id=NEW.admission_id)>20" in retain
    assert "COMMIT" not in retain and "migration_ledger" not in retain
    assert "pg_trigger_depth()<>2" in functions["knowledge_grant_account_guard()"][-1]
    for table, field in owner._FAMILIES.items():
        assert table in owner._totals() and field in owner._totals()
        assert (table, "immutable") in {row[:2] for row in owner._TRIGGERS}
        assert (table, "retain") in {row[:2] for row in owner._TRIGGERS}


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return list(self)


@pytest.fixture
def catalog(monkeypatch):
    """Scripted catalog rows exercise comparisons and DDL routing, never PostgreSQL."""
    from types import SimpleNamespace

    from psycopg.pq import TransactionStatus

    from ai_support.knowledge import grant_admission_sql as owner

    runtime = "runtime"
    tables = owner._COLUMNS
    command = owner._ADMISSIONS
    expected = {
        "FROM pg_database": [("owner", "migration", "owner")],
        "FROM pg_roles": sorted(
            (role, role != "owner", False, False, False, False, False, False)
            for role in ("owner", "runtime", "migration")
        ),
        "FROM pg_namespace WHERE": [("owner", True, False, True)],
        "SELECT EXISTS(SELECT FROM pg_class": [(False,)],
        "SELECT count(*) FROM pg_class": [(len(owner._PREDECESSORS),)],
        "c.relkind, c.relpersistence": sorted(
            (name, "r", "p", "owner", True, True, False, None, False, False) for name in tables
        ),
        "a.attnum,a.attname": sorted(
            (name, n, key, kind, key not in owner._NULLABLE, "", "", False, False, None, True)
            for name, fields in tables.items()
            for n, (key, kind) in enumerate(fields.items(), 1)
        ),
        "pg_get_constraintdef": sorted(
            [
                (name, cn, definition, True, True, False, False)
                for name, items in owner._CONSTRAINTS.items()
                for cn, definition in items.items()
            ]
            + [
                (
                    command,
                    "check_kg_expiry",
                    "TRIGGER DEFERRABLE INITIALLY DEFERRED",
                    True,
                    True,
                    True,
                    True,
                )
            ]
        ),
        "pg_get_indexdef": sorted(
            (key, name, definition, primary, True, True, True, True, True, "owner", None)
            for key, (name, definition, primary) in owner._indexes().items()
        ),
        "FROM pg_policy": sorted(
            (name, "tenant_scope", "*", True, [0], owner._POLICY, owner._POLICY) for name in tables
        ),
        "acldefault('r'": [
            (command, runtime, privilege, False, True) for privilege in ("INSERT", "SELECT")
        ],
        "p.prorettype::regtype": sorted(
            (
                signature,
                result,
                security,
                source,
                ["search_path=pg_catalog", "bytea_output=hex"],
                "v",
                False,
                False,
                "u",
                False,
                0,
                "f",
                "plpgsql",
                "owner",
                True,
            )
            for signature, (result, security, _, source) in owner._functions(runtime).items()
        ),
        "acldefault('f'": [("knowledge_grant_totals()", runtime, "EXECUTE", False, True)],
        "t.tgname,t.tgtype": sorted(
            (table, name, kind, "aep", function, deferred, deferred, "O", 0, True, "", None, None)
            for table, name, _, kind, function, deferred in owner._TRIGGERS
        ),
        "t.tgisinternal AND t.tgenabled": [],
        "SELECT nullif(current_setting": [(None,)],
        "SELECT aep.knowledge_grant_totals()": [(True,)],
    }

    class Script:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def __init__(self):
            self.expected = expected
            self.ddl = []

        def execute(self, statement, args=()):
            text = statement if isinstance(statement, str) else statement.as_string()
            if text.startswith("SELECT"):
                assert text.count("%s") == len(args)
                for fragment, rows in self.expected.items():
                    if fragment in text:
                        return _Rows(rows)
                pytest.fail("Unexpected catalog read")
            self.ddl.append(text)
            return _Rows()

    monkeypatch.setattr(owner, "Connection", Script)
    return Script(), owner


def test_scripted_explicit_install_and_complete_replay(catalog):
    db, owner = catalog
    owner.migrate_knowledge_grant_admission(db, "runtime")
    assert sum(line.startswith("CREATE TABLE") for line in db.ddl) == 5
    assert sum(line.startswith("CREATE FUNCTION") for line in db.ddl) == 6
    assert sum("FOR EACH ROW" in line for line in db.ddl) == 10
    assert all(
        "COMMIT" not in line and "migration_ledger" not in line and "IF NOT EXISTS aep." not in line
        for line in db.ddl
    )
    assert all(
        "GRANT" not in line
        or "knowledge_grant_admissions" in line
        or "knowledge_grant_totals" in line
        for line in db.ddl
    )
    db.ddl.clear()
    db.expected["SELECT EXISTS(SELECT FROM pg_class"] = [(True,)]
    owner.migrate_knowledge_grant_admission(db, "runtime")
    owner.verify_knowledge_grant_admission_schema(db, "runtime")
    assert not db.ddl


@pytest.mark.parametrize(
    "damaged",
    [
        "FROM pg_database",
        "FROM pg_roles",
        "FROM pg_namespace WHERE",
        "SELECT count(*) FROM pg_class",
        "c.relkind, c.relpersistence",
        "a.attnum,a.attname",
        "pg_get_constraintdef",
        "pg_get_indexdef",
        "FROM pg_policy",
        "acldefault('r'",
        "p.prorettype::regtype",
        "acldefault('f'",
        "t.tgname,t.tgtype",
        "t.tgisinternal AND t.tgenabled",
    ],
)
def test_scripted_damaged_catalog_never_repaired(catalog, damaged):
    db, owner = catalog
    db.expected["SELECT EXISTS(SELECT FROM pg_class"] = [(True,)]
    db.expected[damaged] = [(1,)] if not db.expected[damaged] else db.expected[damaged][1:]
    with pytest.raises(ValueError, match="knowledge_grant_schema"):
        owner.migrate_knowledge_grant_admission(db, "runtime")
    assert not db.ddl


def test_runtime_execute_on_owner_hidden_overload_is_not_the_totals_grant(catalog, monkeypatch):
    db, owner = catalog
    execute = db.execute

    def overloaded(statement, args=()):
        if isinstance(statement, str) and "FROM pg_proc p" in statement:
            # An overload without owner EXECUTE is invisible to a filtered inventory.
            if "p.prorettype" in statement:
                if "AND EXISTS(SELECT FROM aclexplode" not in statement:
                    return _Rows(
                        [*db.expected["p.prorettype::regtype"], ("knowledge_grant_totals(text)",)]
                    )
            elif "oidvectortypes" in statement:
                return _Rows([("knowledge_grant_totals(text)", "runtime", "EXECUTE", False, True)])
        return execute(statement, args)

    monkeypatch.setattr(db, "execute", overloaded)
    with pytest.raises(ValueError, match="knowledge_grant_schema"):
        owner.verify_knowledge_grant_admission_schema(db, "runtime")
    assert not db.ddl


@pytest.mark.parametrize("damage", ["no_owner_execute", "wrong_overload"])
def test_execute_rights_match_every_routine_signature(catalog, damage):
    db, owner = catalog
    if damage == "no_owner_execute":
        rows = db.expected["p.prorettype::regtype"]
        rows[0] = (*rows[0][:-1], False)
    else:
        rows = db.expected["acldefault('f'"]
        rows[0] = ("knowledge_grant_totals(text)", *rows[0][1:])
    with pytest.raises(ValueError, match="knowledge_grant_schema"):
        owner.verify_knowledge_grant_admission_schema(db, "runtime")
    assert not db.ddl


def test_scripted_runtime_refuses_corrupt_accounting(catalog):
    db, owner = catalog
    db.expected["FROM pg_database"] = [("runtime", "runtime", "owner")]
    db.expected["FROM pg_roles"] = db.expected["FROM pg_roles"][1:]
    binding = {"runtime_role": "runtime", "owner_role": "owner"}
    owner._runtime_catalog(db, binding)
    db.expected["SELECT aep.knowledge_grant_totals()"] = [(False,)]
    with pytest.raises(ValueError, match="knowledge_grant_schema"):
        owner._runtime_catalog(db, binding)
    assert not db.ddl


def test_scripted_scoped_original_correspondence(catalog, admission, decision, delivery, page):
    db, owner = catalog
    raw = canonical_json(admission)
    db.expected["SELECT nullif(current_setting"] = [(admission["tenant_id"],)]
    db.expected["SELECT a.wire_bytes"] = [
        (
            raw,
            hashed(admission),
            {"actor_user_id": admission["actor_user_id"]},
            None,
            admission["human_lease_sha256"],
            admission["source_session_sha256"],
            admission["actor_user_id"],
            hashed([admission[k] for k in SCOPE_FIELDS]),
        )
    ]
    audit = dict(
        tenant_id=delivery["tenant_id"], event_id=delivery["event_id"], outcome="succeeded"
    )
    metadata = dict(
        application_project_id=delivery["application_project_id"],
        previous_tenant_authorization_revision=0,
        tenant_authorization_revision=1,
    )
    delivery.update(
        audit_sha256=hashed(audit),
        metadata_sha256=hashed(metadata),
        outbox_sha256=hashed(audit | metadata),
    )
    db.expected["FROM aep.access_audit"] = [
        ("project", delivery["application_project_id"], audit, metadata, audit | metadata, None)
    ]
    db.expected["FROM aep.knowledge_grant_authorization_delivery d"] = [
        (canonical_json(delivery), hashed(delivery), {"event_id": delivery["event_id"]})
    ]
    db.expected["FROM aep.knowledge_grant_decisions d"] = [
        (
            canonical_json(decision),
            hashed(decision),
            {"decision_id": decision["decision_id"]},
            raw,
            None,
            None,
        )
    ]
    db.expected["SELECT p.wire_bytes"] = [
        (
            canonical_json(page),
            hashed(page),
            {"request_nonce": page["request_nonce"]},
            raw,
            None,
            [],
            1,
        )
    ]
    owner.verify_knowledge_grant_admission_schema(db, "runtime")
    for key in (
        "SELECT a.wire_bytes",
        "FROM aep.knowledge_grant_authorization_delivery d",
        "FROM aep.knowledge_grant_decisions d",
        "SELECT p.wire_bytes",
    ):
        old = db.expected[key]
        db.expected[key] = [(old[0][0], "f" * 64, *old[0][2:])]
        with pytest.raises(ValueError, match="knowledge_grant_schema"):
            owner.verify_knowledge_grant_admission_schema(db, "runtime")
        db.expected[key] = old
    assert not db.ddl


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "duplicate",
        "no_receipt",
        "bad_hash",
        "wrong_revision",
        "wrong_user",
        "absent_denial",
        "missing_all_suspension_evidence",
        "missing_receipt_projection",
        "outbox",
    ],
)
def test_retained_suspension_requires_exact_journal_and_receipt(catalog, delivery, fault):
    db, owner = catalog
    tenant = delivery["tenant_id"]
    project = delivery["application_project_id"]
    event = dict(
        tenant_id=tenant,
        event_id=delivery["event_id"],
        resource_id=project,
        actor_id="user",
        revision=2,
        outcome="succeeded",
        operation="change_project_lifecycle",
        changed_permissions=[],
    )
    metadata = dict(
        application_project_id=project,
        authorization_revision=9,
        previous_tenant_authorization_revision=0,
        tenant_authorization_revision=1,
    )
    receipt = dict(
        tenant_id=tenant,
        application_project_id=project,
        requester_id="user",
        operation="suspend",
        state="suspended",
        expected_project_revision=2,
        expected_authorization_revision=9,
        receipt_id="receipt",
    )
    row = event | metadata
    delivery.update(
        audit_sha256=hashed(event),
        metadata_sha256=hashed(metadata),
        outbox_sha256=hashed(row),
        denial_sha256=hashed(row),
        suspension_receipt_id="receipt",
        suspension_receipt_sha256=hashed(receipt),
    )
    if fault in ("missing_all_suspension_evidence", "missing_receipt_projection"):
        delivery.update(suspension_receipt_id=None, suspension_receipt_sha256=None)
        if fault == "missing_all_suspension_evidence":
            delivery.update(denial_sha256=None)
    if fault == "wrong_revision":
        receipt["expected_project_revision"] = 3
    if fault == "wrong_user":
        receipt["requester_id"] = "other"
    if fault == "bad_hash":
        delivery["audit_sha256"] = "0" * 64
    db.expected["FROM aep.access_audit"] = [
        (
            "project",
            project,
            event,
            metadata,
            {} if fault == "outbox" else row,
            None if fault in ("absent_denial", "missing_all_suspension_evidence") else row,
        )
    ]
    db.expected["FROM aep.project_provisioning_receipts"] = [("receipt", receipt)] * (
        2 if fault == "duplicate" else 0 if fault == "no_receipt" else 1
    )
    if fault:
        with pytest.raises(ValueError, match="knowledge_grant_schema"):
            owner._delivery_original(db, delivery)
    else:
        owner._delivery_original(db, delivery)


def test_retained_principal_delivery_checks_user_projection(catalog, delivery):
    db, owner = catalog
    audit = dict(
        tenant_id=delivery["tenant_id"], event_id=delivery["event_id"], outcome="succeeded"
    )
    metadata = dict(
        affected_user_id="operator",
        previous_tenant_authorization_revision=0,
        tenant_authorization_revision=1,
    )
    row = audit | metadata
    delivery.update(
        family="tenant",
        effect="fence_principal",
        application_project_id=None,
        affected_user_id="operator",
        audit_sha256=hashed(audit),
        metadata_sha256=hashed(metadata),
        outbox_sha256=hashed(row),
        denial_sha256=hashed(row),
    )
    db.expected["FROM aep.access_audit"] = [("tenant", None, audit, metadata, row, row)]
    owner._delivery_original(db, delivery)
    delivery["affected_user_id"] = "other"
    with pytest.raises(ValueError, match="knowledge_grant_schema"):
        owner._delivery_original(db, delivery)
