"""Inert validation/original-row/history and actual joined-thread controls.

Synthetic lifecycle seams below do not qualify SQL, enrollment or Human authority.
"""

import asyncio
import inspect
import secrets
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from tests.unit.test_model_draft_source import admission, material
from tests.unit.test_project_model_configurations import settings
from tests.unit.test_source_tail_transitions import history, source_step

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import model_draft_admission as owner
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.domain import COOKIE, Domain
from ai_support.domain_budgets.enrollment_records import EnrollmentError
from ai_support.model_configurations.service import validate_save
from ai_support.security import seal


def request(
    *,
    path="/v1/tenants/tenant/projects/project/model-configurations",
    method="POST",
    query=b"",
    headers=(),
):
    return Request(
        dict(
            type="http",
            method=method,
            scheme="https",
            server=("example.invalid", 443),
            path=path,
            raw_path=path.encode(),
            query_string=query,
            headers=[(b"content-type", b"application/json"), *headers],
        )
    )


def domain():
    value = object.__new__(Domain)
    value.registry = ContractRegistry()
    value.secret = secrets.token_bytes(32)
    value.pool = SimpleNamespace(binding={})
    return value


def body():
    return dict(environment_id="environment", settings=settings())


@pytest.mark.parametrize("action", ("create", "revise"))
def test_strict_save_contract_decodes_without_sql(action):
    d = domain()
    identity = None if action == "create" else "configuration"
    value = body() if identity is None else dict(expected_revision=1, settings=settings())
    path = request().url.path + ("/configuration/revisions" if identity else "")
    assert (
        owner._decode(d, request(path=path), "tenant", "project", identity, canonical_json(value))
        == value
    )


@pytest.mark.parametrize("field", ("max_output_tokens", "max_cost_microunits", "deadline_seconds"))
@pytest.mark.parametrize("invalid", (True, False, 1.0, -1, 2**53, "1", None))
def test_canonical_aliases_and_out_of_range_values_refuse_before_receipt(field, invalid):
    value = body()
    value["settings"][field] = invalid
    with pytest.raises(HTTPException) as caught:
        validate_save(value)
    assert caught.value.status_code == 422


@pytest.mark.parametrize("invalid", (True, 1.0, 0, -1, 2**53, "1", None))
def test_revision_intent_is_strict_before_replay(invalid):
    with pytest.raises(HTTPException) as caught:
        validate_save(dict(expected_revision=invalid, settings=settings()), "configuration")
    assert caught.value.status_code == 422


@pytest.mark.parametrize(
    "fault,status",
    (
        ("method", 400),
        ("query", 400),
        ("path", 400),
        ("content-type", 415),
        ("bytes", 400),
        ("oversize", 413),
        ("json", 400),
        ("duplicate", 400),
        ("shape", 422),
    ),
)
def test_transport_refusals_have_no_sql_or_auth_projection(fault, status):
    selected, raw = request(), canonical_json(body())
    if fault == "method":
        selected = request(method="GET")
    elif fault == "query":
        selected = request(query=b"anything=yes")
    elif fault == "path":
        selected = request(path="/foreign")
    elif fault == "content-type":
        selected.scope["headers"] = [(b"content-type", b"text/plain")]
    elif fault == "bytes":
        raw = bytearray(raw)
    elif fault == "oversize":
        raw = b" " * (1024 * 1024 + 1)
    elif fault == "json":
        raw = b"{"
    elif fault == "duplicate":
        raw = b'{"settings":{},"settings":{}}'
    elif fault == "shape":
        raw = canonical_json(dict(body(), authority=True))
    with pytest.raises(HTTPException) as caught:
        owner._decode(domain(), selected, "tenant", "project", None, raw)
    assert caught.value.status_code == status


def test_cookie_helper_uses_actual_authenticated_envelope_without_pool_checkout():
    d = domain()
    token = seal(d.secret, "session", {"tenant_id": "tenant"})
    actual = request(headers=[(b"cookie", (COOKIE + "=" + token).encode())])
    assert d.request_session(actual, "tenant") == ("tenant", token)
    with pytest.raises(HTTPException) as caught:
        d.request_session(actual, "foreign")
    assert caught.value.status_code == 404
    with pytest.raises(HTTPException) as caught:
        d.request_session(request(), "tenant")
    assert caught.value.status_code == 401


