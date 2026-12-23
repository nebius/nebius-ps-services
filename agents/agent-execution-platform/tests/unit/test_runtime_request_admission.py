"""Transport, orchestration and joined lifecycle controls using explicit inert seams."""

import asyncio
import inspect
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, current_thread
from time import monotonic
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import runtime_request_admission as admission
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.domain import Domain


def request():
    return Request(
        dict(
            type="http",
            method="POST",
            scheme="https",
            server=("example.invalid", 443),
            path="/v1/tenants/tenant/projects",
            query_string=b"",
            headers=[(b"content-type", b"application/json")],
        )
    )


def domain():
    result = object.__new__(Domain)
    result.registry = ContractRegistry()
    result.pool = SimpleNamespace(binding={})
    return result


@pytest.mark.parametrize(
    "fault,status",
    (
        ("method", 400),
        ("path", 400),
        ("query", 400),
        ("type", 415),
        ("bytes", 400),
        ("large", 413),
        ("json", 400),
        ("duplicate", 400),
        ("extra", 422),
        ("empty", 422),
    ),
)
def test_request_is_closed_before_sql(fault, status):
    req, raw = request(), canonical_json(dict(display_name="Project"))
    if fault == "method":
        req.scope["method"] = "GET"
    elif fault == "path":
        req.scope["path"] += "/foreign"
    elif fault == "query":
        req.scope["query_string"] = b"other=true"
    elif fault == "type":
        req.scope["headers"] = []
    elif fault == "bytes":
        raw = bytearray(raw)
    elif fault == "large":
        raw = b" " * (1024 * 1024 + 1)
    elif fault == "json":
        raw = b"{"
    elif fault == "duplicate":
        raw = b'{"display_name":"a","display_name":"b"}'
    elif fault == "extra":
        raw = canonical_json(dict(display_name="Project", authority=True))
    else:
        raw = canonical_json(dict(display_name=""))
    with pytest.raises(HTTPException) as caught:
        admission._decode(domain(), req, "tenant", raw)
    assert caught.value.status_code == status


def test_exact_internal_interface_and_forged_owner_refusal():
    assert tuple(
        inspect.signature(admission.RuntimeRequestAdmission.create_access_project).parameters
    ) == ("self", "request", "tenant_id", "raw_body", "cancel_event")
    with pytest.raises(ValueError, match="domain_enrollment_owner_unavailable"):
        admission.RuntimeRequestAdmission(object(), domain(), "https://example.invalid")
    assert admission._decode(domain(), request(), "tenant", b'{"display_name":"Project"}') == dict(
        display_name="Project"
    )


@pytest.mark.parametrize("receipt_present", (False, True))
def test_orphan_receipt_or_tail_refuses_before_any_new_creation(monkeypatch, receipt_present):
    """Actual admission control flow with explicit inert transaction/authority seams."""
    from tests.unit.test_runtime_request_source import admission as source_request
    from tests.unit.test_runtime_request_source import material
    from tests.unit.test_source_tail_transitions import history, source_step

    identity, _ = material()
    h = history()
    if not receipt_present:
        source_step(h, source_request())
    selected = object.__new__(admission.RuntimeRequestAdmission)
    selected._owner = object()
    selected._domain = domain()
    view = dict(tenant_id="tenant", principal_id="principal")
    selected._domain.lookup_admission = lambda *args, **kwargs: (
        identity["request_sha256"],
        (202, {}, "location") if receipt_present else None,
    )
    selected._domain.admitted = lambda *args, **kwargs: pytest.fail(
        "orphan admission attempted creation"
    )
    selected._check = lambda call: None

    @contextmanager
    def transaction(call):
        yield (
            object(),
            dict(deployment_id="deployment", environment_id="environment"),
            identity["idempotency_scope"]["retry_key"],
            7,
            lambda: view,
        )

    @contextmanager
    def change(*args):
        yield SimpleNamespace(stored=SimpleNamespace(head=h.plan.head, tails=h.tails))

    selected._transaction = transaction
    monkeypatch.setattr(admission, "_source_change_current", change)
    monkeypatch.setattr(admission, "browser_activity", lambda request: False)
    call = admission._Call(None, None, request(), "tenant", identity["command"], "inert")
    with pytest.raises(ValueError, match="orphan_receipt"):
        selected._execute(call)


def lifecycle(monkeypatch, tmp_path):
    """Synthetic lineage and Human identity; actual original _run/to_thread join."""
    lineage = SimpleNamespace(
        end=monotonic() + 10,
        journal=SimpleNamespace(end=monotonic() + 10),
        before_effect=lambda: None,
        owners=SimpleNamespace(retain=lambda error: None),
        payload_raw=canonical_json(dict(binding={})),
    )
    owner = _DomainEnrollmentOwner(
        lineage,
        None,
        tmp_path,
        Event(),
        datetime.now(UTC) + timedelta(seconds=10),
        original_inputs=None,
        selection=None,
        review_inputs=None,
        verifier=None,
    )
    owner._end = monotonic() + 10
    owner._connection = owner._opened_connection = SimpleNamespace(closed=False)

    async def refresh():
        owner._local()

    owner._refresh = refresh
    monkeypatch.setattr(admission, "_original_owner", lambda value: value._local())
    monkeypatch.setattr(admission, "validate_payload", lambda value: value)
    actual_domain = domain()
    actual_domain.request_session = lambda req, tenant: (tenant, "inert-session")
    return owner, admission.RuntimeRequestAdmission(owner, actual_domain, "https://example.invalid")


