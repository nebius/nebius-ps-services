"""Private authority owner and consumer tests, not live session or lock qualification."""

from __future__ import annotations

import copy
import importlib.util
import json
from contextlib import nullcontext
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg import OperationalError
from starlette.requests import Request

from ai_support.cases.authority import (
    CaseAuthority,
    resolve_initiating_authority,
    resolve_pending_case_authority,
    sha,
)
from ai_support.cases.contracts import CaseIntakeError, InitiatingAuthority
from ai_support.cases.service import Cases
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import COOKIE, CurrentAuthorityError, Domain
from ai_support.security import digest, seal

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 4, 20, tzinfo=UTC)
TOKEN_SECRET = b"x" * 32
REFERENCE_KEYS = {
    "session_hash",
    "principal_id",
    "identity_provider_id",
    "provider_revision",
    "recovery_generation",
    "original_session_expires_at",
}
spec = importlib.util.spec_from_file_location(
    "case_authority_fixture", ROOT / "tests/fixtures/case_intake.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


class Rows:
    def __init__(self, rows=()):
        self.rows = rows

    def fetchone(self):
        return next(iter(self.rows), None)

    def fetchall(self):
        return self.rows


class Database:
    """SQL-boundary fixture executes the real resolver/producer, with no live grant claim."""

    def __init__(self, token):
        self.now = NOW
        self.queries = []
        self.session_hash = digest(token)
        self.expires = NOW + timedelta(hours=1)
        self.revoked = False
        self.missing = False
        self.provider_state = "active"
        self.provider_revision = 1
        self.principal_revision = 2
        self.access = "active"
        self.project_status = "active"
        self.grants = [("user", "project-case")]
        self.metadata = {
            "authorization_revision": 1,
            "recovery_generation": "recovery-test",
            "sensitive_authentication_proof": "private-proof-not-retained",
        }
        self.after_session_lock = lambda: None
        self.after_grants = lambda: None
        self.records = fixture.predecessor_records(now=NOW)
        self.inputs = {}
        self.commands = {}
        self.fences = {}
        self.retry = None
        self.inserted = []
        self.transaction = nullcontext

    def execute(self, query, params=()):
        if isinstance(query, str) and query.startswith("SELECT record FROM aep.case_fences"):
            value = self.fences.get(params[-1])
            return Rows([] if value is None else [(value,)])
        query = query if isinstance(query, str) else query.as_string()
        self.queries.append((query, params))
        query = query.replace(chr(34), "")
        if query == "SELECT clock_timestamp()":
            return Rows([(self.now,)])
        if query.startswith("SELECT idle_expires_at"):
            return Rows([(self.expires,)])
        if query.startswith("UPDATE aep.session_activity"):
            return Rows()
        if query.startswith("SELECT current_setting"):
            return Rows([(None, None, None)])
        if query.startswith("SELECT principal_id,identity_provider_id"):
            self.after_session_lock()
            if self.missing or params != ("tenant-case", self.session_hash):
                return Rows()
            return Rows([("person-case", "provider-case", self.expires, self.revoked)])
        if query.startswith("SELECT s.principal_id,s.identity_provider_id"):
            return Rows(
                [
                    (
                        "person-case",
                        "provider-case",
                        1,
                        self.principal_revision,
                        "https://issuer.example.invalid",
                        "subject",
                        self.expires,
                        self.metadata,
                        self.revoked,
                        self.provider_state,
                        self.provider_revision,
                        "provider-case",
                        "https://issuer.example.invalid",
                        self.access,
                    )
                ]
            )
        if query.startswith("SELECT s.principal_id, s.identity_provider_id"):
            return Rows(
                [
                    (
                        "person-case",
                        "provider-case",
                        self.expires,
                        NOW,
                        "Person",
                        self.access,
                        "Tenant",
                        3,
                        "tenant-slug",
                    )
                ]
            )
        if query.startswith("SELECT a.role_id"):
            self.after_grants()
            return Rows(self.grants)
        if query.startswith("SELECT record FROM aep.access_projects"):
            return Rows([({"authorization_revision": 4, "status": self.project_status},)])
        if query.startswith("SELECT authorization_revision FROM aep.principals"):
            return Rows([(self.principal_revision,)])
        if query.startswith("SELECT record->>'status'"):
            return Rows([(self.project_status,)])
        if query.startswith("SELECT revision FROM aep.groups"):
            return Rows([(1,)])
        if query.startswith("SELECT c.record,i.record,i.input_kind"):
            command_id = params[2]
            return Rows([(self.commands[command_id], self.inputs[command_id], "case_create")])
        if "FROM aep.idempotency_requests" in query:
            if self.retry is None:
                return Rows()
            if query.startswith("SELECT response"):
                return Rows([(self.retry[2],)])
            return Rows([self.retry])
        for table, name in (
            ("case_registration_heads", "head"),
            ("case_registration_observations", "observation"),
            ("case_audience_projections", "audience"),
            ("case_source_bindings", "binding"),
            (
                "case_source_grants",
                "principal_grant" if params[-2:-1] == ("principal",) else "audience_grant",
            ),
        ):
            if "FROM aep." + table in query:
                value = self.records[name]
                if value is None:
                    return Rows()
                return Rows([(value, canonical_json(value), sha(value))])
        if query.startswith("INSERT"):
            self.inserted.append((query, params))
            if query.startswith("INSERT INTO aep.commands("):
                self.commands[params[2]] = copy.deepcopy(params[-1].obj)
            if query.startswith("INSERT INTO aep.case_fences("):
                self.fences[params[2]] = copy.deepcopy(params[-1].obj)
            if query.startswith("INSERT INTO aep.command_inputs("):
                assert canonical_json(params[-2].obj) == params[-1]
                self.inputs[params[2]] = copy.deepcopy(params[-2].obj)
            if query.startswith("INSERT INTO aep.idempotency_requests("):
                self.retry = (
                    params[5],
                    params[6],
                    copy.deepcopy(params[7].obj),
                    params[8],
                    params[9],
                )
                return Rows([(self.retry[2],)])
            return Rows()
        if query.startswith(
            (
                "SELECT set_config",
                "SELECT tenant_id",
                "SELECT pg_advisory_xact_lock",
                "SELECT identity_provider_id",
                "SELECT principal_id FROM aep.principals",
            )
        ):
            return Rows([("guarded",)])
        raise AssertionError(query)


@pytest.fixture
def context():
    token = seal(TOKEN_SECRET, "session", {"tenant_id": "tenant-case"})
    db = Database(token)
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    view = next(
        row["value"]
        for row in fixtures
        if row["definition"] == "SessionView" and row["expected_valid"]
    )
    domain = Domain(
        SimpleNamespace(connection=lambda: nullcontext(db)),
        ContractRegistry(),
        TOKEN_SECRET,
        view["contract_identity"],
        SimpleNamespace(recovery_generation="recovery-test"),
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [
                (b"cookie", (COOKIE + "=" + token).encode()),
                (b"idempotency-key", b"original-authority-retry-123"),
                (b"origin", b"https://app.example.invalid"),
                (b"x-csrf-token", domain.csrf(token).encode()),
                (b"x-aep-contract-identity", sha(domain.identity).encode()),
            ],
        }
    )
    return domain, db, request, token


