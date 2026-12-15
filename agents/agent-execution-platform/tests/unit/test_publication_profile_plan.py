"""Publication admission and owner mechanics; synthetic seams grant no authority."""

import asyncio
import base64
import copy
import inspect
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, current_thread
from time import monotonic
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from tests.unit.test_publication_profile_records import document, template

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import publication_profile_plan as producer
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.deployment_control.publication_profile_records import (
    PublicationPlan,
    PublicationProfile,
)
from ai_support.domain import Domain as ActualDomain
from ai_support.model_configurations.publication_admission import (
    _operation_reference,
    admit_publication,
    validate_command,
)
from ai_support.model_configurations.service import install_routes


@pytest.mark.parametrize("value", (True, False, 1.0, 0, -1, "1", None, 2**53))
def test_activate_revision_rejects_type_and_range_aliases_before_admission(value):
    with pytest.raises(HTTPException) as caught:
        validate_command("configuration", dict(expected_revision=value, candidate_digest="a" * 64))
    assert caught.value.status_code == 422


@pytest.mark.parametrize("fault", ("digest", "extra", "missing"))
def test_activate_exact_body_cannot_supply_a_plan_or_bad_digest(fault):
    value = dict(expected_revision=1, candidate_digest="a" * 64)
    if fault == "digest":
        value["candidate_digest"] = "A" * 64
    elif fault == "extra":
        value["plan"] = {}
    else:
        value.pop("candidate_digest")
    with pytest.raises(HTTPException) as caught:
        validate_command("configuration", value)
    assert caught.value.status_code == 422


def test_unwired_public_adapter_refuses_without_candidate_sql_or_operation_writes():
    calls = []
    service = SimpleNamespace(require=lambda permission: calls.append(permission))
    with pytest.raises(HTTPException) as caught:
        admit_publication(
            service, object(), "configuration", dict(expected_revision=1, candidate_digest="a" * 64)
        )
    assert caught.value.status_code == 503
    assert calls == ["project.models.manage"]


def test_real_route_keeps_session_mutation_contract_idempotency_order_and_closed_gate():
    """Actual FastAPI route; inert Domain seams do not prove Human admission."""
    calls = []
    session = dict(
        tenant_id="tenant",
        principal_id="human",
        project_permissions={"permissions": ["project.models.manage"]},
    )

    class Domain:
        @contextmanager
        def session(self, request, project, tenant, *, content):
            assert (tenant, project, content) == ("tenant", "project", True)
            calls.append("session")
            yield object(), session, []

        def mutation(self, request, view, permission, origin):
            assert (
                view is session
                and permission == "project.models.manage"
                and origin == "https://example.invalid"
            )
            calls.append("origin-csrf-permission")
            return "retry"

        def admitted(self, db, view, key, operation, target, value, action):
            assert operation == "activate_project_model_configuration"
            assert key == "retry" and target.endswith("/configuration/activate")
            calls.append("idempotency")
            return action("body-digest")

    async def body(request, schema):
        value = await request.json()
        ContractRegistry().validate(schema, value)
        calls.append("body-contract")
        return value

    app = FastAPI()
    install_routes(
        app,
        Domain(),
        b"{}",
        body=body,
        query=lambda _: calls.append("query"),
        output=lambda *_: None,
        admitted_response=lambda _: pytest.fail("No activation response permitted"),
        origin="https://example.invalid",
    )
    path = "/v1/tenants/tenant/projects/project/model-configurations/configuration/activate"
    route = next(
        route for route in app.routes if getattr(route, "path", "").endswith("/{id}/activate")
    )
    assert route.operation_id == "activate_project_model_configuration"
    with TestClient(app) as client:
        response = client.post(path, json=dict(expected_revision=1, candidate_digest="a" * 64))
    assert response.status_code == 503
    assert calls == ["query", "body-contract", "session", "origin-csrf-permission", "idempotency"]


