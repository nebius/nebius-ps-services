"""Modeled SQL/custody mechanics, never positive signed-original qualification."""

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace

import pytest
from tests.unit.test_configuration_database import session as session

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_publication as product
from ai_support.deployment_control.configuration_inputs import CanonicalRecord, digest


@pytest.fixture
def importing(session, monkeypatch):
    owner, lineage, _borrow, connection = session
    initial = {
        "deployment_id": "deployment",
        "environment_id": "test",
        "source_revision": "a" * 40,
        "configuration_sha256": "b" * 64,
        "release_sha256": "c" * 64,
    }
    lineage.originals.journal = SimpleNamespace(
        installation=SimpleNamespace(
            value={
                "intent": initial,
                "input_sha256": [
                    [
                        "original.expected_repository_binding_id",
                        digest(canonical_json("repository")),
                    ]
                ],
            }
        )
    )
    desired = {
        "generation": 1,
        "commit_sha": initial["source_revision"],
        "configuration_digest": initial["configuration_sha256"],
    }
    capture = (
        {"raw_revision": canonical_json(desired)},
        {"prior_desired_commit_sha": None},
        {},
        {
            "deployment_id": "deployment",
            "environment_id": "test",
            "repository_binding_id": "repository",
        },
        "d" * 64,
        {},
        {},
    )
    original = SimpleNamespace(
        raw_registry=b"registry",
        raw_permission_catalog=b"permissions",
        raw_tenant_budget_policy=b"policy",
        raw_global_budget_policy=b"global-policy",
    )
    connection.execute = lambda *_: SimpleNamespace(fetchone=lambda: None)
    monkeypatch.setattr(product, "capture_originals", lambda *_a, **_k: capture)
    monkeypatch.setattr(product, "_guard", lambda *_: connection.events.append("lifecycle"))
    monkeypatch.setattr(product, "_head", lambda *_: None)
    return owner, connection, capture, original


def arguments(original):
    return dict(
        operation_id="operation",
        review_evidence_id="review",
        evidence_artifact_id="evidence",
        original=original,
        model_profile_id="model",
        expected_prior_generation=None,
        coordination_owner=object(),
    )


def test_cancel_during_review_does_not_start_original_verifier(importing, monkeypatch):
    owner, connection, _capture, original = importing
    calls = []

    async def review(**_kwargs):
        calls.append("review")
        owner._cancel.set()
        return object()

    monkeypatch.setattr(product, "read_configuration_review_evidence", review)
    monkeypatch.setattr(
        product,
        "verify_originals",
        lambda *_a, **_k: pytest.fail("Verifier started after cancellation"),
    )

    async def run():
        try:
            with pytest.raises(ValueError, match="configuration_database_unresolved"):
                await owner.import_configuration(**arguments(original))
        finally:
            assert await owner.close()

    asyncio.run(run())
    assert calls == ["review"]
    assert connection.events.index("_require_unsealed") < connection.events.index("lifecycle")
    assert connection.closed and not owner._workers


@pytest.mark.parametrize("field", ["deployment_id", "environment_id", "repository_binding_id"])
def test_foreign_candidate_scope_refuses_before_lookup(importing, field):
    owner, connection, capture, original = importing
    capture[3][field] = "foreign"

    async def run():
        try:
            with pytest.raises(ValueError, match="configuration_original_scope_changed"):
                await owner.import_configuration(**arguments(original))
        finally:
            assert await owner.close()

    asyncio.run(run())
    assert connection.events == []


def test_future_expected_generation_cannot_wait_for_an_intervening_import(importing, monkeypatch):
    owner, connection, capture, _original = importing
    capture[0]["raw_revision"] = canonical_json({"generation": 3})
    monkeypatch.setattr(product, "_head", lambda *_: {"desired_generation": 1, "fence": 1})
    # This request could previously review G1, wait for a competing G2, then CAS G3.
    # It must fail at its G1 lookup before external review or coordinator acquisition.
    with pytest.raises(ValueError):
        product._lookup_import(owner, capture, "operation", "request", 2)
    assert connection.events[-1] == "rollback"


