"""Closed conversation continuations and immutable original joins."""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from tests.unit import test_case_intake as source
from tests.unit import test_case_message_authority as pending

from ai_support.cases.authority import sha
from ai_support.cases.conversation import decode_original, visible_original
from ai_support.cases.conversation_cursor import (
    PURPOSE,
    conversation_scope,
    issue_conversation_cursor,
    parse_conversation_cursor,
)
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.security import seal


def request(query=""):
    return Request({"type": "http", "query_string": query.encode()})


def test_cursor_keeps_snapshot_and_scanned_position():
    key = b"x" * 32
    token = issue_conversation_cursor(key, "a" * 64, (9, 7), 3)
    assert len(token) <= 512
    assert parse_conversation_cursor(request("cursor=" + token), key, "a" * 64) == (50, (9, 7, 3))
    with pytest.raises(HTTPException) as error:
        parse_conversation_cursor(request("cursor=" + token), key, "b" * 64)
    assert error.value.status_code == 400


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "limit=-1",
        "limit=1.0",
        "limit=1&limit=2",
        "other=1",
        "cursor=",
        "cursor=broken",
        "cursor=" + "a" * 513,
    ],
)
def test_closed_page_parameters(query):
    with pytest.raises(HTTPException) as error:
        parse_conversation_cursor(request(query), b"x" * 32, "a" * 64)
    assert error.value.status_code == 400


# The unchanged pending-message fixture drives the real intake producer. These
# rows remain SQL-boundary fixtures, not applied-command authorization.
pending_context = pending.pending_context
setup = source.setup


@pytest.fixture
def original(pending_context):
    context, command, payload = pending_context()
    domain, db, _, _ = context
    initial = next(c for c in db.commands.values() if c["sequence"] == 1)
    scope = {key: command[key] for key in ("tenant_id", "application_project_id")}
    identity = {
        key: command[key] for key in ("case_id", "generation", "command_id", "workflow_binding_id")
    }
    record = {
        "message_id": "fixture-message",
        "case_id": command["case_id"],
        "principal_id": command["principal_id"],
        "message": payload["request"]["message"],
        "created_at": payload["received_at"],
    }
    digest = sha(record)
    m = {
        **scope,
        **identity,
        "message_id": record["message_id"],
        "conversation_sequence": 2,
        "revision_id": digest,
        "transition_sequence": 2,
    }
    c = {
        **scope,
        "command_id": command["command_id"],
        "workflow_binding_id": command["workflow_binding_id"],
        "sequence": 2,
    }
    receipt = {
        key: command[key]
        for key in (
            "schema_version",
            "command_id",
            "case_id",
            "generation",
            "sequence",
            "workflow_binding_id",
            "run_id",
        )
    }
    receipt.update(status="applied", projection_version=2)
    t = {
        **scope,
        **identity,
        "transition_sequence": 2,
        "command_sequence": 2,
        "projection_version": 2,
        "event_sequence": 2,
        "decision_digest": sha(
            {
                "schema_version": 1,
                "operation": "commit_case_message",
                **scope,
                **identity,
                "input_digest": command["payload_digest"],
                "expected_objective_revision": 1,
                "transition_sequence": 2,
            }
        ),
    }
    row = [
        m,
        record,
        canonical_json(record),
        digest,
        c,
        command,
        "case_message",
        payload,
        canonical_json(payload),
        receipt,
        t,
        copy.deepcopy(receipt),
        canonical_json(receipt),
        sha(receipt),
        copy.deepcopy(db.tables["workflow_bindings"][command["workflow_binding_id"]]),
    ]
    session = {
        **scope,
        "project_permissions": {"application_project_id": scope["application_project_id"]},
    }
    return row, domain.registry, session, command["case_id"], initial, (2, 2)


