"""Private observation admission and exact-history selection; no runtime proof."""

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from starlette.exceptions import HTTPException

from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.native_profiles import change_reviews as owner
from ai_support.native_profiles import review_evidence


@pytest.fixture
def observation(monkeypatch):
    events = []
    connection = object()
    scope = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "deployment_id": "deployment",
        "environment_id": "production",
    }
    binding = {"database": "original"}
    domain = SimpleNamespace(pool=SimpleNamespace(binding=binding))
    schema, draft, retained, result = {}, object(), object(), object()
    controls = SimpleNamespace(
        deny_at=None, checks=0, missing=None, captures=0, deny_final=False, change_identity=False
    )

    def check(actual):
        assert actual is connection
        controls.checks += 1
        events.append("authority")
        if controls.checks == controls.deny_at:
            raise HTTPException(403)

    def capture(actual_domain, actual_request, tenant, project, *, _bounded):
        assert actual_domain is domain and actual_request is request
        assert (tenant, project) == ("tenant", "project") and _bounded is True
        controls.captures += 1
        events.append("admission")
        if controls.captures == 2 and controls.deny_final:
            raise HTTPException(403)
        return SimpleNamespace(
            check=check, identity=controls.captures if controls.change_identity else 1
        )

    async def refresh():
        events.append("refresh")

    @contextmanager
    def original_transaction():
        events.append("original-enter")
        try:
            yield connection
        finally:
            events.append("original-exit")

    @contextmanager
    def tenant_transaction(actual, **kwargs):
        assert actual is connection
        assert kwargs == {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "principal_id": "session-resolution",
        }
        yield
        events.append("tenant-exit")

    def metadata(actual, **kwargs):
        assert actual is connection
        assert kwargs == {"scope": scope, "change_id": "change", "revision": 7}
        events.append("metadata")
        return None if controls.missing == "draft" else SimpleNamespace(metadata_sha256="a" * 64)

    def hydrate(actual, **kwargs):
        assert actual is connection
        assert kwargs == {
            "scope": scope,
            "change_id": "change",
            "revision": 7,
            "expected_metadata_sha256": "a" * 64,
            "schema": schema,
        }
        events.append("hydrate")
        return draft

    def evidence(actual, **kwargs):
        assert actual is connection
        assert kwargs == {**scope, "evidence_artifact_id": "evidence"}
        events.append("evidence")
        return None if controls.missing == "evidence" else retained

    def compare(actual_draft, actual_retained, *, schema):
        assert actual_draft is draft and actual_retained is retained
        events.append("compare")
        return result

    request = object()
    original = SimpleNamespace(
        _local=lambda: events.append("local"),
        _refresh=refresh,
        _original_transaction=original_transaction,
    )
    monkeypatch.setattr(
        owner, "_inputs", lambda *args: ({"binding": binding}, {}, scope, (), schema)
    )
    monkeypatch.setattr(owner, "_Admission", SimpleNamespace(capture=capture))
    monkeypatch.setattr(owner, "tenant_transaction", tenant_transaction)
    monkeypatch.setattr(owner, "_read_metadata", metadata)
    monkeypatch.setattr(owner, "_hydrate_revision", hydrate)
    monkeypatch.setattr(owner, "_read_project_evidence", evidence)
    monkeypatch.setattr(owner, "_compare_configuration_change_review", compare)
    arguments = {
        "domain": domain,
        "request": request,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "change_id": "change",
        "revision": 7,
        "evidence_artifact_id": "evidence",
    }
    return SimpleNamespace(
        original=original, arguments=arguments, result=result, events=events, controls=controls
    )


def test_exact_history_uses_one_original_connection_and_no_current_head(observation):
    actual = asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert actual is observation.result
    assert observation.controls.checks == 6
    assert observation.controls.captures == 2
    assert observation.events.index("original-exit") < len(observation.events) - 3
    selected = [
        event for event in observation.events if event not in {"authority", "local", "admission"}
    ]
    assert selected == [
        "refresh",
        "original-enter",
        "metadata",
        "hydrate",
        "evidence",
        "compare",
        "tenant-exit",
        "original-exit",
    ]


def test_authority_expiry_at_original_exit_prevents_return(observation):
    observation.controls.deny_final = True
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert observation.events[-2:] == ["local", "admission"]
    assert "original-exit" in observation.events


def test_final_admission_cannot_switch_session_identity(observation):
    observation.controls.change_identity = True
    with pytest.raises(ValueError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "original-exit" in observation.events


@pytest.mark.parametrize("boundary", range(1, 7))
def test_current_authority_loss_prevents_return_at_each_read_or_exit(observation, boundary):
    observation.controls.deny_at = boundary
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize("missing", ["draft", "evidence"])
def test_missing_scoped_history_never_reaches_comparison(observation, missing):
    observation.controls.missing = missing
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 404
    assert "compare" not in observation.events
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize("revision", [None, True, False, 0, -1, 1.0, "1", 2**53])
def test_explicit_revision_refuses_before_custody_refresh(observation, revision):
    with pytest.raises(ValueError):
        asyncio.run(
            owner._observe(observation.original, **(observation.arguments | {"revision": revision}))
        )
    assert observation.events == []


def test_fixed_original_method_accepts_identifiers_not_detached_evidence(monkeypatch):
    calls = []

    async def invoke(operation):
        return await operation()

    async def observe(actual_owner, **kwargs):
        calls.append((actual_owner, kwargs))
        return "observed"

    monkeypatch.setattr(owner, "_observe", observe)
    original = SimpleNamespace(_invoke=invoke)
    arguments = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        change_id="change",
        revision=7,
        evidence_artifact_id="evidence",
    )
    assert (
        asyncio.run(
            _ConfigurationDatabase.observe_configuration_change_review(original, **arguments)
        )
        == "observed"
    )
    assert calls == [(original, arguments)]
    with pytest.raises(TypeError):
        asyncio.run(
            _ConfigurationDatabase.observe_configuration_change_review(
                original, **arguments, retained=object()
            )
        )


def test_transaction_local_evidence_read_refuses_idle_connection():
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
    with pytest.raises(review_evidence.ProjectConfigurationEvidenceError):
        review_evidence._read_project_evidence(
            connection,
            tenant_id="tenant",
            application_project_id="project",
            deployment_id="deployment",
            environment_id="production",
            evidence_artifact_id="evidence",
        )
