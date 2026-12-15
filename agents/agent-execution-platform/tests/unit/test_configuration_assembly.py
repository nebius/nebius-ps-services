"""Independent signed-input composition, without admission/runtime authority."""

import base64
import copy
import dataclasses
import hashlib
import json
import os
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from tests.fixtures.retained_release_catalogs import catalog_bytes

from ai_support import configuration_artifacts as owner
from ai_support.contracts import DATA, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "deployment/tests/fixtures/slice008/crypto"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def signed(data):
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key()
    pem = public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    digest = sha(
        public.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    bundle = canonical_json(
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {
                "publicKey": {"hint": base64.b64encode(bytes.fromhex(digest)).decode()}
            },
            "messageSignature": {
                "messageDigest": {
                    "algorithm": "SHA2_256",
                    "digest": base64.b64encode(hashlib.sha256(data).digest()).decode(),
                },
                "signature": base64.b64encode(key.sign(data, ec.ECDSA(hashes.SHA256()))).decode(),
            },
        }
    )
    return pem, digest, bundle


def configuration(arguments, payload):
    raw = canonical_json(payload)
    repository = payload["spec"]["configuration_repositories"][0]
    revision = canonical_json(
        {
            "repository_binding_id": repository["binding_id"],
            "environment_id": repository["environment_id"],
            "configuration_digest": sha(raw),
            "commit_sha": "a" * 40,
            "generation": 1,
            "review_evidence_id": "unapproved-synthetic-review",
        }
    )
    pem, digest, bundle = signed(revision)
    arguments.update(
        raw_revision=revision,
        raw_payload=raw,
        configuration_trust_policy={
            "repository_binding_id": repository["binding_id"],
            "environment_id": repository["environment_id"],
            "trusted_keys": [{"signer_identity": "private-test", "public_key_digest": digest}],
        },
        configuration_signer_identity="private-test",
        configuration_public_key_pem=pem,
        configuration_bundle_bytes=bundle,
        expected_repository_binding_id=repository["binding_id"],
        expected_environment_id=repository["environment_id"],
        expected_deployment_id=payload["metadata"]["name"],
    )


def release(arguments, schema):
    manifest = strict_json((CORPUS / "original-manifest.json").read_bytes())
    manifest["configuration_schema_digest"] = sha(schema)
    manifest["packaging_catalog_digest"] = sha(arguments["packaging_catalog_bytes"])
    manifest["deployment_catalog_digest"] = sha(arguments["deployment_catalog_bytes"])
    for artifact in manifest["artifacts"]:
        if artifact["artifact_id"] == "schema:aep-schema":
            artifact["digest"] = sha(schema)
            for evidence in artifact["evidence"]:
                evidence["subject_digest"] = sha(schema)
    raw = canonical_json(manifest)
    pem, digest, bundle = signed(raw)
    arguments.update(
        raw_manifest=raw,
        release_public_key_pem=pem,
        release_bundle_bytes=bundle,
        release_signature={
            "manifest_digest": sha(raw),
            "signer_identity": manifest["signer_identity"],
            "bundle_digest": sha(bundle),
            "bundle_url": "https://example.invalid/local-bundle",
        },
        release_trust_policy={
            "trusted_keys": [
                {"signer_identity": manifest["signer_identity"], "public_key_digest": digest}
            ]
        },
    )