def test_final_head_must_match_reviewed_parent_not_only_expected_generation(importing, monkeypatch):
    owner, connection, capture, original = importing
    capture[1]["prior_desired_commit_sha"] = "a" * 40
    monkeypatch.setattr(product, "_lease_current", lambda *_: {"desired_generation": 2, "fence": 2})
    current = CanonicalRecord(canonical_json({"desired_revision": {"commit_sha": "e" * 40}}))
    monkeypatch.setattr(product, "_import", lambda *_: (current, None))
    with pytest.raises(ValueError, match="configuration_ancestry_changed"):
        product._commit_import(
            owner,
            capture=capture,
            operation_id="operation",
            request="request",
            original=original,
            desired={"generation": 3},
            inputs=None,
            expected_prior_generation=2,
            lease=None,
            verified=None,
            evidence=None,
            verification=None,
            selected=None,
            closure=None,
            cancel_event=owner._cancel,
        )
    assert connection.events[-1] == "rollback"


@pytest.mark.parametrize("field", ["commit_sha", "configuration_digest", "release"])
def test_initial_candidate_must_match_retained_original(importing, monkeypatch, field):
    owner, connection, capture, original = importing
    from ai_support.contracts import strict_json

    desired = strict_json(capture[0]["raw_revision"])
    release = "c" * 64
    if field == "release":
        release = "e" * 64
    else:
        desired[field] = "e" * len(desired[field])
    monkeypatch.setattr(product, "_lease_current", lambda *_: None)
    verified = SimpleNamespace(
        release=SimpleNamespace(manifest=SimpleNamespace(manifest_sha256=release))
    )
    with pytest.raises(ValueError, match="configuration_initial_original_changed"):
        product._commit_import(
            owner,
            capture=capture,
            operation_id="operation",
            request="request",
            original=original,
            desired=desired,
            inputs=None,
            expected_prior_generation=None,
            lease=None,
            verified=verified,
            evidence=None,
            verification=None,
            selected=None,
            closure=None,
            cancel_event=owner._cancel,
        )
    assert connection.events[-1] == "rollback"


def test_replay_still_checks_original_transaction_and_never_reverifies(importing, monkeypatch):
    owner, connection, _capture, original = importing
    record = CanonicalRecord(canonical_json({"historical": True}))
    monkeypatch.setattr(product, "_same_operation", lambda *_: record)
    monkeypatch.setattr(
        product,
        "read_configuration_review_evidence",
        lambda **_: pytest.fail("Replay refreshed review"),
    )

    async def run():
        try:
            assert await owner.import_configuration(**arguments(original)) == record
        finally:
            assert await owner.close()

    asyncio.run(run())
    assert "_require_unsealed" in connection.events and "lifecycle" in connection.events


def test_changed_global_bytes_cannot_replay_same_operation(importing, monkeypatch):
    owner, connection, _capture, original = importing
    record = CanonicalRecord(canonical_json({"historical": True}))
    requests, statements = [], []
    lookup = product._lookup_import

    def capture_request(*args):
        requests.append(args[3])
        return lookup(*args)

    def execute(statement, _args):
        statements.append(statement)
        assert statement.startswith("SELECT request_sha256,")
        return SimpleNamespace(
            fetchone=lambda: (requests[0], record.canonical_bytes, record.digest)
        )

    monkeypatch.setattr(product, "_lookup_import", capture_request)
    connection.execute = execute
    for name in ("read_configuration_review_evidence", "verify_originals"):
        monkeypatch.setattr(product, name, lambda *_a, **_k: pytest.fail("Replay reverified"))

    async def run():
        try:
            assert await owner.import_configuration(**arguments(original)) == record
            assert await owner.import_configuration(**arguments(original)) == record
            changed = SimpleNamespace(**vars(original))
            changed.raw_global_budget_policy = b"changed-global-policy"
            with pytest.raises(ValueError, match="^configuration_operation_conflict$"):
                await owner.import_configuration(**arguments(changed))
            assert connection.events[-1] == "rollback"
        finally:
            assert await owner.close()

    asyncio.run(run())
    assert len(statements) == 3
    assert requests[0] == requests[1] != requests[2]


