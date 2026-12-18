"""Closed ingress and joined ownership faults; no database/provider proof."""

import asyncio
import copy
import hashlib
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from tests.unit.test_extension_package_validation import archive, manifest

from ai_support.contracts import ContractRegistry
from ai_support.extensions.installation_runtime import ExtensionInstallations
from ai_support.extensions.installation_types import PackageObservation, manifest_input


def value():
    package = manifest(archive())
    return {
        "external_manifest": package,
        "source": copy.deepcopy(package["source"]),
        "kind": "skill",
        "expected_scope_revision": 0,
        "access": {
            "eligible_role_ids": ["unverified-agent-role"],
            "execution_profile_id": "instruction-only-v1",
            "destination_binding_ids": [],
            "credential_connection_ids": [],
        },
    }


def test_external_manifest_required_for_both_scopes():
    registry = ContractRegistry()
    for kind in ("ExtensionInstallRequest", "FoundationInstallRequest"):
        request = value()
        assert registry.validate(kind, request) == request
        del request["external_manifest"]
        with pytest.raises(ValueError):
            registry.validate(kind, request)
    request = value()
    raw, digest = manifest_input(request, ("tenant", "example"))
    assert hashlib.sha256(raw).hexdigest() == digest
    # This namespace is explicitly not the human IAM catalog.
    request["access"]["eligible_role_ids"] = ["another-unverified-agent-role"]
    assert manifest_input(request, ("tenant", "example")) == (raw, digest)


@pytest.mark.parametrize(
    "fault", ["namespace", "digest", "component", "profile", "binding", "revision", "kind"]
)
def test_inert_installation_intent_refuses_other_scope_or_authority(fault):
    request = value()
    if fault == "namespace":
        request["external_manifest"]["namespace"] = "project/other"
    elif fault == "digest":
        request["external_manifest"]["artifact_digest"] = "f" * 64
    elif fault == "component":
        request["external_manifest"]["components"][0]["artifact_id"] = "foreign"
    elif fault == "profile":
        request["access"]["execution_profile_id"] = "executable"
    elif fault == "binding":
        request["access"]["credential_connection_ids"] = ["credential"]
    elif fault == "revision":
        request["expected_scope_revision"] = 2**53
    else:
        request["kind"] = "hook"
    with pytest.raises(HTTPException) as error:
        manifest_input(request, ("tenant", "example"))
    assert error.value.status_code == 422


class Store:
    def __init__(self):
        self.events, self.claim, self.terminal = [], None, None
        self.admission_lost, self.terminal_lost, self.observe_failure = False, False, False
        self.denied = False

    def admit_validation(self, _request, _scope, _installation, _value, worker):
        self.events.append("admit")
        raw = b"{}"
        self.claim = {
            "worker": worker,
            "manifest_bytes": raw,
            "manifest_digest": hashlib.sha256(raw).hexdigest(),
            "deadline": datetime.now(UTC) + timedelta(seconds=30),
            "row": {
                "version": "retained-version",
                "intent": {
                    "artifact_id": "a" * 32,
                    "scope_digest": "b" * 64,
                    "sha256": "c" * 64,
                    "size_bytes": 100,
                },
            },
        }
        if self.admission_lost:
            raise OSError("controlled commit reply loss")
        return (202, {"state": "validating"}), self.claim

    def observed_admission(self, *_args):
        self.events.append("observe-admit")
        return ((202, {"state": "validating"}), self.claim)

    def spooled(self, *_args):
        self.events.append("spooled")

    def settle(self, *_args):
        self.events.append("settle")
        if self.denied:
            raise HTTPException(403)
        self.terminal = {"state": "validated"}
        if self.terminal_lost:
            raise OSError("controlled terminal reply loss")
        return self.terminal

    def settle_failure(self, *_args, denied=False):
        self.events.append("denied" if denied else "failure")
        self.terminal = {"state": "policy_denied" if denied else "deployment_failed"}
        return self.terminal

    def observed_terminal(self, *_args):
        self.events.append("observe-terminal")
        if self.observe_failure:
            raise OSError("controlled observation outage")
        return self.terminal

    def release(self, *_args, cleaned, quiescent):
        assert cleaned and quiescent and self.terminal is not None
        self.events.append("release")
        return True


