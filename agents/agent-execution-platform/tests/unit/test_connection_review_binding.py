"""Pure declared joins, with no forged live verification, credential or DB authority."""

import copy
import dataclasses
import json
import pickle
from pathlib import Path

import pytest
from tests.unit import test_configuration_change_review_binding as historical
from tests.unit.test_configuration_change_intent import declared_documents
from tests.unit.test_configuration_change_review_binding import seal, sha
from tests.unit.test_configuration_references import reseal
from tests.unit.test_integration_identities import intent as identity_request

from ai_support.contracts import canonical_json, strict_json
from ai_support.credential_connections import review_binding as owner
from ai_support.deployment_control.configuration_evidence_migration import RETAINED_LIMIT
from ai_support.native_profiles.review_evidence import RetainedProjectConfigurationEvidence

declared_pair = historical.declared_pair


def reservation(request, scope):
    return {
        **request,
        "connection_id": "declared-current-connection",
        "tenant_id": scope["tenant_id"],
        "owner_scope": "project",
        "approved_configuration_digest": None,
        "generation": 1,
        "authorization_generation": 1,
        "credential_generation": None,
        "credential_ref": None,
        "state": "reserved",
        "granted_scopes": [],
        "verified_subject": None,
        "verified_provider_tenant": None,
        "expires_at": None,
        "last_verified_at": None,
        "refresh_supported": False,
        "upstream_revocation": "not_requested",
        "blocking_codes": ["configuration_review_required"],
        "workload_identity_binding_id": None,
    }


@pytest.fixture
def state(declared_pair):
    draft, retained, schema = declared_pair
    blobs = dict(retained.original_bytes)
    profile = strict_json(blobs["raw_payload"])
    integration = profile["spec"]["integration_profiles"][0]
    integration.update(connection_id="declared-current-connection", identity_binding=None)
    profile["spec"]["integration_profiles"] = [integration]
    scope = draft.metadata.document["scope"]
    request = {
        "environment_id": scope["environment_id"],
        "application_project_id": scope["application_project_id"],
        "target": {"kind": "mcp", "definition_id": integration["mcp_server_id"]},
        "integration_profile_id": integration["profile_id"],
        "identity_id": None,
        "authentication_profile_id": integration["authentication_profile_id"],
        "auth_profile": "none",
        "destination_binding_id": integration["binding_id"],
        "smtp_profile": None,
    }
    return {
        "schema": schema,
        "scope": scope,
        "profile": profile,
        "registry": declared_documents()[1],
        "manifest": strict_json(blobs["raw_manifest"]),
        "metadata": strict_json(retained.metadata_bytes, max_bytes=RETAINED_LIMIT),
        "blobs": blobs,
        "request": request,
        "record": reservation(request, scope),
        "identity": None,
        "pins": (None, None, None),
    }


def authenticated(state, **changes):
    value = identity_request(
        application_project_id=state["scope"]["application_project_id"],
        environment_id=state["scope"]["environment_id"],
        service="unrelated-free-text-service",
        provider_subject="private-identity-subject",
        approval_evidence_ref="unverified-approval-reference",
        **changes,
    )
    binding = {
        "identity_id": "declared-identity",
        "generation": 1,
        "intent_digest": sha(canonical_json(value)),
    }
    state["identity"] = {
        **value,
        **binding,
        "tenant_id": state["scope"]["tenant_id"],
        "owner_scope": "project",
        "verification_state": "unverified",
    }
    state["pins"] = tuple(binding[key] for key in ("identity_id", "generation", "intent_digest"))
    state["request"].update(identity_id=binding["identity_id"], auth_profile="service_api_key")
    state["record"] = reservation(state["request"], state["scope"])
    state["profile"]["spec"]["integration_profiles"][0].update(
        identity_binding=binding, auth_profile="service_api_key"
    )
    state["registry"]["authentication_profiles"][0].update(
        auth_profile="service_api_key",
        credential_scheme="bearer_api_key",
        identity_verifier_id="unverified-verifier-reference",
    )