def test_final_sql_worker_rolls_back_before_releasing_cancelled_owner(importing, monkeypatch):
    owner, connection, capture, original = importing
    reached, release = Event(), Event()
    writes = []

    def execute(statement, _args):
        if statement.startswith("INSERT"):
            writes.append(statement.split("(", 1)[0])
        row = (1,) if statement.startswith("SELECT recovery_generation") else None
        return SimpleNamespace(fetchone=lambda: row)

    def check(_now):
        reached.set()
        assert release.wait(3)

    connection.execute = execute
    monkeypatch.setattr(product, "_lease_current", lambda *_: None)
    monkeypatch.setattr(product, "_clock", lambda *_: datetime.now(UTC))
    verified = SimpleNamespace(
        profile_sha256="d" * 64,
        schema_sha256="e" * 64,
        release=SimpleNamespace(manifest=SimpleNamespace(manifest_sha256="c" * 64)),
    )

    async def operation():
        from ai_support.contracts import strict_json

        return await asyncio.to_thread(
            product._commit_import,
            owner,
            capture=capture,
            operation_id="operation",
            request="request",
            original=original,
            desired=strict_json(capture[0]["raw_revision"]),
            inputs=SimpleNamespace(transport_bytes=b"{}"),
            expected_prior_generation=None,
            lease=SimpleNamespace(lease_uid="lease", holder_identity="holder", check=check),
            verified=verified,
            evidence={},
            verification={},
            selected={"runtime_lock_sha256": "f" * 64},
            closure=SimpleNamespace(payload_digests=(), payload_bytes=0),
            cancel_event=owner._cancel,
        )

    async def run():
        task = asyncio.create_task(owner._invoke(operation))
        try:
            async with asyncio.timeout(3):
                while not reached.is_set():
                    await asyncio.sleep(0.001)
                assert len(writes) == 2
                task.cancel()
                while not owner._stop.is_set():
                    await asyncio.sleep(0.001)
                assert owner._workers and not connection.closed
                assert owner._borrowed.exits == [] and not owner._cancel.is_set()
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            release.set()
            assert await owner.close()

    asyncio.run(run())
    assert connection.events[-1] == "rollback" and "commit" not in connection.events
    assert connection.closes == 1 and len(owner._borrowed.exits) == 1
    assert not owner._workers


@pytest.mark.parametrize("historical", [False, True])
def test_activation_needs_current_policy_but_historical_receipt_does_not(monkeypatch, historical):
    from ai_support.model_configurations import qualification_publication as models
    from ai_support.model_gateway import publication as gateway

    pending = CanonicalRecord(canonical_json({"mappings": []}))
    request = digest(
        canonical_json({"publication_id": "publication", "pending_sha256": pending.digest})
    )
    receipt = CanonicalRecord(canonical_json({"historical": True}))
    row = (request, receipt.canonical_bytes, receipt.digest) if historical else None
    writes = []

    def execute(statement, _args):
        assert statement.startswith("SELECT")
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)
    monkeypatch.setattr(product, "_transaction", lambda *_: nullcontext())
    monkeypatch.setattr(product, "_read_pending_publication", lambda *_a, **_k: pending)
    monkeypatch.setattr(product, "_guard", lambda *_: None)
    monkeypatch.setattr(product, "_lease_current", lambda *_: {})
    monkeypatch.setattr(models, "lock_project_authorities", lambda *_: None)
    monkeypatch.setattr(models, "lock_model_heads", lambda *_: ())
    monkeypatch.setattr(gateway, "lock_gateway", lambda *_a, **_k: None)

    async def lease():
        writes.append("lease-read")
        return object()

    invocation = product.activate_publication(
        connection,
        {},
        deployment_id="deployment",
        environment_id="test",
        publication_id="publication",
        operation_id="operation",
        publisher=object(),
        coordination_owner=SimpleNamespace(publication_lease=lease),
    )
    if historical:
        assert asyncio.run(invocation) == receipt and writes == []
    else:
        with pytest.raises(ValueError, match="configuration_current_policy_unavailable"):
            asyncio.run(invocation)
        assert writes == ["lease-read"]