@pytest.mark.parametrize("after_commit", (False, True))
def test_cancellation_waits_for_owned_thread_without_inventing_rollback(
    monkeypatch, tmp_path, after_commit
):
    owner, selected = lifecycle(monkeypatch, tmp_path)
    entered, release, finished = Event(), Event(), Event()
    state = dict(committed=False)

    def execute(call):
        call.thread = current_thread()
        selected._check(call)
        try:
            state["committed"] = after_commit
            entered.set()
            assert release.wait(2)
            selected._check(call)
            state["committed"] = True
        finally:
            finished.set()

    monkeypatch.setattr(selected, "_execute", execute)

    async def run():
        task = asyncio.create_task(
            selected.create_access_project(
                request(), "tenant", b'{"display_name":"Project"}', owner._cancel
            )
        )
        try:
            while not entered.is_set():
                assert not task.done()
                await asyncio.sleep(0.005)
            task.cancel()
            await asyncio.sleep(0.04)
            assert not task.done() and not finished.is_set()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert finished.is_set() and state["committed"] is after_commit
    assert not owner._workers and not owner._busy and selected._call is None


@pytest.mark.parametrize("fault", (None, "rights-after-wait", "expired-after-wait"))
def test_tenant_update_precedes_human_and_continuation_with_postwait_revalidation(
    monkeypatch, fault
):
    """Actual transaction orchestration over inert SQL/authority seams only."""
    events = []

    class Connection:
        closed = False
        info = SimpleNamespace(transaction_status=admission.TransactionStatus.IDLE)

        @contextmanager
        def transaction(self):
            try:
                yield
            except BaseException:
                events.append("rollback")
                raise
            else:
                events.append("commit")

        @contextmanager
        def cursor(self, **kwargs):
            yield self

        def execute(self, statement, args):
            events.append(statement)
            return SimpleNamespace(fetchone=lambda: (7,))

    connection = Connection()
    owner = SimpleNamespace(_current_source_connection=None, _current_source_lease=None)
    d = domain()
    d.request_session = lambda req, tenant: (tenant, "token")
    d.resolve_current_session = lambda *args, **kwargs: events.append("session-provider-principal")

    def current(*args, **kwargs):
        assert kwargs == dict(authorization_write=True, session_write=True)
        events.append("current-human")
        if "continuation" in events and fault == "expired-after-wait":
            raise HTTPException(401)
        return SimpleNamespace(
            governance_permissions=set()
            if "continuation" in events and fault
            else {"tenant.projects.create"}
        )

    d.current_project_authority = current
    d.session_view = lambda authority, token: dict(tenant_id="tenant", principal_id="principal")
    d.mutation = lambda *args: "runtime_request_retry"
    selected = object.__new__(admission.RuntimeRequestAdmission)
    selected._owner, selected._domain, selected._origin = owner, d, "https://example.invalid"
    selected._check = lambda call: None
    monkeypatch.setattr(admission, "psycopg", SimpleNamespace(Connection=Connection))
    payload = dict(
        binding={},
        origin=dict(identity=dict(deployment_id="deployment", environment_id="environment")),
    )
    phase = SimpleNamespace(payload=canonical_json(payload))
    monkeypatch.setattr(
        admission, "_enter_foundation", lambda value: events.append("foundation") or phase
    )
    monkeypatch.setattr(admission, "_assert_foundation", lambda *args: None)
    monkeypatch.setattr(
        admission, "_continue_current", lambda *args: events.append("continuation") or phase
    )
    monkeypatch.setattr(admission, "validate_payload", lambda value: value)
    monkeypatch.setattr(admission, "lock_platform", lambda *args: events.append("platform"))
    monkeypatch.setattr(admission, "_pair", lambda *args: "present")
    monkeypatch.setattr(admission, "_require_unsealed", lambda *args: None)
    monkeypatch.setattr(admission, "_assert_current", lambda *args: None)
    monkeypatch.setattr(admission, "_clear_prephase", lambda *args: events.append("clear"))
    call = admission._Call(None, connection, request(), "tenant", {}, "token")
    if fault:
        with pytest.raises(HTTPException), selected._transaction(call):
            pytest.fail("Revoked authority reached command")
        assert events[-2:] == ["rollback", "clear"]
    else:
        with selected._transaction(call) as result:
            assert result[3] == 7
        assert events[-2:] == ["commit", "clear"]
    tenant_sql = "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s FOR UPDATE"
    assert (
        events.index("foundation")
        < events.index(tenant_sql)
        < events.index("session-provider-principal")
        < events.index("continuation")
    )
    assert not any("FOR SHARE" in statement for statement in events)
    assert owner._current_source_connection is None and owner._current_source_lease is None
