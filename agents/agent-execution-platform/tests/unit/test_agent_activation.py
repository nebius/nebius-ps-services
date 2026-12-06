"""Blocked activation through real admission code and an explicitly inert SQL store.

No synthetic head or check result qualifies a positive activation.
"""

import asyncio
import copy
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from tests.unit.test_agent_configuration import inputs
from tests.unit.test_agent_drafts import settings
from tests.unit.test_agent_validation import candidate, request, session

from ai_support.agents import service
from ai_support.contracts import ContractRegistry
from ai_support.domain import CurrentAuthorityError, Domain


@pytest.fixture
def activation():
    configured, profile = inputs.__wrapped__()
    state = SimpleNamespace(
        queries=[],
        fresh=0,
        expired_at=None,
        permission_at=None,
        denied=False,
        rollbacks=0,
        command="activate",
        receipts=[],
    )
    state.row = [
        "agent",
        "tenant",
        "project",
        1,
        None,
        "draft",
        ["configuration_not_checked"],
        settings(),
        "a" * 64,
        datetime.now(UTC),
    ]

    class Store:
        def execute(self, sql, values):
            state.queries.append((sql, values))
            if sql.startswith("SELECT h.agent_definition_id"):
                assert state.command == "disable" or sql.endswith("FOR UPDATE OF h")
                assert values == ("tenant", "project", "agent")
                found = copy.deepcopy(state.row)
            elif state.command == "disable" and sql.startswith("SELECT revision FROM"):
                assert sql.endswith("FOR UPDATE")
                found = (state.row[3],)
            elif state.command == "disable" and sql.startswith("UPDATE aep.agent_definition_heads"):
                state.row[4:7] = [None, "disabled", ["agent_disabled"]]
                found = None
            elif state.command == "disable" and sql.startswith(
                "INSERT INTO aep.idempotency_requests"
            ):
                state.receipts.append(values)
                found = None
            else:
                assert sql.startswith(
                    ("SELECT pg_advisory_xact_lock", "SELECT request_digest,status,response")
                ), "Blocked activation attempted a write"
                found = None
            return SimpleNamespace(fetchone=lambda: found)

    class Owner:
        identity = {}
        registry = ContractRegistry()
        admitted = Domain.admitted
        mutation = Domain.mutation
        contract_identity = Domain.contract_identity

        @contextmanager
        def session_context(self, request, project, tenant, *, content):
            assert (tenant, project, content) == ("tenant", "project", True)
            if state.denied:
                raise HTTPException(403)
            before, receipts = copy.deepcopy(state.row), list(state.receipts)
            try:
                yield SimpleNamespace(
                    db=Store(),
                    view=session(),
                    authority=SimpleNamespace(
                        current_session=SimpleNamespace(session_id="session-hash")
                    ),
                )
            except BaseException:
                state.rollbacks += 1
                state.row, state.receipts = before, receipts
                raise

        def current_project_authority(self, db, tenant, session_id, project, *, content):
            assert (tenant, session_id, project, content) == (
                "tenant",
                "session-hash",
                "project",
                True,
            )
            state.fresh += 1
            if state.fresh == state.expired_at:
                raise CurrentAuthorityError("expired")
            return SimpleNamespace(
                project_permissions=(
                    set() if state.fresh == state.permission_at else {"project.agents.manage"}
                )
            )

    routes = {}

    class App:
        @staticmethod
        def route(path, *, operation_id):
            def register(function):
                routes[operation_id] = function
                return function

            return register

        get = post = route

    async def body(req, definition):
        try:
            return Owner.registry.validate(definition, copy.deepcopy(req.state.payload))
        except ValueError:
            raise HTTPException(422) from None

    def query(req):
        if req.url.query:
            raise HTTPException(422)

    def send(
        value=None,
        *,
        keys=("activation-command-key",),
        selected_candidate=None,
        header_change=None,
        command="activate",
    ):
        state.command = command
        service.install_routes(
            App(),
            Owner(),
            body=body,
            query=query,
            output=None,
            admitted_response=lambda value: value,
            origin="https://example.invalid",
            validation_candidate=selected_candidate,
        )
        assert "activate_project_agent" in routes, "Declared activation route is absent"
        value = (
            value if value is not None else {"expected_revision": 1, "candidate_digest": "a" * 64}
        )
        req = request(keys, payload=value, path="/agents/agent/" + command)
        if header_change:
            name, replacement = header_change
            req.scope["headers"] = [
                (key, replacement if key == name else val) for key, val in req.scope["headers"]
            ]
        return asyncio.run(routes[command + "_project_agent"](req, "tenant", "project", "agent"))

    return state, send, configured, candidate(profile)


def reject(send, expected=409, **kwargs):
    with pytest.raises(HTTPException) as error:
        send(**kwargs)
    assert error.value.status_code == expected