class Rows:
    """Explicit inert SQL-response double; actual row validators run unchanged."""

    def __init__(self, row, previous, receipt):
        self.rows = {row["revision"]: deepcopy(row)}
        if previous is not None:
            self.rows[previous["revision"]] = deepcopy(previous)
        self.receipt = receipt

    def execute(self, statement, parameters):
        if "project_model_revisions" in statement:
            row = self.rows.get(parameters[-1])
            result = (row,) if row is not None else None
        else:
            assert "idempotency_requests" in statement
            result = self.receipt
        return SimpleNamespace(fetchone=lambda: result)


@pytest.mark.parametrize("action", ("create", "revise"))
def test_identity_reconstructs_exact_actual_original_row_hashes(action):
    identity, row, previous, receipt = material(action)
    value = dict(
        settings=row["settings"],
        **({"environment_id": "environment"} if action == "create" else {"expected_revision": 1}),
    )
    result = owner._identity(
        Rows(row, previous, receipt),
        identity,
        identity["idempotency_scope"],
        identity["request_sha256"],
        value,
        receipt[2],
        None if action == "create" else "configuration",
    )
    assert result == identity


@pytest.mark.parametrize(
    "fault",
    (
        "orphan",
        "wrong-candidate",
        "wrong-request",
        "wrong-location",
        "missing-predecessor",
        "credential-classification",
    ),
)
def test_actual_original_join_refuses_orphan_or_changed_immutable_data(fault):
    identity, row, previous, receipt = material("revise")
    db = Rows(row, previous, receipt)
    if fault == "orphan":
        db.receipt = None
    elif fault == "wrong-candidate":
        db.rows[2]["candidate_digest"] = "0" * 64
    elif fault == "wrong-request":
        db.receipt = ("0" * 64, *receipt[1:])
    elif fault == "wrong-location":
        db.receipt = (*receipt[:3], "/foreign")
    elif fault == "missing-predecessor":
        del db.rows[1]
    else:
        db.rows[2]["requires_credentials_manage"] = True
    with pytest.raises(EnrollmentError):
        owner._identity(
            db,
            identity,
            identity["idempotency_scope"],
            identity["request_sha256"],
            dict(expected_revision=1, settings=row["settings"]),
            receipt[2],
            "configuration",
        )


@pytest.mark.parametrize("fault", (None, "orphan-receipt", "changed-identity"))
def test_replay_requires_the_original_terminal_source_tail_and_has_no_new_effect(fault):
    identity = material()[0]
    h = history()
    if fault != "orphan-receipt":
        source_step(h, admission(identity))
    if fault == "changed-identity":
        identity = dict(identity, request_sha256="0" * 64)
    change = SimpleNamespace(
        authority=SimpleNamespace(record=h.authority),
        stored=SimpleNamespace(head=h.plan.head, operations=h.operations, tails=h.tails),
    )
    if fault:
        with pytest.raises(EnrollmentError, match="model_draft_receipt_tail_missing"):
            owner._plan(change, identity, None, replay=True)
    else:
        plan = owner._plan(change, identity, None, replay=True)
        assert plan.replay and plan.head == h.plan.head and plan.appended_tails == ()


def test_public_interface_cannot_accept_connection_callback_or_permission_projection():
    assert tuple(inspect.signature(owner.ModelDraftAdmission.execute).parameters) == (
        "self",
        "request",
        "tenant_id",
        "application_project_id",
        "configuration_id",
        "raw_body",
        "cancel_event",
    )
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        owner.ModelDraftAdmission(object(), domain(), None, "https://example.invalid")


@pytest.mark.parametrize("selector", ("tenant", "project", "configuration"))
@pytest.mark.parametrize("invalid", (False, 1, [], {}))
def test_selector_types_refuse_before_transport_or_sql(selector, invalid):
    values = dict(tenant="tenant", project="project", configuration=None)
    values[selector] = invalid
    with pytest.raises(HTTPException) as caught:
        owner._decode(
            domain(),
            request(),
            values["tenant"],
            values["project"],
            values["configuration"],
            canonical_json(body()),
        )
    assert caught.value.status_code == 422