def test_exact_message_original_is_detached_and_never_resolves_contributor_session(original):
    result, payload = decode_original(*original)
    assert result["sequence"] == 2 and result["content_status"] == "available"
    assert result["content"] == payload["request"]["message"]
    result["content"] = "changed projection"
    assert original[0][1]["message"] != result["content"]


@pytest.mark.parametrize(
    "index,key,value",
    [
        (0, "case_id", "another-case"),
        (0, "tenant_id", "another-tenant"),
        (0, "application_project_id", "another-project"),
        (0, "generation", 2),
        (0, "revision_id", "a" * 64),
        (0, "message_id", "different"),
        (0, "command_id", "different"),
        (0, "workflow_binding_id", "different"),
        (0, "transition_sequence", 3),
        (0, "conversation_sequence", 3),
        (1, "message", "altered"),
        (1, "principal_id", "other"),
        (1, "created_at", "2000-01-01T00:00:00Z"),
        (4, "command_id", "other"),
        (4, "sequence", 3),
        (5, "payload_digest", "f" * 64),
        (5, "principal_id", "other"),
        (5, "audience_id", "other"),
        (5, "generation", 1.0),
        (7, "source_operation", "create_case"),
        (9, "status", "received"),
        (9, "projection_version", 3),
        (10, "command_sequence", 3),
        (10, "event_sequence", 3),
        (10, "decision_digest", "f" * 64),
        (10, "case_id", "another"),
        (14, "case_id", "another"),
        (14, "registration_observation_digest", "f" * 64),
    ],
)
def test_original_joins_refuse_independent_substitution(original, index, key, value):
    row = original[0]
    row[index][key] = value
    with pytest.raises((ValueError, KeyError, TypeError)):
        decode_original(*original)


@pytest.mark.parametrize(
    "index,value",
    [
        (2, b"{}"),
        (3, "a" * 64),
        (8, b"{}"),
        (12, b"{}"),
        (13, "a" * 64),
        (6, "case_create"),
        (9, None),
        (14, None),
    ],
)
def test_missing_associations_and_original_digest_corruption(original, index, value):
    original[0][index] = value
    with pytest.raises((ValueError, KeyError, TypeError)):
        decode_original(*original)


@pytest.mark.parametrize(
    "field,value",
    [("v", True), ("v", 2**53), ("h", 10), ("a", 0), ("a", 7), ("a", -1), ("s", "foreign")],
)
def test_authenticated_but_invalid_continuation_refuses(field, value):
    decoded = {"s": "a" * 64, "v": 9, "h": 7, "a": 3}
    decoded[field] = value
    token = seal(b"x" * 32, PURPOSE, decoded).rstrip("=")
    with pytest.raises(HTTPException) as error:
        parse_conversation_cursor(request("cursor=" + token), b"x" * 32, "a" * 64)
    assert error.value.status_code == 400


@pytest.mark.parametrize(
    "key", ["tenant_id", "principal_id", "authorization_revision", "expires_at"]
)
def test_cursor_scope_binds_reader_and_current_authorization(key):
    session = {
        "tenant_id": "tenant",
        "principal_id": "person",
        "authorization_revision": 1,
        "expires_at": "later",
        "project_permissions": {"application_project_id": "project", "permissions": ["case.read"]},
    }
    first = conversation_scope(session, "case", "recovery")
    changed = copy.deepcopy(session)
    changed[key] = "changed"
    assert first != conversation_scope(changed, "case", "recovery")
    assert first != conversation_scope(session, "other-case", "recovery")
    assert first != conversation_scope(session, "case", "other-recovery")
    changed = copy.deepcopy(session)
    changed["project_permissions"]["application_project_id"] = "other-project"
    assert first != conversation_scope(changed, "case", "recovery")


