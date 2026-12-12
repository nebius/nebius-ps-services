"""Pure declared repository joins; no live review, database or source-access authority."""

import copy
import dataclasses
import json
import pickle
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.unit import test_connection_review_binding as connection
from tests.unit import test_native_connection_review_binding as native
from tests.unit.test_configuration_native_resources import repository_revision

from ai_support.configuration_native_resources import MAX_BYTES
from ai_support.contracts import canonical_json, strict_json
from ai_support.repositories import review_binding as owner

declared_pair = native.declared_pair
mcp_state = native.mcp_state
state = native.state
REPOSITORY = "declared-product-repository"
PROVIDER = "declared-provider-profile"
PROVIDER_CONNECTION = "declared-provider-connection"
_RESERVATION_FIELDS = (
    "raw_enrollment",
    "connection_id",
    "raw_reservation_request",
    "reservation_request_sha256",
    "raw_reservation_record",
    "identity_pins",
    "raw_identity_record",
)


def arguments(state, *, provider=False, mutate_reviews=None):
    """Reuse the native grammar and one sealed import for both repository roles."""
    state = copy.deepcopy(state)
    transport_current = native.native_revision(state)
    declarations = [native.declaration(transport_current)]
    provider_role = None
    if provider:
        provider_state = copy.deepcopy(state)
        configuration = provider_state["configuration"]
        configuration["target"] = {
            "kind": "provider_api",
            "definition_id": "different-provider-definition",
        }
        configuration["authentication_profile_id"] = "declared-provider-authentication"
        request = provider_state["request"]
        request.update(
            target=configuration["target"],
            integration_profile_id=PROVIDER,
            authentication_profile_id=configuration["authentication_profile_id"],
        )
        record = connection.reservation(request, state["scope"])
        record["connection_id"] = PROVIDER_CONNECTION
        current = native.native_revision(provider_state)
        native_record = strict_json(current.record_bytes)
        native_record["profile_id"] = PROVIDER
        current = dataclasses.replace(
            current, profile_id=PROVIDER, record_bytes=canonical_json(native_record)
        )
        declarations.append(native.declaration(current))
        auth = copy.deepcopy(state["registry"]["authentication_profiles"][-1])
        auth.update(
            profile_id=configuration["authentication_profile_id"], target=configuration["target"]
        )
        state["registry"]["authentication_profiles"].append(auth)
        request_bytes = canonical_json(request)
        provider_role = {
            "integration_profile_id": PROVIDER,
            "raw_native_profile_create": canonical_json(configuration),
            "connection_id": PROVIDER_CONNECTION,
            "current_native_revision": current,
            "raw_reservation_request": request_bytes,
            "reservation_request_sha256": native.sha(request_bytes),
            "raw_reservation_record": canonical_json(record),
            "identity_pins": state["pins"],
            "raw_identity_record": None
            if state["identity"] is None
            else canonical_json(state["identity"]),
        }
    binding, current = repository_revision(
        tuple(
            state["scope"][name]
            for name in ("tenant_id", "application_project_id", "environment_id")
        ),
        identity=REPOSITORY,
        number=3,
        connection_id=state["record"]["connection_id"],
        provider_api_connection_id=PROVIDER_CONNECTION if provider else None,
        repository_resource_id="private-provider-repository-resource",
        allowed_refs=["refs/heads/private-review-ref"],
    )
    declarations.append(
        {"binding": binding, "configuration": strict_json(current.configuration_bytes)}
    )
    if mutate_reviews is not None:
        mutate_reviews(declarations)
    declarations.sort(
        key=lambda row: tuple(
            row["binding"][name]
            for name in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "resource_kind",
                "resource_id",
            )
        )
    )
    state["profile"]["spec"]["native_resource_reviews"] = declarations
    state["metadata"]["native_declarations"] = copy.deepcopy(declarations)
    shared = connection.arguments(state)
    transport = {name: shared.pop(name) for name in _RESERVATION_FIELDS}
    transport.update(
        integration_profile_id=native.PROFILE,
        raw_native_profile_create=canonical_json(state["configuration"]),
        current_native_revision=transport_current,
    )
    if provider_role is not None:
        provider_role["raw_enrollment"] = transport["raw_enrollment"]
    return {
        **shared,
        "repository_id": REPOSITORY,
        "raw_repository_binding_create": current.configuration_bytes,
        "current_repository_revision": current,
        "transport": transport,
        "provider": provider_role,
    }


def commands(args):
    provider = args["provider"]
    return {
        "raw_repository_binding_create": args["raw_repository_binding_create"],
        "raw_transport_native_profile_create": args["transport"]["raw_native_profile_create"],
        "raw_transport_enrollment": args["transport"]["raw_enrollment"],
        "raw_provider_native_profile_create": None
        if provider is None
        else provider["raw_native_profile_create"],
        "raw_provider_enrollment": None if provider is None else provider["raw_enrollment"],
        "schema": args["schema"],
    }


