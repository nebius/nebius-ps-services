"""Pure declared joins, with no forged live verification, credential or DB authority."""

import copy
import dataclasses
import json
import pickle
import threading
from pathlib import Path

import pytest
from tests.fixtures.configuration_protocol_references import (
    install_native_declarations,
    native_profile,
    native_request,
)
from tests.unit import test_configuration_change_review_binding as historical
from tests.unit.test_configuration_change_intent import declared_documents
from tests.unit.test_configuration_change_review_binding import seal, sha
from tests.unit.test_configuration_references import reseal
from tests.unit.test_credential_connections import smtp_configuration
from tests.unit.test_integration_identities import intent as identity_request

from ai_support import configuration_protocol_references as protocol_references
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
    carriers = [row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2"]
    assert len(carriers) == 1
    reseal(profile, registry, carriers[0])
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


def compare(args, *, cancel_event=None):
    event = threading.Event() if cancel_event is None else cancel_event
    return owner._compare_current_connection_review(**args, cancel_event=event)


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
    monkeypatch.setattr(
        owner,
        "_check_native_protocol_one",
        lambda **_: pytest.fail("MCP comparison must retain its original distinct owner"),
    )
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
def test_mcp_profile_cannot_be_retyped_or_substituted_without_native_declarations(
    state, field, value
):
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


def smtp_reservation(state, top="smtp_password", nested="password", **authentication):
    """Complete schema-admitted reservation data, without a native success receipt."""
    request = smtp_configuration(top, nested, **authentication)
    request.update(
        application_project_id=state["scope"]["application_project_id"],
        environment_id=state["scope"]["environment_id"],
    )
    request["smtp_profile"]["display_name"] = ""
    record = reservation(request, state["scope"])
    return request, record


def check_reservation(state, request, record, *, raw_request=None):
    raw = canonical_json(request) if raw_request is None else raw_request
    return owner._reservation(
        raw,
        canonical_json(record),
        sha(raw),
        record["connection_id"],
        state["scope"],
        {"expected_generation": 1, "expected_authorization_generation": 1},
        state["schema"],
    )


@pytest.mark.parametrize(
    "top,nested",
    [
        ("smtp_password", "password"),
        ("smtp_app_password", "app_password"),
        ("smtp_expiring_token", "expiring_token"),
        ("service_oauth", "oauth"),
        ("delegated_oauth", "oauth"),
    ],
)
def test_current_reservation_accepts_schema_valid_empty_display_and_unresolved_modes(
    state, top, nested
):
    request, record = smtp_reservation(state, top, nested)
    before = copy.deepcopy((request, record, state["schema"]))
    observed = check_reservation(state, request, record)
    assert observed == (request, record)
    assert (request, record, state["schema"]) == before
    assert record["smtp_profile"]["display_name"] == ""
    if nested == "oauth":
        assert (
            request["smtp_profile"]["authentication"]["oauth_connection_id"]
            != record["connection_id"]
        )
    assert record["credential_ref"] is record["credential_generation"] is None
    assert record["verified_subject"] is record["verified_provider_tenant"] is None
    assert record["generation"] == record["authorization_generation"] == 1


@pytest.mark.parametrize(
    "timestamp", ["2000-02-29T00:00:00Z", "2030-01-01t00:00:00." + "1" * 600 + "z"]
)
def test_current_reservation_keeps_smtp_calendar_without_expiry_or_512_rule(state, timestamp):
    request, record = smtp_reservation(
        state, "smtp_expiring_token", "expiring_token", expires_at=timestamp
    )
    assert check_reservation(state, request, record) == (request, record)
    assert record["expires_at"] is None
    assert record["smtp_profile"]["authentication"]["expires_at"] == timestamp


@pytest.mark.parametrize("fault", ["mode", "calendar", "nul", "required-id"])
def test_current_reservation_uses_shared_semantic_and_field_aware_schema_checks(state, fault):
    request, _ = smtp_reservation(state, "smtp_expiring_token", "expiring_token")
    if fault == "mode":
        request["auth_profile"] = "smtp_password"
    elif fault == "calendar":
        request["smtp_profile"]["authentication"]["expires_at"] = "2030-02-31T00:00:00Z"
    elif fault == "nul":
        request["smtp_profile"]["display_name"] = "private\x00sender"
    else:
        request["smtp_profile"]["profile_id"] = ""
    record = reservation(request, state["scope"])
    before = copy.deepcopy((request, record))
    with pytest.raises(ValueError):
        check_reservation(state, request, record)
    assert (request, record) == before


@pytest.mark.parametrize(
    "field",
    [
        "revision",
        "max_message_bytes",
        "max_recipients",
        "max_messages_per_minute",
        "connection_timeout_seconds",
        "phase_timeout_seconds",
        "attempt_timeout_seconds",
    ],
)
@pytest.mark.parametrize("value", [True, 1.0])
def test_shared_text_traversal_never_weakens_actual_integer_smtp_fields(state, field, value):
    request, record = smtp_reservation(state)
    request["smtp_profile"][field] = value
    record = reservation(request, state["scope"])
    raw = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    with pytest.raises(ValueError):
        check_reservation(state, request, record, raw_request=raw)


def native_metadata_shape(state, target_kind):
    """Constructor-shape data only, never substituted for a native kernel result."""
    value = compare(arguments(state)).document
    del value["mcp_server_id"]
    value.update(
        kind="current_native_connection_review_correspondence",
        protocol_definition_sha256="a" * 64,
        protocol_correspondence_sha256="b" * 64,
        native_connection_request_sha256="c" * 64,
        target={"kind": target_kind, "definition_id": "declared-adapter"},
        smtp_profile_binding=None
        if target_kind == "provider_api"
        else {"profile_id": "distinct-smtp-instance", "revision": 1, "profile_sha256": "d" * 64},
    )
    return value


@pytest.mark.parametrize("target_kind", ["provider_api", "smtp"])
def test_native_metadata_constructor_is_closed_redacted_frozen_and_unserializable(
    state, target_kind
):
    value = native_metadata_shape(state, target_kind)
    observation = owner._CurrentConnectionReviewObservation(canonical_json(value))
    assert observation.document == value and observation.qualified_for_runtime is False
    assert "declared-adapter" not in repr(observation)
    assert not hasattr(observation, "__dict__")
    view = observation.document
    view["target"]["definition_id"] = "changed"
    assert observation.document == value
    with pytest.raises(dataclasses.FrozenInstanceError):
        observation.metadata_bytes = b"{}"
    for operation in (
        pickle.dumps,
        lambda observed: observed.__getstate__(),
        lambda observed: observed.__reduce__(),
    ):
        with pytest.raises(TypeError, match="cannot be serialized"):
            operation(observation)


@pytest.mark.parametrize("target_kind", ["provider_api", "smtp"])
@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "mcp-field",
        "missing",
        "hash",
        "target-extra",
        "target-kind",
        "target-id",
        "smtp-mismatch",
        "version",
        "qualified",
        "oversize",
    ],
)
def test_native_metadata_variant_rejects_mixed_or_malformed_fields(state, target_kind, fault):
    value = native_metadata_shape(state, target_kind)
    if fault == "extra":
        value["endpoint"] = "https://private.example.invalid:443"
    elif fault == "mcp-field":
        value["mcp_server_id"] = "not-native"
    elif fault == "missing":
        del value["protocol_definition_sha256"]
    elif fault == "hash":
        value["native_connection_request_sha256"] = "A" * 64
    elif fault == "target-extra":
        value["target"]["host"] = "private.example.invalid"
    elif fault == "target-kind":
        value["target"]["kind"] = "mcp"
    elif fault == "target-id":
        value["target"]["definition_id"] = ""
    elif fault == "smtp-mismatch":
        value["smtp_profile_binding"] = (
            {"profile_id": "instance", "revision": 1, "profile_sha256": "d" * 64}
            if target_kind == "provider_api"
            else None
        )
    elif fault == "version":
        value["version"] = True
    elif fault == "qualified":
        value["qualified_for_runtime"] = True
    else:
        value["target"]["definition_id"] = "x" * (owner.METADATA_BYTES + 1)
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._CurrentConnectionReviewObservation(canonical_json(value))


