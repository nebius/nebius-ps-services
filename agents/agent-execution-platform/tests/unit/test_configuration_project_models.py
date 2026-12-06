"""Mapping predicates use synthetic declarations, never qualification authority."""

import copy
import dataclasses
import hashlib
import json
import threading
from pathlib import Path

import pytest
import yaml
from tests.unit.test_configuration_references import arguments, documents

from ai_support import configuration_project_models as owner
from ai_support.configuration import agent_configuration_profile_policy
from ai_support.configuration_references import _check_configuration_references
from ai_support.configuration_source import compile_configuration_source
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.model_configurations import policy

ROOT = Path(__file__).resolve().parents[2]


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def reseal(entry):
    entry["candidate_digest"] = policy.candidate_digest(
        tenant=entry["tenant_id"],
        project=entry["application_project_id"],
        environment=entry["environment_id"],
        settings=entry["settings"],
        pins=entry["source_pins"],
    )
    entry["publication_id"] = "pmp:" + digest(
        {key: value for key, value in entry.items() if key != "publication_id"}
    )


def synthetic_mapping(*, authentication_target="provider"):
    profile, registry, manifest = documents()
    environment = profile["spec"]["configuration_repositories"][0]["environment_id"]
    model = profile["spec"]["model_profiles"][0]
    assert model["protocol"] == "responses"
    service = {
        "binding_id": model["binding_id"],
        "kind": "model",
        "endpoint": "https://model.example.invalid",
        "secret_refs": [],
        "scope_profile_id": "scope",
        "capability_profile_id": "capability",
        "residency": "region",
    }
    profile["spec"]["services"].append(service)
    auth = {
        "profile_id": "anonymous",
        "target": {"kind": "model_provider", "definition_id": authentication_target},
        "auth_profile": "none",
        "credential_scheme": "none",
        "identity_verifier_id": None,
        "issuer_binding_id": None,
        "client_registration": "none",
        "allowed_destination_binding_ids": [service["binding_id"]],
        "allowed_resource_ids": [],
        "scope_ceiling": [],
        "refresh_policy": "none",
        "qualification_evidence_ref": "synthetic-predicate-only",
    }
    registry["authentication_profiles"].append(auth)
    from tests.unit.test_configuration_references import reseal as reseal_registry

    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal_registry(profile, registry, carrier)
    settings = {
        "provider_profile_id": "provider",
        "model_profile_id": model["profile_id"],
        "provider_revision": model["provider_revision"],
        "purpose": "general",
        "max_output_tokens": 1,
        "max_cost_microunits": 0,
        "deadline_seconds": 1,
        "connection_id": "connection",
        "connection_grant_id": None,
        "cache_policy": None,
    }
    approvals = {
        "deployment_profile_sha256": digest(profile),
        "approvals": [
            {
                "tenant_id": "tenant",
                "application_project_id": "project",
                "environment_id": environment,
                **{
                    key: settings[key]
                    for key in ("provider_profile_id", "model_profile_id", "purpose")
                },
            }
        ],
    }
    connection = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "connection_id": "connection",
        "revision": 2,
        "settings": {
            "name": "anonymous",
            "environment_id": environment,
            "provider_profile_id": "provider",
            "provider_metadata": {
                "kind": "self_hosted",
                "locality": "region",
                "budget_owner_ref": "budget",
            },
        },
        "credential_connection_id": "opaque-distinct-credential",
    }
    connection["candidate_digest"] = digest(connection["settings"])
    snapshot = policy.load_approvals(approvals, profile, ContractRegistry())
    approved, binding_digest = policy.resolve_settings(
        snapshot, settings, tenant="tenant", project="project", environment=environment
    )
    pins = policy.source_pins(
        approved,
        tenant="tenant",
        project="project",
        environment=environment,
        settings=settings,
        connection=(2, connection["settings"], connection["credential_connection_id"]),
        binding_digest=binding_digest,
    )
    entry = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "environment_id": environment,
        "configuration_id": "model-configuration",
        "configuration_revision": 3,
        "connection_owner_scope": "project",
        "credential_connection_id": connection["credential_connection_id"],
        "model_profile_digest": digest(model),
        "provider_binding_digest": digest(service),
        "authentication_profile_id": "anonymous",
        "authentication_profile_digest": digest(auth),
        "auth_profile": "none",
        "credential_generation": None,
        "connection_grant_revision": None,
        "qualification_record_id": "pmq:" + "a" * 64,
        "qualification_digest": "b" * 64,
        "settings": settings,
        "source_pins": pins,
    }
    reseal(entry)
    return profile, registry, manifest, entry, approvals, connection