def compare(args):
    return owner._compare_current_repository_review(**args)


def rejected(args):
    with pytest.raises(
        owner.RepositoryReviewBindingError, match="^repository_review_binding$"
    ) as error:
        compare(args)
    assert error.value.__cause__ is None


def rewrite(raw, **changes):
    return canonical_json(strict_json(raw) | changes)


@pytest.mark.parametrize("provider", [False, True])
@pytest.mark.parametrize("authenticated", [False, True])
def test_complete_repository_join_is_redacted_inert_and_role_definitions_are_independent(
    state, provider, authenticated
):
    if authenticated:
        native.authentication(state)
    args = arguments(state, provider=provider)
    before = copy.deepcopy(args)
    observed = compare(args)
    doc = observed.document
    desired = strict_json(args["raw_revision"])
    current = args["current_repository_revision"]
    assert doc["version"] == 1 and doc["kind"] == "current_repository_review_correspondence"
    assert doc["repository_id"] == REPOSITORY != doc["repository_binding_id"]
    assert doc["repository_revision"] == current.revision == 3
    assert doc["repository_configuration_digest"] == current.configuration_digest
    assert doc["configuration_digest"] == desired["configuration_digest"]
    assert doc["desired_generation"] == desired["generation"]
    assert doc["head_revision"] == args["head_revision"]
    assert doc["scope"] == args["scope"]
    assert doc["import_receipt_sha256"] == args["import_receipt_sha256"]
    assert doc["commit_sha"] == desired["commit_sha"]
    assert doc["release_manifest_digest"] == args["release_manifest_digest"]
    assert doc["review_metadata_sha256"] == native.sha(args["retained"].metadata_bytes)
    assert doc["review_evidence_id"] == desired["review_evidence_id"]
    expected_roles = {
        "connection_id",
        "generation",
        "authorization_generation",
        "integration_profile_id",
        "native_profile_revision",
        "native_configuration_digest",
        "target",
        "authentication_profile_id",
        "destination_binding_id",
        "reviewed_connection_id",
        "reserved_identity_binding",
    }
    for role, kind in (("transport", "git"), ("provider", "provider_api")):
        if role == "provider" and not provider:
            assert doc[role] is None
            continue
        actual = doc[role]
        assert set(actual) == expected_roles
        assert actual["connection_id"] == args[role]["connection_id"]
        assert actual["integration_profile_id"] == args[role]["integration_profile_id"]
        assert actual["native_profile_revision"] == args[role]["current_native_revision"].revision
        assert (
            actual["native_configuration_digest"]
            == args[role]["current_native_revision"].configuration_digest
        )
        assert actual["target"]["kind"] == kind
        assert actual["generation"] == actual["authorization_generation"] == 1
        assert (actual["reserved_identity_binding"] is not None) == authenticated
    if provider:
        assert (
            doc["transport"]["target"]["definition_id"]
            != doc["provider"]["target"]["definition_id"]
        )
    assert args == before
    assert observed.qualified_for_runtime is False and doc["qualified_for_runtime"] is False
    assert len(observed.metadata_bytes) <= owner.METADATA_BYTES == 32768
    for private in (
        "private-provider-repository-resource",
        "private-review-ref",
        "private-reserved-subject",
        "allowed_refs",
        "resource_allowlist",
        "endpoint_policy",
        "credential_ref",
    ):
        assert private not in observed.metadata_bytes.decode()
    assert repr(observed) == "<CurrentRepositoryReviewObservation redacted>"
    doc["transport"]["target"]["kind"] = "mutated-copy"
    doc["scope"]["tenant_id"] = "mutated-copy"
    assert observed.document["scope"] == args["scope"]
    assert observed.document["transport"]["target"]["kind"] == "git"