def runtime_resource(root):
    """Explicit unit package fixture; never a production checkout fallback."""
    from tests.unit.test_configuration_model_artifacts import UNIT_RUNTIME_LOCK

    (root / "agent-runtime.uv.lock").write_bytes(UNIT_RUNTIME_LOCK)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    package = tmp_path / "package-data"
    (package / "schemas").mkdir(parents=True)
    (package / "schemas/domain.schema.json").write_bytes(
        (DATA / "schemas/domain.schema.json").read_bytes()
    )
    (package / "current-human-access.json").write_bytes(
        (DATA / "current-human-access.json").read_bytes()
    )
    runtime_resource(package)
    monkeypatch.setattr(owner, "DATA", package)
    from ai_support import human_access_catalog

    monkeypatch.setattr(human_access_catalog, "DATA", package)
    domain = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
    payload = next(
        row["value"] for row in domain["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    for name in ("configuration_digest", "release_manifest_digest"):
        del payload["spec"][name]
    arguments = {
        "cosign_executable": tmp_path / "missing",
        # Current configuration/schema composition with the retained release generation.
        **catalog_bytes(),
    }
    configuration(arguments, payload)
    release(arguments, (DATA / "schemas/domain.schema.json").read_bytes())
    return arguments


@pytest.fixture
def native_inputs(inputs):
    path = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not path:
        pytest.skip("Actual native composition requires the pinned local executable")
    inputs["cosign_executable"] = Path(path)
    return inputs


def test_independent_native_signatures_insert_only_two_exact_digests(native_inputs):
    before = copy.deepcopy(native_inputs)
    result = owner.verify_and_assemble_configuration(
        **native_inputs, cancel_event=threading.Event()
    )
    assert native_inputs == before
    expected = strict_json(before["raw_payload"])
    expected["spec"]["configuration_digest"] = sha(before["raw_payload"])
    expected["spec"]["release_manifest_digest"] = sha(before["raw_manifest"])
    assert result.profile_bytes == canonical_json(expected)
    assert result.profile_sha256 == sha(result.profile_bytes)
    assert result.profile_sha256 != result.configuration.payload_sha256
    assert (
        result.schema_sha256
        == result.configuration.schema_sha256
        == result.release.configuration_schema_sha256
    )
    assert (
        result.configuration.public_key_spki_sha256
        != result.release.manifest.public_key_spki_sha256
    )
    assert result.configuration.revision_bytes == before["raw_revision"]
    assert result.release.manifest.manifest_bytes == before["raw_manifest"]
    assert (
        result.configuration.qualified_for_runtime
        is result.release.qualified_for_runtime
        is result.qualified_for_runtime
        is False
    )
    assert result.release.artifact_payloads_verified is result.release.evidence_verified is False
    assert not hasattr(result, "review_approved") and not hasattr(result, "active_generation")
    assert "private-test" not in repr(result) and "sample/project" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.profile_bytes = b"{}"


def test_cancellation_between_signature_chains_prevents_second_verifier(inputs, monkeypatch):
    event = threading.Event()
    calls = []

    def first_signature(**kwargs):
        assert kwargs["cancel_event"] is event
        calls.append(kwargs["raw_blob"])
        event.set()
        return "f" * 64

    monkeypatch.setattr(owner._protected_key, "verify_blob", first_signature)
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=event)
    assert calls == [inputs["raw_revision"]]


def test_same_operation_event_reaches_both_chains_without_retained_input_changes(
    inputs, monkeypatch
):
    event = threading.Event()
    before = copy.deepcopy(inputs)
    calls = []

    def signature(**kwargs):
        calls.append((kwargs["cancel_event"], kwargs["raw_blob"]))
        return "f" * 64

    monkeypatch.setattr(owner._protected_key, "verify_blob", signature)
    result = owner.verify_and_assemble_configuration(**inputs, cancel_event=event)
    assert calls == [(event, inputs["raw_revision"]), (event, inputs["raw_manifest"])]
    assert inputs == before
    assert "cancel_event" not in dataclasses.asdict(result)
    assert result.profile_sha256 == sha(result.profile_bytes)


@pytest.mark.parametrize("field", ["configuration_schema_bytes", "configuration", "release"])
def test_no_schema_or_preconstructed_verification_override(inputs, field):
    inputs[field] = object()
    with pytest.raises(TypeError, match="unexpected keyword"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field,limit",
    [
        ("raw_revision", 16384),
        ("configuration_public_key_pem", 16384),
        ("release_public_key_pem", 16384),
        ("raw_payload", 1048576),
        ("configuration_bundle_bytes", 1048576),
        ("raw_manifest", 1048576),
        ("release_bundle_bytes", 1048576),
        ("packaging_catalog_bytes", 1048576),
        ("deployment_catalog_bytes", 1048576),
    ],
)
@pytest.mark.parametrize("case", ["oversize", "mutable", "empty"])
def test_byte_limits_precede_policy_copy_schema_and_crypto(inputs, monkeypatch, field, limit, case):
    inputs[field] = (
        b"x" * (limit + 1) if case == "oversize" else bytearray(b"x") if case == "mutable" else b""
    )
    monkeypatch.setattr(
        owner, "_bounded_policy", lambda *_args, **_kwargs: pytest.fail("copy started")
    )
    monkeypatch.setattr(owner, "_schemas", lambda: pytest.fail("schema started"))
    with pytest.raises(ValueError, match="^configuration_assembly_bytes$"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field,limit",
    [
        ("configuration_trust_policy", 1048576),
        ("release_trust_policy", 1048576),
        ("release_signature", 16384),
    ],
)
@pytest.mark.parametrize("case", ["bytes", "depth", "cycle", "custom"])
def test_mutable_input_snapshot_bounds_precede_validation(inputs, monkeypatch, field, limit, case):
    if case == "bytes":
        value = {"secret": "x" * limit}
    elif case == "cycle":
        value = {}
        value["secret"] = value
    elif case == "depth":
        value = {}
        for _ in range(34):
            value = {"secret": value}
    else:

        class Unexpected(dict):
            def items(self):
                pytest.fail("untrusted mapping hook")

        value = Unexpected()
    inputs[field] = value
    monkeypatch.setattr(owner, "_schemas", lambda: pytest.fail("schema validation started"))
    with pytest.raises(ValueError, match="^configuration_policy$"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=threading.Event())


def test_policies_and_signature_metadata_detach_before_both_verifiers(native_inputs, monkeypatch):
    original = owner._schemas
    private_hash = sha(canonical_json(native_inputs["configuration_trust_policy"]))
    release_hash = sha(canonical_json(native_inputs["release_trust_policy"]))
    signature_hash = sha(canonical_json(native_inputs["release_signature"]))

    def mutate_inputs():
        for name in ("configuration_trust_policy", "release_trust_policy", "release_signature"):
            native_inputs[name].clear()
        return original()

    monkeypatch.setattr(owner, "_schemas", mutate_inputs)
    result = owner.verify_and_assemble_configuration(
        **native_inputs, cancel_event=threading.Event()
    )
    assert result.configuration.trust_policy_sha256 == private_hash
    assert result.release.manifest.trust_policy_sha256 == release_hash
    assert result.release.manifest.detached_signature_sha256 == signature_hash


def test_valid_signatures_do_not_authorize_another_configuration_schema(native_inputs):
    # A real fresh signature over the unchanged historical schema declaration.
    release(native_inputs, (CORPUS / "configuration-schema.json").read_bytes())
    with pytest.raises(ValueError, match="^inventory_catalog_digest$"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field", ["expected_repository_binding_id", "expected_environment_id", "expected_deployment_id"]
)
def test_assembly_retains_independent_private_scope_checks(inputs, field):
    inputs[field] = "foreign"
    with pytest.raises(ValueError, match="^configuration_scope$"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("side", ["configuration", "release"])
@pytest.mark.parametrize("case", ["signature", "key", "trust", "malformed"])
def test_neither_trust_chain_can_replace_the_other(native_inputs, side, case):
    if case == "signature":
        value = strict_json(native_inputs[side + "_bundle_bytes"])
        signature = bytearray(base64.b64decode(value["messageSignature"]["signature"]))
        signature[-1] ^= 1
        value["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[side + "_bundle_bytes"] = canonical_json(value)
        if side == "release":
            native_inputs["release_signature"]["bundle_digest"] = sha(
                native_inputs["release_bundle_bytes"]
            )
    elif case == "key":
        other = "release" if side == "configuration" else "configuration"
        native_inputs[side + "_public_key_pem"] = native_inputs[other + "_public_key_pem"]
    elif case == "trust":
        native_inputs[side + "_trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    else:
        native_inputs[side + "_bundle_bytes"] = b"{}"
        if side == "release":
            native_inputs["release_signature"]["bundle_digest"] = sha(b"{}")
    with pytest.raises(ValueError, match="^(configuration|release)_"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field",
    [
        "raw_revision",
        "raw_payload",
        "raw_manifest",
        "packaging_catalog_bytes",
        "deployment_catalog_bytes",
    ],
)
def test_tampered_original_content_is_rejected(native_inputs, field):
    native_inputs[field] += b"\n"
    with pytest.raises(ValueError):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["parallel_children", "memory_reserve", "duplicate_resource", "float_quantity"]
)
def test_signed_payload_must_pass_shared_resource_budget_semantics(native_inputs, case):
    payload = strict_json(native_inputs["raw_payload"])
    if case == "parallel_children":
        budget = payload["spec"]["agent_budget_profiles"][0]
        budget["max_parallel_children"] = budget["max_children"] + 1
    else:
        resources = payload["spec"]["resource_management"]["workload_profiles"]
        if case == "memory_reserve":
            resources[0]["response_reserve_bytes"] = resources[0]["limits"]["memory_bytes"]
        elif case == "float_quantity":
            resources[0]["requests"]["cpu_millicores"] = 1.5
        else:
            resources.append(copy.deepcopy(resources[0]))
    configuration(native_inputs, payload)
    with pytest.raises(ValueError, match="^configuration_(assembly_profile|schema)$"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case",
    [
        row
        for row in json.loads((ROOT / "docs/contracts/fixtures/resources.json").read_text())[
            "cases"
        ]
        if row["name"]
        in {
            "explicit-below-100MiB",
            "exact-response-reserve",
            "one-byte-response-deficit",
            "fractional-clipped-stop-equality",
            "fractional-small-boundaries",
            "rounded-boundary-collapse",
            "safe-integer-intermediates",
        }
    ],
    ids=lambda case: case["name"],
)
def test_signed_current_resource_arithmetic_preserves_original_assembly(
    native_inputs, monkeypatch, case
):
    """Fresh genuine signatures; no semantic or authentication replacement."""
    payload = strict_json(native_inputs["raw_payload"])
    policy = next(change["value"] for change in case["mutations"] if change["path"] == ["policy"])
    payload["spec"]["resource_management"] = copy.deepcopy(policy)
    configuration(native_inputs, payload)
    original = owner._schemas
    captures = []

    def capture():
        snapshot = original()
        captures.append(sha(snapshot[2]))
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture)
    before = copy.deepcopy(native_inputs)
    if case["expected_codes"]:
        with pytest.raises(ValueError, match="^configuration_assembly_profile$"):
            owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())
        assert len(captures) == 1
    else:
        result = owner.verify_and_assemble_configuration(
            **native_inputs, cancel_event=threading.Event()
        )
        assert strict_json(result.profile_bytes)["spec"]["resource_management"] == policy
        assert captures == [result.schema_sha256]
        assert result.qualified_for_runtime is False
    assert native_inputs == before


@pytest.mark.parametrize("selected", [True, False])
def test_signed_selected_and_unselected_recovery_reference_refuses(native_inputs, selected):
    payload = strict_json(native_inputs["raw_payload"])
    profiles = payload["spec"]["resource_management"]["workload_profiles"]
    profiles[0 if selected else 1]["recovery"]["metric_rules"][0]["signal_slot"] = "foreign"
    configuration(native_inputs, payload)
    with pytest.raises(ValueError, match="^configuration_assembly_profile$"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("field", ["max_pending_runs_per_tenant", "max_pending_runs_global"])
def test_signed_distributed_policy_rejects_inverted_scope_order(native_inputs, field):
    payload = strict_json(native_inputs["raw_payload"])
    payload["spec"]["distributed_execution"][field] = 999
    configuration(native_inputs, payload)
    with pytest.raises(ValueError, match="^configuration_assembly_profile$"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())


def test_signed_lowered_distributed_policy_is_preserved_without_runtime_authority(native_inputs):
    payload = strict_json(native_inputs["raw_payload"])
    policy = payload["spec"]["distributed_execution"]
    policy.update(dict.fromkeys(policy, 1))
    policy.update(max_pending_runs_per_tenant=2, max_pending_runs_global=3)
    configuration(native_inputs, payload)
    before = copy.deepcopy(native_inputs)
    result = owner.verify_and_assemble_configuration(
        **native_inputs, cancel_event=threading.Event()
    )
    assert strict_json(result.profile_bytes)["spec"]["distributed_execution"] == policy
    assert result.qualified_for_runtime is False
    assert native_inputs == before


def test_complete_profile_uses_same_capture_even_after_schema_file_replacement(
    native_inputs, monkeypatch, tmp_path
):
    schema = json.loads((DATA / "schemas/domain.schema.json").read_bytes())
    # A schema-valid payload can still fail a rule conditional on assembled fields.
    schema["$defs"]["DeploymentProfile"]["allOf"] = [
        {
            "if": {"properties": {"spec": {"required": ["configuration_digest"]}}},
            "then": {
                "properties": {"metadata": {"properties": {"owner": {"const": "other-owner"}}}}
            },
        }
    ]
    raw = canonical_json(schema)
    path = tmp_path / "schemas/domain.schema.json"
    path.parent.mkdir()
    path.write_bytes(raw)
    release(native_inputs, raw)
    runtime_resource(tmp_path)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    original = owner._schemas
    calls = []

    def capture_then_replace():
        snapshot = original()
        calls.append(sha(snapshot[2]))
        path.write_bytes((DATA / "schemas/domain.schema.json").read_bytes())
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture_then_replace)
    with pytest.raises(ValueError, match="^configuration_assembly_profile$"):
        owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())
    assert calls == [sha(raw)]