def arguments(state):
    """Reseal declared content so semantic negatives reach the intended join."""
    profile, registry, manifest = (
        copy.deepcopy(state[name]) for name in ("profile", "registry", "manifest")
    )
    reseal(profile, registry, manifest["artifacts"][-1])
    blobs, metadata = copy.deepcopy(state["blobs"]), copy.deepcopy(state["metadata"])
    raw_payload, raw_manifest = canonical_json(profile), canonical_json(manifest)
    configuration_digest, release_digest = sha(raw_payload), sha(raw_manifest)
    revision = strict_json(blobs["raw_revision"])
    revision["configuration_digest"] = configuration_digest
    intent = strict_json(blobs["review_intent"])
    intent.update(configuration_digest=configuration_digest, release_manifest_digest=release_digest)
    evidence = metadata["review_evidence"]
    evidence.update(
        configuration_digest=configuration_digest, candidate_digest=sha(canonical_json(intent))
    )
    metadata["verification"]["release_manifest_sha256"] = release_digest
    provenance = strict_json(blobs["merged_review"])
    provenance.update(
        candidate_digest=evidence["candidate_digest"], release_manifest_digest=release_digest
    )
    for snapshot in provenance["snapshots"]:
        for name in ("head_source", "merge_source"):
            snapshot[name].update(
                configuration_digest=configuration_digest, release_manifest_digest=release_digest
            )
    blobs.update(
        raw_payload=raw_payload,
        raw_manifest=raw_manifest,
        raw_revision=canonical_json(revision),
        review_intent=canonical_json(intent),
        merged_review=canonical_json(provenance),
        assembled_profile=canonical_json(
            {
                **profile,
                "spec": {
                    **profile["spec"],
                    "configuration_digest": configuration_digest,
                    "release_manifest_digest": release_digest,
                },
            }
        ),
    )
    command = {
        "expected_generation": 1,
        "expected_authorization_generation": 1,
        "expected_desired_generation": revision["generation"],
        "configuration_review_evidence_id": evidence["review_evidence_id"],
        "expected_reviewed_configuration_digest": configuration_digest,
    }
    request_bytes = canonical_json(state["request"])
    return {
        "raw_enrollment": canonical_json(command),
        "connection_id": state["record"]["connection_id"],
        "raw_reservation_request": request_bytes,
        "reservation_request_sha256": sha(request_bytes),
        "raw_reservation_record": canonical_json(state["record"]),
        "identity_pins": state["pins"],
        "raw_identity_record": None
        if state["identity"] is None
        else canonical_json(state["identity"]),
        "raw_revision": blobs["raw_revision"],
        "raw_payload": raw_payload,
        "raw_manifest": raw_manifest,
        "raw_registry": canonical_json(registry),
        "release_manifest_digest": release_digest,
        "retained": seal(metadata, blobs),
        "scope": copy.deepcopy(state["scope"]),
        "head_revision": 3,
        "import_receipt_sha256": sha(b"declared-import-receipt"),
        "schema": state["schema"],
    }


def compare(args):
    return owner._compare_current_connection_review(**args)


def rejected(args):
    with pytest.raises(
        owner.ConnectionReviewBindingError, match="^connection_review_binding$"
    ) as error:
        compare(args)
    assert error.value.__cause__ is None


def replace(args, field, **changes):
    value = strict_json(args[field])
    value.update(changes)
    args[field] = canonical_json(value)


def replace_wire_number(args, field, **changes):
    """Preserve invalid numeric spellings for the comparator's canonical parser."""
    value = strict_json(args[field])
    value.update(changes)
    args[field] = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