@pytest.mark.parametrize("point", [1, 2, 3, 4])
@pytest.mark.parametrize("denial", ["expired_at", "permission_at"])
def test_disable_rechecks_authority_after_admission_head_wait_and_before_commit(
    activation, point, denial
):
    """Inert transaction oracle; live SQL atomicity is covered in backend trials."""
    state, send, _, _ = activation
    before = copy.deepcopy(state.row)
    setattr(state, denial, point)
    reject(send, expected=401 if denial == "expired_at" else 403, command="disable")
    assert state.row == before
    assert state.receipts == []
    assert state.fresh == point and state.rollbacks == 1


@pytest.mark.parametrize("checked", [False, True])
def test_blocked_activation_preserves_diagnostics_and_retries_without_receipt(activation, checked):
    state, send, _, _ = activation
    if checked:
        state.row[6] = ["configuration_unavailable", "model_authority_unavailable"]
    before = copy.deepcopy(state.row)
    reject(send)
    reject(send)
    assert state.row == before and state.rollbacks == 2
    assert state.fresh == 6
    assert sum(sql.startswith("SELECT pg_advisory_xact_lock") for sql, _ in state.queries) == 2
    assert sum(sql.startswith("SELECT request_digest") for sql, _ in state.queries) == 2


@pytest.mark.parametrize(
    "saved_state,active",
    [
        ("draft", None),
        ("validated", None),
        ("draft", 1),
        ("validated", 1),
        ("active", 2),
        ("disabled", 1),
        ("blocked", None),
    ],
)
def test_saved_state_never_supplies_activation_authority(activation, saved_state, active):
    state, send, configured, selected = activation
    state.row[3:8] = [2, active, saved_state, [], configured]
    before = copy.deepcopy(state.row)
    reject(
        send,
        value={"expected_revision": 2, "candidate_digest": "a" * 64},
        selected_candidate=selected,
    )
    assert state.row == before


def test_even_empty_diagnostics_are_not_a_positive_activation_producer(activation, monkeypatch):
    state, send, _, _ = activation
    observed = []
    monkeypatch.setattr(
        service,
        "check_configuration",
        lambda *args: observed.append(args) or {"outcome": "validated", "blocking_codes": []},
    )
    before = copy.deepcopy(state.row)
    reject(send)
    assert len(observed) == 1 and state.row == before


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("expected_revision", 2, 409),
        ("expected_revision", True, 422),
        ("expected_revision", 1.0, 422),
        ("expected_revision", 0, 422),
        ("expected_revision", 2**53, 422),
        ("candidate_digest", "b" * 64, 409),
        ("candidate_digest", "A" * 64, 422),
        ("candidate_digest", "a" * 63, 422),
        ("candidate_digest", "a" * 64 + "\n", 422),
        ("candidate_digest", None, 422),
        ("client_request_id", "not-a-retry-key", 422),
    ],
)
def test_exact_command_before_head_effects(activation, field, value, status):
    state, send, _, _ = activation
    body = {"expected_revision": 1, "candidate_digest": "a" * 64, field: value}
    before = copy.deepcopy(state.row)
    reject(send, expected=status, value=body)
    assert state.row == before
    if status == 422:
        assert state.queries == []


@pytest.mark.parametrize(
    "keys",
    [(), ("activation-command-key",) * 2, ("x" * 15,), ("x" * 129,), ("contains.period.123",)],
)
def test_exact_retry_key_precedes_sql(activation, keys):
    state, send, _, _ = activation
    reject(send, expected=400, keys=keys)
    assert state.queries == []


@pytest.mark.parametrize(
    "name,value,status",
    [
        (b"origin", b"https://untrusted.invalid", 403),
        (b"x-csrf-token", b"wrong", 403),
        (b"x-aep-contract-identity", b"f" * 64, 409),
    ],
)
def test_current_request_authority_before_lookup(activation, name, value, status):
    state, send, _, _ = activation
    reject(send, expected=status, header_change=(name, value))
    assert state.queries == []


def test_missing_scoped_agent_is_404_and_permission_denial_precedes_lookup(activation):
    state, send, _, _ = activation
    state.row = None
    reject(send, expected=404)
    state.queries.clear()
    state.denied = True
    reject(send, expected=403)
    assert state.queries == []


@pytest.mark.parametrize("checkpoint", [1, 2, 3])
@pytest.mark.parametrize("kind,status", [("expired_at", 401), ("permission_at", 403)])
def test_current_authority_after_each_wait_and_final_check(activation, checkpoint, kind, status):
    state, send, _, _ = activation
    setattr(state, kind, checkpoint)
    before = copy.deepcopy(state.row)
    reject(send, expected=status)
    assert state.fresh == checkpoint and state.row == before
    if checkpoint == 1:
        assert not any("agent_definition_heads" in sql for sql, _ in state.queries)


def test_retry_scope_uses_actual_activation_operation(activation):
    state, send, _, _ = activation
    reject(send)
    lookup = next(
        values for sql, values in state.queries if sql.startswith("SELECT request_digest")
    )
    assert lookup == (
        "tenant",
        "author",
        "activate_project_agent",
        "/agents/agent/activate",
        "activation-command-key",
    )