def resolve(context, *, session_write=False):
    domain, db, _, token = context
    return domain.current_project_authority(
        db, "tenant-case", digest(token), "project-case", content=True, session_write=session_write
    )


def produce(context, *, source=False):
    domain, db, request, _ = context
    with domain.session_context(request, "project-case", content=True) as current:
        service = Cases(domain, db.records["parsed_settings"])
        result = service.admit(
            db,
            current.view,
            request,
            {
                "application_project_id": "project-case",
                "message": "Investigate",
                **({"source_binding_id": "case-source"} if source else {}),
            },
            "https://app.example.invalid",
            current_authority=current.authority,
        )
    command_id = result[1]["command_id"]
    return result, db.commands[command_id], db.inputs[command_id]


def test_public_view_exact_keys_and_private_context_are_independent(context):
    domain, db, request, token = context
    with domain.session_context(request, "project-case", content=True) as current:
        assert current.db is db
        authority = current.authority
        assert authority.current_session.authorization_revision == 2
        assert authority.tenant_authorization_revision == 3
        assert authority.project_authorization_revision == 4
        assert current.view["authorization_revision"] == 3
        assert current.view["project_permissions"]["authorization_revision"] == 4
        assert set(current.view) == {
            "principal_display_name",
            "tenant_display_name",
            "tenant_slug",
            "csrf_token",
            "expires_at",
            "principal_id",
            "tenant_id",
            "principal_type",
            "authentication_method",
            "authorization_revision",
            "identity_validated_at",
            "reauthentication_due_at",
            "access_state",
            "identity_provider_id",
            "governance_permissions",
            "project_permissions",
            "contract_identity",
        }
        for private in (token, digest(token), "private-proof-not-retained", "subject"):
            assert private not in canonical_json(current.view).decode()
        current.view["project_permissions"]["permissions"].clear()
        assert "chat.use" in authority.project_permissions
        with pytest.raises(FrozenInstanceError):
            authority.access_state = "active"
        assert isinstance(authority.project_permissions, frozenset)
    with domain.session(request, "project-case", content=True) as public:
        assert type(public) is tuple and len(public) == 3
        assert type(public[2]) is set and public[2] == {"project-case"}
        assert public[1] == domain.session_view(authority, token)


