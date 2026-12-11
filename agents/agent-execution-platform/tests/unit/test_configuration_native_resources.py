"""Constructed private observations prove compilation semantics, not database ownership."""

import copy
import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from tests.unit.test_configuration_references import documents

from ai_support import configuration_native_resources as owner
from ai_support.contracts import ContractRegistry, canonical_json


def configuration(environment="test-environment", **changes):
    return {
        "target": {"kind": "git", "definition_id": "unresolved-git"},
        "transport": "https",
        "authentication_profile_id": "unresolved-authentication",
        "connection_id": None,
        "endpoint_policy": {
            "destination_binding_id": "unresolved-destination",
            "approved_origin_ids": ["unresolved-origin"],
            "trust_bundle_ref": "unresolved-trust",
            "ssh_host_key_fingerprints": [],
            "authentication_origin_ids": [],
            "private_route_binding_id": None,
            "credentials_in_urls": False,
            "unapproved_redirects": False,
            "metadata_access": False,
        },
        "resource_allowlist": ["unresolved-resource"],
        "operations": ["fetch"],
        "max_concurrency": 1,
        "deadline_seconds": 60,
        "environment_id": environment,
        **changes,
    }


def revision(scope, identity="profile-a", number=1, **changes):
    config = configuration(scope[2], **changes)
    raw = canonical_json(config)
    digest = hashlib.sha256(raw).hexdigest()
    binding = dict(zip(owner._SCOPE, scope, strict=True)) | {
        "resource_kind": "native_integration_profile",
        "resource_id": identity,
        "revision": number,
        "configuration_digest": digest,
    }
    record = {
        **config,
        "tenant_id": scope[0],
        "application_project_id": scope[1],
        "profile_id": identity,
        "revision": number,
        "configuration_digest": digest,
        "state": "draft",
        "qualification_evidence_ref": None,
        "configuration_review_evidence_ref": None,
    }
    observed = owner._NativeProfileRevision(
        *scope, identity, number, raw, digest, config["connection_id"], canonical_json(record)
    )
    return binding, observed


def selection(bindings=(), *, omitted=False):
    # The existing selection contract requires a role even when native selection
    # is empty. This compiler preserves that other family without compiling it.
    fixtures = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/contracts/fixtures/domain.json").read_bytes()
    )["fixtures"]
    role = next(row["value"] for row in fixtures if row["name"] == "RoleBinding-valid")
    result = {
        "integration_profiles": [],
        "role_bindings": [role],
        "service_bindings": [],
    }
    if not omitted:
        result["native_resource_revisions"] = list(bindings)
    return canonical_json(result)


def candidate(scope=None):
    profile, _, _ = documents()
    environment = profile["spec"]["configuration_repositories"][0]["environment_id"]
    scope = scope or ("tenant-a", "project-a", environment)
    for key in ("configuration_digest", "release_manifest_digest"):
        profile["spec"].pop(key)
    binding, observed = revision(scope)
    return {
        "raw_payload": canonical_json(profile),
        "raw_selection": selection([binding]),
        "scope": scope,
        "revisions": (observed,),
        "schema": ContractRegistry().schema,
    }


def declaration(binding, observed):
    return {"binding": binding, "configuration": json.loads(observed.configuration_bytes)}


def test_exact_candidate_snapshot_and_fixed_unqualified_records():
    args = candidate()
    before = copy.deepcopy(args)
    result = owner._compile_native_resource_reviews(**args)
    assert args == before and result.scope == args["scope"]
    assert result.qualified_for_runtime is False
    assert len(result.selected_declarations) == 1
    observed = result.selected_declarations[0]
    assert observed.configuration_digest == args["revisions"][0].configuration_digest
    assert observed.revision == 1 and observed.qualified_for_runtime is False
    assert owner.parse_native_resource_reviews(raw_payload=result.payload_bytes) == (observed,)
    for value in (result, observed):
        assert not hasattr(value, "__dict__")
        assert "unresolved" not in repr(value) and "tenant-a" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        with pytest.raises((TypeError, ValueError), match="qualified_for_runtime"):
            dataclasses.replace(value, qualified_for_runtime=True)
        assert value.qualified_for_runtime is False
    assert json.loads(observed.declaration_bytes)["configuration"] == configuration(
        args["scope"][2]
    )