def materials():
    """Detached syntax/bookkeeping fixture; never passed as SQL authority."""
    value = document()
    project = dict(
        tenant_id="tenant",
        application_project_id="project",
        configuration_id="model",
        revision=1,
        candidate_digest="1" * 64,
        environment_id="environment",
        settings={"connection_id": "connection"},
        source_pins={"connection_revision": 1},
        requires_credentials_manage=False,
    )
    context = dict(
        project_revision=project,
        connection_revision={},
        authority={"principal_id": "human"},
        admitted_at="2030-01-01T00:00:00Z",
        approval_document={},
    )
    reference = (
        "human",
        "f" * 64,
        canonical_json(context),
        canonical_json({"operation_id": "activation"}),
    )
    entry = {
        key: project[key]
        for key in (
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "candidate_digest",
            "environment_id",
            "settings",
            "source_pins",
        )
    }
    entry["configuration_revision"] = 1
    other = copy.deepcopy(entry)
    other.update(application_project_id="another", configuration_id="other")
    record = {
        key: value["original"][key]
        for key in (
            "deployment_id",
            "environment_id",
            "profile_sha256",
            "release_manifest_digest",
            "policy_sha256",
            "recovery_generation",
        )
    }
    record["desired_revision"] = dict(generation=2, configuration_digest="5" * 64)
    record["review_evidence"] = dict(review_evidence_id="review", review_policy_digest="8" * 64)
    raw_template = canonical_json(template())
    profile = PublicationProfile("publication-template", digest(raw_template))
    record["payload_digests"] = [profile.template_sha256]
    manifest = dict(
        artifacts=[
            dict(
                artifact_id=profile.template_artifact_id,
                kind="policy",
                digest_kind="blob",
                digest=profile.template_sha256,
            )
        ]
    )
    loader = SimpleNamespace(
        transport_bytes=canonical_json(
            dict(bytes=dict(raw_manifest=base64.b64encode(canonical_json(manifest)).decode()))
        )
    )
    imported = SimpleNamespace(
        record=record,
        canonical_bytes=canonical_json(record),
        project_model_publications=(entry, other),
        loader_inputs=loader,
        artifact_bytes_by_id=((profile.template_artifact_id, raw_template),),
    )
    mappings = tuple(
        dict(
            declaration=row,
            expected_active_revision=None,
            expected_active_publication_id=None,
            qualification_valid_until="2030-01-01T00:00:45.000000Z",
            mapping_kind="new_or_changed",
        )
        for row in sorted(imported.project_model_publications, key=producer._key)
    )
    return imported, reference, profile, raw_template, value["gateway"], mappings


def test_derivation_binds_exact_complete_scopes_candidate_originals_and_cutoff():
    imported, reference, profile, raw_template, gateway, mappings = materials()
    result = producer._derive(imported, None, reference, profile, raw_template, gateway, mappings)
    value = result.record
    assert value["whole_publication"] == dict(
        expected_active_digest=None,
        expected_active_generation=None,
        expected_active_publication_id=None,
        mapping_sha256=digest(canonical_json(list(mappings))),
        affected_scopes_sha256=digest(
            canonical_json([["tenant", "another"], ["tenant", "project"]])
        ),
        mapping_count=2,
        affected_scope_count=2,
    )
    assert value["original"]["import_sha256"] == digest(imported.canonical_bytes)
    assert value["context_sha256"] == digest(reference[2])
    assert value["template"] == dict(
        artifact_id=profile.template_artifact_id, sha256=digest(raw_template)
    )
    assert value["execution_cutoff"] == "2030-01-01T00:00:45.000000Z"
    assert value["budget"] == template()["budget"]
    assert (
        producer._derive(imported, None, reference, profile, raw_template, gateway, mappings)
        == result
    )


@pytest.mark.parametrize(
    "fault",
    (
        "missing-candidate",
        "candidate",
        "revision",
        "settings",
        "source-pins",
        "duplicate",
        "removed-active",
        "reordered",
        "incomplete",
    ),
)
def test_derivation_rejects_candidate_scope_and_mapping_drift(fault):
    imported, reference, profile, raw_template, gateway, mappings = materials()
    active = None
    first = imported.project_model_publications[0]
    if fault == "missing-candidate":
        first["configuration_id"] = "foreign"
    elif fault == "candidate":
        first["candidate_digest"] = "c" * 64
    elif fault == "revision":
        first["configuration_revision"] += 1
    elif fault == "settings":
        first["settings"] = {"connection_id": "foreign"}
    elif fault == "source-pins":
        first["source_pins"] = {"connection_revision": 2}
    elif fault == "duplicate":
        imported.project_model_publications += (first,)
    elif fault == "removed-active":
        active = SimpleNamespace(
            project_model_publications=({**first, "configuration_id": "removed"},)
        )
    elif fault == "reordered":
        mappings = tuple(reversed(mappings))
    else:
        mappings = mappings[:1]
    with pytest.raises(ValueError):
        producer._derive(imported, active, reference, profile, raw_template, gateway, mappings)