def test_resolver_holds_tenant_then_session_provider_principal_locks(context):
    _, db, _, _ = context
    resolve(context, session_write=True)
    locks = [query for query, _ in db.queries if " FOR " in query]
    assert "aep.tenants" in locks[0] and locks[0].endswith("FOR SHARE")
    assert "aep.sessions" in locks[1] and locks[1].endswith("FOR UPDATE")
    assert "aep.identity_providers" in locks[2]
    assert "aep.principals" in locks[3]


def test_current_memberships_and_principal_revision_are_live(context):
    domain, db, _, token = context
    first = resolve(context)
    db.principal_revision = 9
    db.grants = [("project-administrator", "project-case")]
    current = resolve(context)
    assert current.current_session.authorization_revision == 9
    assert "chat.use" in first.project_permissions
    assert "chat.use" not in current.project_permissions
    assert db.metadata["authorization_revision"] == 1
    assert domain.current_session(db, "tenant-case", digest(token)).authorization_revision == 9


@pytest.mark.parametrize(
    "change,outcome",
    [
        ({"revoked": True}, "denied"),
        ({"expires": NOW}, "expired"),
        ({"missing": True}, "unavailable"),
        ({"provider_state": "revoked"}, "denied"),
        ({"provider_state": None}, "unavailable"),
        ({"provider_revision": 2}, "denied"),
        ({"access": "suspended"}, "denied"),
        ({"metadata": {}}, "unavailable"),
    ],
)
def test_session_owner_classifies_and_http_translation_stays_401(context, change, outcome):
    domain, db, _, token = context
    for key, value in change.items():
        setattr(db, key, value)
    with pytest.raises(CurrentAuthorityError) as internal:
        resolve(context)
    assert internal.value.outcome == outcome
    with pytest.raises(HTTPException) as public:
        domain.current_session(db, "tenant-case", digest(token))
    assert public.value.status_code == 401
    assert digest(token) not in str(internal.value)


@pytest.mark.parametrize("boundary", ["after_session_lock", "after_grants"])
def test_database_clock_expiry_after_each_wait_is_classified(context, boundary):
    _, db, _, _ = context
    setattr(db, boundary, lambda: setattr(db, "now", db.expires))
    with pytest.raises(CurrentAuthorityError) as denied:
        resolve(context)
    assert denied.value.outcome == "expired"


