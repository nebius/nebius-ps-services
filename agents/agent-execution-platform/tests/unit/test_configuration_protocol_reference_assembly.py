"""Facade wiring seams; these tests do not qualify signatures or native protocols."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import inspect
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support import _protected_key
from ai_support import configuration_artifacts as facade

PREDECESSOR_INPUTS = (
    "raw_registry",
    "artifact_bytes_by_id",
    "workload_identity_artifact_bytes_by_id",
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
    "cosign_executable",
    "cancel_event",
)
REQUEST_MAP = "raw_native_connection_requests_by_connection_id"


def sha256(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def inputs(tmp_path):
    return {
        REQUEST_MAP: {"connection": b"opaque request bytes before authenticated digest binding"},
        "raw_registry": b'{"original":"registry"}',
        "artifact_bytes_by_id": {"artifact": b"original artifact"},
        "workload_identity_artifact_bytes_by_id": {"identity": b"original identity"},
        "raw_permission_catalog": b"original permission catalog",
        "raw_tenant_budget_policy": b"original tenant budget",
        "raw_global_budget_policy": b"original global budget",
        "raw_revision": b"original revision",
        "raw_payload": b'{"original":"signed payload"}',
        "configuration_trust_policy": {"configuration": "trust"},
        "configuration_signer_identity": "configuration-signer",
        "configuration_public_key_pem": b"original configuration public key",
        "configuration_bundle_bytes": b"original configuration bundle",
        "expected_repository_binding_id": "repository",
        "expected_environment_id": "expected-environment",
        "expected_deployment_id": "deployment",
        "raw_manifest": b'{"original":"release manifest"}',
        "release_signature": {"release": "signature"},
        "release_trust_policy": {"release": "trust"},
        "release_public_key_pem": b"original release public key",
        "release_bundle_bytes": b"original release bundle",
        "packaging_catalog_bytes": b"original packaging catalog",
        "deployment_catalog_bytes": b"original deployment catalog",
        "cosign_executable": tmp_path / "not-executed",
        "cancel_event": threading.Event(),
    }


@pytest.fixture
def seams(inputs, monkeypatch):
    calls = []
    snapshots = []
    retained_manifest = memoryview(inputs["raw_manifest"]).tobytes()
    predecessor = SimpleNamespace(
        assembly=SimpleNamespace(
            profile_bytes=b"derived projection with injected configuration and release digests",
            configuration=SimpleNamespace(
                payload_sha256=sha256(inputs["raw_payload"]),
                environment_id="verified-environment",
            ),
            release=SimpleNamespace(manifest=SimpleNamespace(manifest_bytes=retained_manifest)),
        ),
        references=SimpleNamespace(registry_sha256=sha256(inputs["raw_registry"])),
    )
    schema = {"$defs": {"unit-marker": {"type": "object"}}}
    captured = (schema, {"unused": "payload schema"}, b"captured schema bytes")
    protocol_observation = object()
    snapshot_original = facade._snapshot_native_connection_requests

    def snapshot(**kwargs):
        calls.append(("snapshot", kwargs))
        result = snapshot_original(**kwargs)
        snapshots.append(result)
        return result

    def authenticate(**kwargs):
        calls.append(("predecessor", kwargs))
        return predecessor, captured

    def check(**kwargs):
        calls.append(("kernel", kwargs))
        return protocol_observation

    def forbidden_capture():
        pytest.fail("facade recaptured the schema instead of borrowing the original owner's schema")

    # The snapshot is the real callable. Only existing callable dependencies
    # receive ordinary unit seams; no synthetic modules or import fallbacks exist.
    monkeypatch.setattr(facade, "_snapshot_native_connection_requests", snapshot)
    monkeypatch.setattr(facade, "_verify_configuration_references", authenticate)
    monkeypatch.setattr(facade, "_check_native_protocol_all", check)
    monkeypatch.setattr(facade, "_schemas", forbidden_capture)
    return SimpleNamespace(
        calls=calls,
        snapshots=snapshots,
        predecessor=predecessor,
        captured=captured,
        protocol_observation=protocol_observation,
        snapshot=snapshot,
        authenticate=authenticate,
        check=check,
    )


def test_exact_public_keyword_interface_and_no_optional_authority_inputs():
    parameters = inspect.signature(facade.verify_configuration_protocol_references).parameters
    assert tuple(parameters) == (REQUEST_MAP, *PREDECESSOR_INPUTS)
    assert all(row.kind is inspect.Parameter.KEYWORD_ONLY for row in parameters.values())
    assert all(row.default is inspect.Parameter.empty for row in parameters.values())


def test_exact_forwarding_order_original_bytes_schema_and_result_identity(inputs, seams):
    originals = copy.deepcopy(
        {key: value for key, value in inputs.items() if key != "cancel_event"}
    )
    schema_before = copy.deepcopy(seams.captured)
    result = facade.verify_configuration_protocol_references(**inputs)
    assert [stage for stage, _ in seams.calls] == ["snapshot", "predecessor", "kernel"]
    snapshot_arguments, original_arguments, kernel_arguments = [row[1] for row in seams.calls]
    assert set(snapshot_arguments) == {REQUEST_MAP, "cancel_event"}
    assert snapshot_arguments[REQUEST_MAP] is inputs[REQUEST_MAP]
    assert tuple(original_arguments) == PREDECESSOR_INPUTS
    assert all(original_arguments[key] is inputs[key] for key in PREDECESSOR_INPUTS)
    assert kernel_arguments["requests"] is seams.snapshots[0]
    assert kernel_arguments["raw_payload"] is inputs["raw_payload"]
    assert kernel_arguments["raw_payload"] != seams.predecessor.assembly.profile_bytes
    assert (
        kernel_arguments["raw_manifest"]
        is seams.predecessor.assembly.release.manifest.manifest_bytes
    )
    assert kernel_arguments["raw_manifest"] == inputs["raw_manifest"]
    assert kernel_arguments["raw_registry"] is inputs["raw_registry"]
    assert kernel_arguments["schema"] is seams.captured[0]
    assert kernel_arguments["expected_environment_id"] == "verified-environment"
    assert all(row[1]["cancel_event"] is inputs["cancel_event"] for row in seams.calls)
    assert result.references is seams.predecessor
    assert result.protocol_references is seams.protocol_observation
    assert seams.captured == schema_before
    assert {key: value for key, value in inputs.items() if key != "cancel_event"} == originals


def test_request_map_is_owned_before_original_verifier_can_run(inputs, seams, monkeypatch):
    original_request = inputs[REQUEST_MAP]["connection"]

    def mutate_caller(**kwargs):
        inputs[REQUEST_MAP].clear()
        inputs[REQUEST_MAP]["substitute"] = b"replacement"
        return seams.authenticate(**kwargs)

    monkeypatch.setattr(facade, "_verify_configuration_references", mutate_caller)
    facade.verify_configuration_protocol_references(**inputs)
    captured = seams.snapshots[0]
    assert len(captured.entries) == 1
    assert captured.entries[0].connection_id == "connection"
    assert type(captured.entries[0].request_bytes) is bytes
    assert captured.entries[0].request_bytes == original_request
    assert captured.entries[0].request_sha256 == sha256(original_request)
    assert seams.calls[-1][1]["requests"] is captured


def test_snapshot_failure_prevents_original_owner_and_kernel(inputs, seams, monkeypatch):
    failure = ValueError("configuration_protocol_references_request_map")

    def refuse(**kwargs):
        raise failure

    monkeypatch.setattr(facade, "_snapshot_native_connection_requests", refuse)
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_protocol_references(**inputs)
    assert caught.value is failure
    assert not seams.calls


@pytest.mark.parametrize("kind", [ValueError, RuntimeError])
def test_predecessor_failure_is_unchanged_and_stops_new_interpretation(
    inputs, seams, monkeypatch, kind
):
    failure = kind("original_owner_static_failure")

    def refuse(**kwargs):
        raise failure

    monkeypatch.setattr(facade, "_verify_configuration_references", refuse)
    with pytest.raises(kind) as caught:
        facade.verify_configuration_protocol_references(**inputs)
    assert caught.value is failure
    assert [stage for stage, _ in seams.calls] == ["snapshot"]


def test_predecessor_cleanup_custody_is_not_wrapped(inputs, seams, monkeypatch):
    process = object()
    directory = Path("retained-owned-custody")
    failure = _protected_key._CleanupPending(process, directory)

    def refuse(**kwargs):
        raise failure

    monkeypatch.setattr(facade, "_verify_configuration_references", refuse)
    with pytest.raises(_protected_key._CleanupPending) as caught:
        facade.verify_configuration_protocol_references(**inputs)
    assert caught.value is failure
    assert caught.value.process is process and caught.value.directory is directory
    assert [stage for stage, _ in seams.calls] == ["snapshot"]


@pytest.mark.parametrize("mismatch", ["payload", "manifest", "registry"])
def test_original_byte_binding_failure_precedes_kernel(inputs, seams, mismatch):
    if mismatch == "payload":
        seams.predecessor.assembly.configuration.payload_sha256 = "f" * 64
    elif mismatch == "manifest":
        seams.predecessor.assembly.release.manifest.manifest_bytes = b"substituted manifest"
    else:
        seams.predecessor.references.registry_sha256 = "f" * 64
    with pytest.raises(ValueError, match="^configuration_protocol_references_originals$") as caught:
        facade.verify_configuration_protocol_references(**inputs)
    assert caught.value.__cause__ is None
    assert [stage for stage, _ in seams.calls] == ["snapshot", "predecessor"]


def test_kernel_failure_is_unchanged(inputs, seams, monkeypatch):
    failure = ValueError("configuration_protocol_references_request_digest")

    def refuse(**kwargs):
        seams.check(**kwargs)
        raise failure

    monkeypatch.setattr(facade, "_check_native_protocol_all", refuse)
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_protocol_references(**inputs)
    assert caught.value is failure
    assert [stage for stage, _ in seams.calls] == ["snapshot", "predecessor", "kernel"]


@pytest.mark.parametrize("stage", ["entry", "snapshot", "predecessor", "kernel"])
def test_same_event_cancellation_stops_at_each_boundary(inputs, seams, monkeypatch, stage):
    if stage == "entry":
        inputs["cancel_event"].set()
        expected = []
    else:
        name, original, expected = {
            "snapshot": ("_snapshot_native_connection_requests", seams.snapshot, ["snapshot"]),
            "predecessor": (
                "_verify_configuration_references",
                seams.authenticate,
                ["snapshot", "predecessor"],
            ),
            "kernel": (
                "_check_native_protocol_all",
                seams.check,
                ["snapshot", "predecessor", "kernel"],
            ),
        }[stage]

        def cancel_after(**kwargs):
            result = original(**kwargs)
            inputs["cancel_event"].set()
            return result

        monkeypatch.setattr(facade, name, cancel_after)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_protocol_references(**inputs)
    assert [called for called, _ in seams.calls] == expected


def test_real_event_required_before_snapshot(inputs, seams):
    inputs["cancel_event"] = object()
    with pytest.raises(TypeError, match="^cancel_event$"):
        facade.verify_configuration_protocol_references(**inputs)
    assert not seams.calls


def test_cancellation_during_original_byte_binding_prevents_kernel(inputs, seams, monkeypatch):
    original = facade._digest

    def cancel_after_hash(value):
        digest = original(value)
        inputs["cancel_event"].set()
        return digest

    monkeypatch.setattr(facade, "_digest", cancel_after_hash)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_protocol_references(**inputs)
    assert [stage for stage, _ in seams.calls] == ["snapshot", "predecessor"]


@pytest.mark.parametrize(
    "name", ["schema", "schema_snapshot", "references", "verified", "cancel_callback"]
)
def test_caller_cannot_inject_captured_schema_or_prior_success(inputs, seams, name):
    with pytest.raises(TypeError):
        facade.verify_configuration_protocol_references(**inputs, **{name: object()})
    assert not seams.calls


def test_frozen_slotted_redacted_result_has_no_runtime_override(inputs, seams):
    result = facade.verify_configuration_protocol_references(**inputs)
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "__dict__")
    assert "original" not in repr(result)
    assert "verified-environment" not in repr(result)
    assert "references=" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.references = object()
    with pytest.raises(ValueError):
        dataclasses.replace(result, qualified_for_runtime=True)
    with pytest.raises(TypeError):
        facade.VerifiedConfigurationProtocolReferences(
            result.references, result.protocol_references, qualified_for_runtime=True
        )
