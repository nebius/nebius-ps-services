"""Composition seams only; actual signing and pinned-tool proof are integration work."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ai_support import _protected_key
from ai_support import release_artifact_signatures as owner
from ai_support.contracts import canonical_json

CORPUS = Path(__file__).resolve().parents[2] / "deployment/tests/fixtures/slice008/crypto"
SUBJECT = hashlib.sha256(b"unit artifact bytes").hexdigest()
TOOL = "a" * 64


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def reference(bundle, *, kind="signature", issuer="release", subject=SUBJECT):
    return {"kind": kind, "issuer": issuer, "subject_digest": subject, "digest": sha256(bundle)}


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    started = time.monotonic()
    clock = [started]
    # A module-local proxy leaves shared time and all earlier owners untouched.
    monkeypatch.setattr(owner, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    calls = []
    batches = []
    observations = []

    def authenticate(**arguments):
        calls.append(arguments)
        parsed = json.loads(arguments["raw_manifest"])
        manifest = SimpleNamespace(
            manifest_bytes=arguments["raw_manifest"],
            release_id="unit-release",
            manifest_sha256=sha256(arguments["raw_manifest"]),
            trust_policy_sha256=sha256(canonical_json(arguments["trust_policy"])),
            detached_signature_sha256=sha256(canonical_json(arguments["detached_signature"])),
            bundle_sha256=sha256(arguments["bundle_bytes"]),
            signer_identity="unit-signer",
            public_key_spki_sha256=_protected_key.public_key(arguments["public_key_pem"])[1],
            verifier_sha256=TOOL,
            verifier_version=_protected_key.COSIGN_VERSION,
        )
        result = SimpleNamespace(
            artifacts=SimpleNamespace(
                inventory=SimpleNamespace(
                    manifest=manifest,
                    packaging_catalog_sha256=sha256(arguments["packaging_catalog_bytes"]),
                    deployment_catalog_sha256=sha256(arguments["deployment_catalog_bytes"]),
                    configuration_schema_sha256=sha256(arguments["configuration_schema_bytes"]),
                ),
                payload_digests=tuple(row["digest"] for row in parsed["artifacts"]),
            )
        )
        observations.append(result)
        return result

    def batch(**arguments):
        batches.append(arguments)
        return TOOL

    monkeypatch.setattr(owner, "verify_release_evidence", authenticate)
    # This intentionally requires the real primitive to exist after integration;
    # it is not an import fallback for an unfinished preparation lane.
    monkeypatch.setattr(_protected_key, "verify_digests", batch)

    def inputs(references=None, *, origin="first_party", bundles=None):
        if bundles is None:
            bundles = [b"unit bundle bytes"]
        paths = {}
        for bundle in bundles:
            digest = sha256(bundle)
            (tmp_path / digest).write_bytes(bundle)
            paths[digest] = digest
        if references is None:
            references = [reference(bundles[0])]
        manifest = {
            "artifacts": [
                {
                    "artifact_id": "artifact:unit",
                    "origin": origin,
                    "digest": SUBJECT,
                    "evidence": references,
                }
            ]
        }
        return {
            "raw_manifest": json.dumps(manifest).encode(),
            "detached_signature": {"nested": {"value": "signature"}},
            "trust_policy": {"nested": [{"value": "policy"}]},
            "public_key_pem": (CORPUS / "manifest-public.pem").read_bytes(),
            "bundle_bytes": b"unit manifest bundle",
            "cosign_executable": tmp_path / "never-executed",
            "packaging_catalog_bytes": b"unit packaging",
            "deployment_catalog_bytes": b"unit deployment",
            "configuration_schema_bytes": b"unit schema",
            "artifact_root": tmp_path / "no-second-artifact-read",
            "payload_paths": {SUBJECT: "artifact-path-owned-by-original-boundary"},
            "evidence_root": tmp_path,
            "evidence_paths": paths,
            "cancel_event": threading.Event(),
        }

    return SimpleNamespace(
        inputs=inputs,
        calls=calls,
        batches=batches,
        observations=observations,
        clock=clock,
        started=started,
        authenticate=authenticate,
    )


def test_exact_once_owned_copies_and_unchanged_immutable_inputs(prepared):
    arguments = prepared.inputs()
    originals = {
        key: copy.deepcopy(arguments[key])
        for key in ("detached_signature", "trust_policy", "payload_paths", "evidence_paths")
    }
    result = owner.verify_release_artifact_signatures(**arguments)
    assert len(prepared.calls) == len(prepared.batches) == 1
    received = prepared.calls[0]
    for key, value in originals.items():
        assert arguments[key] == received[key] == value
        assert received[key] is not arguments[key]
    assert received["detached_signature"]["nested"] is not arguments["detached_signature"]["nested"]
    assert received["trust_policy"]["nested"] is not arguments["trust_policy"]["nested"]
    for key in (
        "raw_manifest",
        "public_key_pem",
        "bundle_bytes",
        "packaging_catalog_bytes",
        "deployment_catalog_bytes",
        "configuration_schema_bytes",
        "cancel_event",
    ):
        assert received[key] is arguments[key]
    assert result.manifest_sha256 == sha256(arguments["raw_manifest"])
    assert result.selected_bundle_bytes == len(b"unit bundle bytes")
    assert prepared.batches[0]["deadline_monotonic"] == prepared.started + 120.0
    assert prepared.batches[0]["signatures"] == ((SUBJECT, b"unit bundle bytes"),)


def test_mutating_caller_documents_and_paths_cannot_retarget_added_phase(prepared, monkeypatch):
    arguments = prepared.inputs()

    def mutate(**owned):
        arguments["detached_signature"]["nested"]["value"] = "changed"
        arguments["trust_policy"]["nested"][0]["value"] = "changed"
        arguments["payload_paths"].clear()
        arguments["evidence_paths"].clear()
        return prepared.authenticate(**owned)

    monkeypatch.setattr(owner, "verify_release_evidence", mutate)
    owner.verify_release_artifact_signatures(**arguments)
    assert prepared.calls[0]["detached_signature"]["nested"]["value"] == "signature"
    assert prepared.calls[0]["trust_policy"]["nested"][0]["value"] == "policy"
    assert prepared.calls[0]["evidence_paths"]
    assert len(prepared.batches) == 1


@pytest.mark.parametrize("kind", [ValueError, RuntimeError])
def test_original_owner_failure_is_not_reclassified(prepared, monkeypatch, kind):
    failure = kind("original-owner-static-reason")

    def refuse(**arguments):
        raise failure

    monkeypatch.setattr(owner, "verify_release_evidence", refuse)
    with pytest.raises(kind) as caught:
        owner.verify_release_artifact_signatures(**prepared.inputs())
    assert caught.value is failure
    assert not prepared.batches


@pytest.mark.parametrize("phase", ["original", "batch"])
def test_cleanup_pending_retains_identical_custody_object(prepared, monkeypatch, phase, tmp_path):
    handle = object()
    failure = _protected_key._CleanupPending(handle, tmp_path / "retained-custody")

    def refuse(**arguments):
        raise failure

    if phase == "original":
        monkeypatch.setattr(owner, "verify_release_evidence", refuse)
    else:
        monkeypatch.setattr(_protected_key, "verify_digests", refuse)
    with pytest.raises(_protected_key._CleanupPending) as caught:
        owner.verify_release_artifact_signatures(**prepared.inputs())
    assert caught.value is failure
    assert caught.value.process is handle
    assert caught.value.directory == tmp_path / "retained-custody"


def test_repeats_order_required_ids_and_upstream_attribution(prepared):
    first, second = b"first unit bundle", b"second unit bundle"
    rows = [
        reference(first, issuer="upstream"),
        reference(second),
        reference(first),
        reference(first),
        reference(second, kind="upstream_signature", issuer="upstream"),
    ]
    result = owner.verify_release_artifact_signatures(
        **prepared.inputs(rows, bundles=[first, second])
    )
    assert [row.evidence_index for row in result.signatures] == [1, 2, 3]
    assert [row.bundle_sha256 for row in result.signatures] == [
        sha256(second),
        sha256(first),
        sha256(first),
    ]
    assert prepared.batches[0]["signatures"] == (
        (SUBJECT, second),
        (SUBJECT, first),
        (SUBJECT, first),
    )
    assert result.selected_bundle_bytes == len(second) + 2 * len(first)
    assert result.selected_reference_count == 3
    assert result.required_artifact_ids == ("artifact:unit",)
    assert result.unverified_upstream_signature_reference_count == 2


def test_required_artifact_ids_keep_manifest_order(prepared):
    arguments = prepared.inputs()
    manifest = json.loads(arguments["raw_manifest"])
    first = manifest["artifacts"][0]
    first["artifact_id"] = "z-first"
    second = copy.deepcopy(first)
    second["artifact_id"] = "a-second"
    second["origin"] = "upstream_assembly"
    manifest["artifacts"].append(second)
    arguments["raw_manifest"] = json.dumps(manifest).encode()
    result = owner.verify_release_artifact_signatures(**arguments)
    assert result.required_artifact_ids == ("z-first", "a-second")
    assert tuple(row.artifact_id for row in result.signatures) == ("z-first", "a-second")


def test_invalid_additional_signature_is_passed_to_batch_and_refuses_whole_result(
    prepared, monkeypatch
):
    first, second = b"first selected bundle", b"invalid additional bundle"
    arguments = prepared.inputs([reference(first), reference(second)], bundles=[first, second])
    failure = ValueError("artifact_signature_invalid")

    def refuse(**kwargs):
        assert kwargs["signatures"] == ((SUBJECT, first), (SUBJECT, second))
        raise failure

    monkeypatch.setattr(_protected_key, "verify_digests", refuse)
    with pytest.raises(ValueError) as caught:
        owner.verify_release_artifact_signatures(**arguments)
    assert caught.value is failure


def test_empty_optional_coverage_does_not_read_or_call_crypto(prepared, monkeypatch):
    arguments = prepared.inputs(
        [reference(b"unit bundle bytes", issuer="upstream")], origin="upstream_vendor"
    )

    def forbidden(*args, **kwargs):
        pytest.fail("empty selection opened an added-phase payload reader")

    monkeypatch.setattr(owner, "_Payloads", forbidden)
    result = owner.verify_release_artifact_signatures(**arguments)
    assert result.artifact_verifier_sha256 is None
    assert result.selected_reference_count == result.selected_bundle_bytes == 0
    assert result.signatures == result.required_artifact_ids == ()
    assert result.unverified_upstream_signature_reference_count == 1
    assert not prepared.batches


@pytest.mark.parametrize("origin", ["first_party", "upstream_assembly"])
def test_required_artifact_without_selected_release_coverage_is_a_subject_refusal(prepared, origin):
    with pytest.raises(ValueError, match="^artifact_signature_subject$"):
        owner.verify_release_artifact_signatures(**prepared.inputs([], origin=origin))
    assert not prepared.batches


@pytest.mark.parametrize("mutation", ["wrong_artifact_subject", "not_observed_payload"])
def test_subject_requires_exact_artifact_digest_and_current_payload_membership(
    prepared, monkeypatch, mutation
):
    arguments = prepared.inputs()
    if mutation == "wrong_artifact_subject":
        manifest = json.loads(arguments["raw_manifest"])
        manifest["artifacts"][0]["evidence"][0]["subject_digest"] = "b" * 64
        arguments["raw_manifest"] = json.dumps(manifest).encode()
    else:

        def missing(**owned):
            result = prepared.authenticate(**owned)
            result.artifacts.payload_digests = ("c" * 64,)
            return result

        monkeypatch.setattr(owner, "verify_release_evidence", missing)
    with pytest.raises(ValueError, match="^artifact_signature_subject$"):
        owner.verify_release_artifact_signatures(**arguments)
    assert not prepared.batches


@pytest.mark.parametrize("count", [256, 257])
def test_reference_limit_precedes_selected_bundle_reads(prepared, monkeypatch, count):
    arguments = prepared.inputs([reference(b"unit bundle bytes")] * count)
    opens = []
    original = owner._Payloads

    def observe(*args, **kwargs):
        opens.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, "_Payloads", observe)
    if count == 256:
        result = owner.verify_release_artifact_signatures(**arguments)
        assert result.selected_reference_count == 256
        assert result.selected_bundle_bytes == count * len(b"unit bundle bytes")
        assert len(opens) == 1
    else:
        with pytest.raises(ValueError, match="^artifact_signature_limits$"):
            owner.verify_release_artifact_signatures(**arguments)
        assert not opens and not prepared.batches


@pytest.mark.parametrize("count", [16, 17])
def test_exact_aggregate_bound_counts_repeated_fresh_reads(prepared, monkeypatch, count):
    bundle = b"x" * (1024**2)
    arguments = prepared.inputs([reference(bundle)] * count, bundles=[bundle])
    reads = []
    original = owner._Payloads.read

    def observe(self, *args, **kwargs):
        reads.append((self.deadline, kwargs["bytes_limit"]))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(owner._Payloads, "read", observe)
    if count == 16:
        result = owner.verify_release_artifact_signatures(**arguments)
        assert result.selected_bundle_bytes == 16 * 1024**2
    else:
        with pytest.raises(ValueError, match="^artifact_signature_limits$"):
            owner.verify_release_artifact_signatures(**arguments)
        assert not prepared.batches
    assert reads == [(prepared.started + 120.0, 1024**2)] * 16


def test_reader_oversize_or_unsafe_file_refusal_has_one_sanitized_code(prepared):
    bundle = b"x" * (1024**2 + 1)
    with pytest.raises(ValueError, match="^artifact_signature_bundle_file$"):
        owner.verify_release_artifact_signatures(**prepared.inputs(bundles=[bundle]))
    assert not prepared.batches


def test_each_repeat_reopens_and_rehashes_actual_evidence(prepared, monkeypatch):
    bundle = b"unit bundle bytes"
    arguments = prepared.inputs([reference(bundle)] * 2)
    original = owner._Payloads.read
    reads = []

    def mutate(self, *args, **kwargs):
        data = original(self, *args, **kwargs)
        reads.append(True)
        (arguments["evidence_root"] / sha256(bundle)).write_bytes(b"mutated evidence")
        return data

    monkeypatch.setattr(owner._Payloads, "read", mutate)
    with pytest.raises(ValueError, match="^artifact_signature_bundle_file$"):
        owner.verify_release_artifact_signatures(**arguments)
    assert len(reads) == 1 and not prepared.batches


def test_descriptor_closed_before_batch_and_final_cancellation(prepared, monkeypatch):
    arguments = prepared.inputs()
    descriptors = []
    original = owner._Payloads

    def observe(*args, **kwargs):
        files = original(*args, **kwargs)
        descriptors.append(files.root)
        return files

    def cancel(**kwargs):
        with pytest.raises(OSError):
            os.fstat(descriptors[0])
        arguments["cancel_event"].set()
        return TOOL

    monkeypatch.setattr(owner, "_Payloads", observe)
    monkeypatch.setattr(_protected_key, "verify_digests", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner.verify_release_artifact_signatures(**arguments)


def test_phase_deadline_starts_after_original_authentication_and_never_resets(
    prepared, monkeypatch
):
    original = owner._Payloads.read

    def slow_original(**owned):
        prepared.clock[0] += 1000
        return prepared.authenticate(**owned)

    def slow_read(self, *args, **kwargs):
        assert self.deadline == prepared.started + 1120.0
        prepared.clock[0] += 20
        return original(self, *args, **kwargs)

    monkeypatch.setattr(owner, "verify_release_evidence", slow_original)
    monkeypatch.setattr(owner._Payloads, "read", slow_read)
    owner.verify_release_artifact_signatures(**prepared.inputs())
    assert prepared.batches[0]["deadline_monotonic"] == prepared.started + 1120.0


@pytest.mark.parametrize("where", ["selection", "read", "read_failure"])
def test_expiry_is_operational_and_closes_owned_descriptors(prepared, monkeypatch, where):
    descriptors = []
    original_open = owner._Payloads

    def capture(*args, **kwargs):
        files = original_open(*args, **kwargs)
        descriptors.append(files.root)
        return files

    monkeypatch.setattr(owner, "_Payloads", capture)
    if where == "selection":
        original_select = owner._select

        def expire(*args):
            prepared.clock[0] += 120
            return original_select(*args)

        monkeypatch.setattr(owner, "_select", expire)
    else:
        original_read = original_open.read

        def expire_read(self, *args, **kwargs):
            prepared.clock[0] += 121
            if where == "read_failure":
                raise ValueError("payload_file")
            return original_read(self, *args, **kwargs)

        monkeypatch.setattr(original_open, "read", expire_read)
    with pytest.raises(RuntimeError, match="^artifact_signature_deadline$"):
        owner.verify_release_artifact_signatures(**prepared.inputs())
    assert not prepared.batches
    for descriptor in descriptors:
        with pytest.raises(OSError):
            os.fstat(descriptor)


def test_spki_mismatch_and_wrong_batch_tool_are_not_success(prepared, monkeypatch):
    def changed_key_observation(**owned):
        result = prepared.authenticate(**owned)
        result.artifacts.inventory.manifest.public_key_spki_sha256 = "f" * 64
        return result

    monkeypatch.setattr(owner, "verify_release_evidence", changed_key_observation)
    with pytest.raises(ValueError, match="^artifact_signature_trust_key$"):
        owner.verify_release_artifact_signatures(**prepared.inputs())
    monkeypatch.setattr(owner, "verify_release_evidence", prepared.authenticate)
    monkeypatch.setattr(_protected_key, "verify_digests", lambda **kwargs: "b" * 64)
    with pytest.raises(RuntimeError, match="^artifact_signature_verifier_unavailable$"):
        owner.verify_release_artifact_signatures(**prepared.inputs())


def test_unsupported_curve_rejects_even_without_selected_references(prepared):
    arguments = prepared.inputs([], origin="upstream_vendor")
    arguments["public_key_pem"] = (
        ec.generate_private_key(ec.SECP384R1())
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    with pytest.raises(ValueError, match="^artifact_signature_key_profile$"):
        owner.verify_release_artifact_signatures(**arguments)
    assert not prepared.batches


def test_results_expose_only_immutable_observations_and_fixed_false_flags(prepared):
    result = owner.verify_release_artifact_signatures(**prepared.inputs())
    assert result.scope == "local-release-artifact-signatures"
    assert result.artifact_verifier_sha256 == result.manifest_verifier_sha256 == TOOL
    assert isinstance(result.signatures, tuple)
    assert not hasattr(result, "__dict__")
    for name in (
        "evidence_authenticity_verified",
        "qualification_verified",
        "qualified_for_runtime",
    ):
        assert getattr(result, name) is False
        with pytest.raises(ValueError):
            dataclasses.replace(result, **{name: True})
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.signatures[0].subject_sha256 = "f" * 64
    assert "unit bundle bytes" not in repr(result)
    assert "BEGIN PUBLIC KEY" not in repr(result)


@pytest.mark.parametrize(
    "field,value",
    [
        ("raw_manifest", bytearray(b"mutable")),
        ("detached_signature", []),
        ("trust_policy", {"object": object()}),
        ("payload_paths", {"key": Path("path")}),
        ("evidence_paths", {1: "path"}),
    ],
)
def test_invalid_snapshot_inputs_fail_before_original_owner(prepared, field, value):
    arguments = prepared.inputs()
    arguments[field] = value
    with pytest.raises(ValueError, match="^artifact_signature_input$"):
        owner.verify_release_artifact_signatures(**arguments)
    assert not prepared.calls and not prepared.batches


def test_actual_event_and_early_cancellation_are_required(prepared):
    arguments = prepared.inputs()
    arguments["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner.verify_release_artifact_signatures(**arguments)
    arguments["cancel_event"] = object()
    with pytest.raises(TypeError, match="^cancel_event$"):
        owner.verify_release_artifact_signatures(**arguments)
    assert not prepared.calls