def test_context_exit_rechecks_database_time(context):
    domain, db, request, _ = context
    with pytest.raises(HTTPException) as denied, domain.session_context(request, "project-case"):
        db.now = db.expires
    assert denied.value.status_code == 401


@pytest.mark.parametrize("outcome", [409, 410])
@pytest.mark.parametrize("expired", [False, True])
def test_receipt_error_needs_active_session_at_publication(context, outcome, expired):
    domain, db, request, _ = context
    body = {"command": "example"}
    digest_value = sha({"operation": "example", "target": "/test", "body": body})
    db.retry = (
        "changed" if outcome == 409 else digest_value,
        201,
        {},
        "/original",
        datetime.now(UTC) - timedelta(hours=1),
    )
    with pytest.raises(HTTPException) as denied, domain.session(request, "project-case") as current:
        if expired:
            db.now = db.expires
        domain.lookup_admission(db, current[1], "original-key", "example", "/test", body)
    assert denied.value.status_code == (401 if expired else outcome)
    assert (denied.value.headers or {}) == (
        {"Location": "/original"} if not expired and outcome == 410 else {}
    )


def test_session_does_not_query_again_after_database_failure(context):
    domain, db, request, _ = context
    with (
        pytest.raises(OperationalError, match="transaction aborted"),
        domain.session_context(request, "project-case"),
    ):
        db.now = db.expires
        raise OperationalError("transaction aborted")


def test_reference_closed_round_trip_and_no_mutable_or_token_state(context):
    current = resolve(context).current_session
    value = InitiatingAuthority.from_current_session(current)
    encoded = value.to_mapping()
    assert set(encoded) == REFERENCE_KEYS
    assert InitiatingAuthority.from_mapping(encoded) == value
    assert current.session_id not in repr(value)
    assert current.session_id not in repr(resolve(context))
    encoded["principal_id"] = "changed"
    assert value.principal_id == current.principal_id
    with pytest.raises(FrozenInstanceError):
        value.principal_id = "changed"
    with pytest.raises(CaseIntakeError):
        InitiatingAuthority.from_current_session({"principal_id": "caller"})


@pytest.mark.parametrize(
    "key,value",
    [
        ("session_hash", "cookie"),
        ("session_hash", "A" * 64),
        ("principal_id", ""),
        ("identity_provider_id", "x" * 513),
        ("provider_revision", True),
        ("provider_revision", 0),
        ("provider_revision", 2**53),
        ("recovery_generation", "bad\x00value"),
        ("original_session_expires_at", "2026-12-04T12:00:00-08:00"),
        ("original_session_expires_at", "2026-13-04T20:00:00Z"),
        ("original_session_expires_at", "2026-12-04"),
        ("cookie", "forbidden"),
        ("csrf_token", "forbidden"),
        ("issuer", "forbidden"),
        ("sensitive_authentication_proof", "forbidden"),
    ],
)
def test_reference_rejects_wrong_types_bounds_utc_and_extra_fields(context, key, value):
    reference = InitiatingAuthority.from_current_session(
        resolve(context).current_session
    ).to_mapping()
    reference[key] = value
    with pytest.raises(CaseIntakeError):
        InitiatingAuthority.from_mapping(reference)


@pytest.mark.parametrize("key", sorted(REFERENCE_KEYS))
def test_reference_requires_all_six_fields(context, key):
    reference = InitiatingAuthority.from_current_session(
        resolve(context).current_session
    ).to_mapping()
    del reference[key]
    with pytest.raises(CaseIntakeError):
        InitiatingAuthority.from_mapping(reference)


