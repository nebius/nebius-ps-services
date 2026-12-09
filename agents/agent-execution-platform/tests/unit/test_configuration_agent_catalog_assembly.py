"""Original-input facade with independent real signatures; no runtime admission."""

import base64
import copy
import dataclasses
import inspect
import threading
import traceback

import pytest
from tests.unit import test_configuration_assembly as assembly_fixtures
from tests.unit.test_configuration_agent_catalog_sources import (
    CORE_PATHS,
    CORE_ROLES,
    LIMIT,
    PREFIX,
    SUPPORT_PATH,
    HostileBytes,
    HostileMap,
    add_carriers,
    role_binding,
    sha,
    source_bytes,
    write_resources,
)
from tests.unit.test_configuration_assembly import reference_candidate
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_references import reseal

from ai_support import configuration_agent_catalog_sources as catalog
from ai_support import configuration_artifacts as owner
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs


def catalog_candidate(arguments, selected=("managed-agent", "compute-troubleshooter")):
    """Explicit package fixture plus independently signed original input chains."""
    reference_candidate(arguments)
    profile = strict_json(arguments["raw_payload"])
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["raw_manifest"])
    sources = source_bytes(support=any(role not in CORE_ROLES for role in selected))
    registry["roles"] = [
        role_binding(role, profile["spec"]["role_catalog_digest"]) for role in selected
    ]
    for role in registry["roles"]:
        role["model_profile_id"] = profile["spec"]["model_profiles"][0]["profile_id"]
    identities = add_carriers(manifest, sources)
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(profile, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    arguments["raw_agent_catalog_sources_by_path"] = sources
    write_resources(owner.DATA, sources)
    resign(arguments, profile, manifest)
    return identities


def _unchecked_arguments(arguments, sources):
    """Structurally complete public call for failures before original verification."""
    return {
        **arguments,
        "raw_registry": b"{}",
        "artifact_bytes_by_id": {},
        "workload_identity_artifact_bytes_by_id": {},
        "raw_permission_catalog": b"{}",
        "raw_tenant_budget_policy": b"{}",
        "raw_global_budget_policy": b"{}",
        "raw_agent_catalog_sources_by_path": sources,
    }


@pytest.mark.parametrize("selected", [(), ("managed-agent",), ("judge", "compute-troubleshooter")])
def test_real_independent_signatures_preserve_original_references_and_catalogs(
    native_inputs, selected
):
    identities = catalog_candidate(native_inputs, selected)
    before = copy.deepcopy(native_inputs)
    result = owner.verify_configuration_agent_catalog_sources(
        **native_inputs, cancel_event=threading.Event()
    )
    assembly = result.references.assembly
    assert (
        assembly.configuration.public_key_spki_sha256
        != assembly.release.manifest.public_key_spki_sha256
    )
    assert assembly.configuration.revision_bytes == before["raw_revision"]
    assert assembly.release.manifest.manifest_bytes == before["raw_manifest"]
    assert result.references.references.registry_sha256 == sha(before["raw_registry"])
    assert (
        result.references.human_permission_catalog.catalog_bytes == before["raw_permission_catalog"]
    )
    assert result.catalog_sources.selected_core_role_ids == tuple(
        sorted(set(selected) & set(CORE_ROLES))
    )
    assert result.catalog_sources.selected_support_role_ids == tuple(
        sorted(set(selected) - set(CORE_ROLES))
    )
    for row in result.catalog_sources.sources:
        assert row.artifact_id == identities[row.source_path]
        assert row.source_bytes == before["raw_agent_catalog_sources_by_path"][row.source_path]
        assert row.source_sha256 == row.packaged_source_sha256 == sha(row.source_bytes)
    assert result.qualified_for_runtime is result.catalog_sources.qualified_for_runtime is False
    assert result.references.qualified_for_runtime is False
    assert not hasattr(result, "dependency_closure_verified")
    assert not hasattr(result, "tool_grants")
    assert "catalog-source-" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.references = None
    # Supported CPython 3.12/3.13 differ in this dataclasses error class.
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert native_inputs == before
    if not result.catalog_sources.selected_support_role_ids:
        assert SUPPORT_PATH not in before["raw_agent_catalog_sources_by_path"]
        assert not (owner.DATA / SUPPORT_PATH).exists()


def test_map_and_resources_are_snapshotted_before_crypto_and_forwarded_once(
    native_inputs, monkeypatch
):
    identities = catalog_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    original_read = catalog._read_agent_catalog_resource
    original_snapshot = owner._snapshot_agent_catalog_inputs
    original_references = owner.verify_configuration_references
    original_check = owner._check_agent_catalog_sources
    original_schema = owner._schemas
    original_verify = owner._protected_key.verify_blob
    reads, snapshots, references, checks, schemas, verified = [], [], [], [], [], []

    def snapshot(**kwargs):
        result = original_snapshot(**kwargs)
        snapshots.append(result)
        return result

    def read(**kwargs):
        assert len(snapshots) == 1
        assert not references and not verified
        reads.append(kwargs["source_path"])
        value = original_read(**kwargs)
        if len(reads) == 1:
            # Mutation of caller-owned containers must not select a new source set.
            native_inputs["raw_agent_catalog_sources_by_path"].clear()
            native_inputs["raw_registry"] = b"caller changed its argument table"
        return value

    def reference(**kwargs):
        references.append(kwargs)
        assert sorted(reads) == sorted(identities)
        return original_references(**kwargs)

    def schema():
        result = original_schema()
        schemas.append(result)
        return result

    def verify(**kwargs):
        assert sorted(reads) == sorted(identities)
        for path in identities:
            (owner.DATA / path).write_bytes(b"replacement after capture")
        verified.append(sha(kwargs["raw_blob"]))
        return original_verify(**kwargs)

    def check(**kwargs):
        checks.append(kwargs)
        return original_check(**kwargs)

    monkeypatch.setattr(owner, "_snapshot_agent_catalog_inputs", snapshot)
    monkeypatch.setattr(catalog, "_read_agent_catalog_resource", read)
    monkeypatch.setattr(owner, "verify_configuration_references", reference)
    monkeypatch.setattr(owner, "_schemas", schema)
    monkeypatch.setattr(owner._protected_key, "verify_blob", verify)
    monkeypatch.setattr(owner, "_check_agent_catalog_sources", check)
    event = threading.Event()
    result = owner.verify_configuration_agent_catalog_sources(**native_inputs, cancel_event=event)
    assert len(snapshots) == len(references) == len(checks) == len(schemas) == 1
    assert sorted(reads) == sorted(identities)
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert references[0] == {
        **{
            key: value
            for key, value in before.items()
            if key != "raw_agent_catalog_sources_by_path"
        },
        "cancel_event": event,
    }
    assert checks[0] == {
        "profile_bytes": result.references.assembly.profile_bytes,
        "raw_manifest": result.references.assembly.release.manifest.manifest_bytes,
        "raw_registry": before["raw_registry"],
        "registry_artifact_id": result.references.references.registry_artifact_id,
        "sources": before["raw_agent_catalog_sources_by_path"],
        "packaged_sources": before["raw_agent_catalog_sources_by_path"],
        "cancel_event": event,
    }
    assert {row.source_path: row.source_bytes for row in result.catalog_sources.sources} == before[
        "raw_agent_catalog_sources_by_path"
    ]


@pytest.mark.parametrize(
    "case", ["missing", "ambiguous", "digest", "reformatted", "declaration", "unknown"]
)
def test_correctly_resigned_catalog_negatives_reach_semantic_boundary(
    native_inputs, monkeypatch, case
):
    identities = catalog_candidate(native_inputs)
    profile = strict_json(native_inputs["raw_payload"])
    registry = strict_json(native_inputs["raw_registry"])
    manifest = strict_json(native_inputs["raw_manifest"])
    artifact = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == identities[CORE_PATHS[0]]
    )
    if case == "missing":
        manifest["artifacts"].remove(artifact)
    elif case == "ambiguous":
        extra = copy.deepcopy(artifact)
        extra.update(artifact_id="second-template-carrier", version="0.0.199")
        manifest["artifacts"].append(extra)
    elif case == "digest":
        artifact["digest"] = "b" * 64
    elif case == "reformatted":
        raw = canonical_json(
            strict_json(native_inputs["raw_agent_catalog_sources_by_path"][CORE_PATHS[0]])
        )
        native_inputs["raw_agent_catalog_sources_by_path"][CORE_PATHS[0]] = raw
        artifact["digest"] = sha(raw)
    elif case == "declaration":
        registry["roles"][0]["catalog_digest"] = "b" * 64
    else:
        registry["roles"][0]["role_id"] = "unknown-private-role"
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(profile, registry, carrier)
    native_inputs["raw_registry"] = canonical_json(registry)
    resign(native_inputs, profile, manifest)
    original = owner._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(owner._protected_key, "verify_blob", verify)
    before = copy.deepcopy(native_inputs)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        owner.verify_configuration_agent_catalog_sources(
            **native_inputs, cancel_event=threading.Event()
        )
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert "unknown-private-role" not in "".join(traceback.format_exception(raised.value))
    assert native_inputs == before


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_neither_original_signature_can_be_replaced_by_catalog_observations(
    native_inputs, monkeypatch, side
):
    catalog_candidate(native_inputs)
    key = side + "_bundle_bytes"
    bundle = strict_json(native_inputs[key])
    signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
    signature[-1] ^= 1
    bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    native_inputs[key] = canonical_json(bundle)
    if side == "release":
        native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[key])
    monkeypatch.setattr(
        owner,
        "_check_agent_catalog_sources",
        lambda **_: pytest.fail("unverified originals reached catalog checker"),
    )
    original = owner._protected_key.verify_blob
    attempted = []

    def verify(**kwargs):
        attempted.append(sha(kwargs["raw_blob"]))
        return original(**kwargs)

    monkeypatch.setattr(owner._protected_key, "verify_blob", verify)
    with pytest.raises((ValueError, RuntimeError)):
        owner.verify_configuration_agent_catalog_sources(
            **native_inputs, cancel_event=threading.Event()
        )
    expected = [sha(native_inputs["raw_revision"])]
    if side == "release":
        expected.append(sha(native_inputs["raw_manifest"]))
    assert attempted == expected


