"""Declared native joins; these unit inputs grant no live signature or DB authority."""

import copy
import dataclasses
import json
import pickle
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.unit import test_connection_review_binding as connection
from tests.unit.test_configuration_change_review_binding import seal, sha
from tests.unit.test_integration_identities import intent as identity_request
from tests.unit.test_native_profiles import configuration as native_configuration

from ai_support.configuration_native_resources import MAX_BYTES, _NativeProfileRevision
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_evidence_migration import INPUT_LIMITS
from ai_support.native_profiles import connection_review_binding as owner

declared_pair = connection.declared_pair
mcp_state = connection.state
PROFILE = "declared-native-profile"
AUTH = "declared-native-authentication"


def native_revision(state, configuration=None, **changes):
    configuration = state["configuration"] if configuration is None else configuration
    raw = canonical_json(configuration)
    scope = state["scope"]
    record = {
        **configuration,
        "profile_id": PROFILE,
        "tenant_id": scope["tenant_id"],
        "application_project_id": scope["application_project_id"],
        "revision": 2,
        "configuration_digest": sha(raw),
        "state": "draft",
        "qualification_evidence_ref": None,
        "configuration_review_evidence_ref": None,
    }
    return _NativeProfileRevision(
        **{
            "tenant_id": scope["tenant_id"],
            "application_project_id": scope["application_project_id"],
            "environment_id": scope["environment_id"],
            "profile_id": PROFILE,
            "revision": 2,
            "configuration_bytes": raw,
            "configuration_digest": sha(raw),
            "connection_id": configuration["connection_id"],
            "record_bytes": canonical_json(record),
            **changes,
        }
    )


def declaration(current):
    return {
        "binding": {
            "tenant_id": current.tenant_id,
            "application_project_id": current.application_project_id,
            "environment_id": current.environment_id,
            "resource_kind": "native_integration_profile",
            "resource_id": current.profile_id,
            "revision": current.revision,
            "configuration_digest": current.configuration_digest,
        },
        "configuration": strict_json(current.configuration_bytes),
    }


@pytest.fixture
def state(mcp_state):
    state = mcp_state
    destination = state["profile"]["spec"]["configuration_repositories"][0]["service_binding_id"]
    configuration = native_configuration(
        environment_id=state["scope"]["environment_id"],
        authentication_profile_id=AUTH,
        target={"kind": "git", "definition_id": "declared-native-adapter"},
        resource_allowlist=["declared-repository", "declared-secondary-repository"],
        operations=["fetch", "inspect_repository"],
    )
    configuration["endpoint_policy"]["destination_binding_id"] = destination
    state["configuration"] = configuration
    auth = copy.deepcopy(state["registry"]["authentication_profiles"][0])
    auth.update(
        profile_id=AUTH,
        target=configuration["target"],
        allowed_destination_binding_ids=[destination],
    )
    state["registry"]["authentication_profiles"].append(auth)
    state["request"].update(
        target=configuration["target"],
        integration_profile_id=PROFILE,
        authentication_profile_id=AUTH,
        destination_binding_id=destination,
    )
    state["record"] = connection.reservation(state["request"], state["scope"])
    return state


def authentication(state, mode="service_api_key", **changes):
    intent = identity_request(
        application_project_id=state["scope"]["application_project_id"],
        environment_id=state["scope"]["environment_id"],
        service="unverified-free-text-service",
        provider_subject="private-reserved-subject",
        approval_evidence_ref="unverified-approval-reference",
        **changes,
    )
    state["pins"] = ("declared-reserved-identity", 1, sha(canonical_json(intent)))
    state["identity"] = {
        **intent,
        "identity_id": state["pins"][0],
        "generation": 1,
        "intent_digest": state["pins"][2],
        "tenant_id": state["scope"]["tenant_id"],
        "owner_scope": "project",
        "verification_state": "unverified",
    }
    state["request"].update(identity_id=state["pins"][0], auth_profile=mode)
    state["record"] = connection.reservation(state["request"], state["scope"])
    auth = state["registry"]["authentication_profiles"][-1]
    auth.update(
        auth_profile=mode,
        credential_scheme="ssh_private_key" if mode == "ssh_key" else "bearer_api_key",
        identity_verifier_id="unverified-verifier-reference",
    )