@pytest.mark.parametrize("empty", [False, True, "omitted"])
def test_replace_only_selected_scope_and_preserve_other_content(empty):
    args = candidate()
    profile = json.loads(args["raw_payload"])
    own, old = revision(args["scope"], number=1, deadline_seconds=30)
    other_scope = (args["scope"][0], "project-z", args["scope"][2])
    foreign, other = revision(other_scope, "foreign")
    profile["spec"]["native_resource_reviews"] = [
        declaration(own, old),
        declaration(foreign, other),
    ]
    args["raw_payload"] = canonical_json(profile)
    if empty:
        args["raw_selection"] = selection(omitted=empty == "omitted")
        args["revisions"] = ()
    else:
        binding, observed = revision(args["scope"], number=2)
        args.update(raw_selection=selection([binding]), revisions=(observed,))
    result = owner._compile_native_resource_reviews(**args)
    after = json.loads(result.payload_bytes)
    assert after["spec"].pop("native_resource_reviews")[-1] == declaration(foreign, other)
    profile["spec"].pop("native_resource_reviews")
    assert after == profile
    assert len(result.selected_declarations) == (0 if empty else 1)
    if not empty:
        assert result.selected_declarations[0].revision == 2


@pytest.mark.parametrize("omitted", [False, True])
def test_no_remaining_declarations_omit_carrier(omitted):
    args = candidate()
    existing = owner._compile_native_resource_reviews(**args)
    args.update(
        raw_payload=existing.payload_bytes, raw_selection=selection(omitted=omitted), revisions=()
    )
    result = owner._compile_native_resource_reviews(**args)
    assert "native_resource_reviews" not in json.loads(result.payload_bytes)["spec"]
    assert result.selected_declarations == ()


@pytest.mark.parametrize("kind", ["unrecognized"])
def test_unknown_resource_kinds_are_explicitly_rejected(kind):
    args = candidate()
    selected = json.loads(args["raw_selection"])
    selected["native_resource_revisions"][0]["resource_kind"] = kind
    args["raw_selection"] = canonical_json(selected)
    with pytest.raises(ValueError, match="native_review_schema"):
        owner._compile_native_resource_reviews(**args)


def repository_revision(scope, identity="repository-a", number=1, **changes):
    config = {
        "connection_id": "declared-git",
        "provider_api_connection_id": None,
        "repository_resource_id": "declared-repository",
        "allowed_refs": ["refs/heads/main"],
        **changes,
    }
    raw = canonical_json(config)
    digest = hashlib.sha256(raw).hexdigest()
    binding = dict(zip(owner._SCOPE, scope, strict=True)) | {
        "resource_kind": "repository_binding",
        "resource_id": identity,
        "revision": number,
        "configuration_digest": digest,
    }
    record = {
        **config,
        **dict(zip(owner._SCOPE, scope, strict=True)),
        "repository_id": identity,
        "revision": number,
        "configuration_digest": digest,
        "state": "draft",
        "configuration_review_evidence_ref": None,
    }
    return binding, owner._RepositoryRevision(
        *scope,
        identity,
        number,
        raw,
        digest,
        config["connection_id"],
        config["provider_api_connection_id"],
        canonical_json(record),
    )


def artifact_revision(scope, identity="destination-a", number=1, **changes):
    config = {
        "connection_id": "declared-registry",
        "repository_resource_id": "declared-namespace",
        "artifact_kind": "oci_image",
        "visibility": "public",
        "conflict_control": "server_immutable",
        **changes,
    }
    raw = canonical_json(config)
    digest = hashlib.sha256(raw).hexdigest()
    binding = dict(zip(owner._SCOPE, scope, strict=True)) | {
        "resource_kind": "artifact_destination",
        "resource_id": identity,
        "revision": number,
        "configuration_digest": digest,
    }
    record = {
        **config,
        **dict(zip(owner._SCOPE, scope, strict=True)),
        "destination_id": identity,
        "revision": number,
        "configuration_digest": digest,
        "state": "draft",
        "configuration_review_evidence_ref": None,
        "conflict_evidence_ref": None,
        "publisher_ownership_evidence_ref": None,
    }
    return binding, owner._ArtifactDestinationRevision(
        *scope, identity, number, raw, digest, config["connection_id"], canonical_json(record)
    )