@pytest.mark.parametrize("authentication", [False, True])
@pytest.mark.parametrize("transport", ["stdio", "streamable_http"])
def test_complete_mcp_correspondence_is_inert_bounded_and_redacted(
    state, authentication, transport
):
    if authentication:
        authenticated(state)
    integration = state["profile"]["spec"]["integration_profiles"][0]
    server = state["registry"]["mcp_servers"][0]
    if transport == "stdio":
        artifact = next(row for row in state["manifest"]["artifacts"] if row["kind"] == "image")
        server.update(
            deployment="managed_stdio",
            executable_artifact_id=artifact["artifact_id"],
            executable_artifact_digest=artifact["digest"],
        )
        server.pop("hosted_qualification_id", None)
    integration["transport"] = server["transport"] = transport
    args = arguments(state)
    before = copy.deepcopy(args)
    observed = compare(args)
    document = observed.document
    assert document == {
        "version": 1,
        "kind": "current_mcp_connection_review_correspondence",
        "scope": args["scope"],
        "connection_id": args["connection_id"],
        "generation": 1,
        "authorization_generation": 1,
        "desired_generation": 1,
        "head_revision": 3,
        "import_receipt_sha256": args["import_receipt_sha256"],
        "configuration_digest": sha(args["raw_payload"]),
        "repository_binding_id": strict_json(args["raw_revision"])["repository_binding_id"],
        "commit_sha": strict_json(args["raw_revision"])["commit_sha"],
        "release_manifest_digest": args["release_manifest_digest"],
        "review_evidence_id": state["metadata"]["review_evidence_id"],
        "evidence_artifact_id": state["metadata"]["evidence_artifact_id"],
        "review_metadata_sha256": sha(args["retained"].metadata_bytes),
        "integration_profile_id": integration["profile_id"],
        "mcp_server_id": integration["mcp_server_id"],
        "authentication_profile_id": integration["authentication_profile_id"],
        "destination_binding_id": integration["binding_id"],
        "identity_binding": integration["identity_binding"],
        "qualified_for_runtime": False,
    }
    assert args == before and observed.qualified_for_runtime is False
    assert len(observed.metadata_bytes) <= 16 * 1024
    assert observed.metadata_bytes == canonical_json(document)
    assert "private-identity-subject" not in repr(observed) + observed.metadata_bytes.decode()
    assert "unverified-approval-reference" not in observed.metadata_bytes.decode()
    assert "https://" not in observed.metadata_bytes.decode()
    document["scope"]["tenant_id"] = "mutated"
    assert observed.document["scope"] == args["scope"]