@pytest.fixture
def mapping():
    profile, registry, manifest, entry, approvals, connection = synthetic_mapping()
    profile["spec"]["project_model_publications"] = [entry]
    return profile, registry, manifest, entry


def parse(profile):
    return owner.parse_project_model_publications(raw_payload=canonical_json(profile))


def test_mapping_is_detached_immutable_and_not_authority(mapping):
    profile, _, _, entry = mapping
    raw = canonical_json(profile)
    result = parse(profile)[0]
    assert result.publication_bytes == canonical_json(entry)
    assert result.publication_sha256 == digest(entry)
    assert result.publication_id != "pmp:" + result.publication_sha256
    assert result.candidate_digest != hashlib.sha256(raw).hexdigest()
    assert result.publication_bytes not in repr(result).encode()
    assert not hasattr(result, "qualified_for_runtime")
    assert (
        owner.mapping_for_publication(raw, publication_id=result.publication_id)
        == result.publication_bytes
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.publication_id = "replacement"
    entry["settings"]["purpose"] = "code"
    assert json.loads(result.publication_bytes)["settings"]["purpose"] == "general"


def test_absent_is_empty_without_reinterpreting_static_models(mapping):
    profile, _, _, _ = mapping
    del profile["spec"]["project_model_publications"]
    assert parse(profile) == ()
    with pytest.raises(ValueError, match="missing"):
        owner.mapping_for_publication(canonical_json(profile), publication_id="unknown")


@pytest.mark.parametrize("count", [0, 257])
def test_present_collection_is_finite_nonempty(mapping, count):
    profile, _, _, entry = mapping
    profile["spec"]["project_model_publications"] = [entry] * count
    with pytest.raises(ValueError):
        parse(profile)


@pytest.mark.parametrize(
    "location,key,value",
    [
        ("entry", "configuration_revision", True),
        ("entry", "configuration_revision", 1.0),
        ("entry", "configuration_revision", 0),
        ("entry", "configuration_revision", 2**53),
        ("entry", "credential_generation", 1),
        ("entry", "connection_grant_revision", 1),
        ("entry", "connection_owner_scope", "tenant"),
        ("entry", "auth_profile", "service_api_key"),
        ("entry", "tenant_id", "bad\x00"),
        ("entry", "tenant_id", "bad\ud800"),
        ("entry", "tenant_id", ""),
        ("entry", "tenant_id", "x" * 513),
        ("entry", "qualification_digest", "B" * 64),
        ("entry", "extra", "no"),
        ("entry", "qualification_record_id", "opaque"),
        ("settings", "provider_revision", 1),
        ("settings", "max_output_tokens", True),
        ("settings", "max_output_tokens", 1.0),
        ("settings", "connection_grant_id", "grant"),
        ("settings", "max_cost_microunits", -1),
        ("settings", "max_cost_microunits", 2**53),
        ("source_pins", "connection_revision", True),
        ("source_pins", "connection_revision", 1.0),
        ("source_pins", "connection_revision", 0),
        ("source_pins", "deployment_profile_sha256", "x" * 64),
    ],
)
def test_closed_strict_fields_before_canonicalization(mapping, location, key, value):
    profile, _, _, entry = mapping
    (entry if location == "entry" else entry[location])[key] = value
    with pytest.raises(ValueError):
        owner._check_project_model_publications(profile)


def test_unmodified_original_source_pin_and_candidate_survive_new_payload(mapping):
    profile, _, _, entry = mapping
    original_pin, candidate = (
        entry["source_pins"]["deployment_profile_sha256"],
        entry["candidate_digest"],
    )
    result = parse(profile)[0]
    assert original_pin != digest(profile)
    assert result.candidate_digest == candidate
    del profile["spec"]["project_model_publications"]
    assert digest(profile) == original_pin


@pytest.mark.parametrize(
    "case",
    [
        "id",
        "settings",
        "pins",
        "candidate",
        "model",
        "service",
        "secret",
        "wi",
        "ceiling",
        "revision",
        "protocol",
    ],
)
def test_recomputed_id_does_not_hide_candidate_or_static_mismatch(mapping, case):
    profile, _, _, entry = mapping
    if case == "id":
        entry["publication_id"] = "pmp:" + "0" * 64
    elif case == "settings":
        entry["settings"]["purpose"] = "code"
    elif case == "pins":
        entry["source_pins"]["approval_policy_sha256"] = "0" * 64
    elif case == "candidate":
        entry["candidate_digest"] = "0" * 64
    else:
        model = profile["spec"]["model_profiles"][0]
        service = next(
            row for row in profile["spec"]["services"] if row["binding_id"] == model["binding_id"]
        )
        if case == "model":
            model["model_id"] = "replacement"
        elif case == "service":
            service["endpoint"] = "https://other.example.invalid"
        elif case == "secret":
            service["secret_refs"] = [{"store": "vault", "name": "never-copied"}]
        elif case == "wi":
            service["workload_identity_binding_id"] = "identity"
        elif case == "ceiling":
            entry["settings"]["max_output_tokens"] = model["max_output_tokens"] + 1
            reseal(entry)
        elif case == "revision":
            model["provider_revision"] = "changed"
        elif case == "protocol":
            model["protocol"] = "messages"
    if case in {"settings", "pins", "candidate"}:
        entry["publication_id"] = "pmp:" + digest(
            {k: v for k, v in entry.items() if k != "publication_id"}
        )
    with pytest.raises(ValueError):
        owner._check_project_model_publications(profile)


@pytest.mark.parametrize("case", ["duplicate", "same-scope-new-revision", "order"])
def test_unique_scoped_identity_and_canonical_order(mapping, case):
    profile, _, _, entry = mapping
    other = copy.deepcopy(entry)
    if case == "same-scope-new-revision":
        other["configuration_revision"] += 1
    if case == "order":
        other["configuration_id"] = "a-earlier"
    reseal(other)
    profile["spec"]["project_model_publications"].append(other)
    with pytest.raises(ValueError):
        parse(profile)


def test_256_unique_entries_are_accepted(mapping):
    profile, _, _, entry = mapping
    rows = []
    for n in range(256):
        row = copy.deepcopy(entry)
        row["configuration_id"] = f"configuration-{n:03d}"
        reseal(row)
        rows.append(row)
    profile["spec"]["project_model_publications"] = rows
    assert len(parse(profile)) == 256


@pytest.mark.parametrize("limit", ["entry", "whole"])
def test_actual_canonical_byte_caps(mapping, monkeypatch, limit):
    profile, _, _, entry = mapping
    # Lower the exact same owner cap to one byte below this concrete valid record.
    monkeypatch.setattr(
        owner,
        "MAX_PUBLICATION_BYTES" if limit == "entry" else "MAX_PAYLOAD_BYTES",
        len(canonical_json(entry if limit == "entry" else profile)) - 1,
    )
    with pytest.raises(ValueError):
        parse(profile)


@pytest.mark.parametrize("case", ["missing", "digest", "environment", "target", "destination"])
def test_reference_facade_checks_authentication_and_scope(mapping, case):
    profile, registry, manifest, entry = mapping
    if case == "missing":
        entry["authentication_profile_id"] = "missing"
    elif case == "digest":
        entry["authentication_profile_digest"] = "0" * 64
    elif case == "environment":
        entry["environment_id"] = "other"
    else:
        auth = next(
            row for row in registry["authentication_profiles"] if row["profile_id"] == "anonymous"
        )
        if case == "target":
            auth["target"]["kind"] = "mcp"
        else:
            auth["allowed_destination_binding_ids"] = []
        entry["authentication_profile_digest"] = digest(auth)
        from tests.unit.test_configuration_references import reseal as reseal_registry

        reseal_registry(profile, registry, manifest["artifacts"][-1])
    reseal(entry)
    with pytest.raises(ValueError):
        _check_configuration_references(**arguments(profile, registry, manifest))


def test_existing_source_policy_and_authenticated_reference_entry_points(mapping):
    profile, registry, manifest, entry = mapping
    reference = _check_configuration_references(**arguments(profile, registry, manifest))
    assert reference.project_model_references == (
        (entry["publication_id"], entry["qualification_record_id"], entry["qualification_digest"]),
    )
    assert reference.qualified_for_runtime is False
    agent_configuration_profile_policy(profile)
    for field in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][field]
    manifest_raw = canonical_json(manifest)
    binding = profile["spec"]["configuration_repositories"][0]
    compiled = compile_configuration_source(
        files=(
            ("application.yaml", yaml.safe_dump(profile).encode()),
            (
                "release.yaml",
                canonical_json(
                    {"release_manifest_digest": hashlib.sha256(manifest_raw).hexdigest()}
                ),
            ),
        ),
        raw_manifest=manifest_raw,
        expected_repository_binding_id=binding["binding_id"],
        expected_environment_id=binding["environment_id"],
        expected_deployment_id=profile["metadata"]["name"],
    )
    assert compiled.payload_bytes == canonical_json(profile)
    assert compiled.qualified_for_runtime is False
    entry["settings"]["max_output_tokens"] = True
    with pytest.raises(ValueError):
        agent_configuration_profile_policy(profile)


