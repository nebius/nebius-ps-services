"""Operation/source binding controls; fake SQL is not native authority proof."""

import asyncio
import copy
import importlib.util
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations import qualification_store as operation_owner
from ai_support.model_configurations.policy import (
    digest,
    load_approvals,
    resolve_settings,
    source_pins,
)
from ai_support.model_configurations.qualification_store import reconstruct_approvals
from ai_support.model_configurations.service import ModelConfigurations

_spec = importlib.util.spec_from_file_location(
    "draft_fixture", Path(__file__).with_name("test_project_model_configurations.py")
)
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)
settings, startup = _fixture.settings, _fixture.startup


def test_all_approval_rows_and_order_recover_exact_original_canonical_document():
    profile, approvals = startup()
    snapshot = load_approvals(approvals, profile, ContractRegistry())
    raw = reconstruct_approvals(snapshot, digest(approvals))
    assert raw == canonical_json(approvals)
    assert len(strict_json(raw)["approvals"]) == 8


@pytest.mark.parametrize(
    "change", ["drop", "reverse", "duplicate", "scope", "profile", "hash", "extra", "rows-type"]
)
def test_lossless_reconstitution_refuses_synthesized_or_drifted_policy(change):
    profile, approvals = startup()
    snapshot = strict_json(load_approvals(approvals, profile, ContractRegistry()))
    if change == "drop":
        snapshot["admitted"].pop()
    elif change == "reverse":
        snapshot["admitted"].reverse()
    elif change == "duplicate":
        snapshot["admitted"].append(copy.deepcopy(snapshot["admitted"][0]))
    elif change == "scope":
        snapshot["admitted"][0]["approval"]["tenant_id"] = "foreign"
    elif change == "profile":
        snapshot["deployment_profile_sha256"] = "0" * 64
    elif change == "hash":
        snapshot["approval_policy_sha256"] = "0" * 64
    elif change == "extra":
        snapshot["approved"] = True
    else:
        snapshot["admitted"] = {}
    with pytest.raises(ValueError):
        reconstruct_approvals(canonical_json(snapshot), digest(approvals))


class Result:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class DraftDB:
    def __init__(
        self, approvals, *, revision=1, environment="environment", connection_state="draft"
    ):
        self.statements = []
        self.connection_locked = False
        self.connection_state = connection_state
        self.revision, self.environment = revision, environment
        self.connection = {
            "name": "synthetic",
            "environment_id": "environment",
            "provider_profile_id": "provider",
            "provider_metadata": {
                "kind": "self_hosted",
                "locality": "local",
                "budget_owner_ref": "budget",
            },
        }
        policy, binding = resolve_settings(
            approvals, settings(), tenant="tenant", project="project", environment="environment"
        )
        self.pins = source_pins(
            policy,
            tenant="tenant",
            project="project",
            environment="environment",
            settings=settings(),
            connection=(1, self.connection, "credential"),
            binding_digest=binding,
        )

    def execute(self, query, params=()):
        self.statements.append((query, params))
        if query.startswith("SELECT environment_id"):
            return Result(("environment",))
        if query.startswith("SELECT revision,state FROM aep.model_connections"):
            self.connection_locked = True
            return Result((1, self.connection_state))
        if query.startswith("SELECT settings,credential_connection_id"):
            return Result((self.connection, "credential"))
        if query.startswith("SELECT revision,environment_id,active_revision"):
            if not self.connection_locked:
                raise AssertionError("model head acquired before connection")
            return Result((self.revision, self.environment, 1, "draft", 5))
        if query.startswith("SELECT source_pins"):
            return Result((self.pins,))
        return Result()


def draft_service(**db_options):
    profile, approvals = startup()
    registry = ContractRegistry()
    snapshot = load_approvals(approvals, profile, registry)
    db = DraftDB(snapshot, **db_options)
    service = ModelConfigurations(
        db,
        SimpleNamespace(registry=registry),
        {
            "tenant_id": "tenant",
            "project_permissions": {
                "permissions": ["project.models.manage", "project.credentials.manage"]
            },
        },
        "project",
        snapshot,
    )
    return db, service


def test_revision_locks_connection_before_model_and_preserves_active_revision():
    db, service = draft_service()
    status, record, _ = service.save(
        {"settings": settings(), "expected_revision": 1}, "configuration"
    )
    assert status == 200 and record["revision"] == 2 and record["active_revision"] == 1
    assert record["credential_generation"] == 5
    locks = [query for query, _ in db.statements if "FOR SHARE" in query or "FOR UPDATE" in query]
    assert "model_connections" in locks[0] and "project_model_configurations" in locks[1]
    assert len([query for query, _ in db.statements if query.startswith("INSERT")]) == 1


@pytest.mark.parametrize("change", [{"revision": 2}, {"environment": "foreign"}])
def test_post_connection_wait_rechecks_exact_revision_and_immutable_scope(change):
    db, service = draft_service(**change)
    with pytest.raises(HTTPException) as error:
        service.save({"settings": settings(), "expected_revision": 1}, "configuration")
    assert error.value.status_code == 409
    assert not any(query.startswith(("INSERT", "UPDATE")) for query, _ in db.statements)