def runtime(storage):
    uploads = SimpleNamespace(store=SimpleNamespace(configuration={}), storage=storage)
    result = ExtensionInstallations(None, "https://example.invalid", uploads)
    result.store = Store()
    return result


@pytest.mark.parametrize("phase", ["admission", "terminal", "denied", "unknown-terminal"])
def test_commit_reply_loss_observes_original_owner_without_replay(phase):
    seen = []

    def inspect(*_args, manifest, **_kwargs):
        seen.append(manifest.fd)
        return PackageObservation(summary={}, local_quiescent=True)

    owner = runtime(SimpleNamespace(inspect_package=inspect))
    owner.store.admission_lost = phase == "admission"
    owner.store.terminal_lost = phase in {"terminal", "unknown-terminal"}
    owner.store.observe_failure = phase == "unknown-terminal"
    owner.store.denied = phase == "denied"

    async def run():
        if phase == "unknown-terminal":
            with pytest.raises(HTTPException) as error:
                await owner.validate(None, ("tenant", "project"), "id", {})
            assert error.value.status_code == 503
        else:
            assert await owner.validate(None, ("tenant", "project"), "id", {}) == (
                202,
                {"state": "validating"},
            )

    asyncio.run(run())
    assert len(seen) == 1 and owner.store.events.count("admit") == 1
    assert owner.store.events.count("settle") == 1
    assert ("release" in owner.store.events) == (phase != "unknown-terminal")
    if phase == "admission":
        assert owner.store.events.index("observe-admit") < owner.store.events.index("spooled")
    if phase == "denied":
        assert owner.store.terminal == {"state": "policy_denied"}
    owner.store.observe_failure = False
    assert owner.close(quiescent=True)


def test_direct_cancellation_joins_inspector_before_settlement_and_cleanup(monkeypatch):
    import ai_support.extensions.installation_runtime as module

    entered, finish, exited = threading.Event(), threading.Event(), threading.Event()
    spools = []
    original = module.Spool

    class Tracked(original):
        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

        def cleanup(self):
            assert exited.is_set()
            return super().cleanup()

    monkeypatch.setattr(module, "Spool", Tracked)

    def inspect(*_args, **_kwargs):
        entered.set()
        try:
            assert finish.wait(5)
            return PackageObservation(summary={}, local_quiescent=True)
        finally:
            exited.set()

    owner = runtime(SimpleNamespace(inspect_package=inspect))

    async def run():
        task = asyncio.create_task(owner.validate(None, ("tenant", "project"), "id", {}))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            task.cancel()
            await asyncio.sleep(0.03)
            assert "settle" not in owner.store.events and "release" not in owner.store.events
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert owner.store.events[-2:] == ["settle", "release"]

    asyncio.run(run())
    assert len(spools) == 1 and not spools[0].directory.exists() and not owner.held


def test_unreaped_child_holds_spool_and_transfer_until_owner_close(monkeypatch):
    """Modeled owner uncertainty only; this does not create an unreapable process."""
    import ai_support.extensions.installation_runtime as module

    spools = []
    original = module.Spool

    class Tracked(original):
        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

    monkeypatch.setattr(module, "Spool", Tracked)
    owner = runtime(SimpleNamespace(inspect_package=lambda *_a, **_kw: PackageObservation()))
    asyncio.run(owner.validate(None, ("tenant", "project"), "id", {}))
    assert "release" not in owner.store.events and spools[0].directory.exists()
    assert not owner.close(quiescent=False)
    assert owner.close(quiescent=True)
    assert not spools[0].directory.exists() and owner.store.events[-1] == "release"