def test_installed_schema_size_is_bounded_before_parse(inputs, monkeypatch, tmp_path):
    path = tmp_path / "schemas/domain.schema.json"
    path.parent.mkdir()
    path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    runtime_resource(tmp_path)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    with pytest.raises(ValueError, match="^configuration_schema$"):
        owner.verify_and_assemble_configuration(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("excess", [0, 1])
def test_assembled_output_exact_one_mib_boundary(native_inputs, excess):
    payload = strict_json(native_inputs["raw_payload"])
    assembled = copy.deepcopy(payload)
    assembled["spec"].update(configuration_digest="0" * 64, release_manifest_digest="0" * 64)
    overhead = len(canonical_json(assembled)) - len(canonical_json(payload))
    target = 1048576 - overhead + excess
    # Public-origin has no schema length bound; no deployment-origin qualification
    # is implied. This inert synthetic value exercises the byte boundary only.
    payload["spec"]["public_origin"] += "a" * (target - len(canonical_json(payload)))
    configuration(native_inputs, payload)
    assert len(native_inputs["raw_payload"]) == target
    if excess:
        with pytest.raises(ValueError, match="^configuration_assembly_bytes$"):
            owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())
    else:
        assert (
            len(
                owner.verify_and_assemble_configuration(
                    **native_inputs, cancel_event=threading.Event()
                ).profile_bytes
            )
            == 1048576
        )


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "changed_source",
        "configuration_signature",
        "release_signature",
        "release_selection",
    ],
)
def test_emitted_source_bytes_feed_actual_native_signatures_and_assembly(native_inputs, case):
    import yaml

    from ai_support.configuration_source import compile_configuration_source

    source = {
        "files": (
            (
                "application.yaml",
                yaml.safe_dump(strict_json(native_inputs["raw_payload"])).encode(),
            ),
            (
                "release.yaml",
                f"release_manifest_digest: {sha(native_inputs['raw_manifest'])}\n".encode(),
            ),
        ),
        "raw_manifest": native_inputs["raw_manifest"],
        **{key: value for key, value in native_inputs.items() if key.startswith("expected_")},
    }
    if case == "release_selection":
        source["files"] = (
            source["files"][0],
            ("release.yaml", b"release_manifest_digest: " + b"a" * 64),
        )
        with pytest.raises(ValueError, match="^configuration_source_release$"):
            compile_configuration_source(**source)
        return
    compiled = compile_configuration_source(**source)
    revision = strict_json(native_inputs["raw_revision"])
    revision["configuration_digest"] = sha(compiled.payload_bytes)
    native_inputs["raw_revision"] = canonical_json(revision)
    pem, digest, bundle = signed(native_inputs["raw_revision"])
    native_inputs.update(
        raw_payload=compiled.payload_bytes,
        configuration_public_key_pem=pem,
        configuration_bundle_bytes=bundle,
        configuration_trust_policy={
            "repository_binding_id": revision["repository_binding_id"],
            "environment_id": revision["environment_id"],
            "trusted_keys": [{"signer_identity": "private-test", "public_key_digest": digest}],
        },
    )
    if case == "changed_source":
        changed = strict_json(compiled.payload_bytes)
        changed["metadata"]["owner"] = "another-synthetic-owner"
        source["files"] = (
            ("application.yaml", yaml.safe_dump(changed).encode()),
            source["files"][1],
        )
        changed_compilation = compile_configuration_source(**source)
        assert changed_compilation.payload_sha256 != compiled.payload_sha256
        native_inputs["raw_payload"] = changed_compilation.payload_bytes
        with pytest.raises(ValueError, match="^configuration_binding$"):
            owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())
        return
    if case in {"configuration_signature", "release_signature"}:
        field = (
            "configuration_bundle_bytes"
            if case == "configuration_signature"
            else "release_bundle_bytes"
        )
        forged = strict_json(native_inputs[field])
        signature = bytearray(base64.b64decode(forged["messageSignature"]["signature"]))
        signature[-1] ^= 1
        forged["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[field] = canonical_json(forged)
        if case == "release_signature":
            native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])
        with pytest.raises(ValueError):
            owner.verify_and_assemble_configuration(**native_inputs, cancel_event=threading.Event())
        return
    result = owner.verify_and_assemble_configuration(
        **native_inputs, cancel_event=threading.Event()
    )
    expected = strict_json(compiled.payload_bytes)
    expected["spec"]["configuration_digest"] = sha(compiled.payload_bytes)
    expected["spec"]["release_manifest_digest"] = sha(native_inputs["raw_manifest"])
    assert result.profile_bytes == canonical_json(expected)
    assert result.configuration.payload_bytes == compiled.payload_bytes
    assert result.configuration.payload_sha256 == compiled.payload_sha256
    assert result.release.manifest.manifest_sha256 == compiled.release_manifest_digest
    assert result.schema_sha256 == compiled.schema_sha256
    assert result.configuration.payload_schema_sha256 == compiled.payload_schema_sha256
    assert (
        result.configuration.public_key_spki_sha256
        != result.release.manifest.public_key_spki_sha256
    )
    assert result.qualified_for_runtime is compiled.qualified_for_runtime is False