@pytest.mark.parametrize("fault", (None, "membership", "digest", "duplicate", "body", "kind"))
def test_template_requires_exact_retained_manifest_and_original_bytes(fault):
    imported, _, profile, raw, _, _ = materials()
    if fault == "membership":
        imported.record["payload_digests"] = []
    elif fault == "digest":
        profile = PublicationProfile(profile.template_artifact_id, "f" * 64)
    elif fault == "duplicate":
        imported.artifact_bytes_by_id += imported.artifact_bytes_by_id
    elif fault == "body":
        imported.artifact_bytes_by_id = ((profile.template_artifact_id, b"{}"),)
    elif fault == "kind":
        manifest = dict(
            artifacts=[
                dict(
                    artifact_id=profile.template_artifact_id,
                    kind="provider",
                    digest_kind="blob",
                    digest=profile.template_sha256,
                )
            ]
        )
        imported.loader_inputs.transport_bytes = canonical_json(
            dict(bytes=dict(raw_manifest=base64.b64encode(canonical_json(manifest)).decode()))
        )
    if fault:
        with pytest.raises(ValueError):
            producer._template(imported, profile)
    else:
        assert producer._template(imported, profile) == raw


class PlanRows:
    """Inert original-row bookkeeping only; no connection/SQL authority claim."""

    def __init__(self):
        self.prior = None
        self.inserts = 0

    def execute(self, statement, values):
        if statement.startswith("INSERT"):
            self.inserts += 1
            self.prior = values[3:]
        else:
            assert statement.startswith("SELECT") and statement.endswith("FOR UPDATE")
        return SimpleNamespace(fetchone=lambda: self.prior)


@pytest.mark.parametrize(
    "path",
    (
        ("original", "desired_generation"),
        ("original", "import_sha256"),
        ("original", "policy_sha256"),
        ("original", "review_evidence_id"),
        ("whole_publication", "expected_active_digest"),
        ("whole_publication", "mapping_sha256"),
        ("whole_publication", "affected_scopes_sha256"),
        ("gateway", "boot_id"),
        ("template", "sha256"),
        ("context_sha256",),
        ("candidate_digest",),
        ("expires_at",),
        ("execution_cutoff",),
        ("budget", "max_model_calls"),
    ),
)
def test_existing_plan_replay_never_chooses_new_publication_or_renews_cutoff(path, monkeypatch):
    # Inert SQL bookkeeping behind a synthetic seam; actual persistence remains
    # unavailable and is tested without this seam below. This is not admission.
    connection = PlanRows()
    owner, lease, change = SimpleNamespace(_opened_connection=connection), object(), object()
    pending = SimpleNamespace(plan=None, template_raw=None)
    monkeypatch.setattr(producer, "_original_owner", lambda *_: None)
    monkeypatch.setattr(producer, "_assert_change", lambda *_: None)
    monkeypatch.setattr(producer, "_pending_admission", lambda *_: pending)
    plan = PublicationPlan(canonical_json(document()))
    raw_template = canonical_json(template())
    pending.plan, pending.template_raw = plan, raw_template
    producer._store(owner, lease, change, plan, raw_template)
    producer._store(owner, lease, change, plan, raw_template)
    assert connection.inserts == 1
    value = plan.record
    target = value
    for key in path[:-1]:
        target = target[key]
    old = target[path[-1]]
    if path[-1] == "expires_at":
        new = "2030-01-01T00:02:00.000000Z"
    elif path[-1] == "execution_cutoff":
        new = "2030-01-01T00:00:51.000000Z"
    elif old is None or (type(old) is str and len(old) == 64):
        new = "f" * 64
    elif type(old) is int:
        new = old + 1
    else:
        new = "changed"
    target[path[-1]] = new
    if path == ("whole_publication", "expected_active_digest"):
        value["whole_publication"].update(
            expected_active_generation=1, expected_active_publication_id="prior"
        )
    altered = PublicationPlan(canonical_json(value))
    pending.plan = altered
    with pytest.raises(ValueError, match="publication_original_changed"):
        producer._store(owner, lease, change, altered, raw_template)
    assert connection.inserts == 1