@pytest.mark.parametrize(
    "field,value",
    [
        ("profile_id", ""),
        ("revision", True),
        ("revision", 1.0),
        ("revision", 0),
        ("revision", 2147483648),
        ("profile_sha256", "A" * 64),
        ("unknown", True),
    ],
)
def test_native_smtp_instance_binding_has_exact_fields_types_and_bounds(state, field, value):
    metadata = native_metadata_shape(state, "smtp")
    metadata["smtp_profile_binding"][field] = value
    raw = json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._CurrentConnectionReviewObservation(raw)


def test_mcp_metadata_does_not_accept_native_fields(state):
    value = compare(arguments(state)).document
    value["native_connection_request_sha256"] = "a" * 64
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._CurrentConnectionReviewObservation(canonical_json(value))


@pytest.mark.parametrize(
    "field",
    [
        "protocol_definition_sha256",
        "protocol_correspondence_sha256",
        "native_connection_request_sha256",
    ],
)
@pytest.mark.parametrize("value", [None, False, "A" * 64])
def test_each_native_metadata_digest_requires_exact_lowercase_text(state, field, value):
    metadata = native_metadata_shape(state, "provider_api")
    metadata[field] = value
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._CurrentConnectionReviewObservation(canonical_json(metadata))


def test_comparator_preserves_same_cancellation_before_interpreting_inputs():
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        compare(
            {
                name: None
                for name in (
                    "raw_enrollment",
                    "connection_id",
                    "raw_reservation_request",
                    "reservation_request_sha256",
                    "raw_reservation_record",
                    "identity_pins",
                    "raw_identity_record",
                    "raw_revision",
                    "raw_payload",
                    "raw_manifest",
                    "raw_registry",
                    "release_manifest_digest",
                    "retained",
                    "scope",
                    "head_revision",
                    "import_receipt_sha256",
                    "schema",
                )
            },
            cancel_event=event,
        )