def test_production_reference_is_private_digest_bound_and_replay_never_replaces_it(context):
    domain, db, request, token = context
    first, command, payload = produce(context)
    original = copy.deepcopy(payload)
    assert payload["initiating_authority"]["session_hash"] == digest(token)
    assert command["payload_digest"] == sha(payload)
    without = {key: value for key, value in payload.items() if key != "initiating_authority"}
    assert command["payload_digest"] != sha(without)
    assert payload["request_digest"] == sha(
        {"operation": "create_case", "target": "/v1/cases/project-case", "body": payload["request"]}
    )
    for private in (token, digest(token), "private-proof-not-retained", "subject"):
        assert private not in canonical_json(first[1]).decode()
        if private != digest(token):
            assert private not in canonical_json(payload).decode()
    # A later real HTTP adapter decode selects a different session fixture. The
    # actual shared idempotency owner must reuse the immutable original input.
    later = seal(TOKEN_SECRET, "session", {"tenant_id": "tenant-case", "later": True})
    db.session_hash = digest(later)
    headers = [
        (key, value)
        for key, value in request.scope["headers"]
        if key not in {b"cookie", b"x-csrf-token"}
    ]
    headers += [
        (b"cookie", (COOKIE + "=" + later).encode()),
        (b"x-csrf-token", domain.csrf(later).encode()),
    ]
    second, _, repeated = produce(
        (domain, db, Request({"type": "http", "method": "POST", "headers": headers}), later)
    )
    assert second == first and repeated == original
    assert len(db.inputs) == 1
    with pytest.raises(CurrentAuthorityError) as pending:
        resolve_initiating_authority(db, domain, command, original)
    assert pending.value.outcome == "unavailable"


def test_reference_counts_toward_command_byte_bound_before_any_insert(context):
    domain, db, _, _ = context
    _, _, payload = produce(context)
    without = {key: value for key, value in payload.items() if key != "initiating_authority"}
    allowed = len(canonical_json(without)) + 100
    assert allowed < len(canonical_json(payload))
    settings = db.records["parsed_settings"]
    registration = replace(
        settings.registrations[0],
        max_pending_command_bytes=(allowed + settings.registrations[0].reserved_control_bytes),
    )
    observed = db.records["observation"]
    observed["registration"]["max_pending_command_bytes"] = registration.max_pending_command_bytes
    observed["registration_digest"] = registration.digest
    db.records["head"]["observation_digest"] = sha(observed)
    db.records["parsed_settings"] = replace(settings, registrations=(registration,))
    db.inputs.clear()
    db.commands.clear()
    db.inserted.clear()
    db.retry = None
    with pytest.raises(HTTPException) as limit:
        produce(context)
    assert limit.value.status_code == 429
    assert db.inserted == []


@pytest.mark.parametrize(
    "change,outcome",
    [
        ({"revoked": True}, "denied"),
        ({"expires": NOW}, "expired"),
        ({"missing": True}, "unavailable"),
        ({"provider_revision": 2}, "denied"),
        ({"grants": [("project-administrator", "project-case")]}, "denied"),
        ({"project_status": "suspended"}, "denied"),
    ],
)
def test_original_binding_rechecks_current_authority_without_extra_permission(
    context, change, outcome
):
    domain, db, _, _ = context
    _, command, payload = produce(context)
    for key, value in change.items():
        setattr(db, key, value)
    with pytest.raises(CurrentAuthorityError) as decision:
        resolve_initiating_authority(db, domain, command, payload)
    assert decision.value.outcome == outcome


def test_original_binding_recovery_expiry_ceiling_missing_reference_and_unavailability(context):
    domain, db, _, _ = context
    _, command, payload = produce(context)
    assert (
        "chat.use" in resolve_initiating_authority(db, domain, command, payload).project_permissions
    )
    domain.recovery = SimpleNamespace(recovery_generation="new-recovery")
    with pytest.raises(CurrentAuthorityError) as decision:
        resolve_initiating_authority(db, domain, command, payload)
    assert decision.value.outcome == "denied"
    domain.recovery = SimpleNamespace(recovery_generation="recovery-test")
    db.now = db.expires
    db.expires += timedelta(hours=1)
    with pytest.raises(CurrentAuthorityError) as decision:
        resolve_initiating_authority(db, domain, command, payload)
    assert decision.value.outcome == "expired"
    db.now = NOW
    del payload["initiating_authority"]
    command["payload_digest"] = sha(payload)
    with pytest.raises(CurrentAuthorityError) as decision:
        resolve_initiating_authority(db, domain, command, payload)
    assert decision.value.outcome == "unavailable"

    def unavailable(*_):
        raise OperationalError("private database details")

    db.execute = unavailable
    with pytest.raises(CurrentAuthorityError) as decision:
        resolve_initiating_authority(db, domain, command, payload)
    assert decision.value.outcome == "unavailable"
    assert "private database" not in str(decision.value)