def arguments(state, *, signed=None, current=None):
    """Seal coherent declared review bytes so negatives reach the selected join."""
    current = native_revision(state) if current is None else current
    signed = [declaration(native_revision(state))] if signed is None else signed
    state = copy.deepcopy(state)
    state["profile"]["spec"]["native_resource_reviews"] = signed
    state["metadata"]["native_declarations"] = [
        row
        for row in signed
        if all(
            row["binding"][name] == state["scope"][name]
            for name in ("tenant_id", "application_project_id", "environment_id")
        )
    ]
    return {
        **connection.arguments(state),
        "raw_native_profile_create": canonical_json(state["configuration"]),
        "integration_profile_id": PROFILE,
        "current_native_revision": current,
    }


def compare(args):
    return owner._compare_current_native_profile_review(**args)


def rejected(args):
    with pytest.raises(
        owner.NativeProfileReviewBindingError, match="^native_profile_review_binding$"
    ) as error:
        compare(args)
    assert error.value.__cause__ is None


def replace(args, field, **changes):
    connection.replace(args, field, **changes)


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


@pytest.mark.parametrize("kind", ["git", "provider_api", "oci_registry", "helm_repository"])
@pytest.mark.parametrize("authenticated", [False, True])
@pytest.mark.parametrize("linked", [False, True])
def test_whole_current_native_correspondence_is_inert_and_preserves_nullable_connection(
    state, kind, authenticated, linked
):
    state["configuration"]["target"]["kind"] = kind
    if authenticated:
        authentication(state)
    if linked:
        state["configuration"]["connection_id"] = state["record"]["connection_id"]
    args = arguments(state)
    before = copy.deepcopy(args)
    observed = compare(args)
    document = observed.document
    native = args["current_native_revision"]
    desired = strict_json(args["raw_revision"])
    metadata = strict_json(args["retained"].metadata_bytes)
    assert document == {
        "version": 1,
        "kind": "current_native_profile_review_correspondence",
        "scope": args["scope"],
        "connection_id": args["connection_id"],
        "generation": 1,
        "authorization_generation": 1,
        "desired_generation": desired["generation"],
        "head_revision": 3,
        "import_receipt_sha256": args["import_receipt_sha256"],
        "configuration_digest": desired["configuration_digest"],
        "repository_binding_id": desired["repository_binding_id"],
        "commit_sha": desired["commit_sha"],
        "release_manifest_digest": args["release_manifest_digest"],
        "review_evidence_id": metadata["review_evidence"]["review_evidence_id"],
        "evidence_artifact_id": metadata["review_evidence"]["evidence_artifact_id"],
        "review_metadata_sha256": sha(args["retained"].metadata_bytes),
        "integration_profile_id": PROFILE,
        "native_profile_revision": 2,
        "native_configuration_digest": native.configuration_digest,
        "target": state["configuration"]["target"],
        "authentication_profile_id": AUTH,
        "destination_binding_id": state["request"]["destination_binding_id"],
        "reviewed_connection_id": state["configuration"]["connection_id"],
        "reserved_identity_binding": None
        if not authenticated
        else dict(zip(("identity_id", "generation", "intent_digest"), state["pins"], strict=True)),
        "qualified_for_runtime": False,
    }
    assert observed.qualified_for_runtime is False and args == before
    assert len(observed.metadata_bytes) <= owner.METADATA_BYTES
    assert "private-reserved-subject" not in observed.metadata_bytes.decode()
    assert "resource_allowlist" not in document and "operations" not in document
    assert repr(observed) == "<CurrentNativeProfileReviewObservation redacted>"
    document["scope"]["tenant_id"] = "changed-copy"
    assert observed.document["scope"] == args["scope"]