def test_schema_mirrors_and_closed_optional_field():
    paths = [
        ROOT / path
        for path in (
            "docs/contracts/schemas/domain.schema.json",
            "src/ai_support/data/schemas/domain.schema.json",
            "deployment/src/aep_deployment/data/domain.schema.json",
        )
    ]
    assert len({path.read_bytes() for path in paths}) == 1
    schema = json.loads(paths[0].read_bytes())
    field = schema["$defs"]["DeploymentProfile"]["properties"]["spec"]
    assert "project_model_publications" not in field["required"]
    assert schema["$defs"]["ProjectModelPublication"]["additionalProperties"] is False


@pytest.mark.parametrize("case", ["valid", "post-sign-substitution", "resigned-semantic-mismatch"])
def test_original_independent_signatures_bind_whole_mapping(tmp_path, monkeypatch, case):
    """Prepared real-crypto facade proof; synthetic mapping still supplies no Q authority."""
    import os

    from tests.unit import test_configuration_assembly as assembly_fixture

    from ai_support import configuration_artifacts

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if executable is None:
        pytest.skip("Prepared signed mapping proof requires the pinned local Cosign executable")
    arguments = assembly_fixture.inputs.__wrapped__(tmp_path, monkeypatch)
    profile, _, _, entry, _, _ = synthetic_mapping()
    for key in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][key]
    profile["spec"]["project_model_publications"] = [entry]
    arguments["cosign_executable"] = Path(executable)
    assembly_fixture.configuration(arguments, profile)

    # Real assembly must continue using the schema captured by its verifier.
    def forbid_reload():
        raise AssertionError("mapping semantics reloaded a different schema")

    def actual_assembly():
        with monkeypatch.context() as scope:
            scope.setattr(owner, "ContractRegistry", forbid_reload)
            return configuration_artifacts.verify_and_assemble_configuration(
                **arguments, cancel_event=threading.Event()
            )

    if case != "valid":
        entry["settings"]["purpose"] = "code"
        entry["publication_id"] = "pmp:" + digest(
            {key: value for key, value in entry.items() if key != "publication_id"}
        )
        if case == "post-sign-substitution":
            arguments["raw_payload"] = canonical_json(profile)
        else:
            assembly_fixture.configuration(arguments, profile)
        with pytest.raises(ValueError):
            actual_assembly()
    else:
        result = actual_assembly()
        selected = owner.mapping_for_publication(
            result.profile_bytes, publication_id=entry["publication_id"]
        )
        assert selected == canonical_json(entry)
        assert (
            json.loads(selected)["source_pins"]["deployment_profile_sha256"]
            == entry["source_pins"]["deployment_profile_sha256"]
        )
        assert result.qualified_for_runtime is False
        assert result.configuration.payload_sha256 != entry["candidate_digest"]


