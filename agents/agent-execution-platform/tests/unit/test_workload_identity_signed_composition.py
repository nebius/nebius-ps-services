"""Actual original signature chains; controlled declarations, never runtime proof."""

import base64
import copy
import threading

import pytest
from tests.fixtures import workload_identity_declarations as fixture
from tests.unit.test_configuration_assembly import inputs as inputs
from tests.unit.test_configuration_assembly import native_inputs as native_inputs
from tests.unit.test_configuration_assembly import reference_candidate

from ai_support import configuration_artifacts as owner
from ai_support.contracts import canonical_json, strict_json


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "unused",
        "evidence_consumer",
        "configuration_invalid",
        "changed_bytes",
        "configuration_signature",
        "release_signature",
    ],
)
def test_original_signature_and_workload_declaration_composition(native_inputs, monkeypatch, case):
    original_install = fixture.install_identity

    def install(profile, registry, manifest):
        from tests.unit.test_configuration_workload_identity import set_blob

        blobs = original_install(profile, registry, manifest)
        if case == "unused":
            del profile["spec"]["services"][-1]["workload_identity_binding_id"]
        elif case == "evidence_consumer":
            evidence = strict_json(blobs["workload-qualification"])
            evidence["consumer_id"] = "foreign-consumer"
            set_blob((profile, registry, manifest, blobs), "workload-qualification", evidence)
        elif case == "configuration_invalid":
            set_blob(
                (profile, registry, manifest, blobs), "workload-configuration", {"project": 42}
            )
        return blobs

    monkeypatch.setattr(fixture, "install_identity", install)
    reference_candidate(native_inputs, workload_identity=True)
    if case == "changed_bytes":
        native_inputs["workload_identity_artifact_bytes_by_id"]["workload-configuration"] = b"{}"
    elif case in {"configuration_signature", "release_signature"}:
        field = case.removesuffix("_signature") + "_bundle_bytes"
        bundle = strict_json(native_inputs[field])
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[field] = canonical_json(bundle)
        if case == "release_signature":
            native_inputs["release_signature"]["bundle_digest"] = fixture.sha(native_inputs[field])
    before = copy.deepcopy(native_inputs)
    schema_calls = 0
    capture = owner._schemas

    def schemas():
        nonlocal schema_calls
        schema_calls += 1
        return capture()

    monkeypatch.setattr(owner, "_schemas", schemas)
    if case not in {"success", "unused"}:
        expected = (
            "configuration_workload_identity_content"
            if case in {"evidence_consumer", "configuration_invalid", "changed_bytes"}
            else None
        )
        with pytest.raises(ValueError, match=expected):
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    else:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        declarations = result.workload_identity
        assert len(declarations.binding_references) == 1
        assert len(declarations.artifact_references) == 3
        assert len(declarations.service_references) == int(case == "success")
        assert declarations.profile_sha256 == result.assembly.profile_sha256
        assert declarations.schema_sha256 == result.assembly.schema_sha256
        assert declarations.registry_sha256 == fixture.sha(native_inputs["raw_registry"])
        assert not declarations.qualified_for_runtime and not result.qualified_for_runtime
        assert (
            result.assembly.configuration.public_key_spki_sha256
            != result.assembly.release.manifest.public_key_spki_sha256
        )
    assert schema_calls == 1
    assert native_inputs == before