def reference_candidate(arguments, case="success", *, workload_identity=False):
    """Compile the actual source bytes and independently sign both trust chains."""
    import yaml
    from tests.unit.test_configuration_model_artifacts import install_contents
    from tests.unit.test_configuration_references import documents, reseal

    from ai_support.configuration_source import compile_configuration_source

    profile, registry, fixture_manifest = documents()
    manifest = strict_json(arguments["raw_manifest"])
    carrier = fixture_manifest["artifacts"][-1]
    manifest["artifacts"].append(carrier)
    arguments["artifact_bytes_by_id"] = install_contents(registry, manifest)
    arguments["workload_identity_artifact_bytes_by_id"] = {}
    catalog = (DATA / "current-human-access.json").read_bytes()
    profile["spec"]["human_access"]["permission_catalog_digest"] = sha(catalog)
    permission_artifact = copy.deepcopy(carrier)
    permission_artifact.update(
        artifact_id="human-permissions", version="0.0.94", digest=sha(catalog)
    )
    for evidence in permission_artifact["evidence"]:
        evidence["subject_digest"] = permission_artifact["digest"]
    manifest["artifacts"].append(permission_artifact)
    arguments["raw_permission_catalog"] = catalog
    from tests.unit.test_foundation_contract import budget_policy

    budget = budget_policy()
    budget["deployment_id"] = profile["metadata"]["name"]
    budget_raw = canonical_json(budget)
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = sha(budget_raw)
    arguments["raw_tenant_budget_policy"] = budget_raw
    from tests.fixtures.global_budget import global_budget_policy

    global_raw = canonical_json(global_budget_policy(budget))
    profile["spec"]["project_execution"]["global_budget_policy_digest"] = sha(global_raw)
    arguments["raw_global_budget_policy"] = global_raw
    if workload_identity:
        from tests.fixtures.workload_identity_declarations import install_identity

        arguments["workload_identity_artifact_bytes_by_id"] = install_identity(
            profile, registry, manifest
        )
    if case in {"model_binding_missing", "model_binding_alias", "model_binding_prior_wire"}:
        model = profile["spec"]["model_profiles"][-1]
        model["role_ids"] = []
        model["binding_id"] = (
            "SYNTHETIC-EXAMPLE" if case == "model_binding_alias" else "missing-model-service"
        )
        if case == "model_binding_prior_wire":
            profile["spec"]["model_profiles"][0]["wire_contract_id"] = "not-present"
    elif case == "model_service_duplicate":
        profile["spec"]["services"].append(copy.deepcopy(profile["spec"]["services"][0]))
    elif case == "wire_missing":
        profile["spec"]["model_profiles"][0]["wire_contract_id"] = "not-present"
    elif case in {"protocol", "provider_revision"}:
        profile["spec"]["model_profiles"][0][case] = "messages" if case == "protocol" else "changed"
    elif case == "model_duplicate":
        model = copy.deepcopy(profile["spec"]["model_profiles"][0])
        model["routing_key"] = "other-synthetic-route"
        profile["spec"]["model_profiles"].append(model)
    elif case in {"unselected_duplicate", "unselected_missing_artifact"}:
        wire = copy.deepcopy(registry["model_wire_contracts"][0])
        wire.update(wire_contract_id="unused", request_schema_artifact_id="not-present")
        registry["model_wire_contracts"].append(wire)
        if case == "unselected_duplicate":
            wire = copy.deepcopy(wire)
            wire["runtime_digest"] = "b" * 64
            registry["model_wire_contracts"].append(wire)
    elif case in {"artifact_missing", "artifact_kind", "artifact_digest", "self_reference"}:
        wire = registry["model_wire_contracts"][0]
        if case == "artifact_missing":
            wire["request_schema_artifact_id"] = "missing-exact-id"
        elif case == "artifact_kind":
            wire["request_schema_artifact_id"] = "policy:aep-policy"
        elif case == "artifact_digest":
            wire["request_schema_sha256"] = "c" * 64
        else:
            wire["execution_policy_artifact_id"] = carrier["artifact_id"]
    reseal(profile, registry, carrier)
    if case == "ambiguous_carrier":
        duplicate = copy.deepcopy(carrier)
        duplicate.update(artifact_id="second-registry", version="0.0.3")
        manifest["artifacts"].append(duplicate)
    elif case == "inner_digest":
        registry["digest"] = "b" * 64
        carrier["digest"] = sha(canonical_json(registry))
        for evidence in carrier["evidence"]:
            evidence["subject_digest"] = carrier["digest"]
    elif case == "profile_digest":
        profile["spec"]["policy_bundle_digest"] = carrier["digest"]
    raw_manifest = canonical_json(manifest)
    pem, digest, bundle = signed(raw_manifest)
    arguments.update(
        raw_manifest=raw_manifest,
        release_public_key_pem=pem,
        release_bundle_bytes=bundle,
        release_trust_policy={
            "trusted_keys": [
                {"signer_identity": manifest["signer_identity"], "public_key_digest": digest}
            ]
        },
        release_signature={
            "manifest_digest": sha(raw_manifest),
            "signer_identity": manifest["signer_identity"],
            "bundle_digest": sha(bundle),
            "bundle_url": "https://example.invalid/local-bundle",
        },
    )
    for key in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][key]
    compiled = compile_configuration_source(
        files=(
            ("application.yaml", yaml.safe_dump(profile).encode()),
            ("release.yaml", f"release_manifest_digest: {sha(raw_manifest)}\n".encode()),
        ),
        raw_manifest=raw_manifest,
        **{key: value for key, value in arguments.items() if key.startswith("expected_")},
    )
    configuration(arguments, strict_json(compiled.payload_bytes))
    assert arguments["raw_payload"] == compiled.payload_bytes
    arguments["raw_payload"] = compiled.payload_bytes
    arguments["raw_registry"] = canonical_json(registry)
    return compiled