def test_mixed_kind_same_identity_and_repository_external_environment():
    args = candidate()
    pairs = [
        artifact_revision(args["scope"], "shared"),
        repository_revision(args["scope"], "shared"),
        revision(args["scope"], "shared"),
    ]
    args.update(
        raw_selection=selection([p[0] for p in pairs]), revisions=tuple(p[1] for p in pairs)
    )
    result = owner._compile_native_resource_reviews(**args)
    rows = owner.parse_native_resource_reviews(raw_payload=result.payload_bytes)
    assert [r.resource_kind for r in rows] == [
        "artifact_destination",
        "native_integration_profile",
        "repository_binding",
    ]
    assert all(r.resource_id == "shared" and not r.qualified_for_runtime for r in rows)
    for row in (rows[0], rows[2]):
        assert "environment_id" not in json.loads(row.declaration_bytes)["configuration"]
        assert row.environment_id == args["scope"][2]


@pytest.mark.parametrize(
    "fault",
    ["connection", "provider", "environment", "record", "kind", "digest", "extra", "boolean"],
)
def test_repository_observation_and_discriminator_reject_mismatches(fault):
    args = candidate()
    binding, observed = repository_revision(args["scope"])
    if fault in {"connection", "provider", "environment"}:
        key = {
            "connection": "connection_id",
            "provider": "provider_api_connection_id",
            "environment": "environment_id",
        }[fault]
        observed = dataclasses.replace(observed, **{key: "other"})
    elif fault == "record":
        record = json.loads(observed.record_bytes)
        record["state"] = "active"
        observed = dataclasses.replace(observed, record_bytes=canonical_json(record))
    elif fault == "kind":
        binding["resource_kind"] = "native_integration_profile"
    elif fault == "digest":
        observed = dataclasses.replace(observed, configuration_digest="a" * 64)
    elif fault == "boolean":
        observed = dataclasses.replace(observed, revision=True)
    else:
        config = json.loads(observed.configuration_bytes)
        config["environment_id"] = args["scope"][2]
        observed = dataclasses.replace(observed, configuration_bytes=canonical_json(config))
    args.update(raw_selection=selection([binding]), revisions=(observed,))
    with pytest.raises(ValueError):
        owner._compile_native_resource_reviews(**args)


@pytest.mark.parametrize(
    "fault",
    [
        "connection",
        "environment",
        "record",
        "kind",
        "digest",
        "extra",
        "boolean",
        "conflict_evidence_ref",
        "publisher_ownership_evidence_ref",
        "configuration_review_evidence_ref",
    ],
)
def test_artifact_observation_and_discriminator_reject_mismatches(fault):
    args = candidate()
    binding, observed = artifact_revision(args["scope"])
    if fault in {"connection", "environment"}:
        key = {
            "connection": "connection_id",
            "environment": "environment_id",
        }[fault]
        observed = dataclasses.replace(observed, **{key: "other"})
    elif fault == "record" or fault.endswith("evidence_ref"):
        record = json.loads(observed.record_bytes)
        record["state" if fault == "record" else fault] = "forged"
        observed = dataclasses.replace(observed, record_bytes=canonical_json(record))
    elif fault == "kind":
        binding["resource_kind"] = "native_integration_profile"
    elif fault == "digest":
        observed = dataclasses.replace(observed, configuration_digest="a" * 64)
    elif fault == "boolean":
        observed = dataclasses.replace(observed, revision=True)
    else:
        config = json.loads(observed.configuration_bytes)
        config["environment_id"] = args["scope"][2]
        observed = dataclasses.replace(observed, configuration_bytes=canonical_json(config))
    args.update(raw_selection=selection([binding]), revisions=(observed,))
    with pytest.raises(ValueError):
        owner._compile_native_resource_reviews(**args)


