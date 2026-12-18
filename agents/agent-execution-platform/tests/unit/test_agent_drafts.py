"""Exact draft command admission with the real receipt owner and isolated storage.

The route/receipt tests do not claim PostgreSQL persistence or activation.
"""

import asyncio
import copy
import json
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support.agents import service
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import Domain

MAX_REVISION = 2**53 - 1
ROOT = Path(__file__).resolve().parents[2]


def settings():
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/platform.json").read_text())
    return copy.deepcopy(
        next(row["value"] for row in fixtures["schemas"] if row["name"] == "general-agent-settings")
    )


class ReceiptStore:
    def __init__(self):
        self.rows = {}
        self.queries = []

    def execute(self, query, values):
        self.queries.append(query)
        row = None
        if query.startswith("SELECT request_digest,status,response,location,expires_at"):
            row = self.rows.get(values)
        elif query.startswith("INSERT INTO aep.idempotency_requests"):
            self.rows[values[:5]] = (values[5], values[6], values[7].obj, values[8], values[9])
            row = (self.rows[values[:5]][2],)
        else:
            assert query.startswith("SELECT pg_advisory_xact_lock")
        return SimpleNamespace(fetchone=lambda: row)


@pytest.fixture
def admission(monkeypatch):
    state = SimpleNamespace(denied=False, authority=0, writes=[], store=ReceiptStore())
    routes = {}

    class App:
        @staticmethod
        def route(_path, *, operation_id):
            def register(function):
                routes[operation_id] = function
                return function

            return register

        get = post = route

    class Owner:
        registry = ContractRegistry()
        admitted = Domain.admitted

        @contextmanager
        def session(self, request, project, tenant, *, content):
            assert content and project == "project" and tenant == "tenant"
            yield state.store, {"tenant_id": tenant, "principal_id": "author"}, None

        @staticmethod
        def mutation(request, session, permission, origin):
            state.authority += 1
            assert permission == "project.agents.manage"
            if state.denied:
                raise HTTPException(403)
            return request.headers["idempotency-key"]

    async def body(request, definition):
        value = copy.deepcopy(request.state.payload)
        try:
            return Owner.registry.validate(definition, value)
        except ValueError:
            raise HTTPException(422) from None

    def produce(self, value, identity=None):
        state.writes.append(copy.deepcopy(value))
        return (201 if identity is None else 200), copy.deepcopy(value), "/fixture/agent"

    monkeypatch.setattr(service.AgentDrafts, "save", produce)
    service.install_routes(
        App(),
        Owner(),
        catalog=SpecialistContracts(),
        body=body,
        query=lambda _: None,
        output=None,
        admitted_response=lambda value: value,
        origin="https://example.invalid",
        cancel_event=Event(),
    )

    def send(value, *, revision=False, key="same-command-key"):
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "scheme": "https",
                "server": ("example.invalid", 443),
                "path": "/agents/agent/revisions" if revision else "/agents",
                "query_string": b"",
                "headers": [(b"idempotency-key", key.encode())],
                "state": {"payload": value},
            }
        )
        operation = "revise_project_agent" if revision else "create_project_agent"
        arguments = (
            (request, "tenant", "project", "agent") if revision else (request, "tenant", "project")
        )
        return asyncio.run(routes[operation](*arguments))

    return state, send


@pytest.mark.parametrize("replay", [False, True])
def test_expected_revision_integral_float_rejects_before_receipt(admission, replay):
    state, send = admission
    original = {"expected_revision": 1, "settings": settings()}
    if replay:
        assert send(original, revision=True)[0] == 200
    before = copy.deepcopy((state.store.rows, state.writes))
    state.store.queries.clear()
    value = {**original, "expected_revision": 1.0}
    assert canonical_json(value) == canonical_json(original)
    with pytest.raises(HTTPException) as error:
        send(value, revision=True)
    assert error.value.status_code == 422
    assert state.store.queries == []
    assert (state.store.rows, state.writes) == before


@pytest.mark.parametrize("revision", [False, True])
@pytest.mark.parametrize("replay", [False, True])
def test_profile_revision_integral_float_rejects_before_receipt(admission, revision, replay):
    state, send = admission
    profile = SpecialistContracts().profiles()[0]
    draft = settings()
    draft.update(
        template_id=profile["template_id"],
        output_contract_id=profile["output_contract_id"],
        profile={name: profile[name] for name in ("profile_id", "revision", "digest")},
    )
    original = {"settings": draft, **({"expected_revision": 1} if revision else {})}
    if replay:
        assert send(original, revision=revision)[0] == (200 if revision else 201)
    before = copy.deepcopy((state.store.rows, state.writes))
    state.store.queries.clear()
    changed = copy.deepcopy(original)
    changed["settings"]["profile"]["revision"] = float(profile["revision"])
    assert canonical_json(changed) == canonical_json(original)
    with pytest.raises(HTTPException) as error:
        send(changed, revision=revision)
    assert error.value.status_code == 422
    assert state.store.queries == []
    assert (state.store.rows, state.writes) == before


@pytest.mark.parametrize("replay", [False, True])
def test_current_authority_precedes_new_scalar_checks(admission, replay):
    state, send = admission
    original = {"expected_revision": 1, "settings": settings()}
    if replay:
        send(original, revision=True)
    state.store.queries.clear()
    state.denied = True
    with pytest.raises(HTTPException) as error:
        send({**original, "expected_revision": 1.0}, revision=True)
    assert error.value.status_code == 403
    assert state.store.queries == []


def test_exact_integer_replay_preserves_the_original_receipt(admission):
    state, send = admission
    value = {"expected_revision": 1, "settings": settings()}
    saved = send(value, revision=True)
    assert send(value, revision=True) == saved
    assert state.authority == 2 and len(state.writes) == len(state.store.rows) == 1


@pytest.mark.parametrize("index", list(range(9)) + [None])
def test_exact_catalog_profiles_and_custom_remain_drafts(admission, index):
    state, send = admission
    draft = settings()
    if index is not None:
        profile = SpecialistContracts().profiles()[index]
        draft.update(
            template_id=profile["template_id"],
            output_contract_id=profile["output_contract_id"],
            profile={name: profile[name] for name in ("profile_id", "revision", "digest")},
        )
    else:
        draft.update(profile=None, template_id="managed-agent", output_contract_id="task-result")
    assert send({"settings": draft})[0] == 201
    assert state.writes == [{"settings": draft}]


def test_locked_head_cannot_advance_past_safe_integer_ceiling():
    queries = []

    class Store:
        def execute(self, query, values):
            queries.append(query)
            assert query.startswith("SELECT revision,active_revision") and "FOR UPDATE" in query
            return SimpleNamespace(fetchone=lambda: (MAX_REVISION, MAX_REVISION - 1))

    owner = SimpleNamespace(registry=ContractRegistry())
    drafts = service.AgentDrafts(
        Store(), owner, {"tenant_id": "tenant", "principal_id": "author"}, "project"
    )
    with pytest.raises(HTTPException) as error:
        drafts.save({"expected_revision": MAX_REVISION, "settings": settings()}, "agent")
    assert error.value.status_code == 409
    assert len(queries) == 1