def test_result_is_frozen_slotted_and_not_serializable(state):
    observed = compare(arguments(state))
    assert not hasattr(observed, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        observed.metadata_bytes = b"{}"
    for operation in (
        pickle.dumps,
        lambda value: value.__getstate__(),
        lambda value: value.__reduce__(),
    ):
        with pytest.raises(TypeError, match="cannot be serialized"):
            operation(observed)


def test_comparison_does_not_read_resources_or_resolve_unrelated_declarations(state, monkeypatch):
    selected = state["profile"]["spec"]["integration_profiles"][0]
    binding = next(
        row
        for row in state["profile"]["spec"]["services"]
        if row["binding_id"] == selected["binding_id"]
    )
    binding["kind"] = "github"
    authenticated(state)
    args = arguments(state)
    monkeypatch.setattr(Path, "read_bytes", lambda *_: pytest.fail("unexpected resource read"))
    monkeypatch.setattr(Path, "read_text", lambda *_: pytest.fail("unexpected resource read"))
    assert compare(args).qualified_for_runtime is False


@pytest.mark.parametrize(
    "field",
    [
        "expected_generation",
        "expected_authorization_generation",
        "expected_desired_generation",
    ],
)
@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_command_requires_bounded_actual_integers(state, field, value):
    args = arguments(state)
    replace_wire_number(args, "raw_enrollment", **{field: value})
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._connection_review_command(args["raw_enrollment"], schema=args["schema"])


@pytest.mark.parametrize("case", ["unknown", "missing", "spaces", "duplicate", "nonfinite", "deep"])
def test_command_is_closed_canonical_json(state, case):
    args = arguments(state)
    command = strict_json(args["raw_enrollment"])
    if case == "unknown":
        command["approve"] = True
    elif case == "missing":
        del command["expected_generation"]
    raw = canonical_json(command)
    if case == "spaces":
        raw += b"\n"
    elif case == "duplicate":
        raw = b'{"expected_generation":1,' + raw[1:]
    elif case == "nonfinite":
        raw = b'{"expected_generation":NaN}'
    elif case == "deep":
        raw = b"[" * 40 + b"0" + b"]" * 40
    args["raw_enrollment"] = raw
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_generation", 2),
        ("expected_authorization_generation", 2),
        ("expected_desired_generation", 2),
        ("configuration_review_evidence_id", "other-review"),
        ("expected_reviewed_configuration_digest", "a" * 64),
    ],
)
def test_each_command_pin_matches_originals(state, field, value):
    args = arguments(state)
    replace(args, "raw_enrollment", **{field: value})
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("environment_id", "other"),
        ("connection_id", "other"),
        ("owner_scope", "tenant"),
        ("generation", 2),
        ("authorization_generation", 2),
        ("approved_configuration_digest", "a" * 64),
        ("credential_generation", 1),
        ("credential_ref", {"secret_id": "not-a-credential"}),
        ("state", "active"),
        ("granted_scopes", ["read"]),
        ("verified_subject", "subject"),
        ("verified_provider_tenant", "provider"),
        ("expires_at", "2030-01-01T00:00:00Z"),
        ("last_verified_at", "2026-12-10T00:00:00Z"),
        ("refresh_supported", True),
        ("upstream_revocation", "confirmed"),
        ("blocking_codes", []),
        ("workload_identity_binding_id", "workload"),
        ("integration_profile_id", "other"),
        ("destination_binding_id", "other"),
        ("authentication_profile_id", "other"),
        ("auth_profile", "service_api_key"),
        ("identity_id", "identity"),
    ],
)
def test_complete_reservation_projection_is_immutable(state, field, value):
    args = arguments(state)
    replace(args, "raw_reservation_record", **{field: value})
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_id", "wrong"),
        ("connection_id", "\x00"),
        ("reservation_request_sha256", "0" * 64),
        ("reservation_request_sha256", "A" * 64),
        ("head_revision", True),
        ("head_revision", 0),
        ("head_revision", 2**53),
        ("import_receipt_sha256", "A" * 64),
        ("release_manifest_digest", "0" * 64),
    ],
)
def test_observed_identity_and_digest_pins_are_exact(state, field, value):
    args = arguments(state)
    args[field] = value
    rejected(args)


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "deployment_id", "environment_id"]
)
def test_scope_cannot_cross_tenant_project_deployment_or_environment(state, field):
    args = arguments(state)
    args["scope"][field] = "other-scope"
    rejected(args)


@pytest.mark.parametrize(
    "field,limit",
    [
        ("raw_enrollment", 16 * 1024),
        ("raw_reservation_request", 1024 * 1024),
        ("raw_reservation_record", 1024 * 1024),
        ("raw_identity_record", 1024 * 1024),
        ("raw_revision", 16 * 1024),
        ("raw_payload", 1024 * 1024),
        ("raw_manifest", 1024 * 1024),
        ("raw_registry", 1024 * 1024),
    ],
)
@pytest.mark.parametrize("case", ["empty", "text", "mutable", "over", "noncanonical"])
def test_every_original_byte_input_is_bounded_concrete_and_canonical(state, field, limit, case):
    authenticated(state)
    args = arguments(state)
    raw = args[field]
    args[field] = {
        "empty": b"",
        "text": raw.decode(),
        "mutable": bytearray(raw),
        "over": b"x" * (limit + 1),
        "noncanonical": raw + b"\n",
    }[case]
    rejected(args)


