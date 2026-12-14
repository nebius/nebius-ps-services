"""Actual independent signatures retain declarations without granting native authority."""

import builtins
import copy
import dataclasses
import os
import threading
from pathlib import Path

import pytest
from tests.unit.test_configuration_assembly import inputs as inputs
from tests.unit.test_configuration_assembly import native_inputs as native_inputs
from tests.unit.test_configuration_assembly import reference_candidate
from tests.unit.test_configuration_native_resources import (
    artifact_revision,
    declaration,
    repository_revision,
    revision,
)
from tests.unit.test_configuration_permission_assembly import resign

from ai_support import configuration_artifacts as owner
from ai_support import configuration_references as references
from ai_support.contracts import canonical_json, strict_json


def prepare(arguments, count=1, *, case="success", kind="native_integration_profile"):
    reference_candidate(arguments, case=case)
    profile = strict_json(arguments["raw_payload"])
    rows = []
    for index in range(count):
        make_revision = {
            "repository_binding": repository_revision,
            "artifact_destination": artifact_revision,
            "native_integration_profile": revision,
        }[kind]
        binding, observed = make_revision(
            ("tenant-a", f"project-{index}", arguments["expected_environment_id"])
        )
        rows.append(declaration(binding, observed))
    if rows:
        profile["spec"]["native_resource_reviews"] = rows
    resign(arguments, profile, strict_json(arguments["raw_manifest"]))
    return profile, rows


@pytest.mark.parametrize(
    "kind", ["native_integration_profile", "repository_binding", "artifact_destination"]
)
@pytest.mark.parametrize("count", [0, 1, 2])
def test_actual_independent_signatures_retain_exact_declarations(
    native_inputs, monkeypatch, count, kind
):
    profile, rows = prepare(native_inputs, count, kind=kind)
    before = copy.deepcopy(native_inputs)
    verify = owner._protected_key.verify_blob
    checks, signatures = [], []
    original = references._check_native_resource_reviews

    def signature(**kwargs):
        result = verify(**kwargs)
        signatures.append(kwargs["raw_blob"])
        return result

    def inspect_declarations(*args, **kwargs):
        assert signatures == [before["raw_revision"], before["raw_manifest"]]
        result = original(*args, **kwargs)
        checks.append(result)
        return result

    monkeypatch.setattr(owner._protected_key, "verify_blob", signature)
    monkeypatch.setattr(references, "_check_native_resource_reviews", inspect_declarations)
    result = owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    retained = result.references.native_review_declarations
    assert checks == [retained]
    assert [strict_json(row.declaration_bytes) for row in retained] == rows
    assembled = strict_json(result.assembly.profile_bytes)
    assembled["spec"].pop("configuration_digest")
    assembled["spec"].pop("release_manifest_digest")
    assert assembled == profile
    assert result.qualified_for_runtime is False
    assert (
        result.assembly.configuration.public_key_spki_sha256
        != result.assembly.release.manifest.public_key_spki_sha256
    )
    for row in retained:
        assert row.qualified_for_runtime is False and row.revision == 1
        assert not hasattr(row, "review_approved") and not hasattr(row, "active_generation")
        assert "tenant-a" not in repr(row) and "unresolved" not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.revision = 2
    assert native_inputs == before


@pytest.mark.parametrize(
    "case",
    ["digest", "environment", "configuration", "duplicate", "order", "kind", "extra", "revision"],
)
def test_correctly_resigned_invalid_declarations_are_rejected(native_inputs, case):
    profile, rows = prepare(native_inputs, 2 if case == "order" else 1)
    row = rows[0]
    if case == "digest":
        row["binding"]["configuration_digest"] = "f" * 64
    elif case == "environment":
        row["binding"]["environment_id"] = "other-environment"
    elif case == "configuration":
        row["configuration"]["deadline_seconds"] += 1
    elif case == "duplicate":
        rows.append(copy.deepcopy(row))
    elif case == "order":
        rows.reverse()
    elif case == "kind":
        row["binding"]["resource_kind"] = "repository_binding"
    elif case == "extra":
        row["configuration_review_evidence_ref"] = "unapproved"
    else:
        row["binding"]["revision"] = True
    resign(native_inputs, profile, strict_json(native_inputs["raw_manifest"]))
    with pytest.raises(ValueError):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("chain", ["configuration", "release"])
def test_failed_actual_signature_never_reaches_reference_projection(
    native_inputs, monkeypatch, chain
):
    prepare(native_inputs)
    key = f"{chain}_bundle_bytes"
    bundle = strict_json(native_inputs[key])
    signature = bundle["messageSignature"]["signature"]
    bundle["messageSignature"]["signature"] = ("A" if signature[0] != "A" else "B") + signature[1:]
    native_inputs[key] = canonical_json(bundle)
    if chain == "release":
        import hashlib

        native_inputs["release_signature"]["bundle_digest"] = hashlib.sha256(
            native_inputs[key]
        ).hexdigest()

    def forbidden(*args, **kwargs):
        pytest.fail("reference declaration projection ran after failed authentication")

    monkeypatch.setattr(references, "_check_native_resource_reviews", forbidden)
    with pytest.raises(ValueError):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_unsigned_payload_substitution_is_rejected(native_inputs):
    profile, _ = prepare(native_inputs)
    profile["spec"].pop("native_resource_reviews")
    native_inputs["raw_payload"] = canonical_json(profile)
    with pytest.raises(ValueError):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_existing_model_service_failure_precedes_native_projection(native_inputs, monkeypatch):
    prepare(native_inputs, case="model_binding_missing")

    def forbidden(*args, **kwargs):
        pytest.fail("native projection bypassed the earlier model-service guard")

    monkeypatch.setattr(references, "_check_native_resource_reviews", forbidden)
    with pytest.raises(ValueError, match="configuration_references_model_binding"):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_new_reference_projection_performs_no_file_io(native_inputs, monkeypatch):
    prepare(native_inputs)
    original = references._check_native_resource_reviews
    calls = []

    def forbidden(*args, **kwargs):
        pytest.fail("new pure reference projection attempted file I/O")

    def inspect_declarations(*args, **kwargs):
        with monkeypatch.context() as patch:
            patch.setattr(builtins, "open", forbidden)
            patch.setattr(os, "open", forbidden)
            patch.setattr(Path, "read_bytes", forbidden)
            patch.setattr(Path, "read_text", forbidden)
            result = original(*args, **kwargs)
        calls.append(result)
        return result

    monkeypatch.setattr(references, "_check_native_resource_reviews", inspect_declarations)
    result = owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert calls == [result.references.native_review_declarations]


@pytest.mark.parametrize("when", ["before", "after_projection"])
def test_operation_cancellation_prevents_publication(native_inputs, monkeypatch, when):
    prepare(native_inputs)
    event = threading.Event()
    original = references._check_native_resource_reviews
    calls = []

    def inspect_declarations(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(result)
        event.set()
        return result

    monkeypatch.setattr(references, "_check_native_resource_reviews", inspect_declarations)
    if when == "before":
        event.set()
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_configuration_references(**native_inputs, cancel_event=event)
    assert len(calls) == (0 if when == "before" else 1)