@pytest.mark.parametrize(
    "case,expected",
    [
        ("success", None),
        ("unselected_missing_artifact", None),
        ("wire_missing", "wire"),
        ("protocol", "wire"),
        ("provider_revision", "wire"),
        ("model_duplicate", "duplicate"),
        ("unselected_duplicate", "duplicate"),
        ("artifact_missing", "artifact"),
        ("artifact_kind", "artifact"),
        ("artifact_digest", "artifact"),
        ("self_reference", "artifact"),
        ("ambiguous_carrier", "carrier"),
        ("inner_digest", "digest"),
        ("profile_digest", "digest"),
        ("model_binding_missing", "model_binding"),
        ("model_binding_alias", "model_binding"),
        ("model_binding_prior_wire", "wire"),
        ("model_service_duplicate", "duplicate"),
    ],
)
def test_compiled_and_resigned_reference_graphs(native_inputs, case, expected):
    compiled = reference_candidate(native_inputs, case)
    before = copy.deepcopy(native_inputs)
    if expected:
        with pytest.raises(ValueError, match="^configuration_references_" + expected + "$"):
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    else:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assembly, references = result.assembly, result.references
        assert assembly.configuration.payload_bytes == compiled.payload_bytes
        assert assembly.configuration.payload_sha256 == compiled.payload_sha256
        assert assembly.release.manifest.manifest_sha256 == compiled.release_manifest_digest
        assert (
            assembly.configuration.public_key_spki_sha256
            != assembly.release.manifest.public_key_spki_sha256
        )
        assert references.schema_sha256 == assembly.schema_sha256 == compiled.schema_sha256
        assert references.profile_sha256 == assembly.profile_sha256
        assert references.manifest_sha256 == assembly.release.manifest.manifest_sha256
        assert references.registry_sha256 == sha(native_inputs["raw_registry"])
        assert references.registry_artifact_id == "registry-v2"
        profile = strict_json(assembly.profile_bytes)
        assert references.model_service_references == tuple(
            sorted(
                (row["profile_id"], row["binding_id"]) for row in profile["spec"]["model_profiles"]
            )
        )
        assert len(references.artifact_references) == 6
        assert result.qualified_for_runtime is references.qualified_for_runtime is False
        assert assembly.release.artifact_payloads_verified is False
        assert "registry-v2" not in repr(result)
    assert native_inputs == before


