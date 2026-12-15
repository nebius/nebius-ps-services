"""Fresh original native facade trials; run with ordinary wheel and --assert=plain.

Setup uses actual authenticated reservation, fresh signatures and normal review/
import. The declared operation is the new facade. Whole state, input carriers,
trees, verifier roots, process groups and descriptors are passive observations.
These local fixtures do not qualify native runtime, SMTP delivery or networking.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import os
import subprocess
import sys
import threading
import time

import pytest
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_protocol_references import (
    original_snapshot,
    verifier_observation,
)
from tests.integration.test_configuration_database import opened
from tests.integration.test_current_connection_review import (
    NATIVE_MODES,
    initial_import,
    prepare,
)
from tests.integration.test_current_connection_review import connections as connections
from tests.integration.test_current_connection_review import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_current_connection_review import objects as objects
from tests.integration.test_current_connection_review import package_resources as package_resources
from tests.integration.test_current_connection_review import scenario as scenario
from tests.integration.test_current_connection_review import trial as trial
from tests.integration.test_current_connection_review import verifier as verifier

from ai_support import _protected_key, configuration_artifacts
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest

pytestmark = pytest.mark.local_network


def _signature_diagnostic(side):
    assert side in {"configuration", "release"}
    return "^" + side + "_signature$"


def _expect_failure(operation, error, reason):
    """An ordinary negative expectation must never intercept retained custody."""
    try:
        operation()
    except _protected_key._CleanupPending:
        raise
    except Exception:
        with pytest.raises(error, match=reason) as raised:
            raise
        assert raised.value.__cause__ is None
    else:
        pytest.fail("Expected original operation failure")


def arguments(s):
    original = s.staged
    result = {
        name: getattr(original, name)
        for name in (
            "raw_registry",
            "raw_permission_catalog",
            "raw_tenant_budget_policy",
            "raw_global_budget_policy",
            "raw_revision",
            "raw_payload",
            "configuration_trust_policy",
            "configuration_signer_identity",
            "configuration_public_key_pem",
            "configuration_bundle_bytes",
            "expected_repository_binding_id",
            "expected_environment_id",
            "expected_deployment_id",
            "raw_manifest",
            "release_signature",
            "release_trust_policy",
            "release_public_key_pem",
            "release_bundle_bytes",
            "packaging_catalog_bytes",
            "deployment_catalog_bytes",
        )
    }
    for name in ("configuration_trust_policy", "release_signature", "release_trust_policy"):
        result[name] = strict_json(result[name])
    result.update(
        artifact_bytes_by_id=dict(original.artifact_bytes_by_id),
        workload_identity_artifact_bytes_by_id=dict(
            original.workload_identity_artifact_bytes_by_id
        ),
        raw_native_connection_requests_by_connection_id={
            s.reservation.record["connection_id"]: canonical_json(s.reservation.request)
        },
        cosign_executable=s.trial.journal.verifier.cosign_path,
        cancel_event=threading.Event(),
    )
    return result


async def invoke(
    s, connections, monkeypatch, *, mutate=None, error=None, reason=None, prelaunch_cancel=False
):
    await initial_import(s, connections)
    async with opened(s.trial, s.root, connections) as (owner, values):
        await prepare(s, owner, values)
        call = arguments(s)
        if mutate is not None:
            mutate(call)
        inputs = copy.deepcopy({key: value for key, value in call.items() if key != "cancel_event"})
        originals = original_snapshot(s.staged)
        before = unchanged(s.trial, s.root)
        provider_calls = len(s.trial.journal.review.calls)
        result = None
        with monkeypatch.context() as faults:
            if prelaunch_cancel:
                actual_snapshot = _protected_key._snapshot_tool

                def cancel_after_real_snapshot(*args, **kwargs):
                    observed = actual_snapshot(*args, **kwargs)
                    call["cancel_event"].set()
                    return observed

                faults.setattr(_protected_key, "_snapshot_tool", cancel_after_real_snapshot)
            with verifier_observation(monkeypatch) as execution:
                if error is None:
                    result = configuration_artifacts.verify_configuration_protocol_references(
                        **call
                    )
                else:
                    _expect_failure(
                        lambda: configuration_artifacts.verify_configuration_protocol_references(
                            **call
                        ),
                        error,
                        reason,
                    )
        assert {key: value for key, value in call.items() if key != "cancel_event"} == inputs
        assert original_snapshot(s.staged) == originals
        assert unchanged(s.trial, s.root) == before
        assert len(s.trial.journal.review.calls) == provider_calls
        if prelaunch_cancel:
            assert execution.roots and not execution.children
        return result, call, execution


@pytest.mark.parametrize("scenario", NATIVE_MODES, indirect=True)
def test_fresh_original_native_facade_retains_real_predecessor_and_exact_bytes(
    scenario, connections, monkeypatch
):
    result, call, execution = asyncio.run(invoke(scenario, connections, monkeypatch))
    observed = result.protocol_references
    assert result.qualified_for_runtime is False and observed.qualified_for_runtime is False
    assert result.references.assembly.configuration.payload_sha256 == digest(call["raw_payload"])
    assert result.references.references.registry_sha256 == digest(call["raw_registry"])
    assert result.references.references.unchecked_integration_profile_ids == (
        scenario.reservation.profile["profile_id"],
    )
    assert observed.payload_sha256 == digest(call["raw_payload"])
    assert observed.manifest_sha256 == digest(call["raw_manifest"])
    assert observed.registry_sha256 == digest(call["raw_registry"])
    assert observed.selection == "all_native" and observed.remaining_native_profile_ids == ()
    profile = observed.profiles[0]
    assert len(observed.profiles) == 1
    assert profile.connection_id == scenario.reservation.record["connection_id"]
    assert profile.connection_request_sha256 == digest(canonical_json(scenario.reservation.request))
    assert profile.definition_sha256 == digest(
        canonical_json(scenario.reservation.declarations.definition)
    )
    assert observed.unchecked_current_authority_profile_ids == (profile.profile_id,)
    assert len(observed.artifact_references) == 4
    # The exact original is signed; the assembler's injected projection differs.
    assert "configuration_digest" not in strict_json(call["raw_payload"])["spec"]
    assert result.references.assembly.profile_bytes != call["raw_payload"]
    assert execution.roots and execution.children
    assert "native-fixture" not in repr(result)


@pytest.mark.parametrize(
    "scenario,declaration_fault,reason",
    [
        ("native-rest", "tool-row", "tool"),
        ("native-rest", "policy-row", "policy"),
        ("native-rest", "route", "route"),
        ("native-rest", "origin", "origin"),
        ("native-rest", "ambiguous-definition", "duplicate"),
        ("native-smtp", "action-row", "action"),
        ("native-smtp", "action-effect", "action"),
        ("native-smtp", "action-target", "action"),
    ],
    indirect=["scenario"],
)
def test_fresh_signed_semantic_faults_reach_native_owner_without_effects(
    scenario, connections, monkeypatch, declaration_fault, reason
):
    assert declaration_fault
    _, _, execution = asyncio.run(
        invoke(
            scenario,
            connections,
            monkeypatch,
            error=ValueError,
            reason="^configuration_protocol_references_" + reason + "$",
        )
    )
    # Signatures ran successfully; a fixture could not manufacture this failure
    # by passing an unverified predecessor or patching a verification receipt.
    assert execution.roots and execution.children


@pytest.mark.parametrize("scenario", ["native-rest", "native-smtp"], indirect=True)
@pytest.mark.parametrize("fault", ["substituted-bytes", "alias", "extra", "oversized", "too-many"])
def test_original_request_map_substitution_alias_and_bounds(
    scenario, connections, monkeypatch, fault
):
    def mutate(call):
        requests = call["raw_native_connection_requests_by_connection_id"]
        connection_id, raw = next(iter(requests.items()))
        if fault == "substituted-bytes":
            changed = strict_json(raw)
            changed["application_project_id"] = "different-project"
            requests[connection_id] = canonical_json(changed)
        elif fault == "alias":
            requests[connection_id + " "] = requests.pop(connection_id)
        elif fault == "extra":
            requests["unselected-connection"] = raw
        elif fault == "oversized":
            requests[connection_id] = b"x" * (1024**2 + 1)
        elif fault == "too-many":
            requests.update({"extra-" + str(index): raw for index in range(30)})

    reason = {
        "substituted-bytes": "request_digest",
        "alias": "selection",
        "extra": "selection",
        "oversized": "request_bytes",
        "too-many": "request_limit",
    }[fault]
    _, _, execution = asyncio.run(
        invoke(
            scenario,
            connections,
            monkeypatch,
            mutate=mutate,
            error=ValueError,
            reason="^configuration_protocol_references_" + reason + "$",
        )
    )
    if fault in {"oversized", "too-many"}:
        assert not execution.roots and not execution.children
    else:
        assert execution.roots and execution.children


@pytest.mark.parametrize("scenario", ["native-rest", "native-smtp"], indirect=True)
def test_actual_cancellation_after_tool_snapshot_removes_whole_prelaunch_root(
    scenario, connections, monkeypatch
):
    asyncio.run(
        invoke(
            scenario,
            connections,
            monkeypatch,
            error=RuntimeError,
            reason="^configuration_verifier_unavailable$",
            prelaunch_cancel=True,
        )
    )


@pytest.mark.parametrize("scenario", ["native-rest"], indirect=True)
@pytest.mark.parametrize("side", ["configuration", "release"])
def test_original_signature_failure_is_not_relabelled_as_native_correspondence(
    scenario, connections, monkeypatch, side
):
    def mutate(call):
        bundle = strict_json(call[side + "_bundle_bytes"])
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        call[side + "_bundle_bytes"] = canonical_json(bundle)
        if side == "release":
            call["release_signature"]["bundle_digest"] = digest(call["release_bundle_bytes"])

    _, _, execution = asyncio.run(
        invoke(
            scenario,
            connections,
            monkeypatch,
            mutate=mutate,
            error=ValueError,
            reason=_signature_diagnostic(side),
        )
    )
    assert execution.roots and execution.children


@pytest.mark.parametrize("side", ["configuration", "release"])
@pytest.mark.parametrize(
    "diagnostic",
    [
        "configuration_protocol_references_signature",
        "configuration_protocol_references_schema",
        "configuration_trust_policy",
        "release_binding",
    ],
)
def test_signature_diagnostic_oracle_rejects_relabelling_and_earlier_failures(side, diagnostic):
    # A negative control of the same expectation used by the real-signature test.
    # It creates no product result and cannot substitute for the original trial.
    def rejected_operation():
        raise ValueError(diagnostic)

    with pytest.raises(AssertionError):
        _expect_failure(rejected_operation, ValueError, _signature_diagnostic(side))


def _wait_exited_without_reaping(child):
    """Observe the real control child's zombie state; ps owns only its own child."""
    deadline = time.monotonic() + 5
    while True:
        observed = subprocess.run(
            ["/bin/ps", "-o", "stat=", "-p", str(child.pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        assert child.returncode is None
        if observed.returncode == 0 and observed.stdout.strip().startswith("Z"):
            return
        assert time.monotonic() < deadline, "control child exit was not observed"
        time.sleep(0.01)


def test_verifier_oracle_rejects_exited_unreaped_child_without_reaping(monkeypatch):
    """Oracle-only control: no product verifier or verified result is fabricated."""
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", "import os; os._exit(0)"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_exited_without_reaping(child)
        with (
            pytest.raises(AssertionError, match="^verifier cleanup was not complete$"),
            verifier_observation(monkeypatch) as observed,
        ):
            observed.children.append(child)
        # The observer must not turn this negative control into a reaped child.
        assert child.returncode is None
        _wait_exited_without_reaping(child)
    finally:
        # Control cleanup follows the observation and owns this exact handle.
        assert child.wait(timeout=5) == 0


def test_verifier_oracle_rejects_late_unlinked_open_owner_descriptor(tmp_path, monkeypatch):
    root = tmp_path / "late-owner-control"
    root.mkdir(mode=0o700)
    descriptor = None
    try:
        with (
            pytest.raises(AssertionError, match="^verifier cleanup was not complete$"),
            verifier_observation(monkeypatch) as observed,
        ):
            observed.roots.append(root)
            # This file did not exist at the prelaunch snapshot boundary.
            subject = root / "subject-0"
            subject.mkdir(mode=0o700)
            descriptor = os.open(
                subject / "owner.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
            )
            os.write(descriptor, b'{"control":"late-owner"}')
            identity = os.fstat(descriptor)
            _protected_key.shutil.rmtree(subject)
            _protected_key.shutil.rmtree(root)
            assert not root.exists()
        after = os.fstat(descriptor)
        assert (after.st_dev, after.st_ino) == (identity.st_dev, identity.st_ino)
    finally:
        if descriptor is not None:
            os.close(descriptor)


def test_verifier_oracle_preserves_cleanup_pending_identity_and_custody(tmp_path, monkeypatch):
    root = tmp_path / "pending-control"
    root.mkdir(mode=0o700)
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", "import os; os._exit(0)"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    pending = _protected_key._CleanupPending(child, root)

    def pending_operation():
        raise pending

    try:
        _wait_exited_without_reaping(child)
        with (
            pytest.raises(_protected_key._CleanupPending) as raised,
            verifier_observation(monkeypatch) as observed,
        ):
            observed.roots.append(root)
            observed.children.append(child)
            _expect_failure(pending_operation, RuntimeError, "^configuration_verifier_unavailable$")
        assert raised.value is pending
        assert pending.process is child and pending.directory == root
        assert child.returncode is None and root.is_dir()
    finally:
        assert child.wait(timeout=5) == 0
        root.rmdir()