@pytest.mark.parametrize("linked", [False, True])
def test_git_ssh_exact_authentication_and_host_keys(state, linked):
    authentication(state, mode="ssh_key")
    state["configuration"]["transport"] = "ssh"
    state["configuration"]["endpoint_policy"]["ssh_host_key_fingerprints"] = ["declared-host-key"]
    if linked:
        state["configuration"]["connection_id"] = state["record"]["connection_id"]
    assert compare(arguments(state)).document["reserved_identity_binding"]["generation"] == 1


def test_identity_is_reservation_integrity_without_fabricated_signed_approval(state, monkeypatch):
    authentication(state)
    args = arguments(state)
    assert "identity_binding" not in strict_json(args["raw_native_profile_create"])
    assert "native_adapters" not in strict_json(args["raw_registry"])
    monkeypatch.setattr(
        connection.owner, "_identity", lambda *_: pytest.fail("MCP identity join is not native")
    )
    monkeypatch.setattr(Path, "read_bytes", lambda *_: pytest.fail("unexpected resource read"))
    monkeypatch.setattr(Path, "read_text", lambda *_: pytest.fail("unexpected resource read"))
    result = compare(args)
    assert result.document["reserved_identity_binding"]["intent_digest"] == state["pins"][2]
    assert result.qualified_for_runtime is False


def test_observation_is_frozen_slotted_and_not_serializable(state):
    result = compare(arguments(state))
    assert not hasattr(result, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.metadata_bytes = b"{}"
    for operation in (
        pickle.dumps,
        lambda value: value.__getstate__(),
        lambda value: value.__reduce__(),
    ):
        with pytest.raises(TypeError, match="cannot be serialized"):
            operation(result)


@pytest.mark.parametrize(
    "field",
    ["expected_generation", "expected_authorization_generation", "expected_desired_generation"],
)
@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_enrollment_actual_integer_bounds(state, field, value):
    args = arguments(state)
    connection.replace_wire_number(args, "raw_enrollment", **{field: value})
    rejected(args)


@pytest.mark.parametrize("field", ["max_concurrency", "deadline_seconds"])
@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_native_create_actual_integer_bounds(state, field, value):
    args = arguments(state)
    connection.replace_wire_number(args, "raw_native_profile_create", **{field: value})
    rejected(args)


@pytest.mark.parametrize("field", ["raw_enrollment", "raw_native_profile_create"])
@pytest.mark.parametrize(
    "case", ["extra", "missing", "duplicate", "whitespace", "nul", "surrogate"]
)
def test_commands_are_closed_canonical_scalar_documents(state, field, case):
    args = arguments(state)
    value = strict_json(args[field])
    key = next(iter(value))
    if case == "extra":
        value["unapproved"] = "unapproved"
    elif case == "missing":
        del value[key]
    elif case == "duplicate":
        args[field] = b'{"' + key.encode() + b'":null,' + args[field][1:]
    elif case == "whitespace":
        args[field] += b"\n"
    else:
        value[key] = "\x00" if case == "nul" else "\ud800"
    if case not in {"duplicate", "whitespace"}:
        args[field] = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(
        owner.NativeProfileReviewBindingError, match="^native_profile_review_binding$"
    ):
        owner._native_profile_review_command(
            args["raw_enrollment"], args["raw_native_profile_create"], schema=args["schema"]
        )


@pytest.mark.parametrize(
    "field,limit",
    [
        ("raw_enrollment", 16 * 1024),
        ("raw_native_profile_create", MAX_BYTES),
        ("raw_reservation_request", MAX_BYTES),
        ("raw_reservation_record", MAX_BYTES),
        ("raw_identity_record", MAX_BYTES),
        ("raw_revision", INPUT_LIMITS["raw_revision"]),
        ("raw_payload", MAX_BYTES),
        ("raw_manifest", MAX_BYTES),
        ("raw_registry", MAX_BYTES),
    ],
)
@pytest.mark.parametrize("case", ["empty", "oversize", "mutable", "text", "noncanonical"])
def test_all_original_byte_inputs_are_bounded_canonical_and_concrete(state, field, limit, case):
    authentication(state)
    args = arguments(state)
    args[field] = {
        "empty": b"",
        "oversize": b" " * (limit + 1),
        "mutable": bytearray(args[field]),
        "text": args[field].decode(),
        "noncanonical": args[field] + b"\n",
    }[case]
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
def test_each_enrollment_pin_matches_originals(state, field, value):
    args = arguments(state)
    replace(args, "raw_enrollment", **{field: value})
    rejected(args)


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "deployment_id", "environment_id"]
)
def test_no_cross_scope_current_observation(state, field):
    args = arguments(state)
    args["scope"][field] = "other-scope"
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("integration_profile_id", "other-profile"),
        ("connection_id", "other-connection"),
        ("head_revision", True),
        ("head_revision", 0),
        ("head_revision", 2**53),
        ("import_receipt_sha256", "not-a-digest"),
        ("reservation_request_sha256", "a" * 64),
        ("release_manifest_digest", "a" * 64),
    ],
)
def test_caller_and_observation_pins_are_exact(state, field, value):
    args = arguments(state)
    args[field] = value
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("environment_id", "other"),
        ("profile_id", "other"),
        ("revision", 3),
        ("revision", True),
        ("configuration_digest", "a" * 64),
        ("connection_id", "other"),
        ("configuration_bytes", b"{}"),
        ("record_bytes", b"{}"),
    ],
)
def test_current_native_revision_is_exact_not_just_equivalent_configuration(state, field, value):
    args = arguments(state)
    args["current_native_revision"] = dataclasses.replace(
        args["current_native_revision"], **{field: value}
    )
    rejected(args)