@pytest.mark.parametrize("make_revision", [repository_revision, artifact_revision])
def test_replacing_mixed_selected_scope_retains_foreign_declaration(make_revision):
    args = candidate()
    foreign = (args["scope"][0], "project-z", args["scope"][2])
    retained = declaration(*make_revision(foreign))
    profile = json.loads(args["raw_payload"])
    profile["spec"]["native_resource_reviews"] = [retained]
    binding, observed = repository_revision(args["scope"])
    args.update(
        raw_payload=canonical_json(profile),
        raw_selection=selection([binding]),
        revisions=(observed,),
    )
    result = owner._compile_native_resource_reviews(**args)
    assert json.loads(result.payload_bytes)["spec"]["native_resource_reviews"][-1] == retained
    assert len(result.selected_declarations) == 1


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "application_project_id",
        "environment_id",
        "resource_id",
        "configuration_digest",
        "revision",
    ],
)
def test_selected_identity_and_digest_cannot_substitute_owner_observation(field):
    args = candidate()
    selected = json.loads(args["raw_selection"])
    selected["native_resource_revisions"][0][field] = (
        2 if field == "revision" else ("a" * 64 if field == "configuration_digest" else "other")
    )
    args["raw_selection"] = canonical_json(selected)
    with pytest.raises(ValueError):
        owner._compile_native_resource_reviews(**args)


@pytest.mark.parametrize(
    "change",
    [
        "bytes",
        "noncanonical",
        "digest",
        "record",
        "connection",
        "revision_bool",
        "extra",
        "missing",
    ],
)
def test_private_observation_integrity_is_not_a_trusted_flag(change):
    args = candidate()
    original = args["revisions"][0]
    if change == "bytes":
        updated = dataclasses.replace(
            original,
            configuration_bytes=canonical_json(
                configuration(args["scope"][2], deadline_seconds=61)
            ),
        )
    elif change == "noncanonical":
        updated = dataclasses.replace(
            original, configuration_bytes=original.configuration_bytes + b"\n"
        )
    elif change == "digest":
        updated = dataclasses.replace(original, configuration_digest="f" * 64)
    elif change == "record":
        record = json.loads(original.record_bytes)
        record["state"] = "disabled"
        updated = dataclasses.replace(original, record_bytes=canonical_json(record))
    elif change == "connection":
        updated = dataclasses.replace(original, connection_id="other")
    elif change == "revision_bool":
        updated = dataclasses.replace(original, revision=True)
    else:
        updated = original
    args["revisions"] = (
        () if change == "missing" else (updated, updated) if change == "extra" else (updated,)
    )
    with pytest.raises(ValueError):
        owner._compile_native_resource_reviews(**args)


def test_duplicate_conflicting_selection_is_rejected():
    args = candidate()
    bindings = json.loads(args["raw_selection"])["native_resource_revisions"]
    bindings.append({**bindings[0], "revision": 2})
    args["raw_selection"] = selection(bindings)
    with pytest.raises(ValueError, match="native_review_duplicate"):
        owner._compile_native_resource_reviews(**args)


@pytest.mark.parametrize(
    "invalid", ["order", "duplicate", "digest", "environment", "extra", "boolean", "nul"]
)
def test_signed_declaration_semantics_reject_invalid_content(invalid):
    args = candidate()
    binding, first = revision(args["scope"], "a")
    second_binding, second = revision(args["scope"], "b")
    rows = [declaration(binding, first), declaration(second_binding, second)]
    if invalid == "order":
        rows.reverse()
    elif invalid == "duplicate":
        rows[1]["binding"] = dict(rows[0]["binding"])
    elif invalid == "digest":
        rows[0]["configuration"]["deadline_seconds"] = 61
    elif invalid == "environment":
        rows[0]["binding"]["environment_id"] = "other"
    elif invalid == "extra":
        rows[0]["qualified_for_runtime"] = True
    elif invalid == "boolean":
        rows[0]["binding"]["revision"] = True
    else:
        rows[0]["binding"]["resource_id"] = "x\x00y"
    profile = json.loads(args["raw_payload"])
    profile["spec"]["native_resource_reviews"] = rows
    with pytest.raises(ValueError):
        owner._check_native_resource_reviews(profile, schema=args["schema"])