def test_source_admission_gate_prevents_even_the_first_plan_sql_statement():
    class Trap:
        def execute(self, *args):
            pytest.fail("Publication persistence touched SQL without activate source admission")

    with pytest.raises(ValueError):
        producer._store(
            Trap(),
            object(),
            object(),
            PublicationPlan(canonical_json(document())),
            canonical_json(template()),
        )


def test_private_activate_admission_also_refuses_before_any_sql():
    from ai_support.model_configurations.publication_admission import _capture_operation

    with pytest.raises(ValueError):
        _capture_operation(object(), object(), object(), object(), object(), "configuration", {})


def test_every_affected_project_rechecks_current_publisher_and_credentials(monkeypatch):
    _, reference, _, _, _, _ = materials()
    scopes = (("tenant", "another"), ("tenant", "project"))
    rows = {
        scope: SimpleNamespace(
            current_session=SimpleNamespace(principal_id="human"),
            project_permissions={"project.models.manage"},
        )
        for scope in scopes
    }
    seen = []
    monkeypatch.setattr(
        producer,
        "lock_project_authorities",
        lambda connection, publisher, actual: seen.append(actual) or rows,
    )
    assert producer._authorities(None, None, scopes, reference) == rows
    assert seen == [scopes]
    rows[scopes[0]].current_session.principal_id = "different"
    with pytest.raises(ValueError, match="publication_publisher_changed"):
        producer._authorities(None, None, scopes, reference)


def test_public_interface_has_no_connection_plan_authority_or_callback_parameters():
    assert tuple(inspect.signature(producer.PublicationOriginalControl.prepare).parameters) == (
        "self",
        "raw_selector",
        "cancel_event",
    )
    with pytest.raises(ValueError):
        producer.PublicationOriginalControl(
            object(),
            domain=object(),
            profile=object(),
            origin="https://example.invalid",
            approvals=b"{}",
        )


@pytest.mark.parametrize(
    "fault",
    (
        None,
        "principal",
        "session",
        "kind",
        "state",
        "sent",
        "scope",
        "candidate",
        "revision",
        "context",
        "time",
    ),
)
def test_retained_operation_reader_binds_exact_session_context_and_candidate(fault):
    """Inert row projection exercises validation only, not retained SQL authority."""
    from tests.unit.test_model_qualification_authority import operation_fixture

    context, record = operation_fixture()
    record["kind"] = "activate"
    context["authority"]["principal_id"] = "human"
    principal, session, sent = "human", "a" * 64, None
    selector = dict(tenant_id="tenant", application_project_id="project", operation_id="operation")
    if fault == "principal":
        principal = "other"
    elif fault == "session":
        session = "A" * 64
    elif fault == "kind":
        record["kind"] = "probe"
    elif fault == "state":
        record["state"] = "failed"
    elif fault == "sent":
        sent = datetime.now(UTC)
    elif fault == "scope":
        record["tenant_id"] = "foreign"
    elif fault == "candidate":
        record["candidate_digest"] = "b" * 64
    elif fault == "revision":
        record["revision"] = 2
    elif fault == "context":
        context["authority"]["principal_id"] = "foreign"
    elif fault == "time":
        record["created_at"] = "2030-01-01T00:00:01Z"
    row = principal, session, canonical_json(context), record, sent
    statements = []

    def execute(statement, values):
        statements.append((statement, values))
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)
    if fault:
        with pytest.raises(ValueError):
            _operation_reference(connection, selector, lock=True)
    else:
        result = _operation_reference(connection, selector, lock=True)
        assert result == (*row[:3], canonical_json(record))
        assert statements[-1][0].endswith("FOR UPDATE")
        assert statements[-1][1] == ("tenant", "project", "operation")
        assert all(statement.startswith("SELECT") for statement, _ in statements)