@pytest.mark.parametrize(
    "case",
    [
        "responses",
        "embeddings",
        "messages",
        "typed_scoring",
        "missing_nested",
        "equal_hash_wrong_id",
        "noncanonical",
        "unused_reference",
        "containment_cycle",
        "manifest_kind",
        "runtime_mismatch",
        "configuration_signature",
        "release_signature",
    ],
)
def test_compiled_resigned_model_artifact_contents(native_inputs, monkeypatch, case):
    from tests.unit import test_configuration_model_artifacts as content_fixtures
    from tests.unit import test_configuration_references as reference_fixtures

    original_documents = reference_fixtures.documents
    if case in {"responses", "embeddings", "messages", "typed_scoring"}:

        def selected_protocol():
            profile, registry, manifest = original_documents()
            for model in profile["spec"]["model_profiles"]:
                model["protocol"] = case
                model["service_purposes"] = ["scoring"] if case == "typed_scoring" else []
                model["service_cache_policy"] = None
            for wire in registry["model_wire_contracts"]:
                wire["protocol"] = case
            return profile, registry, manifest

        monkeypatch.setattr(reference_fixtures, "documents", selected_protocol)

    original_install = content_fixtures.install_contents

    def install(registry, manifest, schema_snapshot=None):
        blobs = original_install(registry, manifest, schema_snapshot)
        if case == "manifest_kind":
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-tools")[
                "kind"
            ] = "schema"
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-tools")[
                "catalog_id"
            ] = "schema:aep-schema"
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-tools")[
                "name"
            ] = next(
                row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema"
            )["name"]
        elif case == "runtime_mismatch":
            registry["model_wire_contracts"][-1]["runtime_digest"] = "b" * 64
        elif case in {"noncanonical", "unused_reference", "containment_cycle"}:
            raw = {
                "noncanonical": b'{"type": "object"}',
                "unused_reference": canonical_json(
                    {"$defs": {"unused": {"$ref": "#/$defs/missing"}}}
                ),
                "containment_cycle": canonical_json({"properties": {"self": {"$ref": "#"}}}),
            }[case]
            blobs["model-schema"] = raw
            digest = sha(raw)
            row = next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-schema")
            row["digest"] = digest
            for evidence in row["evidence"]:
                evidence["subject_digest"] = digest
            for wire in registry["model_wire_contracts"]:
                wire["request_schema_sha256"] = wire["event_schema_sha256"] = digest
        return blobs

    monkeypatch.setattr(content_fixtures, "install_contents", install)
    compiled = reference_candidate(native_inputs)
    if case == "missing_nested":
        del native_inputs["artifact_bytes_by_id"]["model-tools"]
    elif case == "equal_hash_wrong_id":
        native_inputs["artifact_bytes_by_id"]["wrong-id"] = native_inputs[
            "artifact_bytes_by_id"
        ].pop("model-tools")
    elif case.endswith("_signature"):
        field = case.removesuffix("_signature") + "_bundle_bytes"
        forged = strict_json(native_inputs[field])
        signature = bytearray(base64.b64decode(forged["messageSignature"]["signature"]))
        signature[-1] ^= 1
        forged["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[field] = canonical_json(forged)
        if case == "release_signature":
            native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])
    captures = []
    original_schema = owner._schemas

    def capture():
        snapshot = original_schema()
        captures.append(sha(snapshot[2]))
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture)
    before = copy.deepcopy(native_inputs)
    if case in {"responses", "embeddings", "messages", "typed_scoring"}:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assert len(result.model_artifacts.artifacts) == 3
        assert len(result.model_artifacts.wire_references) == 8
        assert result.assembly.configuration.payload_bytes == before["raw_payload"]
        assert result.assembly.configuration.payload_bytes == compiled.payload_bytes
        assert result.assembly.configuration.payload_sha256 == sha(before["raw_payload"])
        assert result.assembly.release.manifest.manifest_sha256 == sha(before["raw_manifest"])
        assert (
            result.assembly.configuration.public_key_spki_sha256
            != result.assembly.release.manifest.public_key_spki_sha256
        )
        assert result.model_artifacts.artifacts == tuple(
            (identity, raw, sha(raw))
            for identity, raw in sorted(before["artifact_bytes_by_id"].items())
        )
        assert result.qualified_for_runtime is result.model_artifacts.qualified_for_runtime is False
        assert result.assembly.release.artifact_payloads_verified is False
        assert not hasattr(result.model_artifacts, "dependency_closure_verified")
    else:
        expected = case if case.endswith("_signature") else "configuration_model_artifacts_content"
        with pytest.raises(ValueError, match="^" + expected + "$") as error:
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
        assert error.value.__cause__ is None
    assert captures == [compiled.schema_sha256]
    assert native_inputs == before


@pytest.mark.parametrize("which", ["configuration", "release"])
def test_reference_facade_still_requires_both_original_signatures(
    native_inputs, monkeypatch, which
):
    from ai_support import configuration_references as references_owner

    reference_candidate(native_inputs)
    field = which + "_bundle_bytes"
    forged = strict_json(native_inputs[field])
    signature = bytearray(base64.b64decode(forged["messageSignature"]["signature"]))
    signature[-1] ^= 1
    forged["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    native_inputs[field] = canonical_json(forged)
    if which == "release":
        native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])
    monkeypatch.setattr(
        references_owner,
        "_model_service_references",
        lambda *_: pytest.fail("service join before authentication"),
    )
    with pytest.raises(ValueError, match="^(configuration|release)_signature$"):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field",
    [
        "schema_snapshot",
        "configuration_schema_bytes",
        "assembly",
        "release",
        "dependency_closure_verified",
    ],
)
def test_reference_facade_has_no_schema_or_verification_override(inputs, field):
    inputs.update(
        raw_registry=b"{}",
        artifact_bytes_by_id={},
        workload_identity_artifact_bytes_by_id={},
        raw_permission_catalog=b"{}",
        raw_tenant_budget_policy=b"{}",
        raw_global_budget_policy=b"{}",
        **{field: object()},
    )
    with pytest.raises(TypeError, match="unexpected keyword"):
        owner.verify_configuration_references(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("value", [b"", b"x" * 1048577, bytearray(b"{}"), "{}"])
def test_reference_byte_limit_precedes_existing_verification(inputs, monkeypatch, value):
    monkeypatch.setattr(owner, "_schemas", lambda: pytest.fail("schema read"))
    with pytest.raises(ValueError, match="^configuration_references_bytes$"):
        owner.verify_configuration_references(
            raw_registry=value,
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )


def test_reference_registry_uses_the_same_single_captured_schema(
    native_inputs, monkeypatch, tmp_path
):
    schema = strict_json(
        (DATA / "schemas/domain.schema.json").read_bytes(), max_bytes=2 * 1024 * 1024
    )
    schema["$defs"]["RegistryBundle"]["properties"]["model_wire_contracts"]["maxItems"] = 0
    raw = canonical_json(schema)
    path = tmp_path / "schemas/domain.schema.json"
    path.parent.mkdir()
    path.write_bytes(raw)
    runtime_resource(tmp_path)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    (tmp_path / "current-human-access.json").write_bytes(
        (DATA / "current-human-access.json").read_bytes()
    )
    from ai_support import human_access_catalog

    monkeypatch.setattr(human_access_catalog, "DATA", tmp_path)
    release(native_inputs, raw)
    reference_candidate(native_inputs)
    original = owner._schemas
    calls = []

    def capture_then_replace():
        snapshot = original()
        calls.append(sha(snapshot[2]))
        path.write_bytes((DATA / "schemas/domain.schema.json").read_bytes())
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture_then_replace)
    with pytest.raises(ValueError, match="^configuration_references_registry$"):
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert calls == [sha(raw)]