def test_maximum_ordered_union_and_aggregate_count_after_merge():
    args = candidate()
    pairs = [revision(args["scope"], f"profile-{n:03}") for n in range(100)]
    args.update(
        raw_selection=selection([p[0] for p in reversed(pairs)]),
        revisions=tuple(p[1] for p in pairs),
    )
    result = owner._compile_native_resource_reviews(**args)
    assert len(result.selected_declarations) == 100
    assert [r.resource_id for r in result.selected_declarations] == sorted(
        r.resource_id for r in result.selected_declarations
    )
    foreign = (args["scope"][0], "project-z", args["scope"][2])
    binding, observed = revision(foreign)
    args.update(
        raw_payload=result.payload_bytes,
        scope=foreign,
        raw_selection=selection([binding]),
        revisions=(observed,),
    )
    with pytest.raises(ValueError, match="native_review_count"):
        owner._compile_native_resource_reviews(**args)


@pytest.mark.parametrize("field", ["raw_payload", "raw_selection"])
@pytest.mark.parametrize("bad", [b"", b"{" + b" " * owner.MAX_BYTES, bytearray(b"{}"), b"{}\n"])
def test_concrete_canonical_byte_bounds(field, bad):
    args = candidate()
    args[field] = bad
    with pytest.raises(ValueError):
        owner._compile_native_resource_reviews(**args)


def test_malformed_prior_scope_cannot_be_erased_by_replacement():
    args = candidate()
    result = owner._compile_native_resource_reviews(**args)
    profile = json.loads(result.payload_bytes)
    profile["spec"]["native_resource_reviews"][0]["binding"]["configuration_digest"] = "f" * 64
    args.update(raw_payload=canonical_json(profile), raw_selection=selection(), revisions=())
    with pytest.raises(ValueError, match="native_review_digest"):
        owner._compile_native_resource_reviews(**args)


def test_individually_valid_inputs_cannot_publish_excess_aggregate_nodes():
    args = candidate()
    profile = json.loads(args["raw_payload"])
    policies = []
    for index in range(7):
        policies.append(
            {
                "profile_id": f"p{index}",
                "revision": 1,
                "digest": "a" * 64,
                "expert_owner_id": "e",
                "subject_profile_digests": ["b" * 64],
                "dataset_manifest_digest": "c" * 64,
                "rubric_manifest_digest": "d" * 64,
                "baseline_profile_digest": "e" * 64,
                "blinded": True,
                "metrics": [
                    {
                        "metric_id": f"m{n}",
                        "unit": "u",
                        "direction": "at_least",
                        "threshold": 0,
                        "minimum_samples": 1,
                        "confidence_method": "c",
                        "confidence_level": 0.95,
                        "slice_ids": [str(item) for item in range(100)],
                    }
                    for n in range(100)
                ],
                "repetitions": 1,
                "max_cost_microunits": 0,
                "forbidden_authorization_transitions": 0,
                "forbidden_privacy_transitions": 0,
                "freeze_before_trial": True,
                "approval_artifact_id": "a",
            }
        )
    profile["spec"]["profile_registry"]["evaluation_policies"] = policies
    args["raw_payload"] = canonical_json(profile)
    # These are real schema-valid inputs, not lowered limits or parser stubs.
    owner._payload(args["raw_payload"], args["schema"])
    endpoint = configuration(args["scope"][2])["endpoint_policy"]
    endpoint["approved_origin_ids"] = [str(n) for n in range(100)]
    endpoint["authentication_origin_ids"] = [str(n) for n in range(100)]
    pairs = [
        revision(
            args["scope"],
            f"profile-{n:03}",
            resource_allowlist=[str(item) for item in range(100)],
            endpoint_policy=endpoint,
        )
        for n in range(100)
    ]
    for binding, observed in pairs:
        owner._revision_declaration(binding, observed, args["schema"])
    profile["spec"]["native_resource_reviews"] = [declaration(*pair) for pair in pairs]
    combined = canonical_json(profile)
    assert len(combined) < owner.MAX_BYTES

    def nodes(value):
        children = (
            value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        )
        return 1 + sum(nodes(item) for item in children)

    assert nodes(json.loads(args["raw_payload"])) <= 100_000 < nodes(profile)
    args.update(
        raw_selection=selection([pair[0] for pair in pairs]),
        revisions=tuple(pair[1] for pair in pairs),
    )
    with pytest.raises(ValueError, match="JSON structure exceeds limit"):
        owner._compile_native_resource_reviews(**args)