def qualification_compiler_inputs(*, authentication_target="provider"):
    """Join two synthetic predicate fixtures through the real closed Q decoder."""
    from tests.unit.test_model_qualification import qualification_record

    from ai_support.model_configurations.qualification import PROFILE

    profile, registry, _, entry, approvals, connection = synthetic_mapping(
        authentication_target=authentication_target
    )
    project = {
        **{
            key: entry[key]
            for key in ("tenant_id", "application_project_id", "environment_id", "configuration_id")
        },
        "revision": entry["configuration_revision"],
        "settings": entry["settings"],
        "candidate_digest": entry["candidate_digest"],
        "source_pins": entry["source_pins"],
        "connection_id": connection["connection_id"],
        "connection_revision": connection["revision"],
        "requires_credentials_manage": False,
    }
    q = qualification_record()
    q.update(
        project_revision=project,
        connection_revision=connection,
        deployment_id=profile["metadata"]["name"],
        environment_id=project["environment_id"],
    )
    q["base"]["profile_sha256"] = digest(profile)
    q["base"]["release_manifest_digest"] = profile["spec"]["release_manifest_digest"]
    q["base"]["desired_revision"].update(
        environment_id=q["environment_id"],
        configuration_digest=profile["spec"]["configuration_digest"],
        repository_binding_id=profile["spec"]["configuration_repositories"][0]["binding_id"],
    )
    q["grant"].update(
        deployment_id=q["deployment_id"],
        environment_id=q["environment_id"],
        configuration_digest=q["base"]["desired_revision"]["configuration_digest"],
        release_manifest_digest=q["base"]["release_manifest_digest"],
    )
    q["grant_sha256"] = digest(q["grant"])
    q["reservation"].update(
        deployment_id=q["deployment_id"],
        environment_id=q["environment_id"],
        grant_sha256=q["grant_sha256"],
    )
    q["completion"]["grant_sha256"] = q["grant_sha256"]
    q["completion"]["receipt_sha256"] = digest(
        {key: value for key, value in q["completion"].items() if key != "receipt_sha256"}
    )
    q["qualification_id"] = "pmq:" + digest(
        {
            "profile": PROFILE,
            "operation_id": q["operation_id"],
            "completion_receipt_sha256": q["completion"]["receipt_sha256"],
        }
    )
    for key in (
        "model_profile_digest",
        "provider_binding_digest",
        "authentication_profile_id",
        "authentication_profile_digest",
    ):
        q["selected"][key] = entry[key]
    model = profile["spec"]["model_profiles"][0]
    wire = next(
        row
        for row in registry["model_wire_contracts"]
        if row["wire_contract_id"] == model["wire_contract_id"]
    )
    q["selected"].update(
        wire_contract_id=wire["wire_contract_id"],
        wire_contract_digest=digest(wire),
        **{
            key: wire[key]
            for key in (
                "execution_policy_sha256",
                "request_schema_sha256",
                "event_schema_sha256",
                "runtime_digest",
            )
        },
    )
    target = copy.deepcopy(profile)
    for key in ("configuration_digest", "release_manifest_digest"):
        del target["spec"][key]
    args = {
        "captured_project_revision_bytes": canonical_json(project),
        "captured_connection_revision_bytes": canonical_json(connection),
        "original_profile_bytes": canonical_json(profile),
        "original_approval_bytes": canonical_json(approvals),
        "target_payload_bytes": canonical_json(target),
        "raw_registry": canonical_json(registry),
        "raw_qualification": canonical_json(q),
    }
    return args, q