@pytest.mark.parametrize(
    "family,identity",
    [
        ("integration_profiles", "profile_id"),
        ("services", "binding_id"),
        ("authentication_profiles", "profile_id"),
        ("mcp_servers", "server_id"),
    ],
)
def test_duplicate_identities_are_rejected_even_outside_selected_record(state, family, identity):
    rows = state["profile"]["spec"].get(family, state["registry"].get(family))
    extra = copy.deepcopy(rows[0])
    extra[identity] = "unselected-duplicate"
    if family == "integration_profiles":
        extra["connection_id"] = "another-connection"
    rows.extend([extra, copy.deepcopy(extra)])
    rejected(arguments(state))


def test_second_profile_naming_selected_connection_is_ambiguous(state):
    rows = state["profile"]["spec"]["integration_profiles"]
    extra = copy.deepcopy(rows[0])
    extra["profile_id"] = "another-profile"
    rows.append(extra)
    rejected(arguments(state))


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_id", "other"),
        ("profile_id", "other"),
        ("binding_id", "other"),
        ("authentication_profile_id", "other"),
        ("auth_profile", "service_api_key"),
        ("mcp_server_id", None),
        ("mcp_server_id", "other"),
        ("transport", "rest"),
        ("transport", "smtp"),
        ("protocol_revision", "other"),
    ],
)
def test_signed_integration_pins_are_exact_and_mcp_only(state, field, value):
    state["profile"]["spec"]["integration_profiles"][0][field] = value
    rejected(arguments(state))


@pytest.mark.parametrize(
    "family,field,value",
    [
        ("authentication_profiles", "auth_profile", "service_api_key"),
        ("authentication_profiles", "target", {"kind": "mcp", "definition_id": "other"}),
        ("authentication_profiles", "target", {"kind": "git", "definition_id": "sample-server"}),
        ("authentication_profiles", "allowed_destination_binding_ids", ["other"]),
        ("mcp_servers", "protocol_revision", "other"),
        ("mcp_servers", "transport", "stdio"),
        ("mcp_servers", "auth_profiles", ["service_api_key"]),
    ],
)
def test_hash_consistent_registry_substitution_still_checks_selected_joins(
    state, family, field, value
):
    state["registry"][family][0][field] = value
    rejected(arguments(state))


@pytest.mark.parametrize("family", ["services", "authentication_profiles", "mcp_servers"])
def test_referenced_destination_authentication_and_server_must_exist(state, family):
    integration = state["profile"]["spec"]["integration_profiles"][0]
    if family == "services":
        state["profile"]["spec"][family] = [
            row
            for row in state["profile"]["spec"][family]
            if row["binding_id"] != integration["binding_id"]
        ]
    else:
        state["registry"][family] = []
    rejected(arguments(state))


@pytest.mark.parametrize("case", ["signed", "request", "pins", "record"])
def test_anonymous_mode_requires_null_identity_everywhere(state, case):
    if case == "signed":
        state["profile"]["spec"]["integration_profiles"][0]["identity_binding"] = {
            "identity_id": "identity",
            "generation": 1,
            "intent_digest": "a" * 64,
        }
    elif case == "request":
        state["request"]["identity_id"] = "identity"
        state["record"] = reservation(state["request"], state["scope"])
    elif case == "pins":
        state["pins"] = ("identity", 1, "a" * 64)
    else:
        state["identity"] = {}
    rejected(arguments(state))


@pytest.mark.parametrize(
    "field,value",
    [
        ("identity_id", "other"),
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("environment_id", "other"),
        ("owner_scope", "tenant"),
        ("generation", 2),
        ("generation", True),
        ("verification_state", "verified"),
        ("intent_digest", "a" * 64),
        ("provider_subject", "changed-subject"),
        ("approved_permissions", ["changed-permission"]),
        ("approval_evidence_ref", "another-unverified-reference"),
    ],
)
def test_current_identity_matches_signed_and_captured_unverified_intent(state, field, value):
    authenticated(state)
    state["identity"][field] = value
    rejected(arguments(state))