@pytest.mark.parametrize(
    "case",
    [
        "hosted",
        "managed",
        "anonymous",
        "native_profiles",
        "server",
        "protocol",
        "target_kind",
        "destination",
        "tool_server",
        "tool_kind",
        "active_read",
        "server_schema",
        "metadata_carrier",
        "executable_carrier",
    ],
)
def test_compiled_resigned_mcp_declarations(native_inputs, monkeypatch, case):
    from tests.unit import test_configuration_references as fixtures

    from ai_support import configuration

    candidate = fixtures.mcp_documents(
        "managed" if case in {"managed", "executable_carrier"} else "hosted",
        "none" if case == "anonymous" else "service_api_key",
    )
    profile, registry, manifest = candidate
    schema_digest = strict_json(native_inputs["raw_manifest"])["configuration_schema_digest"]
    registry["mcp_servers"][0]["configuration_schema_digest"] = schema_digest
    for tool in registry["tools"]:
        tool["input_schema_digest"] = tool["output_schema_digest"] = schema_digest
    positive = case in {"hosted", "managed", "anonymous", "native_profiles"}
    if case == "native_profiles":
        fixtures.add_native_profiles(profile)
    elif not positive:
        fixtures.mcp_mutation(case, *candidate)
    fixtures.reseal(profile, registry, manifest["artifacts"][-1])
    monkeypatch.setattr(fixtures, "documents", lambda: copy.deepcopy(candidate))
    compiled = reference_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    original = owner._schemas
    captures = []

    def capture():
        snapshot = original()
        captures.append(sha(snapshot[2]))
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture)
    monkeypatch.setattr(
        configuration,
        "ContractRegistry",
        lambda: pytest.fail("tool predicate loaded another schema"),
    )
    if not positive:
        with pytest.raises(ValueError, match="^configuration_references_mcp_"):
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    else:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assert result.assembly.configuration.payload_bytes == compiled.payload_bytes
        assert (
            result.references.schema_sha256
            == result.assembly.schema_sha256
            == compiled.schema_sha256
        )
        assert result.references.model_references
        assert len(result.references.mcp_references) == 5
        assert len(result.references.mcp_artifact_references) == (8 if case == "managed" else 7)
        expected = ("unchecked-rest", "unchecked-smtp") if case == "native_profiles" else ()
        assert result.references.unchecked_integration_profile_ids == expected
        assert (
            result.assembly.configuration.public_key_spki_sha256
            != result.assembly.release.manifest.public_key_spki_sha256
        )
        assert result.qualified_for_runtime is result.references.qualified_for_runtime is False
        assert result.assembly.release.artifact_payloads_verified is False
    assert captures == [compiled.schema_sha256]
    assert native_inputs == before