def test_original_binding_needs_chat_use_without_task_start_or_case_read(context):
    domain, db, _, _ = context
    _, command, payload = produce(context)
    domain.roles["chat-only"] = {"scope": "project", "permissions": ["chat.use"]}
    db.grants = [("chat-only", "project-case")]
    authority = resolve_initiating_authority(db, domain, command, payload)
    assert authority.project_permissions == frozenset({"chat.use"})


def test_history_still_accepts_reference_free_input_under_current_rights(context):
    domain, db, request, _ = context
    _, command, payload = produce(context)
    del payload["initiating_authority"]
    command["payload_digest"] = sha(payload)
    db.inputs[command["command_id"]] = payload
    db.commands[command["command_id"]] = command
    with domain.session(request, "project-case", content=True) as (_, session, _):
        service = Cases(domain, db.records["parsed_settings"])
        assert service.authorize_receipt(db, session, command["command_id"]) == (command, payload)
    with pytest.raises(CurrentAuthorityError) as pending:
        resolve_initiating_authority(db, domain, command, payload)
    assert pending.value.outcome == "unavailable"


def test_original_binding_rejects_malformed_and_cross_tenant_references(context):
    domain, db, _, _ = context
    _, command, payload = produce(context)
    cross_tenant = {**command, "tenant_id": "foreign"}
    with pytest.raises(CurrentAuthorityError) as denied:
        resolve_initiating_authority(db, domain, cross_tenant, payload)
    assert denied.value.outcome == "unavailable"
    payload["initiating_authority"]["principal_id"] = "different-principal"
    command["payload_digest"] = sha(payload)
    with pytest.raises(CurrentAuthorityError) as invalid:
        resolve_initiating_authority(db, domain, command, payload)
    assert invalid.value.outcome == "unavailable"


def test_original_binding_expires_at_original_ceiling_after_project_wait(context):
    domain, db, _, _ = context
    _, command, payload = produce(context)
    ceiling = db.expires
    db.expires += timedelta(hours=1)
    db.after_grants = lambda: setattr(db, "now", ceiling)
    with pytest.raises(CurrentAuthorityError) as expired:
        resolve_initiating_authority(db, domain, command, payload)
    assert expired.value.outcome == "expired"


def pending(context, command, payload):
    domain, db, _, _ = context
    return resolve_pending_case_authority(
        db, domain, db.records["parsed_settings"], command, payload
    )


def pending_outcome(context, command, payload, expected):
    db = context[1]
    before = list(db.inserted)
    query_count = len(db.queries)
    with pytest.raises(CurrentAuthorityError) as error:
        pending(context, command, payload)
    assert error.value.outcome == expected
    assert str(error.value) == "Current authority unavailable"
    assert db.inserted == before
    assert all(query.startswith("SELECT") for query, _ in db.queries[query_count:])


@pytest.mark.parametrize("source", [False, True])
def test_pending_composes_real_resolver_and_current_pins_without_effects(context, source):
    domain, db, _, _ = context
    _, command, payload = produce(context, source=source)
    before = list(db.inserted)
    query_count = len(db.queries)
    domain.roles["chat-only"] = {"scope": "project", "permissions": ["chat.use"]}
    db.grants = [("chat-only", "project-case")]
    observed = pending(context, command, payload)
    assert observed.current_project_authority.project_permissions == frozenset({"chat.use"})
    assert asdict(observed.current_registration.registration) == payload["registration"]
    assert observed.source_context.record == payload["source_context"]
    assert db.inserted == before
    assert all(query.startswith("SELECT") for query, _ in db.queries[query_count:])
    with pytest.raises(FrozenInstanceError):
        observed.source_context = None
    detached = observed.source_context.record
    detached["audience"]["members"].clear()
    assert observed.source_context.record["audience"]["members"]