def test_identical_configuration_in_a_new_revision_is_not_the_signed_revision(state):
    current = native_revision(state)
    record = strict_json(current.record_bytes)
    record["revision"] = 3
    current = dataclasses.replace(current, revision=3, record_bytes=canonical_json(record))
    rejected(arguments(state, current=current))


@pytest.mark.parametrize("case", ["namespace", "subclass", "none"])
def test_native_revision_requires_the_exact_owner_observation_type(state, case):
    args = arguments(state)
    current = args["current_native_revision"]
    if case == "namespace":
        current = SimpleNamespace(**dataclasses.asdict(current))
    elif case == "subclass":

        class Lookalike(_NativeProfileRevision):
            pass

        current = Lookalike(**dataclasses.asdict(current))
    else:
        current = None
    args["current_native_revision"] = current
    rejected(args)


@pytest.mark.parametrize("field", ["configuration_bytes", "record_bytes"])
@pytest.mark.parametrize("case", ["empty", "oversize", "mutable", "noncanonical"])
def test_native_revision_original_bytes_have_independent_limits(state, field, case):
    current = native_revision(state)
    raw = getattr(current, field)
    value = {
        "empty": b"",
        "oversize": b" " * (MAX_BYTES + 1),
        "mutable": bytearray(raw),
        "noncanonical": raw + b"\n",
    }[case]
    rejected(arguments(state, current=dataclasses.replace(current, **{field: value})))


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "disabled"),
        ("qualification_evidence_ref", "unapproved-qualification"),
        ("configuration_review_evidence_ref", "unapproved-review"),
        ("max_concurrency", True),
        ("deadline_seconds", 60.0),
        ("revision", 2.0),
        ("tenant_id", "other"),
    ],
)
def test_native_record_projection_rejects_state_evidence_and_boolean_numeric_aliases(
    state, field, value
):
    current = native_revision(state)
    record = strict_json(current.record_bytes)
    record[field] = value
    rejected(arguments(state, current=dataclasses.replace(current, record_bytes=wire(record))))


@pytest.mark.parametrize(
    "field,value",
    [
        ("operations", ["fetch"]),
        ("operations", ["inspect_repository", "fetch"]),
        ("resource_allowlist", ["declared-repository"]),
        ("resource_allowlist", ["declared-secondary-repository", "declared-repository"]),
        ("max_concurrency", 2),
        ("deadline_seconds", 61),
        ("environment_id", "other"),
        ("connection_id", "other"),
        ("authentication_profile_id", "other"),
        ("target", {"kind": "git", "definition_id": "other"}),
    ],
)
def test_entire_create_bytes_must_equal_current_and_signed_configuration(state, field, value):
    args = arguments(state)
    replace(args, "raw_native_profile_create", **{field: value})
    rejected(args)