@pytest.mark.parametrize("authentication_target", ["provider", "distinct-explicit-provider-target"])
def test_real_decoder_and_compiler_keep_original_b_c_q_and_finite_cutoff(authentication_target):
    args, q = qualification_compiler_inputs(authentication_target=authentication_target)
    before = copy.deepcopy(args)
    result = owner._compile_project_model_publication(**args)
    assert args == before
    entry = json.loads(result.publication.publication_bytes)
    assert entry["source_pins"] == q["project_revision"]["source_pins"]
    assert entry["candidate_digest"] == q["project_revision"]["candidate_digest"]
    assert entry["qualification_digest"] == hashlib.sha256(args["raw_qualification"]).hexdigest()
    assert result.qualification_valid_until == min(
        q["grant"]["expires_at"], q["grant"]["budget"]["deadline"]
    )
    assert result.publication.publication_bytes not in repr(result).encode()
    target = json.loads(args["target_payload_bytes"])
    target["spec"]["project_model_publications"] = [entry]
    assert (
        owner.mapping_for_publication(
            canonical_json(target), publication_id=entry["publication_id"]
        )
        == result.publication.publication_bytes
    )
    assert digest(target) not in args["raw_qualification"].decode()
    assert entry["publication_id"] not in args["raw_qualification"].decode()
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualification_valid_until = "renewed"