@pytest.mark.parametrize("state", ["disabled", "revoked"])
def test_revision_rejects_closed_connection_before_model_lock_or_write(state):
    db, service = draft_service(connection_state=state)
    with pytest.raises(HTTPException) as error:
        service.save({"settings": settings(), "expected_revision": 1}, "configuration")
    assert error.value.status_code == 409
    assert not any(
        query.startswith(("SELECT revision,environment_id,active_revision", "INSERT", "UPDATE"))
        for query, _ in db.statements
    )


def operation_service(monkeypatch, *, credentials=False):
    captured = {
        "project_revision": {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "configuration_id": "model",
            "revision": 1,
            "candidate_digest": "a" * 64,
            "environment_id": "environment",
            "requires_credentials_manage": credentials,
        },
        "connection_revision": {},
        "approval_document": {},
    }
    monkeypatch.setattr(operation_owner, "capture_candidate", lambda *_: copy.deepcopy(captured))
    now = datetime.now(UTC)
    statements = []

    def execute(query, params=()):
        statements.append((query, params))
        if query == "SELECT clock_timestamp()":
            return Result((now,))
        assert query.startswith("INSERT INTO aep.project_model_operations")
        return Result()

    current = SimpleNamespace(
        principal_id="actor",
        authorization_revision=1,
        provider_id="provider",
        provider_revision=1,
        recovery_generation="recovery",
    )
    authority = SimpleNamespace(
        current_session=current,
        tenant_authorization_revision=1,
        project_authorization_revision=1,
        project_permissions=["project.models.manage"],
    )
    service = SimpleNamespace(
        db=SimpleNamespace(execute=execute),
        tenant="tenant",
        project="project",
        require=lambda permission: None,
        location=lambda identity: "/model-configurations/" + identity,
        domain=SimpleNamespace(
            registry=ContractRegistry(),
            current_project_authority=lambda *_args, **_kwargs: authority,
        ),
    )
    return operation_owner.ModelOperations(service, SimpleNamespace(cookies={})), statements


@pytest.mark.parametrize(
    "kind,expected,codes",
    [("validate", "succeeded", []), ("probe", "failed", ["qualification_unavailable"])],
)
def test_local_validation_and_missing_relay_are_distinct_durable_outcomes(
    monkeypatch, kind, expected, codes
):
    operations, statements = operation_service(monkeypatch)
    status, record, location = operations.admit(
        kind, "model", {"expected_revision": 1, "candidate_digest": "a" * 64}
    )
    assert status == 202 and record["state"] == expected and record["blocking_codes"] == codes
    assert location.endswith(record["operation_id"])
    writes = [query for query, _ in statements if query.startswith(("INSERT", "UPDATE"))]
    assert len(writes) == 1 and "project_model_operations" in writes[0]


def test_local_validation_rechecks_original_credential_narrowing_before_insertion(monkeypatch):
    operations, statements = operation_service(monkeypatch, credentials=True)
    with pytest.raises(HTTPException) as error:
        operations.admit(
            "validate", "model", {"expected_revision": 1, "candidate_digest": "a" * 64}
        )
    assert error.value.status_code == 403 and not statements