@pytest.mark.parametrize("transport", ["mcp", "rest", "smtp"])
def test_final_cancel_poll_withholds_an_actual_constructed_observation(
    state, monkeypatch, transport
):
    if transport != "mcp":
        native_state(state, transport)
    event = threading.Event()
    original = owner._CurrentConnectionReviewObservation
    constructed = []

    def observe_then_cancel(raw):
        result = original(raw)
        constructed.append(result)
        event.set()
        return result

    monkeypatch.setattr(owner, "_CurrentConnectionReviewObservation", observe_then_cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        compare(arguments(state), cancel_event=event)
    assert len(constructed) == 1 and constructed[0].qualified_for_runtime is False


def native_state(state, transport, auth_profile=None):
    """Extend genuine declared review inputs; unit IDs are not current DB authority."""
    mode = auth_profile or ("service_api_key" if transport == "rest" else "smtp_password")
    if mode != "none":
        authenticated(state)
        identity_binding = {
            field: state["identity"][field]
            for field in ("identity_id", "generation", "intent_digest")
        }
    else:
        identity_binding = None
    # Preserve the old MCP declaration without ambiguously reusing the selected connection.
    state["profile"]["spec"]["integration_profiles"][0]["connection_id"] = (
        "unselected-mcp-connection"
    )
    declarations = install_native_declarations(
        state["profile"],
        state["registry"],
        state["manifest"],
        transport=transport,
        auth_profile=mode,
    )
    request = native_request(
        declarations,
        application_project_id=state["scope"]["application_project_id"],
        environment_id=state["scope"]["environment_id"],
        identity_binding=identity_binding,
    )
    if transport == "smtp":
        request["smtp_profile"]["display_name"] = ""
    state["request"] = request
    state["record"] = reservation(request, state["scope"])
    integration = native_profile(
        declarations,
        connection_id=state["record"]["connection_id"],
        raw_request=canonical_json(request),
        identity_binding=identity_binding,
    )
    state["profile"]["spec"]["integration_profiles"].append(integration)
    return declarations, integration


def observe_real_kernel(monkeypatch):
    original = owner._check_native_protocol_one
    calls, results = [], []

    def observe(**kwargs):
        calls.append(kwargs)
        result = original(**kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(owner, "_check_native_protocol_one", observe)
    return calls, results


@pytest.mark.parametrize(
    "transport,mode",
    [
        ("rest", "none"),
        ("rest", "service_api_key"),
        ("smtp", "smtp_password"),
        ("smtp", "smtp_app_password"),
        ("smtp", "smtp_expiring_token"),
        ("smtp", "service_oauth"),
        ("smtp", "delegated_oauth"),
    ],
)
def test_real_native_kernel_receives_exact_originals_and_projects_inert_current_pins(
    state, monkeypatch, transport, mode
):
    declarations, integration = native_state(state, transport, mode)
    args = arguments(state)
    before = copy.deepcopy(args)
    event = threading.Event()
    calls, results = observe_real_kernel(monkeypatch)
    observation = compare(args, cancel_event=event)
    assert len(calls) == len(results) == 1
    assert calls[0] == {
        "integration_profile_id": integration["profile_id"],
        "connection_id": args["connection_id"],
        "raw_connection_request": args["raw_reservation_request"],
        "raw_payload": args["raw_payload"],
        "raw_manifest": args["raw_manifest"],
        "raw_registry": args["raw_registry"],
        "schema": args["schema"],
        "expected_environment_id": args["scope"]["environment_id"],
        "cancel_event": event,
    }
    for field in ("raw_payload", "raw_manifest", "raw_registry", "schema", "cancel_event"):
        expected = event if field == "cancel_event" else args[field]
        assert calls[0][field] is expected
    assert args["raw_payload"] != dict(args["retained"].original_bytes)["assembled_profile"]
    document = observation.document
    assert document["kind"] == "current_native_connection_review_correspondence"
    assert "mcp_server_id" not in document and "transport" not in document
    assert document["protocol_definition_sha256"] == sha(canonical_json(declarations.definition))
    assert document["protocol_correspondence_sha256"] == results[0].correspondence_sha256
    assert document["native_connection_request_sha256"] == sha(args["raw_reservation_request"])
    assert document["target"] == state["request"]["target"]
    assert document["integration_profile_id"] == integration["profile_id"]
    assert document["identity_binding"] == integration["identity_binding"]
    assert document["generation"] == document["authorization_generation"] == 1
    assert document["configuration_digest"] == sha(args["raw_payload"])
    assert document["release_manifest_digest"] == sha(args["raw_manifest"])
    assert document["import_receipt_sha256"] == args["import_receipt_sha256"]
    assert document["qualified_for_runtime"] is observation.qualified_for_runtime is False
    if transport == "smtp":
        smtp = state["request"]["smtp_profile"]
        assert document["smtp_profile_binding"] == {
            "profile_id": smtp["profile_id"],
            "revision": smtp["revision"],
            "profile_sha256": sha(canonical_json(smtp)),
        }
        assert smtp["profile_id"] != document["target"]["definition_id"]
        encoded = observation.metadata_bytes.decode()
        for field in ("host", "header_from", "envelope_from"):
            assert smtp[field] not in encoded
        assert smtp["authentication"]["username"] not in encoded
        if smtp["authentication"]["kind"] == "oauth":
            assert smtp["authentication"]["oauth_connection_id"] != args["connection_id"]
            assert smtp["authentication"]["oauth_connection_id"] not in encoded
    else:
        assert document["smtp_profile_binding"] is None
    assert len(observation.metadata_bytes) <= owner.METADATA_BYTES
    assert args == before and not event.is_set()


@pytest.mark.parametrize("fault", ["stored", "signed", "changed-request"])
def test_native_request_hash_requires_stored_recomputed_and_signed_agreement(
    state, monkeypatch, fault
):
    _, integration = native_state(state, "smtp")
    if fault == "signed":
        integration["native_connection_request_sha256"] = "0" * 64
    elif fault == "changed-request":
        state["request"]["smtp_profile"]["display_name"] = "changed after signed selection"
        state["record"] = reservation(state["request"], state["scope"])
    args = arguments(state)
    if fault == "stored":
        args["reservation_request_sha256"] = "0" * 64
    calls, _ = observe_real_kernel(monkeypatch)
    rejected(args)
    assert calls == []


@pytest.mark.parametrize(
    "transport,fault",
    [
        ("rest", "disabled"),
        ("smtp", "disabled"),
        ("rest", "tool-hash"),
        ("smtp", "tool-hash"),
        ("rest", "target"),
        ("smtp", "target"),
        ("rest", "origin"),
        ("smtp", "action-hash"),
    ],
)
def test_current_native_semantic_failures_come_from_the_real_shared_kernel(
    state, monkeypatch, transport, fault
):
    declarations, integration = native_state(state, transport)
    if fault == "disabled":
        declarations.definition["enabled"] = False
    elif fault == "tool-hash":
        declarations.definition["tool_bindings"][0]["tool_definition_sha256"] = "0" * 64
    elif fault == "target":
        state["request"]["target"] = {
            **state["request"]["target"],
            "definition_id": "another-adapter",
        }
        state["record"] = reservation(state["request"], state["scope"])
        integration["native_connection_request_sha256"] = sha(canonical_json(state["request"]))
    elif fault == "origin":
        declarations.binding["endpoint"] = "https://native.example.invalid:443/extra-path"
    else:
        declarations.definition["tool_bindings"][0]["action_template_sha256"] = "0" * 64
    args = arguments(state)
    before = copy.deepcopy(args)
    calls, results = observe_real_kernel(monkeypatch)
    rejected(args)
    assert len(calls) == 1 and results == []
    assert args == before


@pytest.mark.parametrize(
    "field",
    [
        "profile_id",
        "connection_id",
        "binding_id",
        "authentication_profile_id",
        "native_connection_request_sha256",
        "protocol_revision",
        "transport",
    ],
)
def test_current_projection_rechecks_actual_selected_kernel_identity(state, field):
    _, integration = native_state(state, "rest")
    args = arguments(state)
    protocol = owner._check_native_protocol_one(
        integration_profile_id=integration["profile_id"],
        connection_id=args["connection_id"],
        raw_connection_request=args["raw_reservation_request"],
        raw_payload=args["raw_payload"],
        raw_manifest=args["raw_manifest"],
        raw_registry=args["raw_registry"],
        schema=args["schema"],
        expected_environment_id=args["scope"]["environment_id"],
        cancel_event=threading.Event(),
    )
    changed = dict(integration, **{field: "0" * 64 if field.endswith("sha256") else "another"})
    connection = "another" if field == "connection_id" else args["connection_id"]
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._native_result(protocol, changed, connection)


def test_current_projection_refuses_a_genuine_all_profile_result(state):
    _, integration = native_state(state, "rest")
    args = arguments(state)
    event = threading.Event()
    requests = protocol_references._snapshot_native_connection_requests(
        raw_native_connection_requests_by_connection_id={
            args["connection_id"]: args["raw_reservation_request"]
        },
        cancel_event=event,
    )
    protocol = protocol_references._check_native_protocol_all(
        requests=requests,
        raw_payload=args["raw_payload"],
        raw_manifest=args["raw_manifest"],
        raw_registry=args["raw_registry"],
        schema=args["schema"],
        expected_environment_id=args["scope"]["environment_id"],
        cancel_event=event,
    )
    assert protocol.selection == "all_native"
    with pytest.raises(owner.ConnectionReviewBindingError, match="^connection_review_binding$"):
        owner._native_result(protocol, integration, args["connection_id"])