@pytest.mark.parametrize("transport", ["rest", "smtp"])
@pytest.mark.parametrize("auth_mode", ["none", "service_api_key"])
@pytest.mark.parametrize("case", ["valid", "binding", "authentication", "mode", "destination"])
def test_compiled_resigned_native_common_references(
    native_inputs, monkeypatch, transport, auth_mode, case
):
    from tests.unit import test_configuration_references as fixtures

    candidate = fixtures.native_reference_documents(transport, auth_mode, case)
    profile, registry, manifest = candidate
    schema_digest = strict_json(native_inputs["raw_manifest"])["configuration_schema_digest"]
    registry["mcp_servers"][0]["configuration_schema_digest"] = schema_digest
    for tool in registry["tools"]:
        tool["input_schema_digest"] = tool["output_schema_digest"] = schema_digest
    fixtures.reseal(profile, registry, manifest["artifacts"][-1])
    monkeypatch.setattr(fixtures, "documents", lambda: copy.deepcopy(candidate))
    compiled = reference_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    verify = owner._protected_key.verify_blob
    verified = []

    def actual_signature(**kwargs):
        result = verify(**kwargs)
        verified.append(True)
        return result

    monkeypatch.setattr(owner._protected_key, "verify_blob", actual_signature)
    if case == "valid":
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assert result.assembly.configuration.payload_bytes == compiled.payload_bytes
        assert result.references.unchecked_integration_profile_ids == ("unchecked-" + transport,)
        assert len(result.references.mcp_references) == 5
        assert {row[0] for row in result.references.mcp_references} == {"sample-integration"}
        assert (
            result.assembly.configuration.public_key_spki_sha256
            != result.assembly.release.manifest.public_key_spki_sha256
        )
        assert result.qualified_for_runtime is result.references.qualified_for_runtime is False
        assert result.assembly.release.artifact_payloads_verified is False
    else:
        reason = "binding" if case == "binding" else "authentication"
        with pytest.raises(
            ValueError, match="^configuration_references_integration_" + reason + "$"
        ) as error:
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
        assert error.value.__cause__ is None
    assert verified == [True, True]
    assert native_inputs == before


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize(
    "defect",
    [
        "namespace_ref",
        "secret_name",
        "key",
        "consumer_id",
        "extra",
        "not_string",
    ],
)
def test_artifact_access_invalid_reference_schema_before_verification(
    inputs, monkeypatch, selected, defect
):
    from tests.unit.test_configuration_references import artifact_access_documents

    profile, _, _ = artifact_access_documents("credential" if selected else "anonymous")
    reference = profile["spec"]["artifact_access"]["pull_credentials"][0]["secret_ref"]
    if defect == "extra":
        reference["unsupported"] = "reference-only"
    elif defect == "not_string":
        reference["key"] = None
    else:
        del reference[defect]
    for key in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][key]
    configuration(inputs, profile)
    monkeypatch.setattr(
        owner._protected_key, "verify_blob", lambda **_: pytest.fail("signature verifier reached")
    )
    with pytest.raises(ValueError, match="^configuration_schema$"):
        owner.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "anonymous",
        "credential",
        "missing_artifact",
        "missing_credential",
        "duplicate_mirror",
        "duplicate_selected_credential",
        "duplicate_unused_credential",
        "configuration_signature",
        "release_signature",
    ],
)
def test_compiled_resigned_artifact_access(native_inputs, monkeypatch, case):
    from tests.unit import test_configuration_references as fixtures

    candidate = fixtures.artifact_access_documents(case)
    monkeypatch.setattr(fixtures, "documents", lambda: copy.deepcopy(candidate))
    compiled = reference_candidate(native_inputs)
    if case.endswith("_signature"):
        which = case.removesuffix("_signature")
        field = which + "_bundle_bytes"
        bundle = strict_json(native_inputs[field])
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[field] = canonical_json(bundle)
        if which == "release":
            native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])
    original = owner._schemas
    captures = []

    def capture():
        snapshot = original()
        captures.append(sha(snapshot[2]))
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture)
    before = copy.deepcopy(native_inputs)
    if case.endswith("_signature"):
        error = "(configuration|release)_signature"
    elif case.startswith("duplicate_"):
        error = "configuration_references_duplicate"
    elif case.startswith("missing_"):
        error = "configuration_references_artifact_access"
    else:
        error = None
    if error:
        with pytest.raises(ValueError, match="^" + error + "$"):
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    else:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        mirrors = result.references.mirror_references
        assert len(mirrors) == (0 if case == "absent" else 1)
        if mirrors:
            carrier = next(
                row
                for row in strict_json(native_inputs["raw_manifest"])["artifacts"]
                if row["artifact_id"] == "registry-v2"
            )
            credential = candidate[0]["spec"]["artifact_access"]["pull_credentials"][0]
            assert mirrors == (
                (
                    "registry-v2",
                    carrier["digest"],
                    "policy",
                    "blob",
                    "pull-a" if case == "credential" else None,
                    sha(canonical_json(credential["secret_ref"])) if case == "credential" else None,
                ),
            )
        assert result.references.model_references
        assert result.references.mcp_references == ()
        assert result.assembly.configuration.payload_bytes == compiled.payload_bytes
        assert result.references.schema_sha256 == compiled.schema_sha256
        assert result.references.profile_sha256 == result.assembly.profile_sha256
        assert result.references.manifest_sha256 == compiled.release_manifest_digest
        assert (
            result.assembly.configuration.public_key_spki_sha256
            != result.assembly.release.manifest.public_key_spki_sha256
        )
        assert result.qualified_for_runtime is result.references.qualified_for_runtime is False
        assert result.assembly.release.artifact_payloads_verified is False
    assert captures == [compiled.schema_sha256]
    assert native_inputs == before


@pytest.mark.parametrize(
    ("case", "expected_error"),
    [
        ("empty", None),
        ("duplicate_binding", "configuration_references_duplicate"),
        ("duplicate_service", "configuration_references_duplicate"),
        ("environment", "configuration_references_workload_identity_environment"),
        ("dangling", "configuration_references_workload_identity_binding"),
        ("selected", "configuration_references_workload_identity_unresolved"),
        ("unused", "configuration_references_workload_identity_unresolved"),
        ("mixed", "configuration_schema"),
        ("configuration_signature", "configuration_signature"),
        ("release_signature", "release_signature"),
    ],
)
def test_authenticated_workload_identity_guard(native_inputs, monkeypatch, case, expected_error):
    from tests.unit import test_configuration_references as fixtures

    selected = "unused" if case.endswith("_signature") else case
    candidate = fixtures.workload_identity_documents("empty" if case == "mixed" else selected)
    monkeypatch.setattr(fixtures, "documents", lambda: copy.deepcopy(candidate))
    compiled = reference_candidate(native_inputs)
    if case == "mixed":
        # Re-sign an invalid payload: the canonical schema must reject it before
        # the private semantic checker, rather than relaxing the public shape.
        payload = strict_json(native_inputs["raw_payload"])
        payload["spec"]["services"][0]["workload_identity_binding_id"] = "unresolved-identity"
        payload["spec"]["services"][0]["secret_refs"] = [
            {
                "namespace_ref": "control",
                "secret_name": "private-name",
                "key": "private-key",
                "consumer_id": "private-consumer",
            }
        ]
        configuration(native_inputs, payload)
    if case.endswith("_signature"):
        which = case.removesuffix("_signature")
        field = which + "_bundle_bytes"
        bundle = strict_json(native_inputs[field])
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        native_inputs[field] = canonical_json(bundle)
        if which == "release":
            native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])
    captures = []
    original = owner._schemas

    def capture():
        snapshot = original()
        captures.append(sha(snapshot[2]))
        return snapshot

    monkeypatch.setattr(owner, "_schemas", capture)
    before = copy.deepcopy(native_inputs)
    if expected_error:
        with pytest.raises(ValueError, match="^" + expected_error + "$") as raised:
            owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
        assert raised.value.__cause__ is None
    else:
        result = owner.verify_configuration_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assert (
            result.assembly.configuration.environment_id == native_inputs["expected_environment_id"]
        )
        assert result.assembly.configuration.payload_bytes == compiled.payload_bytes
        assert result.references.profile_sha256 == result.assembly.profile_sha256
        assert result.references.manifest_sha256 == compiled.release_manifest_digest
        assert result.references.schema_sha256 == compiled.schema_sha256
        assert result.qualified_for_runtime is result.references.qualified_for_runtime is False
        assert not hasattr(result.references, "dependency_closure_verified")
    assert captures == [compiled.schema_sha256]
    assert native_inputs == before