def test_actual_signed_three_mib_source_snapshot_boundary(native_inputs):
    identities = catalog_candidate(native_inputs)
    manifest = strict_json(native_inputs["raw_manifest"])
    for path, identity in identities.items():
        raw = native_inputs["raw_agent_catalog_sources_by_path"][path]
        raw += b" " * (LIMIT - len(raw))
        native_inputs["raw_agent_catalog_sources_by_path"][path] = raw
        (owner.DATA / path).write_bytes(raw)
        artifact = next(row for row in manifest["artifacts"] if row["artifact_id"] == identity)
        artifact["digest"] = sha(raw)
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
    resign(native_inputs, strict_json(native_inputs["raw_payload"]), manifest)
    result = owner.verify_configuration_agent_catalog_sources(
        **native_inputs, cancel_event=threading.Event()
    )
    assert len(result.catalog_sources.sources) == 3
    assert all(len(row.source_bytes) == LIMIT for row in result.catalog_sources.sources)


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        HostileMap(),
        {CORE_PATHS[0]: HostileBytes(b"{}"), CORE_PATHS[1]: b"{}"},
        {CORE_PATHS[0]: b"x" * (LIMIT + 1), CORE_PATHS[1]: b"{}"},
    ],
)
def test_supplied_source_rejection_precedes_resource_reads_and_original_verification(
    inputs, monkeypatch, value
):
    monkeypatch.setattr(
        catalog, "_read_agent_catalog_resource", lambda **_: pytest.fail("resource read")
    )
    monkeypatch.setattr(
        owner, "verify_configuration_references", lambda **_: pytest.fail("original verifier")
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner.verify_configuration_agent_catalog_sources(
            **_unchecked_arguments(inputs, value), cancel_event=threading.Event()
        )


@pytest.mark.parametrize("case", ["missing_core", "missing_support", "symlink_core"])
def test_resource_failure_precedes_crypto_without_checkout_fallback(inputs, monkeypatch, case):
    catalog_candidate(inputs)
    path = SUPPORT_PATH if case == "missing_support" else CORE_PATHS[0]
    target = owner.DATA / path
    target.unlink()
    if case == "symlink_core":
        target.symlink_to(owner.DATA / CORE_PATHS[1])
    monkeypatch.setattr(
        owner._protected_key,
        "verify_blob",
        lambda **_: pytest.fail("crypto started before required resource capture"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner.verify_configuration_agent_catalog_sources(**inputs, cancel_event=threading.Event())


def test_cancellation_during_capture_prevents_original_signature_work(inputs, monkeypatch):
    catalog_candidate(inputs)
    event = threading.Event()
    original = catalog._read_agent_catalog_resource
    reads = []

    def read(**kwargs):
        result = original(**kwargs)
        reads.append(kwargs["source_path"])
        event.set()
        return result

    monkeypatch.setattr(catalog, "_read_agent_catalog_resource", read)
    monkeypatch.setattr(
        owner,
        "verify_configuration_references",
        lambda **_: pytest.fail("cancelled capture reached original verifier"),
    )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner.verify_configuration_agent_catalog_sources(**inputs, cancel_event=event)
    assert len(reads) == 1 and reads[0] in CORE_PATHS


@pytest.mark.parametrize(
    "field",
    [
        "references",
        "preverified",
        "qualified_for_runtime",
        "packaged_sources",
        "data",
        "_schema_snapshot",
    ],
)
def test_public_facade_has_no_preverified_or_resource_override(inputs, field):
    parameters = inspect.signature(owner.verify_configuration_agent_catalog_sources).parameters
    original = inspect.signature(owner.verify_configuration_references).parameters
    assert set(parameters) == set(original) | {"raw_agent_catalog_sources_by_path"}
    assert all(
        parameter.kind is inspect.Parameter.KEYWORD_ONLY for parameter in parameters.values()
    )
    with pytest.raises(TypeError, match="unexpected keyword"):
        owner.verify_configuration_agent_catalog_sources(
            **_unchecked_arguments(inputs, source_bytes()),
            **{field: object()},
            cancel_event=threading.Event(),
        )