@pytest.mark.parametrize(
    "case",
    [
        "project-bool",
        "connection-bool",
        "project-scope",
        "connection-scope",
        "approval",
        "base-pin",
        "target",
        "target-bool",
        "registry",
        "q-scope",
        "q-wire",
        "q-model",
        "q-auth",
        "q-auth-digest",
        "q-expiry",
        "future-p",
    ],
)
def test_compiler_rejects_inconsistent_original_and_selected_facts(case):
    args, q = qualification_compiler_inputs()
    field = None
    if case.startswith("project-"):
        field = "captured_project_revision_bytes"
        value = json.loads(args[field])
        if case == "project-bool":
            value["requires_credentials_manage"] = 0
        else:
            value["application_project_id"] = "foreign"
    elif case.startswith("connection-"):
        field = "captured_connection_revision_bytes"
        value = json.loads(args[field])
        if case == "connection-bool":
            value["revision"] = True
        else:
            value["application_project_id"] = "foreign"
    elif case == "approval":
        field = "original_approval_bytes"
        value = json.loads(args[field])
        value["approvals"][0]["purpose"] = "code"
    elif case == "base-pin":
        field = "original_profile_bytes"
        value = json.loads(args[field])
        value["metadata"]["name"] = "other"
    elif case in {"target", "target-bool"}:
        field = "target_payload_bytes"
        value = json.loads(args[field])
        if case == "target":
            value["spec"]["services"][-1]["endpoint"] = "https://replacement.example.invalid"
        else:
            value["spec"]["model_profiles"][0]["max_output_tokens"] = True
    elif case == "registry":
        field = "raw_registry"
        value = json.loads(args[field])
        value["authentication_profiles"][-1]["allowed_destination_binding_ids"] = []
    else:
        field = "raw_qualification"
        value = q
        if case == "q-scope":
            value["environment_id"] = "foreign"
        elif case == "q-wire":
            value["selected"]["wire_contract_digest"] = "0" * 64
        elif case == "q-model":
            value["selected"]["model_profile_digest"] = "0" * 64
        elif case == "q-auth":
            value["selected"]["authentication_profile_id"] = "missing"
        elif case == "q-auth-digest":
            value["selected"]["authentication_profile_digest"] = "0" * 64
        elif case == "q-expiry":
            value["valid_until"] = value["grant"]["expires_at"]
        else:
            value["future_publication_id"] = "pmp:" + "0" * 64
    args[field] = canonical_json(value)
    with pytest.raises(ValueError):
        owner._compile_project_model_publication(**args)


def test_failed_qualification_is_not_a_compilable_mapping():
    from ai_support.model_configurations.qualification import PROFILE, decode_model_qualification

    args, q = qualification_compiler_inputs()
    q["status"] = q["completion"]["status"] = "failed"
    q["blocking_codes"] = ["qualification_response_invalid"]
    q["completion"]["receipt_sha256"] = digest(
        {key: value for key, value in q["completion"].items() if key != "receipt_sha256"}
    )
    q["qualification_id"] = "pmq:" + digest(
        {
            "profile": PROFILE,
            "operation_id": q["operation_id"],
            "completion_receipt_sha256": q["completion"]["receipt_sha256"],
        }
    )
    args["raw_qualification"] = canonical_json(q)
    assert decode_model_qualification(args["raw_qualification"]).record["status"] == "failed"
    with pytest.raises(ValueError, match="qualification"):
        owner._compile_project_model_publication(**args)


def test_compiler_preserves_and_bounds_other_project_entries():
    args, _ = qualification_compiler_inputs()
    compiled = owner._compile_project_model_publication(**args)
    target = json.loads(args["target_payload_bytes"])
    row = json.loads(compiled.publication.publication_bytes)
    row["application_project_id"] = "other-project"
    reseal(row)
    target["spec"]["project_model_publications"] = [row]
    args["target_payload_bytes"] = canonical_json(target)
    assert owner._compile_project_model_publication(**args) == compiled
    # An unrelated invalid mapping is not silently discarded by compilation.
    row["authentication_profile_id"] = "missing"
    reseal(row)
    args["target_payload_bytes"] = canonical_json(target)
    with pytest.raises(ValueError):
        owner._compile_project_model_publication(**args)