def test_actual_source_expiry_and_revocation_omit_existence(setup):
    rows, db, session, domain, authority = setup
    current = authority.current()
    policy, context = authority.current_source(current, "case-source")
    payload = {
        "actor_principal_id": session["principal_id"],
        "registration": rows["observation"]["registration"],
        "policy": policy,
        "source_context": context.record,
    }
    assert visible_original(authority, payload)
    rows["principal_grant"]["revoked_at"] = source.NOW.isoformat()
    assert not visible_original(authority, payload)
    rows["principal_grant"]["revoked_at"] = None
    rows["principal_grant"]["expires_at"] = source.NOW.isoformat()
    assert not visible_original(authority, payload)


@pytest.mark.parametrize("status", [401, 503])
def test_unavailable_authority_and_expired_reader_refuse(status):
    def unavailable(_):
        raise HTTPException(status)

    with pytest.raises(HTTPException) as error:
        visible_original(SimpleNamespace(historical_source=unavailable), {})
    assert error.value.status_code == status


def service_fixture(monkeypatch, *, count=2, content="human original"):
    from ai_support.cases import service

    session = {
        "tenant_id": "tenant",
        "principal_id": "reader",
        "authorization_revision": 1,
        "expires_at": "later",
        "access_state": "active",
        "project_permissions": {"application_project_id": "project", "permissions": ["case.read"]},
    }
    domain = SimpleNamespace(
        secret=b"x" * 32,
        registry=ContractRegistry(),
        recovery=SimpleNamespace(recovery_generation="recovery"),
    )
    cases = service.Cases(domain, None)
    command = {"command_id": "initial"}
    monkeypatch.setattr(cases, "access", lambda *_: ({}, command, {}))
    authority = SimpleNamespace(
        principal="reader", historical_source=lambda _: SimpleNamespace(record={}, expires_at=None)
    )
    authority.now = lambda: source.NOW
    monkeypatch.setattr(cases, "authority", lambda *_: authority)
    originals = [
        (
            {
                "message_id": "message-" + str(i),
                "revision_id": "a" * 64,
                "case_id": "case",
                "generation": 1,
                "sequence": i,
                "created_at": "2000-01-01T00:00:00Z",
                "author_kind": "human",
                "content_status": "available",
                "content": content,
                "resource_ids": [],
                "run_id": None,
            },
            {"actor_principal_id": "reader"},
        )
        for i in range(1, count + 1)
    ]
    monkeypatch.setattr(
        service,
        "read_conversation_page",
        lambda *_args, **_kwargs: ((count, count), originals, count, False),
    )
    return cases, session, authority


def test_expiry_during_final_recheck_omits_content_without_placeholder(monkeypatch):
    cases, session, authority = service_fixture(monkeypatch)
    calls = 0

    def current(_):
        nonlocal calls
        calls += 1
        if calls > 2:
            raise ValueError("source expired")
        return SimpleNamespace(record={}, expires_at=None)

    authority.historical_source = current
    result = cases.messages(None, session, request(), "case")
    assert result == {"items": [], "next_cursor": None, "projection_version": 2}
    assert calls == 4


def test_encoded_response_bound_retains_last_scanned_sequence(monkeypatch):
    from ai_support.cases.conversation import RESPONSE_BYTES

    cases, session, _ = service_fixture(monkeypatch, count=100, content="\U0001f642" * 16000)
    result = cases.messages(None, session, request("limit=100"), "case")
    assert 1 <= len(result["items"]) < 100
    assert len(canonical_json(result)) <= RESPONSE_BYTES
    scope = conversation_scope(session, "case", "recovery")
    _, retained = parse_conversation_cursor(
        request("cursor=" + result["next_cursor"]), cases.domain.secret, scope
    )
    assert retained == (100, 100, result["items"][-1]["sequence"])


def test_authority_unavailability_at_final_recheck_refuses_whole_response(monkeypatch):
    cases, session, authority = service_fixture(monkeypatch, count=1)
    calls = 0

    def current(_):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise HTTPException(503)
        return SimpleNamespace(record={}, expires_at=None)

    authority.historical_source = current
    with pytest.raises(HTTPException) as error:
        cases.messages(None, session, request(), "case")
    assert error.value.status_code == 503


