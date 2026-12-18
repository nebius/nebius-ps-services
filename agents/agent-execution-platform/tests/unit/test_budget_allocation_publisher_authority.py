"""Synthetic owner admission; production protected readers, parser and joins run.

No original custody, database, approval or runtime authority is qualified here.
"""

import asyncio
import copy
import os
import pickle
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from threading import Event, current_thread
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.unit.test_budget_allocation_authority import purpose

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_publisher_authority as product
from ai_support.deployment_control import budget_allocation_records as records
from ai_support.deployment_control import configuration_database as database
from ai_support.deployment_control.configuration_inputs import digest


def prepare_owner(lineage):
    owner = object.__new__(database._ConfigurationDatabase)
    owner._lineage = lineage
    lineage.before_effect = lambda: None  # Explicit synthetic original-custody seam.
    owner._active, owner._busy, owner._workers = True, False, set()
    owner._cancel, owner._stop = Event(), Event()
    owner._end = monotonic() + 30
    owner._expires = datetime.now(UTC) + timedelta(seconds=30)
    owner._connection = owner._opened_connection = SimpleNamespace(closed=False)
    return owner


def admit(owner):
    """Synthetic provenance admission; real loop/worker guards remain installed."""
    database._ASA_OWNERS[owner] = database._AsaProvenance(
        owner._lineage, os.getpid(), current_thread(), asyncio.get_running_loop()
    )


def run(callback):
    async def invoke():
        return callback()

    return asyncio.run(invoke())