def test_endpoint_policy_cannot_be_partially_compared(state):
    args = arguments(state)
    configuration = strict_json(args["raw_native_profile_create"])
    configuration["endpoint_policy"]["approved_origin_ids"] = ["different-origin"]
    args["raw_native_profile_create"] = canonical_json(configuration)
    rejected(args)


@pytest.mark.parametrize(
    "case", ["missing", "duplicate", "unsorted", "scope", "revision", "digest", "kind"]
)
def test_signed_native_declarations_require_unique_exact_ordered_identity(state, case):
    row = declaration(native_revision(state))
    signed = [row]
    if case == "missing":
        signed = []
    elif case == "duplicate":
        signed.append(copy.deepcopy(row))
    elif case == "unsorted":
        other = copy.deepcopy(row)
        other["binding"]["resource_id"] = "a-first-profile"
        signed.append(other)
    elif case == "scope":
        row["binding"]["tenant_id"] = "other"
    elif case == "revision":
        row["binding"]["revision"] = 1
    elif case == "digest":
        row["binding"]["configuration_digest"] = "a" * 64
    else:
        row["binding"]["resource_kind"] = "repository_binding"
    rejected(arguments(state, signed=signed))


def test_signed_self_consistent_different_configuration_is_not_current(state):
    configuration = copy.deepcopy(state["configuration"])
    configuration["operations"] = ["push_branch"]
    signed = [declaration(native_revision(state, configuration))]
    rejected(arguments(state, signed=signed))


def test_unrelated_project_declaration_may_reuse_the_profile_id(state):
    selected = declaration(native_revision(state))
    unrelated = copy.deepcopy(selected)
    unrelated["binding"]["application_project_id"] = "another-declared-project"
    unrelated["configuration"]["operations"] = ["push_branch"]
    unrelated["binding"]["configuration_digest"] = sha(canonical_json(unrelated["configuration"]))
    signed = sorted(
        [selected, unrelated],
        key=lambda row: tuple(
            row["binding"][name]
            for name in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "resource_kind",
                "resource_id",
            )
        ),
    )
    result = compare(arguments(state, signed=signed))
    assert (
        result.document["native_configuration_digest"]
        == selected["binding"]["configuration_digest"]
    )
    assert (
        result.document["scope"]["application_project_id"]
        == state["scope"]["application_project_id"]
    )


@pytest.mark.parametrize("kind", ["mcp", "smtp", "model"])
def test_unsupported_target_is_rejected_without_adapter_lookup(state, kind):
    state["configuration"]["target"]["kind"] = kind
    rejected(arguments(state))


@pytest.mark.parametrize(
    "field",
    ["target", "authentication_profile_id", "destination_binding_id", "integration_profile_id"],
)
def test_self_consistent_reservation_cannot_substitute_native_pins(state, field):
    state["request"][field] = (
        {"kind": "git", "definition_id": "other-adapter"} if field == "target" else "other"
    )
    state["record"] = connection.reservation(state["request"], state["scope"])
    rejected(arguments(state))


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "active"),
        ("generation", 2),
        ("authorization_generation", 2),
        ("generation", True),
        ("authorization_generation", 1.0),
        ("approved_configuration_digest", "a" * 64),
        ("credential_ref", "private-credential-reference"),
        ("credential_generation", 1),
        ("granted_scopes", ["write"]),
        ("verified_subject", "unverified-subject"),
        ("blocking_codes", []),
        ("refresh_supported", True),
        ("workload_identity_binding_id", "unapproved-binding"),
    ],
)
def test_reservation_requires_the_complete_inert_projection(state, field, value):
    args = arguments(state)
    connection.replace_wire_number(args, "raw_reservation_record", **{field: value})
    rejected(args)