def test_input_byte_preflight_refuses_before_materializing_originals(monkeypatch):
    from ai_support.cases import conversation

    calls = []

    class DB:
        def execute(self, sql, params):
            calls.append(sql)
            if "SELECT h.generation" in sql:
                self.rows = [(1, "binding", "initial", 1, "applied", 1)]
            elif "octet_length" in sql:
                self.rows = [(1, conversation.LIMIT + 1, *([1] * 8))]
            else:
                pytest.fail("Must refuse before reading original values")
            return self

        def fetchall(self):
            return self.rows

    monkeypatch.setattr(
        conversation,
        "read_initial_create_original",
        lambda *_a, **_k: SimpleNamespace(command_id="initial", input_digest="a" * 64),
    )
    with pytest.raises(ValueError):
        conversation.read_conversation_page(
            DB(),
            ContractRegistry(),
            {"tenant_id": "tenant", "project_permissions": {"application_project_id": "project"}},
            case_id="case",
            initial_command={
                "command_id": "initial",
                "workflow_binding_id": "binding",
                "payload_digest": "a" * 64,
            },
            cursor=None,
            limit=50,
        )
    assert "LIMIT %s" in calls[-1] and all(q.lstrip().startswith("SELECT") for q in calls)


@pytest.mark.parametrize("purpose,key", [("list-page-v1", b"x" * 32), (PURPOSE, b"y" * 32)])
def test_other_purpose_or_key_never_substitutes_for_snapshot(purpose, key):
    token = seal(key, purpose, {"s": "a" * 64, "v": 9, "h": 7, "a": 3}).rstrip("=")
    with pytest.raises(HTTPException):
        parse_conversation_cursor(request("cursor=" + token), b"x" * 32, "a" * 64)


@pytest.mark.parametrize("count,size,expected", [(201, 1, 200), (2, 1000000, 1)])
def test_scan_and_total_original_bytes_bound_before_values(monkeypatch, count, size, expected):
    from ai_support.cases import conversation

    values = []

    class DB:
        def execute(self, query, params):
            if "SELECT h.generation" in query:
                self.rows = [(1, "binding", "initial", count, "applied", count)]
            elif "octet_length" in query:
                assert params[-1] == conversation.SCAN_LIMIT + 1
                self.rows = [(i, *([size] * 9)) for i in range(1, count + 1)]
            else:
                values.append(params[-1])
                self.rows = [(params[-1],)]
            return self

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return self.rows[0]

    monkeypatch.setattr(
        conversation,
        "read_initial_create_original",
        lambda *_a, **_k: SimpleNamespace(command_id="initial", input_digest="a" * 64),
    )
    monkeypatch.setattr(
        conversation, "decode_original", lambda row, *_args: ({"sequence": row[0]}, {})
    )
    snapshot, originals, after, more = conversation.read_conversation_page(
        DB(),
        ContractRegistry(),
        {"tenant_id": "tenant", "project_permissions": {"application_project_id": "project"}},
        case_id="case",
        initial_command={
            "command_id": "initial",
            "workflow_binding_id": "binding",
            "payload_digest": "a" * 64,
        },
        cursor=None,
        limit=50,
    )
    assert snapshot == (count, count) and len(originals) == after == expected and more
    assert values == list(range(1, expected + 1))


def test_earlier_source_lease_expiring_during_later_checks_is_not_returned(monkeypatch):
    from datetime import timedelta

    cases, session, authority = service_fixture(monkeypatch)
    authority.historical_source = lambda _: SimpleNamespace(
        record={}, expires_at=source.NOW + timedelta(seconds=1)
    )
    authority.now = lambda: source.NOW + timedelta(seconds=2)
    result = cases.messages(None, session, request(), "case")
    assert result["items"] == []