@pytest.mark.parametrize(
    "fault", (None, "foreign-relation", "unexpected-existing-head", "deletion")
)
def test_new_terminal_plan_accounts_for_exact_two_changes_and_refuses_other_rows(fault):
    h = history()
    identity = material()[0]
    names = ["aep.idempotency_requests", "aep.project_model_configurations"]
    if fault == "foreign-relation":
        names[1] = "aep.project_model_operations"
    key = canonical_json([{"value": "inert-key"}])
    old = ((key, "a" * 64, 9),) if fault in {"unexpected-existing-head", "deletion"} else ()
    before_rows = ((names[0], ()), (names[1], old))
    after_rows = (
        (names[0], ((key, "b" * 64, 12),)),
        (names[1], () if fault == "deletion" else ((key, "c" * 64, 15),)),
    )
    change = SimpleNamespace(
        authority=SimpleNamespace(record=h.authority),
        stored=SimpleNamespace(head=h.plan.head, operations=h.operations, tails=h.tails),
        before=SimpleNamespace(rows=before_rows, source_sha256=h.head["source_sha256"]),
    )
    after = SimpleNamespace(rows=after_rows, source_sha256="e" * 64)
    if fault:
        with pytest.raises(EnrollmentError):
            owner._plan(change, identity, after, replay=False)
    else:
        plan = owner._plan(change, identity, after, replay=False)
        assert not plan.replay and len(plan.appended_tails) == 1
        from ai_support.domain_budgets.c10_tail_records import C10Tail

        saved = C10Tail(plan.appended_tails[0]).record["body"]
        assert [row["relation"] for row in saved["request"]["changes"]] == [
            name.removeprefix("aep.") for name in names
        ]
        assert saved["reserve_after"] == dict(
            tail_rows=0, plan_rows=0, plan_bytes=0, refusal_bytes=0
        )


def synthetic_lifecycle(monkeypatch, tmp_path):
    """Only owner custody/authentication are synthetic; actual _run/to_thread join executes."""
    retained = []
    lineage = SimpleNamespace(
        end=monotonic() + 10,
        journal=SimpleNamespace(end=monotonic() + 10),
        before_effect=lambda: None,
        owners=SimpleNamespace(retain=retained.append),
        payload_raw=canonical_json(dict(binding={})),
    )
    actual = _DomainEnrollmentOwner(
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
    actual._end = monotonic() + 10
    actual._connection = actual._opened_connection = SimpleNamespace(closed=False)

    async def refresh():
        actual._local()

    actual._refresh = refresh
    monkeypatch.setattr(owner, "_original_owner", lambda value: value._local())
    monkeypatch.setattr(owner, "validate_payload", lambda value: value)
    d = domain()
    token = seal(d.secret, "session", {"tenant_id": "tenant"})
    selected = request(headers=[(b"cookie", (COOKIE + "=" + token).encode())])
    admission_owner = owner.ModelDraftAdmission(actual, d, None, "https://example.invalid")
    return actual, admission_owner, selected


def test_expected_http_denial_preserves_status_without_invalidating_joined_owner(
    monkeypatch, tmp_path
):
    actual, selected, req = synthetic_lifecycle(monkeypatch, tmp_path)

    def denied(call):
        call.thread = __import__("threading").current_thread()
        selected._check(call)
        raise HTTPException(409)

    monkeypatch.setattr(selected, "_execute", denied)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(
            selected.execute(req, "tenant", "project", None, canonical_json(body()), actual._cancel)
        )
    assert caught.value.status_code == 409
    assert actual._active and not actual._busy and not actual._workers and selected._call is None


@pytest.mark.parametrize("after_commit", (False, True))
def test_cancellation_joins_actual_thread_before_return_preserving_uncertain_result(
    monkeypatch, tmp_path, after_commit
):
    actual, selected, req = synthetic_lifecycle(monkeypatch, tmp_path)
    entered, release, finished = Event(), Event(), Event()
    state = {"committed": False}

    def transaction(call):
        call.thread = __import__("threading").current_thread()
        selected._check(call)
        try:
            if after_commit:
                state["committed"] = True  # Inert commit marker, never SQL proof.
            entered.set()
            assert release.wait(2)
            selected._check(call)
            state["committed"] = True
            return (200, {}, "/unchanged", None)
        finally:
            finished.set()

    monkeypatch.setattr(selected, "_execute", transaction)

    async def run():
        task = asyncio.create_task(
            selected.execute(req, "tenant", "project", None, canonical_json(body()), actual._cancel)
        )
        while not entered.is_set():
            await asyncio.sleep(0.005)
        task.cancel()
        await asyncio.sleep(0.04)
        assert not task.done() and not finished.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert finished.is_set() and state["committed"] is after_commit
    assert not actual._busy and not actual._workers and selected._call is None