def test_one_capture_passes_identical_common_objects_and_has_no_resource_reads(state, monkeypatch):
    args = arguments(state, provider=True)
    original = native.owner._compare_current_native_profile_review
    calls = []

    def compare_native(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(native.owner, "_compare_current_native_profile_review", compare_native)
    monkeypatch.setattr(Path, "read_bytes", lambda *_: pytest.fail("unexpected resource read"))
    monkeypatch.setattr(Path, "read_text", lambda *_: pytest.fail("unexpected resource read"))
    assert compare(args).qualified_for_runtime is False
    assert len(calls) == 2
    for field in (
        "raw_revision",
        "raw_payload",
        "raw_manifest",
        "raw_registry",
        "retained",
        "schema",
        "scope",
    ):
        assert calls[0][field] is calls[1][field]


@pytest.mark.parametrize(
    "field", ["desired_generation", "head_revision", "review_evidence_id", "review_metadata_sha256"]
)
def test_individually_returned_native_metadata_must_share_common_pins(state, monkeypatch, field):
    args = arguments(state, provider=True)
    original = native.owner._compare_current_native_profile_review

    def divergent(**kwargs):
        observation = original(**kwargs)
        if kwargs["integration_profile_id"] == PROVIDER:
            document = observation.document
            document[field] = (
                9 if field.endswith("generation") or field == "head_revision" else "different-pin"
            )
            return native.owner._CurrentNativeProfileReviewObservation(canonical_json(document))
        return observation

    monkeypatch.setattr(native.owner, "_compare_current_native_profile_review", divergent)
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_id", "other-transport"),
        ("provider_api_connection_id", "other-provider"),
        ("repository_resource_id", "other-resource"),
        ("allowed_refs", ["refs/heads/other"]),
    ],
)
def test_every_repository_configuration_field_matches_signed_current_revision(state, field, value):
    args = arguments(state, provider=True)
    args["raw_repository_binding_create"] = rewrite(
        args["raw_repository_binding_create"], **{field: value}
    )
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("repository_id", "other-repository"),
        ("revision", 4),
        ("revision", True),
        ("revision", 2**53),
        ("tenant_id", "other-tenant"),
        ("application_project_id", "other-project"),
        ("environment_id", "other-environment"),
        ("configuration_digest", "a" * 64),
        ("connection_id", "other-transport"),
        ("provider_api_connection_id", "other-provider"),
    ],
)
def test_current_repository_revision_is_exact_and_not_stale(state, field, value):
    args = arguments(state, provider=True)
    args["current_repository_revision"] = dataclasses.replace(
        args["current_repository_revision"], **{field: value}
    )
    rejected(args)


@pytest.mark.parametrize(
    "fault", ["duck", "configuration", "record", "record-bool", "raw-noncanonical"]
)
def test_repository_projection_and_exact_revision_type_are_required(state, fault):
    args = arguments(state)
    current = args["current_repository_revision"]
    if fault == "duck":
        current = SimpleNamespace(**dataclasses.asdict(current))
    elif fault == "configuration":
        current = dataclasses.replace(
            current,
            configuration_bytes=rewrite(
                current.configuration_bytes, allowed_refs=["refs/heads/other"]
            ),
        )
    elif fault == "record":
        current = dataclasses.replace(
            current, record_bytes=rewrite(current.record_bytes, state="disabled")
        )
    elif fault == "record-bool":
        current = dataclasses.replace(
            current, record_bytes=rewrite(current.record_bytes, revision=True)
        )
    else:
        current = dataclasses.replace(current, record_bytes=current.record_bytes + b"\n")
    args["current_repository_revision"] = current
    rejected(args)


@pytest.mark.parametrize(
    "fault", ["missing", "duplicate", "wrong-id", "foreign-scope", "stale", "configuration"]
)
def test_unique_signed_repository_declaration_is_required(state, fault):
    def mutate(rows):
        row = next(
            item for item in rows if item["binding"]["resource_kind"] == "repository_binding"
        )
        if fault == "missing":
            rows.remove(row)
        elif fault == "duplicate":
            rows.append(copy.deepcopy(row))
        elif fault == "wrong-id":
            row["binding"]["resource_id"] = "other-repository"
        elif fault == "foreign-scope":
            row["binding"]["tenant_id"] = "other-tenant"
        elif fault == "stale":
            row["binding"]["revision"] += 1
        else:
            row["configuration"]["allowed_refs"] = ["refs/heads/other"]
            row["binding"]["configuration_digest"] = native.sha(
                canonical_json(row["configuration"])
            )

    rejected(arguments(state, mutate_reviews=mutate))


@pytest.mark.parametrize("provider", [False, True])
@pytest.mark.parametrize("field", ["raw_provider_native_profile_create", "raw_provider_enrollment"])
def test_provider_commands_are_complete_and_follow_repository_nullability(state, provider, field):
    args = arguments(state, provider=provider)
    parsed = commands(args)
    parsed[field] = None if provider else parsed[field.replace("provider", "transport")]
    with pytest.raises(owner.RepositoryReviewBindingError, match="^repository_review_binding$"):
        owner._repository_review_commands(**parsed)


@pytest.mark.parametrize("provider", [False, True])
def test_command_parser_returns_configuration_and_enrollments_only(state, provider):
    args = arguments(state, provider=provider)
    configuration, transport, optional = owner._repository_review_commands(**commands(args))
    assert configuration == strict_json(args["raw_repository_binding_create"])
    assert transport == strict_json(args["transport"]["raw_enrollment"])
    assert optional == (strict_json(args["provider"]["raw_enrollment"]) if provider else None)