def lifecycle(monkeypatch, tmp_path):
    """Synthetic custody/authentication; real owned _run/to_thread/join behavior."""
    retained = []
    lineage = SimpleNamespace(
        end=monotonic() + 10,
        journal=SimpleNamespace(end=monotonic() + 10),
        before_effect=lambda: None,
        owners=SimpleNamespace(retain=retained.append),
        originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db")),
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
    monkeypatch.setattr(producer, "_original_owner", lambda value: value._local())
    monkeypatch.setattr(producer, "validate_payload", lambda value: value)
    domain = object.__new__(ActualDomain)
    domain.pool = SimpleNamespace(binding={})
    profile = PublicationProfile("template", "a" * 64)
    return actual, producer.PublicationOriginalControl(
        actual, domain=domain, profile=profile, origin="https://example.invalid", approvals=b"{}"
    )


@pytest.mark.parametrize("after_commit", (False, True))
def test_cancellation_joins_actual_thread_and_preserves_uncertain_commit(
    monkeypatch, tmp_path, after_commit
):
    entered, release, finished = Event(), Event(), Event()
    observed = {"committed": False}

    async def run():
        actual, selected = lifecycle(monkeypatch, tmp_path)

        def transaction(call):
            call.thread = current_thread()
            selected._check(call)
            try:
                observed["committed"] = after_commit
                entered.set()
                assert release.wait(2)
                selected._check(call)
                observed["committed"] = True
            finally:
                finished.set()

        monkeypatch.setattr(selected, "_execute", transaction)
        raw = canonical_json(
            dict(tenant_id="tenant", application_project_id="project", operation_id="activation")
        )
        task = asyncio.create_task(selected.prepare(raw, actual._cancel))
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
        assert not actual._busy and not actual._workers and selected._call is None

    asyncio.run(run())
    assert finished.is_set() and observed["committed"] is after_commit


@pytest.mark.parametrize("fault", ("process", "thread", "loop", "closed", "cancel", "busy"))
def test_foreign_closed_or_busy_owner_refuses_before_dispatch(monkeypatch, tmp_path, fault):
    async def run():
        actual, selected = lifecycle(monkeypatch, tmp_path)
        if fault == "process":
            selected._pid = -1
        elif fault == "thread":
            selected._thread = object()
        elif fault == "loop":
            selected._loop = object()
        elif fault == "closed":
            actual._active = False
        elif fault == "cancel":
            actual._cancel.set()
        else:
            selected._call = object()
        expected = RuntimeError if fault == "cancel" else ValueError
        with pytest.raises(expected):
            await selected.prepare(
                canonical_json(
                    dict(
                        tenant_id="tenant",
                        application_project_id="project",
                        operation_id="activation",
                    )
                ),
                actual._cancel,
            )
        assert not actual._workers and not actual._busy

    asyncio.run(run())


@pytest.mark.parametrize("expired_after_lock", (False, True))
def test_original_transaction_orders_authority_before_continuation_and_rolls_back_after_wait(
    monkeypatch, expired_after_lock
):
    """Synthetic SQL/authority seams exercise the real orchestration, not admission."""
    imported, reference, profile, raw, gateway, mappings = materials()
    events = []

    class Connection:
        closed = False
        info = SimpleNamespace(transaction_status=producer.TransactionStatus.IDLE)

        @contextmanager
        def transaction(self):
            events.append("transaction")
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

        def execute(self, statement, values):
            assert statement.startswith("SELECT recovery_generation")
            return SimpleNamespace(fetchone=lambda: ("recovery",))

    connection = Connection()
    owner = SimpleNamespace(
        _current_source_connection=None, _current_source_lease=None, _current_source_prephase=None
    )
    control = object.__new__(producer.PublicationOriginalControl)
    control._owner, control._domain, control._profile = (
        owner,
        SimpleNamespace(pool=SimpleNamespace(binding={})),
        profile,
    )
    monkeypatch.setattr(control, "_check", lambda call: None)
    monkeypatch.setattr(producer, "psycopg", SimpleNamespace(Connection=Connection))
    payload = dict(
        binding={},
        origin=dict(identity=dict(deployment_id="deployment", environment_id="environment")),
    )
    phase = SimpleNamespace(payload=canonical_json(payload))
    monkeypatch.setattr(producer, "validate_payload", lambda value: value)
    monkeypatch.setattr(
        producer, "_enter_foundation", lambda value: events.append("foundation") or phase
    )
    monkeypatch.setattr(
        producer, "_assert_foundation", lambda *args: events.append("foundation-recheck")
    )
    monkeypatch.setattr(
        producer, "_continue_current", lambda *args: events.append("continuation") or phase
    )
    monkeypatch.setattr(
        producer,
        "_operation_reference",
        lambda *args, lock=False: (
            events.append("operation-lock" if lock else "operation-read") or reference
        ),
    )
    monkeypatch.setattr(producer, "_publisher", lambda *args: object())
    monkeypatch.setattr(
        producer,
        "_head",
        lambda *args, **kwargs: pytest.fail("Replay must not consult today's desired head"),
    )
    monkeypatch.setattr(producer, "_read_imported_configuration", lambda *args, **kwargs: imported)
    monkeypatch.setattr(producer, "_read_active_configuration", lambda *args, **kwargs: None)
    from ai_support.deployment_control import publication_source_originals as originals

    retained_plan = producer._derive(imported, None, reference, profile, raw, gateway, mappings)
    monkeypatch.setattr(originals, "_retained_plan", lambda *args: (retained_plan, raw))
    monkeypatch.setattr(originals, "_retained_imports", lambda *args: (imported, None))
    monkeypatch.setattr(originals, "_reconstruct", lambda *args: events.append("originals"))
    monkeypatch.setattr(producer, "_replay_source", lambda *args: events.append("source-replay"))
    monkeypatch.setattr(
        producer, "_authorities", lambda *args: events.append("human-project-authority")
    )
    monkeypatch.setattr(producer, "lock_platform", lambda *args: events.append("platform"))
    monkeypatch.setattr(producer, "_pair", lambda *args: "present")
    monkeypatch.setattr(producer, "_require_unsealed", lambda *args: None)
    monkeypatch.setattr(producer, "_guard", lambda *args: events.append("deployment"))
    monkeypatch.setattr(
        producer, "lock_gateway", lambda *args, **kwargs: events.append("gateway") or gateway
    )
    monkeypatch.setattr(
        producer,
        "prepare_publication_mappings",
        lambda *args: events.append("connection-model") or mappings,
    )
    monkeypatch.setattr(producer, "_store", lambda *args: events.append("plan-store"))
    monkeypatch.setattr(producer, "_clock", lambda *args: datetime(2030, 1, 1, tzinfo=UTC))
    monkeypatch.setattr(producer, "_clear_prephase", lambda *args: events.append("clear"))

    def current(*args):
        events.append("current-deadline-recheck")
        if expired_after_lock:
            raise ValueError("original deadline elapsed during lock wait")

    monkeypatch.setattr(producer, "_assert_current", current)
    call = producer._Call(
        None,
        connection,
        dict(tenant_id="tenant", application_project_id="project", operation_id="activation"),
    )
    if expired_after_lock:
        with pytest.raises(ValueError, match="original deadline"):
            control._execute(call)
        assert "plan-store" not in events and events[-2:] == ["rollback", "clear"]
    else:
        result = control._execute(call)
        assert result.record["operation_id"] == "activation"
        order = (
            "foundation",
            "human-project-authority",
            "continuation",
            "platform",
            "deployment",
            "operation-lock",
            "originals",
            "source-replay",
            "commit",
            "clear",
        )
        assert [events.index(name) for name in order] == sorted(
            events.index(name) for name in order
        )
        assert events.count("current-deadline-recheck") >= 3
    assert owner._current_source_connection is None and owner._current_source_lease is None


@pytest.mark.parametrize("fault", (None, "between", "second-tail", "authority", "expiry", "cancel"))
def test_request_entry_has_two_sections_one_commit_and_rolls_back_every_partial_write(
    monkeypatch, fault
):
    """Actual controller/operation/plan writers with inert SQL and authority seams.

    Transaction snapshots are test bookkeeping, not PG, enrollment or Human
    authority. Real-source custody and joined thread controls are tested apart.
    """
    from starlette.requests import Request

    from ai_support.deployment_control import c10_source_delta, domain_enrollment_authority

    imported, reference, profile, raw, gateway, mappings = materials()
    events = []

    class Connection:
        closed = False
        info = SimpleNamespace(transaction_status=producer.TransactionStatus.IDLE)

        def __init__(self):
            self.rows = {}

        @contextmanager
        def transaction(self):
            before = copy.deepcopy(self.rows)
            events.append("begin")
            try:
                yield
            except BaseException:
                self.rows = before
                events.append("rollback")
                raise
            else:
                events.append("commit")

        @contextmanager
        def cursor(self, **kwargs):
            yield self

        def execute(self, statement, values):
            value = None
            if statement.startswith("SELECT recovery_generation"):
                value = ("recovery",)
            elif statement.startswith("SELECT response"):
                value = (self.rows["receipt"][1],) if "receipt" in self.rows else None
            elif statement.startswith("SELECT record,"):
                value = self.rows.get("plan")
            elif statement.startswith("INSERT INTO aep.configuration_verification_plans"):
                assert "operation" in self.rows and "receipt" in self.rows
                self.rows["plan"] = values[3:]
                events.append("plan")
            elif statement.startswith("INSERT INTO aep.project_model_operations"):
                self.rows["operation"] = values
                events.append("operation")
            else:
                assert statement.startswith("SELECT set_config")
            return SimpleNamespace(fetchone=lambda: value)

    connection = Connection()
    owner = type("InertOwner", (), {})()
    owner._opened_connection = connection
    owner._current_source_connection = owner._current_source_lease = (
        owner._current_source_prephase
    ) = None
    owner._cancel = Event()
    request = Request(
        dict(
            type="http",
            method="POST",
            path="/v1/tenants/tenant/projects/project/model-configurations/model/activate",
            scheme="https",
            server=("example.invalid", 443),
            query_string=b"",
            headers=[
                (b"origin", b"https://example.invalid"),
                (b"x-csrf-token", b"csrf"),
                (b"idempotency-key", b"same-original-0001"),
                (b"content-type", b"application/json"),
            ],
        )
    )
    view = dict(
        tenant_id="tenant",
        principal_id="human",
        project_permissions={"permissions": ["project.models.manage"]},
    )
    authority = SimpleNamespace(
        current_session=SimpleNamespace(principal_id="human"),
        project_permissions={"project.models.manage"},
    )

    class Domain:
        pool = SimpleNamespace(binding={})

        def request_session(self, *_):
            return "tenant", "token"

        def current_project_authority(self, *_):
            return authority

        def csrf(self, *_):
            return "csrf"

        def contract_identity(self, *_):
            pass

        def session_view(self, *_):
            return view

        def mutation(self, *_):
            return "same-original-0001"

        def lookup_admission(
            self, connection, session, key, operation, target, body, *, validate_after_lock
        ):
            validate_after_lock()
            return digest(
                canonical_json(dict(operation=operation, target=target, body=body))
            ), connection.rows.get("receipt")

        def admitted(
            self, connection, session, key, operation, target, body, produce, *, validate_after_lock
        ):
            sha, prior = self.lookup_admission(
                connection,
                session,
                key,
                operation,
                target,
                body,
                validate_after_lock=validate_after_lock,
            )
            assert prior is None
            result = (*produce(sha), datetime(2030, 1, 2, tzinfo=UTC))
            connection.rows["receipt"] = result
            events.append("receipt")
            return result

    control = object.__new__(producer.PublicationOriginalControl)
    control._owner, control._domain, control._profile = owner, Domain(), profile
    control._origin, control._approvals = "https://example.invalid", b"{}"
    monkeypatch.setattr(control, "_check", lambda call: None)
    monkeypatch.setattr(producer, "psycopg", SimpleNamespace(Connection=Connection))
    payload = dict(
        binding={},
        origin=dict(identity=dict(deployment_id="deployment", environment_id="environment")),
    )
    phase = SimpleNamespace(payload=canonical_json(payload))
    monkeypatch.setattr(producer, "validate_payload", lambda value: value)
    monkeypatch.setattr(producer, "_enter_foundation", lambda *_: phase)
    monkeypatch.setattr(producer, "_assert_foundation", lambda *_: None)
    monkeypatch.setattr(producer, "_continue_current", lambda *_: phase)
    monkeypatch.setattr(producer, "_clear_prephase", lambda *_: None)
    monkeypatch.setattr(
        producer, "PublisherAdmission", SimpleNamespace(restore=lambda *_: object())
    )
    monkeypatch.setattr(
        producer,
        "_head",
        lambda *_, **__: dict(
            desired_generation=2,
            recovery_generation="recovery",
            policy_sha256=imported.record["policy_sha256"],
        ),
    )
    monkeypatch.setattr(producer, "_read_imported_configuration", lambda *_, **__: imported)
    monkeypatch.setattr(producer, "_read_active_configuration", lambda *_, **__: None)
    for name in ("lock_platform", "_require_unsealed", "_guard"):
        monkeypatch.setattr(producer, name, lambda *_: None)
    monkeypatch.setattr(producer, "_pair", lambda *_: "present")
    monkeypatch.setattr(producer, "lock_gateway", lambda *_, **__: gateway)
    monkeypatch.setattr(producer, "prepare_publication_mappings", lambda *_: mappings)
    monkeypatch.setattr(producer, "_prepare_operation", lambda *_: reference)
    monkeypatch.setattr(producer, "_capture_current", lambda *_: object())
    monkeypatch.setattr(
        producer, "_source_plan", lambda change, identity, action, plan, after: action
    )
    monkeypatch.setattr(producer, "_original_owner", lambda *_: None)
    monkeypatch.setattr(domain_enrollment_authority, "_original_owner", lambda *_: None)
    monkeypatch.setattr(c10_source_delta, "_assert_change", lambda *_: None)
    monkeypatch.setattr(producer, "_assert_change", lambda *_: None)

    late = {"expired": False}

    def authorities(*_):
        if len(connection.rows.get("tails", [])) == 2 and fault == "authority":
            raise ValueError("authority expired after wait")
        if len(connection.rows.get("tails", [])) == 2 and fault == "expiry":
            late["expired"] = True
        return {("tenant", "project"): authority, ("tenant", "another"): authority}

    def current(*_):
        if owner._cancel.is_set():
            raise asyncio.CancelledError

    def clock(*_):
        return datetime(
            2031 if late["expired"] else 2030,
            1,
            1,
            tzinfo=UTC,
        )

    monkeypatch.setattr(producer, "lock_project_authorities", authorities)
    monkeypatch.setattr(producer, "_assert_current", current)
    monkeypatch.setattr(producer, "_clock", clock)
    sections = []

    @contextmanager
    def section(*_):
        sections.append(len(sections) + 1)
        if len(sections) == 2 and fault == "between":
            raise ValueError("between sections")
        with connection.transaction():
            yield SimpleNamespace(stored=SimpleNamespace(head=b"enrolled"))

    def persist(owner, lease, transition, change):
        if transition == "plan" and fault == "second-tail":
            raise ValueError("second tail refused")
        connection.rows.setdefault("tails", []).append(transition)
        if transition == "admit" and fault == "cancel":
            owner._cancel.set()

    monkeypatch.setattr(producer, "_source_change_current", section)
    monkeypatch.setattr(producer.storage, "_persist_current", persist)
    call = producer._Call(
        None,
        connection,
        dict(tenant_id="tenant", application_project_id="project"),
        request=request,
        configuration="model",
        command=dict(expected_revision=1, candidate_digest="1" * 64),
        token="token",
        target=request.url.path,
    )
    if fault:
        with pytest.raises((ValueError, asyncio.CancelledError)):
            control._execute_admission(call)
        assert connection.rows == {} and events[-1] == "rollback"
    else:
        result = control._execute_admission(call)
        assert result[0] == 202 and connection.rows["tails"] == ["admit", "plan"]
        assert set(connection.rows) == {"operation", "receipt", "plan", "tails"}
        assert sections == [1, 2] and events[-1] == "commit"
    assert owner not in producer._PENDING and call.change is None
    assert owner._current_source_connection is owner._current_source_lease is None