@pytest.mark.parametrize(
    "timestamp",
    [
        pytest.param("2030-01-01T01:00:00+01:00", id="positive-offset"),
        pytest.param("2030-01-01T01:00:00-05:30", id="negative-offset"),
        pytest.param("2030-01-01t01:00:00z", id="lowercase-utc"),
        pytest.param("2030-01-01t01:00:00.123+01:00", id="lowercase-offset"),
        pytest.param("2030-01-01T00:00:00." + "1" * 600 + "Z", id="extended-fraction"),
    ],
)
def test_identity_timestamp_preserves_the_identity_owners_accepted_intent(state, timestamp):
    authenticated(state, review_due_at=timestamp)
    args = arguments(state)
    result = compare(args)
    assert result.document["identity_binding"]["intent_digest"] == state["pins"][2]
    assert timestamp not in result.metadata_bytes.decode()
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "timestamp",
    ["2030-02-31T01:00:00Z", "2030-01-01", "2030-01-01T01:00:00+24:00"],
)
def test_identity_timestamp_retains_calendar_and_rfc3339_validation(state, timestamp):
    authenticated(state, review_due_at=timestamp)
    rejected(arguments(state))


@pytest.mark.parametrize(
    "pins",
    [
        None,
        [],
        ["declared-identity", 1, "a" * 64],
        (None, None, None),
        ("other", 1, "a" * 64),
        ("declared-identity", True, "a" * 64),
    ],
)
def test_stored_identity_pins_require_the_exact_tuple(state, pins):
    authenticated(state)
    state["pins"] = pins
    rejected(arguments(state))


@pytest.mark.parametrize(
    "case", ["missing-record", "missing-binding", "signed-digest", "generation"]
)
def test_authenticated_identity_requires_all_three_exact_generation_one_projections(state, case):
    authenticated(state)
    integration = state["profile"]["spec"]["integration_profiles"][0]
    if case == "missing-record":
        state["identity"] = None
    elif case == "missing-binding":
        integration["identity_binding"] = None
    elif case == "signed-digest":
        integration["identity_binding"] = {
            **integration["identity_binding"],
            "intent_digest": "0" * 64,
        }
    else:
        state["identity"]["generation"] = 2
        integration["identity_binding"]["generation"] = 2
        state["pins"] = (state["pins"][0], 2, state["pins"][2])
    rejected(arguments(state))


@pytest.mark.parametrize("field", ["generation", "authorization_generation"])
@pytest.mark.parametrize("value", [True, 1.0])
def test_record_integer_fields_never_use_python_boolean_or_float_equality(state, field, value):
    args = arguments(state)
    replace_wire_number(args, "raw_reservation_record", **{field: value})
    rejected(args)


def test_registry_bytes_cannot_change_without_the_exact_manifest_carrier(state):
    args = arguments(state)
    value = strict_json(args["raw_registry"])
    value["authentication_profiles"][0]["qualification_evidence_ref"] = (
        "another-unverified-reference"
    )
    value["digest"] = sha(
        canonical_json({k: v for k, v in value.items() if k not in {"digest", "signature_ref"}})
    )
    args["raw_registry"] = canonical_json(value)
    rejected(args)


@pytest.mark.parametrize("field", ["raw_revision", "raw_payload", "raw_manifest"])
def test_import_originals_must_be_byte_identical_to_project_review(state, field):
    args = arguments(state)
    value = strict_json(args[field])
    if field == "raw_revision":
        value["generation"] += 1
        replace(args, "raw_enrollment", expected_desired_generation=value["generation"])
    elif field == "raw_manifest":
        value["artifacts"][-1]["evidence"] = list(reversed(value["artifacts"][-1]["evidence"]))
        # Ensure a semantic change even when the evidence array contains one row.
        value["artifacts"][-1]["catalog_id"] = "different-policy-catalog"
        args["release_manifest_digest"] = sha(canonical_json(value))
    else:
        value["metadata"]["name"] = "another-deployment"
        replace(
            args,
            "raw_enrollment",
            expected_reviewed_configuration_digest=sha(canonical_json(value)),
        )
    args[field] = canonical_json(value)
    rejected(args)