@pytest.mark.parametrize("record", ["binding", "principal_grant", "audience_grant"])
def test_pending_explicit_validated_revocation_is_denial_and_http_stays_hidden(context, record):
    domain, db, request, _ = context
    _, command, payload = produce(context, source=True)
    db.records[record]["revoked_at"] = NOW.isoformat()
    pending_outcome(context, command, payload, "denied")
    # The ordinary historical adapter still translates ValueError to 404.
    with (
        domain.session_context(request, "project-case", content=True) as current,
        pytest.raises(HTTPException) as error,
    ):
        Cases(domain, None).receipt(db, current.view, command["command_id"])
    assert error.value.status_code == 404


@pytest.mark.parametrize("record", ["binding", "principal_grant", "audience_grant"])
@pytest.mark.parametrize("revoked", [True, "invalid", "2026-12-05T20:00:00Z"])
def test_pending_malformed_or_future_revocation_is_not_known_denial(context, record, revoked):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records[record]["revoked_at"] = revoked
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("record", ["principal_grant", "audience_grant"])
@pytest.mark.parametrize("stale", ["expired", "over_age"])
def test_pending_stale_revocation_is_unavailable(context, record, stale):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    value = db.records[record]
    value["revoked_at"] = NOW.isoformat()
    if stale == "expired":
        value["checked_at"] = (NOW - timedelta(seconds=1)).isoformat()
        value["expires_at"] = NOW.isoformat()
    else:
        value["checked_at"] = (NOW - timedelta(seconds=301)).isoformat()
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("record", ["principal_grant", "audience_grant"])
def test_pending_revoked_grant_expiry_during_its_read_is_unavailable(context, monkeypatch, record):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    expires = NOW + timedelta(seconds=1)
    db.records[record].update(revoked_at=NOW.isoformat(), expires_at=expires.isoformat())
    execute = db.execute

    def wait(query, params=()):
        result = execute(query, params)
        if "FROM aep.case_source_grants" in str(query) and params[-2] == record.removesuffix(
            "_grant"
        ):
            db.now = expires
        return result

    monkeypatch.setattr(db, "execute", wait)
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize(
    "record,key,value",
    [
        ("head", "observation_id", None),
        ("head", "observation_digest", "0" * 64),
        ("head", "recovery_generation", "old-generation"),
        ("audience", "group_revision", 2),
        ("audience", "tenant_authorization_revision", 2),
        ("audience", "members", []),
        ("binding", "authorization_epoch", 2),
        ("binding", "recovery_generation", "old-generation"),
        ("principal_grant", "tenant_authorization_revision", 2),
        ("audience_grant", "recovery_generation", "old-generation"),
        ("principal_grant", "expires_at", NOW.isoformat()),
        ("audience_grant", "checked_at", (NOW - timedelta(seconds=301)).isoformat()),
        ("principal_grant", "checked_at", (NOW + timedelta(seconds=1)).isoformat()),
    ],
)
def test_pending_stale_missing_or_ambiguous_evidence_is_unavailable(context, record, key, value):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records[record][key] = value
    if record == "head" and value is None:
        db.records[record]["observation_digest"] = None
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize(
    "record", ["head", "observation", "audience", "binding", "principal_grant", "audience_grant"]
)
def test_pending_missing_owned_record_is_unavailable(context, record):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records[record] = None
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("record", ["binding", "principal_grant", "audience_grant"])
def test_pending_foreign_revocation_never_becomes_current_denial(context, record):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records[record].update(tenant_id="foreign", revoked_at=NOW.isoformat())
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("revoked", [None, NOW.isoformat()])
def test_pending_original_source_cannot_be_retargeted_even_to_revoked_record(context, revoked):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records["binding"]["source_reference"]["object_id"] = "another-object"
    db.records["binding"]["revoked_at"] = revoked
    pending_outcome(context, command, payload, "unavailable")