@pytest.mark.parametrize("role", ["transport", "provider"])
@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "missing",
        "not-dict",
        "connection",
        "profile",
        "stale-native",
        "wrong-kind",
        "review",
        "generation",
    ],
)
def test_each_role_is_closed_current_and_bound_to_the_same_repository_review(state, role, fault):
    args = arguments(state, provider=True)
    bundle = args[role]
    if fault == "extra":
        bundle["caller_connection"] = object()
    elif fault == "missing":
        del bundle["raw_identity_record"]
    elif fault == "not-dict":
        args[role] = SimpleNamespace(**bundle)
    elif fault in {"connection", "profile"}:
        bundle["connection_id" if fault == "connection" else "integration_profile_id"] = (
            "other-role-identity"
        )
    elif fault == "stale-native":
        bundle["current_native_revision"] = dataclasses.replace(
            bundle["current_native_revision"], revision=3
        )
    elif fault == "wrong-kind":
        bundle["raw_native_profile_create"] = rewrite(
            bundle["raw_native_profile_create"],
            target={
                "kind": "git" if role == "provider" else "provider_api",
                "definition_id": "other-kind",
            },
        )
    else:
        field = (
            "configuration_review_evidence_id"
            if fault == "review"
            else "expected_desired_generation"
        )
        bundle["raw_enrollment"] = rewrite(
            bundle["raw_enrollment"], **{field: "other-review" if fault == "review" else 7}
        )
    rejected(args)


@pytest.mark.parametrize("fault", ["omit", "unexpected", "swapped"])
def test_role_presence_and_substitution_are_rejected(state, fault):
    args = arguments(state, provider=True)
    if fault == "omit":
        args["provider"] = None
    elif fault == "unexpected":
        args["raw_repository_binding_create"] = rewrite(
            args["raw_repository_binding_create"], provider_api_connection_id=None
        )
    else:
        args["transport"], args["provider"] = args["provider"], args["transport"]
    rejected(args)


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "oversize",
        "mutable",
        "text",
        "whitespace",
        "duplicate",
        "extra",
        "missing",
        "nul",
        "surrogate",
        "oversize-scalar",
        "duplicate-refs",
    ],
)
def test_repository_command_is_closed_canonical_bounded_and_strict(state, fault):
    args = arguments(state)
    raw = args["raw_repository_binding_create"]
    doc = strict_json(raw)
    replacements = {
        "empty": b"",
        "oversize": b" " * (MAX_BYTES + 1),
        "mutable": bytearray(raw),
        "text": raw.decode(),
        "whitespace": raw + b"\n",
        "duplicate": b'{"allowed_refs":[],' + raw[1:],
    }
    if fault in replacements:
        raw = replacements[fault]
    else:
        if fault == "extra":
            doc["unapproved"] = True
        elif fault == "missing":
            del doc["allowed_refs"]
        elif fault == "duplicate-refs":
            doc["allowed_refs"] *= 2
        else:
            doc["repository_resource_id"] = {
                "nul": "\x00",
                "surrogate": "\ud800",
                "oversize-scalar": "x" * 513,
            }[fault]
        raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    args["raw_repository_binding_create"] = raw
    rejected(args)


def test_result_is_frozen_slotted_nonserializable_and_rejects_unbounded_metadata(state):
    result = compare(arguments(state, provider=True))
    assert not hasattr(result, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.metadata_bytes = b"{}"
    for operation in (
        pickle.dumps,
        lambda value: value.__getstate__(),
        lambda value: value.__reduce__(),
        json.dumps,
    ):
        with pytest.raises(TypeError):
            operation(result)
    for raw in (
        b"",
        b" " * (owner.METADATA_BYTES + 1),
        bytearray(result.metadata_bytes),
        result.metadata_bytes + b"\n",
    ):
        with pytest.raises(owner.RepositoryReviewBindingError, match="^repository_review_binding$"):
            owner._CurrentRepositoryReviewObservation(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", True),
        ("qualified_for_runtime", True),
        ("repository_revision", 1.0),
        ("provider", []),
        ("repository_configuration_digest", "not-a-digest"),
    ],
)
def test_result_metadata_has_closed_strict_scalar_contract(state, field, value):
    document = compare(arguments(state, provider=True)).document
    document[field] = value
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(owner.RepositoryReviewBindingError, match="^repository_review_binding$"):
        owner._CurrentRepositoryReviewObservation(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_desired_generation", 7),
        ("configuration_review_evidence_id", "other-review"),
        ("expected_reviewed_configuration_digest", "a" * 64),
    ],
)
def test_mixed_role_review_pins_are_rejected_by_command_parser_before_observation(
    state, field, value
):
    args = arguments(state, provider=True)
    parsed = commands(args)
    parsed["raw_provider_enrollment"] = rewrite(parsed["raw_provider_enrollment"], **{field: value})
    with pytest.raises(owner.RepositoryReviewBindingError, match="^repository_review_binding$"):
        owner._repository_review_commands(**parsed)