@pytest.mark.parametrize("prior", [None, "f" * 40], ids=["absent-prior", "distinct-prior"])
def test_retained_review_can_have_distinct_target_review_and_prior_bases(state, prior):
    state["metadata"]["semantic_request"]["prior_desired_commit_sha"] = prior
    intent = strict_json(state["blobs"]["review_intent"])
    intent.update(target_base_commit_sha="d" * 40, review_base_commit_sha="e" * 40)
    state["blobs"]["review_intent"] = canonical_json(intent)
    provenance = strict_json(state["blobs"]["merged_review"])
    for snapshot in provenance["snapshots"]:
        snapshot.update(target_base_commit_sha="d" * 40, review_base_commit_sha="e" * 40)
        snapshot["merge_commit"]["parents"] = ["d" * 40, intent["review_head_commit_sha"]]
        snapshot["ancestry"] = (
            None
            if prior is None
            else {"prior_commit_sha": prior, "merge_commit_sha": "c" * 40, "status": "ahead"}
        )
    state["blobs"]["merged_review"] = canonical_json(provenance)
    observed = compare(arguments(state))
    assert observed.document["commit_sha"] == "c" * 40
    assert observed.qualified_for_runtime is False


@pytest.mark.parametrize("prior", [None, "f" * 40], ids=["unexpected-ancestry", "wrong-prior"])
def test_retained_provenance_must_match_its_own_prior_not_the_target_base(state, prior):
    state["metadata"]["semantic_request"]["prior_desired_commit_sha"] = prior
    # Keep the original nonnull ancestry pointing at a different, valid commit.
    rejected(arguments(state))


@pytest.mark.parametrize(
    "case", ["policy", "scope", "candidate", "provenance", "repository", "receipt"]
)
def test_retained_review_own_normalization_and_provenance_are_revalidated(state, case):
    args = arguments(state)
    retained = args["retained"]
    metadata = strict_json(retained.metadata_bytes, max_bytes=RETAINED_LIMIT)
    blobs = dict(retained.original_bytes)
    if case == "policy":
        value = strict_json(blobs["raw_policy"])
        value["target_branch"] = "another-branch"
        blobs["raw_policy"] = canonical_json(value)
    elif case == "scope":
        metadata["review_evidence"]["review_scope"] = {
            "kind": "deployment",
            "deployment_id": "other",
        }
    elif case == "candidate":
        metadata["review_evidence"]["candidate_digest"] = "a" * 64
    elif case == "provenance":
        value = strict_json(blobs["merged_review"])
        value["snapshots"][0]["anchor"]["merge_commit_sha"] = "d" * 40
        blobs["merged_review"] = canonical_json(value)
    elif case == "repository":
        value = strict_json(blobs["raw_repository_binding"])
        value["allowed_config_paths"] = ["another/directory"]
        blobs["raw_repository_binding"] = canonical_json(value)
    else:
        metadata["receipt"]["principal_id"] = "other-principal"
    args["retained"] = seal(metadata, blobs)
    rejected(args)


def test_lookalike_retained_observation_has_no_authority(state):
    args = arguments(state)
    original = args["retained"]
    args["retained"] = dataclasses.make_dataclass(
        "Lookalike", ["metadata_bytes", "original_bytes"]
    )(original.metadata_bytes, original.original_bytes)
    rejected(args)
    args["retained"] = RetainedProjectConfigurationEvidence(
        original.metadata_bytes, list(original.original_bytes)
    )
    rejected(args)


@pytest.mark.parametrize("raw", [b"{}", b" " * (16 * 1024 + 1), bytearray(b"{}")])
def test_private_result_rejects_unbounded_or_unshaped_metadata(raw):
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._CurrentConnectionReviewObservation(raw)