@pytest.mark.parametrize(
    "case",
    [
        "destination",
        "target",
        "mode",
        "missing-auth",
        "missing-service",
        "duplicate-auth",
        "duplicate-service",
    ],
)
def test_hash_consistent_registry_and_service_substitution_cannot_change_native_joins(state, case):
    auth = state["registry"]["authentication_profiles"][-1]
    if case == "destination":
        auth["allowed_destination_binding_ids"] = ["other-destination"]
    elif case == "target":
        auth["target"] = {"kind": "git", "definition_id": "other"}
    elif case == "mode":
        authentication(state)
        state["request"].update(auth_profile="none", identity_id=None)
        state["record"] = connection.reservation(state["request"], state["scope"])
        state["pins"], state["identity"] = (None, None, None), None
    elif case == "missing-auth":
        state["registry"]["authentication_profiles"].pop()
    elif case == "missing-service":
        destination = state["request"]["destination_binding_id"]
        state["profile"]["spec"]["services"] = [
            row for row in state["profile"]["spec"]["services"] if row["binding_id"] != destination
        ]
    elif case == "duplicate-auth":
        state["registry"]["authentication_profiles"].append(copy.deepcopy(auth))
    else:
        services = state["profile"]["spec"]["services"]
        services.append(copy.deepcopy(services[0]))
    rejected(arguments(state))


@pytest.mark.parametrize(
    "case",
    [
        "anonymous-ssh",
        "key-over-https",
        "https-mode-over-ssh",
        "no-host-key",
        "non-git",
        "wrong-scheme",
    ],
)
def test_ssh_transport_and_authentication_are_bidirectionally_exact(state, case):
    if case != "anonymous-ssh":
        authentication(state, mode="ssh_key")
    state["configuration"]["transport"] = "ssh"
    state["configuration"]["endpoint_policy"]["ssh_host_key_fingerprints"] = ["declared-host-key"]
    if case == "key-over-https":
        state["configuration"]["transport"] = "https"
    elif case == "https-mode-over-ssh":
        authentication(state)
    elif case == "no-host-key":
        state["configuration"]["endpoint_policy"]["ssh_host_key_fingerprints"] = []
    elif case == "non-git":
        state["configuration"]["target"]["kind"] = "provider_api"
    elif case == "wrong-scheme":
        state["registry"]["authentication_profiles"][-1]["credential_scheme"] = "bearer_api_key"
    rejected(arguments(state))


def test_reviewed_nonnull_connection_must_equal_selected_reservation(state):
    state["configuration"]["connection_id"] = "other-reviewed-connection"
    rejected(arguments(state))


@pytest.mark.parametrize("case", ["identity-id", "pins", "record"])
def test_anonymous_identity_is_null_in_every_reservation_input(state, case):
    if case == "identity-id":
        state["request"]["identity_id"] = "unexpected"
        state["record"] = connection.reservation(state["request"], state["scope"])
    elif case == "pins":
        state["pins"] = ("unexpected", 1, "a" * 64)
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
        ("verification_state", "verified"),
        ("generation", True),
        ("generation", 2),
        ("intent_digest", "a" * 64),
        ("provider_subject", "changed-subject"),
        ("approved_permissions", ["changed-permission"]),
        ("approval_evidence_ref", "changed-unverified-reference"),
    ],
)
def test_reserved_identity_exact_scope_tuple_and_unverified_intent(state, field, value):
    authentication(state)
    state["identity"][field] = value
    rejected(arguments(state))


@pytest.mark.parametrize(
    "case", ["missing", "list-pins", "null-pins", "wrong-digest", "self-consistent-generation-two"]
)
def test_authenticated_identity_requires_exact_immutable_generation_one_tuple(state, case):
    authentication(state)
    if case == "missing":
        state["identity"] = None
    elif case == "list-pins":
        state["pins"] = list(state["pins"])
    elif case == "null-pins":
        state["pins"] = (None, None, None)
    elif case == "wrong-digest":
        state["pins"] = (state["pins"][0], 1, "a" * 64)
    else:
        state["identity"]["generation"] = 2
        state["pins"] = (state["pins"][0], 2, state["pins"][2])
    rejected(arguments(state))


@pytest.mark.parametrize(
    "timestamp",
    ["2030-01-01T01:00:00+01:00", "2030-01-01t01:00:00z", "2030-01-01T00:00:00." + "1" * 600 + "Z"],
)
def test_reserved_identity_uses_its_owners_rfc3339_semantics(state, timestamp):
    authentication(state, review_due_at=timestamp)
    assert (
        compare(arguments(state)).document["reserved_identity_binding"]["intent_digest"]
        == state["pins"][2]
    )


