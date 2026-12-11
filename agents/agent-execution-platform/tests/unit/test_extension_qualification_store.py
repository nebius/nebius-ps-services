"""Qualification ownership controls; native SQL/storage proof is separate."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg import DatabaseError, OperationalError
from tests.unit.test_extension_installation import Store, runtime
from tests.unit.test_extension_package_validation import archive, inspect

from ai_support.contracts import canonical_json
from ai_support.extensions.qualification_store import QualificationStore
from ai_support.extensions.qualification_types import QualificationObservation
from ai_support.extensions.upload_store import UploadStore


class QualificationOwner(Store):
    def __init__(self):
        super().__init__()
        self.dispatch_denied = False
        self.replay = False

    def admit_test(self, *args):
        result, claim = super().admit_validation(*args)
        return (202, {"state": "testing"}), None if self.replay else claim

    def observed_admission(self, *_args):
        self.events.append("observe-admit")
        return (202, {"state": "testing"}), self.claim

    def dispatch(self, *_args):
        self.events.append("dispatch")
        if self.dispatch_denied:
            raise HTTPException(403)

    def settle(self, *_args):
        super().settle(*_args)
        self.terminal = {"state": "ready_to_activate"}


@pytest.mark.parametrize(
    "phase", ["normal", "admission", "terminal", "replay", "dispatch-denied", "unknown-terminal"]
)
def test_qualification_dispatch_replay_and_original_owner(phase):
    reads = []

    def qualify(*_args, manifest, **_kwargs):
        reads.append(manifest.fd)
        return QualificationObservation(summary={}, local_quiescent=True)

    owner = runtime(SimpleNamespace(qualify_package=qualify))
    owner.qualification = QualificationOwner()
    store = owner.qualification
    store.admission_lost = phase == "admission"
    store.terminal_lost = phase in {"terminal", "unknown-terminal"}
    store.observe_failure = phase == "unknown-terminal"
    store.replay = phase == "replay"
    store.dispatch_denied = phase == "dispatch-denied"

    async def run():
        if phase in {"dispatch-denied", "unknown-terminal"}:
            with pytest.raises(HTTPException) as error:
                await owner.test(None, ("tenant", "project"), "id", {})
            assert error.value.status_code == (403 if phase == "dispatch-denied" else 503)
        else:
            assert await owner.test(None, ("tenant", "project"), "id", {}) == (
                202,
                {"state": "testing"},
            )

    asyncio.run(run())
    assert len(reads) == (0 if phase in {"replay", "dispatch-denied"} else 1)
    assert store.events.count("admit") == 1
    assert ("release" in store.events) == (phase not in {"replay", "unknown-terminal"})
    if phase == "dispatch-denied":
        assert store.terminal == {"state": "policy_denied"}
    if reads:
        assert (
            store.events.index("spooled")
            < store.events.index("dispatch")
            < store.events.index("settle")
        )
    assert owner.close(quiescent=True)


def test_unquiet_qualification_retains_physical_owner_until_close():
    owner = runtime(
        SimpleNamespace(qualify_package=lambda *_args, **_kwargs: QualificationObservation())
    )
    owner.qualification = QualificationOwner()
    asyncio.run(owner.test(None, ("tenant", "project"), "id", {}))
    assert "release" not in owner.qualification.events
    held = next(iter(owner.held.values()))
    assert "manifest_bytes" not in held[1] and held[2].directory.exists()
    assert not owner.close(quiescent=False)
    assert owner.close(quiescent=True)
    assert not held[2].directory.exists()
    assert owner.qualification.events[-1] == "release"
    assert not owner.store.events


@pytest.mark.parametrize(
    "purpose,seconds",
    [("test", 300), ("validate", 600), ("upload", 600), ("retry", 600), ("collect", 60)],
)
def test_qualification_has_its_own_transfer_deadline(purpose, seconds):
    inserted = []

    class Database:
        def execute(self, statement, parameters):
            if statement.startswith("INSERT"):
                inserted.append(parameters)
            return SimpleNamespace(fetchone=lambda: None)

    now = datetime.now(UTC)
    claim = UploadStore(None, None, {}).claim(
        Database(),
        {"transfers": 0, "transfer_limit": 1},
        ("tenant", "project"),
        {"artifact_id": "artifact"},
        purpose,
        now,
        "worker",
    )
    assert claim["deadline"] == now + timedelta(seconds=seconds)
    assert inserted[0][-1] == claim["deadline"]


def summary():
    inspected = inspect(archive())
    files, order = [asdict(row) for row in inspected.files], list(inspected.skill_order)
    return {
        "manifest_digest": inspected.manifest_digest,
        "carrier_digest": inspected.carrier_digest,
        "inventory_digest": hashlib.sha256(canonical_json(files)).hexdigest(),
        "order_digest": hashlib.sha256(canonical_json(order)).hexdigest(),
        "file_count": len(files),
        "skill_count": len(order),
        "scope": "instruction-only-content-qualification",
        "qualified_for_runtime": False,
        "profile": "instruction-only-v1",
        "files": files,
        "skill_order": order,
    }


class Settlement(QualificationStore):
    def __init__(self, report):
        self.now = datetime.now(UTC)
        self.principal = "principal"
        self.claim = {
            "principal_id": "principal",
            "deadline": self.now + timedelta(seconds=10),
            "manifest_digest": report["manifest_digest"],
            "carrier_digest": report["carrier_digest"],
            "validation_worker": "validation-worker",
        }
        self.attempt = {
            "purpose": "test",
            "deadline": self.claim["deadline"],
            "spool": {"identity": "sealed"},
        }
        self.uploads = SimpleNamespace(attempt=lambda *_args: self.attempt)

    @contextmanager
    def authorized(self, *_args):
        yield None, {"principal_id": self.principal}, "key"

    def checked_claim(self, *_args):
        return {"artifact_id": "artifact"}, {}, self.claim

    def fresh(self, *_args):
        return self.now

    def retained(self, *_args):
        return None

    def terminal(self, _db, _scope, _work, _head, state, code, report):
        return state, code, report


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "deadline",
        "unquiet",
        "manifest",
        "carrier",
        "inventory",
        "order",
        "predecessor",
        "unknown-code",
        "malformed-code",
        "mixed-observation",
    ],
)
def test_settlement_requires_complete_bound_observation(monkeypatch, fault):
    import ai_support.extensions.qualification_store as module

    report = summary()
    store = Settlement(report)
    predecessor = copy.deepcopy(report)
    quiet, code = True, None
    if fault == "deadline":
        store.now = store.claim["deadline"]
    elif fault == "unquiet":
        quiet = False
    elif fault in {"manifest", "carrier", "inventory", "order"}:
        report[fault + "_digest"] = "f" * 64
    elif fault == "predecessor":
        predecessor["inventory_digest"] = "f" * 64
    elif fault == "unknown-code":
        report, code = None, "unbounded-provider-error"
    elif fault == "malformed-code":
        report, code = None, {}
    elif fault == "mixed-observation":
        code = "unbounded-provider-error"
    monkeypatch.setattr(module, "one", lambda *_args: {"summary": predecessor})
    result = store.settle(
        None,
        ("tenant", "project"),
        {"worker": "worker"},
        QualificationObservation(summary=report, code=code, local_quiescent=quiet),
    )
    if fault == "none":
        assert result == ("ready_to_activate", "instruction_only_qualified", report)
    else:
        assert result == ("deployment_failed", "extension_custody_unavailable", None)


def test_settlement_rejects_changed_principal_before_success():
    report = summary()
    store = Settlement(report)
    store.principal = "other"
    with pytest.raises(HTTPException) as error:
        store.settle(
            None,
            ("tenant", "project"),
            {"worker": "worker"},
            QualificationObservation(summary=report, local_quiescent=True),
        )
    assert error.value.status_code == 403


@pytest.mark.parametrize("kind", ["deadline", "unknown-commit", "other-sql"])
def test_definite_deadline_abort_settles_only_after_transaction_unwinds(monkeypatch, kind):
    import ai_support.extensions.qualification_store as module

    class DeadlineAbort(DatabaseError):
        sqlstate = "P5501"

    report = summary()
    events = []
    failure = (
        DeadlineAbort()
        if kind == "deadline"
        else OperationalError()
        if kind == "unknown-commit"
        else DatabaseError()
    )

    class Aborting(Settlement):
        @contextmanager
        def authorized(self, *_args):
            events.append("begin")
            try:
                yield None, {"principal_id": self.principal}, "key"
            finally:
                events.append("transaction-unwound")

        def terminal(self, *_args):
            events.append("success-attempt")
            raise failure

        def settle_failure(self, scope, work, *, denied=False):
            assert events[-1] == "transaction-unwound"
            assert scope == ("tenant", "project") and work == {"worker": "original-worker"}
            assert not denied
            events.append("owned-failure")
            return {"state": "deployment_failed"}

    store = Aborting(report)
    original_deadline = store.claim["deadline"]
    monkeypatch.setattr(module, "one", lambda *_args: {"summary": report})
    args = (
        None,
        ("tenant", "project"),
        {"worker": "original-worker"},
        QualificationObservation(summary=report, local_quiescent=True),
    )
    if kind == "deadline":
        assert store.settle(*args) == {"state": "deployment_failed"}
        assert events == ["begin", "success-attempt", "transaction-unwound", "owned-failure"]
    else:
        with pytest.raises(type(failure)) as caught:
            store.settle(*args)
        assert caught.value is failure
        assert events == ["begin", "success-attempt", "transaction-unwound"]
    assert store.claim["deadline"] == original_deadline