def test_real_whole_payload_limit_counts_utf8_bytes(mapping):
    profile, _, _, entry = mapping
    entries = []
    for index in range(256):
        row = copy.deepcopy(entry)
        row["tenant_id"] = "😀" * 512
        row["application_project_id"] = "🙂" * 512
        row["configuration_id"] = f"configuration-{index:03d}"
        reseal(row)
        assert len(canonical_json(row)) < owner.MAX_PUBLICATION_BYTES
        entries.append(row)
    ContractRegistry().validate("ProjectModelPublication", entries[0])
    profile["spec"]["project_model_publications"] = entries
    raw = canonical_json(profile)
    assert len(raw) > owner.MAX_PAYLOAD_BYTES
    with pytest.raises(ValueError, match="bytes"):
        owner.parse_project_model_publications(raw_payload=raw)


def test_existing_source_and_authoring_use_their_captured_schema(mapping, monkeypatch):
    from ai_support.configuration import agent_configuration_profiles

    profile, _, manifest, _ = mapping
    registry = ContractRegistry()

    def forbid_reload():
        raise AssertionError("mapping semantics reloaded a different schema")

    monkeypatch.setattr(owner, "ContractRegistry", forbid_reload)
    agent_configuration_profiles(profile, registry=registry)
    for key in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][key]
    binding = profile["spec"]["configuration_repositories"][0]
    manifest_raw = canonical_json(manifest)
    result = compile_configuration_source(
        files=(
            ("application.yaml", canonical_json(profile)),
            (
                "release.yaml",
                canonical_json(
                    {"release_manifest_digest": hashlib.sha256(manifest_raw).hexdigest()}
                ),
            ),
        ),
        raw_manifest=manifest_raw,
        expected_repository_binding_id=binding["binding_id"],
        expected_environment_id=binding["environment_id"],
        expected_deployment_id=profile["metadata"]["name"],
    )
    assert result.payload_bytes == canonical_json(profile)


def test_distinct_authentication_target_definition_is_valid_when_exactly_pinned(mapping):
    """Declaration equality is not the protected fixture's association authority."""
    from tests.unit.test_configuration_references import reseal as reseal_registry

    profile, registry, manifest, entry = mapping
    auth = next(
        row
        for row in registry["authentication_profiles"]
        if row["profile_id"] == entry["authentication_profile_id"]
    )
    assert auth["target"]["definition_id"] == entry["settings"]["provider_profile_id"]
    auth["target"]["definition_id"] = "distinct-explicit-provider-target"
    entry["authentication_profile_digest"] = digest(auth)
    reseal(entry)
    reseal_registry(profile, registry, manifest["artifacts"][-1])
    result = _check_configuration_references(**arguments(profile, registry, manifest))
    assert result.project_model_references[0][0] == entry["publication_id"]
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("field", ["configuration_digest", "release_manifest_digest"])
def test_compiler_rejects_internally_consistent_q_rebound_away_from_original_b(field):
    """Q/grant self-consistency does not establish equality with the original B."""
    from ai_support.model_configurations.qualification import PROFILE, decode_model_qualification

    args, q = qualification_compiler_inputs()
    original = json.loads(args["original_profile_bytes"])
    replacement = "1" * 64 if original["spec"][field] != "1" * 64 else "2" * 64
    if field == "configuration_digest":
        q["base"]["desired_revision"][field] = replacement
    else:
        q["base"][field] = replacement
    q["grant"][field] = replacement
    q["grant_sha256"] = digest(q["grant"])
    q["reservation"]["grant_sha256"] = q["grant_sha256"]
    q["completion"]["grant_sha256"] = q["grant_sha256"]
    q["completion"]["receipt_sha256"] = digest(
        {key: value for key, value in q["completion"].items() if key != "receipt_sha256"}
    )
    q["qualification_id"] = "pmq:" + digest(
        {
            "profile": PROFILE,
            "operation_id": q["operation_id"],
            "completion_receipt_sha256": q["completion"]["receipt_sha256"],
        }
    )
    args["raw_qualification"] = canonical_json(q)
    # First prove this is a validly decoded, internally consistent rebound chain.
    # The compiler must independently join its claimed digests to original B.
    decoded = decode_model_qualification(args["raw_qualification"])
    assert decoded.canonical_bytes == args["raw_qualification"]
    assert decoded.record == q
    assert q["base"]["profile_sha256"] == hashlib.sha256(args["original_profile_bytes"]).hexdigest()
    assert q["grant"][field] != original["spec"][field]
    with pytest.raises(ValueError, match="project_model_publication_qualification"):
        owner._compile_project_model_publication(**args)