@pytest.mark.parametrize("appears_after_observation", [False, True])
def test_qualification_replay_precedes_fresh_candidate_even_after_observation_gap(
    monkeypatch, appears_after_observation
):
    """Inert transaction ordering only; this constructs no authentic C10 authority."""
    from ai_support.deployment_control import (
        configuration_publication,
        configuration_verification,
        registry,
    )
    from ai_support.domain import Domain
    from ai_support.model_configurations.qualification import decode_model_qualification
    from ai_support.model_configurations.qualification_publication import PublisherAdmission

    spec = importlib.util.spec_from_file_location(
        "q_codec_fixture", Path(__file__).with_name("test_model_qualification.py")
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    q = decode_model_qualification(canonical_json(fixture.qualification_record()))
    project = q.record["project_revision"]
    operation = {
        "context": {"project_revision": project, "authority": q.record["authority"]},
        "record": {"kind": "probe", "operation_id": "operation"},
    }
    lookups = []
    events = []

    class Database:
        def execute(self, query, params=()):
            if query.startswith("SELECT set_config"):
                return Result()
            assert query.startswith("SELECT qualification_bytes,")
            lookups.append(query)
            if appears_after_observation and len(lookups) == 1:
                return Result()
            return Result((q.canonical_bytes, q.digest))

    db = Database()
    binding = object()
    domain = object.__new__(Domain)
    authority = SimpleNamespace(
        current_session=SimpleNamespace(principal_id="principal"),
        project_permissions=["project.models.manage", "project.credentials.manage"],
    )
    monkeypatch.setattr(Domain, "current_project_authority", lambda *_args, **_kwargs: authority)
    admission = PublisherAdmission(domain, "tenant", "a" * 64)
    owner = object.__new__(configuration_verification.VerificationAttemptOwner)
    owner._connection = db
    owner._binding = binding
    owner._admission = admission
    monkeypatch.setattr(
        type(owner), "read_model_probe_operation", lambda *_args, **_kwargs: operation
    )
    monkeypatch.setattr(type(owner), "read_model_probe_plan", lambda *_args, **_kwargs: object())

    @dataclass
    class Lifecycle:
        quiescent: bool = True

    def evidence(*_args, **_kwargs):
        events.append("observation")
        return SimpleNamespace(target_observation_bytes=b"{}"), Lifecycle()

    monkeypatch.setattr(type(owner), "read_model_probe_evidence", evidence)

    @contextmanager
    def transaction(*_args):
        events.append("transaction")
        yield

    monkeypatch.setattr(configuration_publication, "_transaction", transaction)
    monkeypatch.setattr(registry, "_guard", lambda *_args: events.append("guard"))
    monkeypatch.setattr(
        operation_owner, "_read_probe_operation", lambda *_args, **_kwargs: operation
    )

    def no_fresh_check(*_args, **_kwargs):
        raise AssertionError("Historical replay reached fresh-use check")

    monkeypatch.setattr(operation_owner, "recheck_probe_candidate", no_fresh_check)
    monkeypatch.setattr(registry, "_clock", no_fresh_check)
    monkeypatch.setattr(configuration_verification, "_read_completed_verification", no_fresh_check)
    result = operation_owner.record_model_qualification(
        db,
        binding,
        owner=owner,
        deployment_id=q.record["deployment_id"],
        environment_id=q.record["environment_id"],
        verification_id=q.record["grant"]["verification_id"],
        reservation_id=q.record["reservation"]["reservation_id"],
        operation_id="operation",
    )
    assert result.canonical_bytes == q.canonical_bytes
    assert len(lookups) == (2 if appears_after_observation else 1)
    assert ("observation" in events) == appears_after_observation


@pytest.mark.parametrize(
    "kind,state,outcome",
    [
        ("probe", "accepted", "success"),
        ("probe", "accepted", "uncertain"),
        ("probe", "accepted", "cancel"),
        ("probe", "accepted", "denied"),
        ("probe", "failed", "success"),
        ("validate", "succeeded", "success"),
    ],
)
def test_public_relay_runs_only_after_commit_and_preserves_original_receipt(
    monkeypatch, kind, state, outcome
):
    """Inert route/transaction ordering; no transport, session or SQL qualification."""
    from starlette.requests import Request

    from ai_support.model_configurations import service
    from ai_support.model_configurations.qualification_relay import (
        QualificationRelay,
        QualificationRelayError,
    )

    events = []
    routes = {}
    active = False
    receipt = (202, {"operation_id": "original", "state": state}, "/original")

    class App:
        def get(self, path, **_kwargs):
            return self.post(path)

        def post(self, path, **_kwargs):
            def save(fn):
                routes[path] = fn
                return fn

            return save

    class Domain:
        @contextmanager
        def session(self, *_args, **_kwargs):
            nonlocal active
            active = True
            events.append("begin")
            try:
                yield object(), {"tenant_id": "tenant"}, None
            finally:
                active = False
                events.append("closed")

        def mutation(self, *_args):
            events.append("auth")
            return "key"

        def admitted(self, *_args):
            events.append("receipt")
            return receipt

    async def body(*_args):
        return {"expected_revision": 1, "candidate_digest": "a" * 64}

    def authorize(*_args):
        assert active
        events.append("original-rights")
        if outcome == "denied":
            raise HTTPException(403)

    monkeypatch.setattr(operation_owner.ModelOperations, "authorize", authorize)
    selectors = []

    async def execute(_self, **selection):
        assert not active and events[-1] == "closed"
        events.append("relay")
        selectors.append(selection)
        if outcome == "uncertain":
            raise QualificationRelayError()
        if outcome == "cancel":
            raise asyncio.CancelledError()
        return b'{"state":"succeeded"}'  # The transport response never replaces the receipt.

    monkeypatch.setattr(QualificationRelay, "execute", execute)
    service.install_routes(
        App(),
        Domain(),
        None,
        body=body,
        query=lambda _: None,
        output=lambda *_: None,
        admitted_response=lambda result: result,
        origin="https://aep.example.invalid",
        qualification_relay=object.__new__(QualificationRelay),
    )
    path = (
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations/{id}/"
        + kind
    )
    request = Request(
        {"type": "http", "method": "POST", "path": "/original", "headers": [], "query_string": b""}
    )

    def call():
        return asyncio.run(routes[path](request, "tenant", "project", "model"))

    if outcome == "cancel":
        with pytest.raises(asyncio.CancelledError):
            call()
    elif outcome == "denied":
        with pytest.raises(HTTPException) as error:
            call()
        assert error.value.status_code == 403
    else:
        assert call() is receipt
        if kind == "probe" and state == "accepted":
            assert call() is receipt
    assert not active
    expected = kind == "probe" and state == "accepted" and outcome != "denied"
    assert bool(selectors) == expected
    assert all(
        s
        == {"tenant_id": "tenant", "application_project_id": "project", "operation_id": "original"}
        for s in selectors
    )