@pytest.fixture
def bound(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    value = purpose() | records.PURPOSE_LITERALS
    original = SimpleNamespace(
        raw=b"synthetic-installation",
        value={"intent": {"operation_id": value["installation_operation_id"]}},
    )
    payload = dict(
        origin=dict(identity=value["identity"], operation_id="database-original"),
        schema=dict(origin=dict(operation_id="schema-original")),
        binding=dict(database_name="application_db"),
    )
    value.update(
        original_authority_sha256=digest(original.raw),
        database_origin_sha256=digest(canonical_json(payload["origin"])),
        schema_origin_sha256=digest(canonical_json(payload["schema"]["origin"])),
        binding_sha256=digest(canonical_json(payload["binding"])),
    )
    owner = prepare_owner(
        SimpleNamespace(
            payload_raw=canonical_json(payload),
            originals=SimpleNamespace(
                root=tmp_path, journal=SimpleNamespace(installation=original)
            ),
        )
    )
    monkeypatch.setattr(
        product, "validate_payload", lambda value: value
    )  # Synthetic payload admission only.
    path = tmp_path / records.PURPOSE_FILE
    path.write_bytes(canonical_json(value))
    path.chmod(0o600)
    return owner, path


def load(owner):
    admit(owner)
    return product._load(owner)


def test_original_bytes_value_is_detached_and_handle_cannot_be_fabricated(bound):
    owner, path = bound

    def check():
        handle = load(owner)
        assert handle.raw == path.read_bytes()
        handle.value.clear()
        assert handle.value["purpose"] == records.PURPOSE_LITERALS["purpose"]
        with pytest.raises(FrozenInstanceError):
            handle.raw = b"{}"
        with pytest.raises(TypeError):
            pickle.dumps(handle)
        with pytest.raises(TypeError):
            copy.copy(handle)
        fake = product._PublisherAuthority(**handle.__dict__)
        with pytest.raises(ValueError):
            fake._local()
        with pytest.raises(ValueError):
            fake.recheck()

    run(check)


@pytest.mark.parametrize(
    "fault",
    [
        "bytes",
        "mode",
        "hardlink",
        "symlink",
        "missing",
        "replace",
        "root",
        "payload",
        "original",
        "lineage",
        "connection",
        "closed",
        "inactive",
        "expired",
        "cancel",
        "provenance",
        "pid",
    ],
)
def test_retained_custody_refuses_each_lifetime_or_original_change(bound, fault, monkeypatch):
    owner, path = bound

    def check():
        handle = load(owner)
        if fault == "bytes":
            path.write_bytes(b"{}")
        elif fault == "mode":
            path.chmod(0o644)
        elif fault == "hardlink":
            path.with_suffix(".link").hardlink_to(path)
        elif fault in ("symlink", "replace"):
            retained = path.with_suffix(".retained")
            path.rename(retained)
            if fault == "symlink":
                path.symlink_to(retained)
            else:
                path.write_bytes(retained.read_bytes())
                path.chmod(0o600)
        elif fault == "missing":
            path.unlink()
        elif fault == "root":
            path.parent.rename(path.parent.with_suffix(".moved"))
            path.parent.mkdir(mode=0o700)
        elif fault == "payload":
            owner._lineage.payload_raw += b" "
        elif fault == "original":
            owner._lineage.originals.journal.installation.raw += b" "
        elif fault == "lineage":
            owner._lineage = copy.copy(owner._lineage)
        elif fault == "connection":
            owner._connection = owner._opened_connection = SimpleNamespace(closed=False)
        elif fault == "closed":
            owner._connection.closed = True
        elif fault == "inactive":
            owner._active = False
        elif fault == "expired":
            owner._end = 0
        elif fault == "cancel":
            owner._cancel.set()
        elif fault == "provenance":
            admit(owner)
        else:
            monkeypatch.setattr(product.os, "getpid", lambda: -1)
        with pytest.raises((ValueError, OSError, RuntimeError, asyncio.CancelledError)):
            handle._local()

    run(check)


@pytest.mark.parametrize(
    "field",
    [
        "original_authority_sha256",
        "database_origin_sha256",
        "schema_origin_sha256",
        "binding_sha256",
        "installation_operation_id",
        "identity",
        "operation_id",
    ],
)
def test_real_join_refuses_foreign_fields(bound, field):
    owner, path = bound
    value = records.purpose(path.read_bytes())
    if field == "identity":
        value[field]["recovery_generation"] = "other"
    elif field == "installation_operation_id":
        value[field] = "00000000-0000-0000-0000-000000000001"
    elif field == "operation_id":
        value[field] = "database-original"
    else:
        value[field] = "0" * 64
    path.write_bytes(canonical_json(value))
    with pytest.raises(ValueError):
        run(lambda: load(owner))


def test_loop_admission_and_retained_worker_are_separate(bound):
    owner, _ = bound

    async def check():
        handle = load(owner)
        proof = database._ASA_OWNERS[owner]

        async def invoke():
            def worker():
                database._require_asa_worker(owner, proof, task, current_thread())
                handle._local()
                with pytest.raises(ValueError):
                    handle.recheck()
                with pytest.raises(ValueError):
                    product._load(owner)

            await asyncio.to_thread(worker)

        owner._busy = True
        task = asyncio.create_task(invoke())
        owner._workers.add(task)
        try:
            await task
        finally:
            owner._workers.remove(task)
            owner._busy = False
        # Retained custody does not itself authorize arbitrary worker execution.
        with pytest.raises(ValueError):
            database._require_asa_worker(owner, proof, task, current_thread())
        return handle

    retained = asyncio.run(check())
    with pytest.raises(ValueError):
        run(retained.recheck)
    with pytest.raises(ValueError):
        product._load(owner)


def test_unregistered_owner_missing_purpose_and_observation_only_refuse(bound):
    owner, path = bound
    with pytest.raises(ValueError):
        run(lambda: product._load(owner))
    path.unlink()
    with pytest.raises(ValueError, match="budget_allocation_owner_unavailable") as caught:
        run(lambda: load(owner))
    assert str(path) not in str(caught.value)
    path.write_bytes(canonical_json(purpose()))
    path.chmod(0o600)
    with pytest.raises(ValueError):
        run(lambda: load(owner))


def test_replacement_during_protected_read_refuses(bound, monkeypatch):
    owner, path = bound
    actual = product.protected

    def replace(target, limit):
        raw = actual(target, limit)
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(raw)
        replacement.chmod(0o600)
        replacement.replace(path)
        return raw

    monkeypatch.setattr(product, "protected", replace)
    with pytest.raises(ValueError):
        run(lambda: load(owner))


def test_original_cancellation_and_cleanup_exception_identity_is_preserved(bound, monkeypatch):
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )

    owner, _ = bound

    def check():
        handle = load(owner)
        for error in (asyncio.CancelledError(), InstallationDatabaseCleanupPending(owner)):

            def stop(error=error):
                raise error

            monkeypatch.setattr(owner, "_local", stop)
            with pytest.raises(type(error)) as caught:
                handle._local()
            assert caught.value is error

    run(check)


def test_loader_signature_has_no_caller_selected_authority_inputs():
    import inspect

    assert list(inspect.signature(product._load).parameters) == ["owner"]