def test_pending_malformed_original_profile_is_not_terminal_even_with_current_revocation(context):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    payload["source_context"]["source_profile"] = None
    command["payload_digest"] = sha(payload)
    db.records["binding"]["revoked_at"] = NOW.isoformat()
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("source", [False, True])
def test_pending_registration_and_audience_are_original_not_latest_defaults(context, source):
    _, db, _, _ = context
    _, command, payload = produce(context, source=source)
    payload["registration"]["worker_build_id"] = "other-build"
    command["payload_digest"] = sha(payload)
    pending_outcome(context, command, payload, "unavailable")
    payload["registration"] = copy.deepcopy(db.records["observation"]["registration"])
    payload["source_context"]["audience"]["output_audience_id"] = "another-audience"
    command["payload_digest"] = sha(payload)
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize(
    "failure",
    [
        HTTPException(401),
        HTTPException(404),
        HTTPException(503),
        ValueError("private value"),
        OperationalError("private value"),
    ],
)
def test_pending_generic_errors_never_imply_denial(context, monkeypatch, failure):
    _, command, payload = produce(context)

    def unavailable(_self):
        raise failure

    monkeypatch.setattr(CaseAuthority, "current", unavailable)
    pending_outcome(context, command, payload, "unavailable")


@pytest.mark.parametrize("target", ["command", "original_session"])
def test_pending_original_deadlines_expire_after_waits(context, monkeypatch, target):
    _, db, _, _ = context
    _, command, payload = produce(context)
    deadline = NOW + timedelta(seconds=1)
    if target == "command":
        command["deadline"] = payload["expires_at"] = deadline.isoformat()
    else:
        payload["initiating_authority"]["original_session_expires_at"] = deadline.isoformat()
    command["payload_digest"] = sha(payload)
    original = CaseAuthority.current_source

    def wait(self, *args):
        result = original(self, *args)
        db.now = deadline
        return result

    monkeypatch.setattr(CaseAuthority, "current_source", wait)
    pending_outcome(context, command, payload, "expired")


def test_pending_source_freshness_expiring_during_read_is_unavailable_not_expired(
    context, monkeypatch
):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    db.records["principal_grant"]["expires_at"] = (NOW + timedelta(seconds=1)).isoformat()
    original = CaseAuthority.current_source

    def wait(self, *args):
        result = original(self, *args)
        db.now += timedelta(seconds=1)
        return result

    monkeypatch.setattr(CaseAuthority, "current_source", wait)
    pending_outcome(context, command, payload, "unavailable")


def test_pending_generic_http_error_only_expires_with_actual_original_clock_bound(
    context, monkeypatch
):
    _, db, _, _ = context
    _, command, payload = produce(context)

    def wait(_self):
        db.now = datetime.fromisoformat(command["deadline"])
        raise HTTPException(401)

    monkeypatch.setattr(CaseAuthority, "current", wait)
    pending_outcome(context, command, payload, "expired")


def test_pending_checks_input_identity_before_trusting_an_expired_timestamp(context):
    _, db, _, _ = context
    _, command, payload = produce(context)
    payload["expires_at"] = NOW.isoformat()  # Digest intentionally unchanged.
    db.queries.clear()
    pending_outcome(context, command, payload, "unavailable")
    assert db.queries == []


def test_pending_fresh_projection_can_renew_observation_but_not_command_deadline(context):
    _, db, _, _ = context
    _, command, payload = produce(context, source=True)
    for name in ("principal_grant", "audience_grant"):
        db.records[name]["revision"] += 1
        db.records[name]["expires_at"] = (NOW + timedelta(minutes=10)).isoformat()
    assert (
        pending(context, command, payload).source_context.record["principal_grant"]["revision"] == 2
    )
    db.now = datetime.fromisoformat(command["deadline"])
    pending_outcome(context, command, payload, "expired")