@pytest.mark.parametrize(
    "timestamp", ["2030-02-31T00:00:00Z", "2030-01-01", "2030-01-01T00:00:00+24:00"]
)
def test_reserved_identity_rejects_invalid_calendars_and_timestamp_forms(state, timestamp):
    authentication(state, review_due_at=timestamp)
    rejected(arguments(state))


@pytest.mark.parametrize("field", ["raw_payload", "raw_manifest", "raw_revision"])
def test_imported_originals_must_match_retained_original_bytes(state, field):
    args = arguments(state)
    value = strict_json(args[field])
    if field == "raw_payload":
        value["metadata"]["name"] = "other-deployment"
    elif field == "raw_manifest":
        value["artifacts"][-1]["uri"] = "https://substitution.example.invalid/policy"
    else:
        value["commit_sha"] = "d" * 40
    args[field] = canonical_json(value)
    if field == "raw_manifest":
        args["release_manifest_digest"] = sha(args[field])
    rejected(args)


def test_registry_bytes_must_match_the_authenticated_manifest_carrier(state):
    args = arguments(state)
    registry = strict_json(args["raw_registry"])
    registry["authentication_profiles"][-1]["allowed_destination_binding_ids"] = ["other"]
    args["raw_registry"] = canonical_json(registry)
    rejected(args)


@pytest.mark.parametrize("prior", [None, "f" * 40])
def test_review_prior_is_independent_of_target_and_review_bases(state, prior):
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
    assert compare(arguments(state)).document["commit_sha"] == "c" * 40


@pytest.mark.parametrize(
    "case", ["prior", "policy", "repository", "provenance", "receipt", "lookalike"]
)
def test_project_review_originals_are_revalidated_independently_of_native_match(state, case):
    args = arguments(state)
    retained = args["retained"]
    metadata = strict_json(retained.metadata_bytes)
    blobs = dict(retained.original_bytes)
    if case == "prior":
        metadata["semantic_request"]["prior_desired_commit_sha"] = "f" * 40
    elif case == "policy":
        policy = strict_json(blobs["raw_policy"])
        policy["target_branch"] = "another-branch"
        blobs["raw_policy"] = canonical_json(policy)
    elif case == "repository":
        repository = strict_json(blobs["raw_repository_binding"])
        repository["allowed_config_paths"] = ["another/directory"]
        blobs["raw_repository_binding"] = canonical_json(repository)
    elif case == "provenance":
        provenance = strict_json(blobs["merged_review"])
        provenance["snapshots"][0]["anchor"]["merge_commit_sha"] = "d" * 40
        blobs["merged_review"] = canonical_json(provenance)
    elif case == "receipt":
        metadata["receipt"]["principal_id"] = "other-principal"
    else:
        args["retained"] = SimpleNamespace(
            metadata_bytes=retained.metadata_bytes, original_bytes=retained.original_bytes
        )
        rejected(args)
        return
    args["retained"] = seal(metadata, blobs)
    rejected(args)


@pytest.mark.parametrize("raw", [b"", b"{}", b"[]", b"null", b" " * (owner.METADATA_BYTES + 1)])
def test_private_observation_rejects_unshaped_or_unbounded_bytes(raw):
    with pytest.raises(
        owner.NativeProfileReviewBindingError, match="^native_profile_review_binding$"
    ):
        owner._CurrentNativeProfileReviewObservation(raw)


@pytest.mark.parametrize(
    "field,value", [("version", True), ("kind", "other"), ("qualified_for_runtime", True)]
)
def test_private_observation_cannot_advertise_different_kind_or_runtime_authority(
    state, field, value
):
    metadata = compare(arguments(state)).document
    metadata[field] = value
    with pytest.raises(
        owner.NativeProfileReviewBindingError, match="^native_profile_review_binding$"
    ):
        owner._CurrentNativeProfileReviewObservation(canonical_json(metadata))
