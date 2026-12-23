"""Artifact intent correspondence using real accepted pure native/review joins."""

import copy
import dataclasses
import json
import pickle
from types import SimpleNamespace

import pytest
from tests.unit import test_native_connection_review_binding as native
from tests.unit.test_configuration_change_review_binding import sha

from ai_support.artifact_destinations import review_binding as owner
from ai_support.configuration_native_resources import MAX_BYTES, _ArtifactDestinationRevision
from ai_support.contracts import canonical_json, strict_json

declared_pair = native.declared_pair
mcp_state = native.mcp_state
native_state = native.state
DESTINATION = "declared-artifact-destination"
KINDS = {
    "oci_image": "oci_registry",
    "oci_chart": "oci_registry",
    "helm_chart": "helm_repository",
    "release_asset": "provider_api",
}
CONNECTION_KEYS = {
    "raw_enrollment",
    "raw_native_profile_create",
    "integration_profile_id",
    "connection_id",
    "current_native_revision",
    "raw_reservation_request",
    "reservation_request_sha256",
    "raw_reservation_record",
    "identity_pins",
    "raw_identity_record",
}


@pytest.fixture
def state(native_state):
    state = native_state
    state["configuration"]["target"]["kind"] = "oci_registry"
    state["record"] = native.connection.reservation(state["request"], state["scope"])
    state["artifact"] = {
        "connection_id": state["record"]["connection_id"],
        "repository_resource_id": "private-artifact-namespace",
        "artifact_kind": "oci_image",
        "visibility": "private",
        "conflict_control": "unqualified",
    }
    return state


def revision(state, **changes):
    configuration = state["artifact"]
    raw = canonical_json(configuration)
    scope = {
        key: state["scope"][key]
        for key in ("tenant_id", "application_project_id", "environment_id")
    }
    record = {
        **scope,
        **configuration,
        "destination_id": DESTINATION,
        "revision": 2,
        "configuration_digest": sha(raw),
        "state": "draft",
        "configuration_review_evidence_ref": None,
        "conflict_evidence_ref": None,
        "publisher_ownership_evidence_ref": None,
    }
    return _ArtifactDestinationRevision(
        **{
            **scope,
            "destination_id": DESTINATION,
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
            **{
                key: getattr(current, key)
                for key in ("tenant_id", "application_project_id", "environment_id")
            },
            "resource_kind": "artifact_destination",
            "resource_id": current.destination_id,
            "revision": current.revision,
            "configuration_digest": current.configuration_digest,
        },
        "configuration": strict_json(current.configuration_bytes),
    }


def arguments(state, *, current=None, signed=None):
    current = revision(state) if current is None else current
    signed = (
        [declaration(revision(state)), native.declaration(native.native_revision(state))]
        if signed is None
        else signed
    )
    signed = sorted(
        signed,
        key=lambda row: tuple(
            row["binding"][key]
            for key in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "resource_kind",
                "resource_id",
            )
        ),
    )
    args = native.arguments(state, signed=signed)
    return {
        "destination_id": DESTINATION,
        "current_artifact_destination_revision": current,
        "raw_artifact_destination_create": canonical_json(state["artifact"]),
        "connection": {key: args[key] for key in CONNECTION_KEYS},
        **{key: value for key, value in args.items() if key not in CONNECTION_KEYS},
    }


def compare(args):
    return owner._compare_current_artifact_destination_review(**args)


def commands(args):
    return owner._artifact_destination_review_commands(
        args["raw_artifact_destination_create"],
        args["connection"]["raw_native_profile_create"],
        args["connection"]["raw_enrollment"],
        schema=args["schema"],
    )


def rejected(args):
    with pytest.raises(
        owner.ArtifactDestinationReviewBindingError, match="^artifact_destination_review_binding$"
    ) as error:
        compare(args)
    assert error.value.__cause__ is None


def replace_wire(args, field, **changes):
    value = strict_json(args[field])
    value.update(changes)
    args[field] = canonical_json(value)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("visibility", ["private", "public"])
@pytest.mark.parametrize("conflict", ["unqualified", "server_immutable", "conditional_create"])
def test_all_declared_intents_remain_inert(state, kind, visibility, conflict):
    state["artifact"].update(artifact_kind=kind, visibility=visibility, conflict_control=conflict)
    state["configuration"]["target"]["kind"] = KINDS[kind]
    state["record"] = native.connection.reservation(state["request"], state["scope"])
    args = arguments(state)
    before = copy.deepcopy(args)
    configuration, enrollment = commands(args)
    assert configuration == state["artifact"]
    assert enrollment == strict_json(args["connection"]["raw_enrollment"])
    observed = compare(args)
    value = observed.document
    current = args["current_artifact_destination_revision"]
    assert value["destination_id"] == DESTINATION
    assert value["destination_revision"] == current.revision
    assert value["destination_configuration_digest"] == current.configuration_digest
    assert value["artifact_kind"] == kind
    assert value["scope"] == args["scope"]
    assert value["connection"]["target"] == state["configuration"]["target"]
    assert value["connection"]["reviewed_connection_id"] is None
    assert value["connection"]["reserved_identity_binding"] is None
    assert value["qualified_for_runtime"] is observed.qualified_for_runtime is False
    assert len(observed.metadata_bytes) <= 32 * 1024
    assert args == before
    for private in (
        "private-artifact-namespace",
        "visibility",
        "conflict_control",
        "endpoint_policy",
        "raw_payload",
    ):
        assert private.encode() not in observed.metadata_bytes


def test_authenticated_linked_connection_and_resource_kind_separation(state):
    native.authentication(state)
    state["configuration"]["connection_id"] = state["record"]["connection_id"]
    native_row = native.declaration(native.native_revision(state))
    artifact = declaration(revision(state))
    unrelated = copy.deepcopy(artifact)
    unrelated["binding"]["resource_id"] = native.PROFILE
    unrelated["configuration"]["repository_resource_id"] = "another-provider-resource"
    unrelated["binding"]["configuration_digest"] = sha(canonical_json(unrelated["configuration"]))
    args = arguments(state, signed=[artifact, unrelated, native_row])
    before = args["raw_payload"]
    value = compare(args).document
    assert value["connection"]["reviewed_connection_id"] == state["record"]["connection_id"]
    assert value["connection"]["reserved_identity_binding"] == {
        "identity_id": state["pins"][0],
        "generation": 1,
        "intent_digest": state["pins"][2],
    }
    assert args["raw_payload"] == before
    assert len(strict_json(before)["spec"]["native_resource_reviews"]) == 3
    assert value["repository_binding_id"] != value["destination_id"]
    assert (
        state["artifact"]["repository_resource_id"] != value["connection"]["destination_binding_id"]
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_id", "other-connection"),
        ("repository_resource_id", "other-resource"),
        ("artifact_kind", "oci_chart"),
        ("visibility", "public"),
        ("conflict_control", "conditional_create"),
    ],
)
def test_each_create_field_must_match_exact_reviewed_revision(state, field, value):
    args = arguments(state)
    replace_wire(args, "raw_artifact_destination_create", **{field: value})
    rejected(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("environment_id", "other"),
        ("destination_id", "other"),
        ("revision", 3),
        ("revision", True),
        ("revision", 2.0),
        ("revision", 2**53),
        ("configuration_digest", "f" * 64),
        ("connection_id", "other"),
        ("configuration_bytes", b"{}"),
    ],
)
def test_exact_stored_revision_pins(state, field, value):
    rejected(arguments(state, current=dataclasses.replace(revision(state), **{field: value})))


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment_id", "other"),
        ("destination_id", "other"),
        ("revision", True),
        ("revision", 2.0),
        ("revision", 2**53),
        ("state", "disabled"),
        ("configuration_review_evidence_ref", "forged"),
        ("conflict_evidence_ref", "forged"),
        ("publisher_ownership_evidence_ref", "forged"),
        ("repository_resource_id", "other"),
        ("configuration_digest", "f" * 64),
    ],
)
def test_complete_stored_projection_is_revalidated(state, field, value):
    current = revision(state)
    record = strict_json(current.record_bytes)
    record[field] = value
    raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    rejected(arguments(state, current=dataclasses.replace(current, record_bytes=raw)))


@pytest.mark.parametrize(
    "case", ["missing", "duplicate", "other-id", "other-scope", "other-kind", "lookalike"]
)
def test_signed_declaration_must_be_unique_and_exact(state, case):
    artifact = declaration(revision(state))
    rows = [native.declaration(native.native_revision(state))]
    if case == "duplicate":
        rows.extend([artifact, copy.deepcopy(artifact)])
    elif case not in {"missing", "lookalike"}:
        field = {
            "other-id": "resource_id",
            "other-scope": "application_project_id",
            "other-kind": "resource_kind",
        }[case]
        artifact["binding"][field] = "repository_binding" if case == "other-kind" else "other"
        rows.append(artifact)
    if case == "lookalike":
        args = arguments(state)
        args["current_artifact_destination_revision"] = SimpleNamespace(
            **dataclasses.asdict(revision(state))
        )
    else:
        args = arguments(state, signed=rows)
    rejected(args)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"null",
        b"[]",
        b"{}",
        b'{"connection_id":"x","connection_id":"y"}',
        b" " * (MAX_BYTES + 1),
    ],
)
def test_create_bytes_are_bounded_canonical_closed_documents(state, raw):
    args = arguments(state)
    args["raw_artifact_destination_create"] = raw
    rejected(args)


@pytest.mark.parametrize(
    "case", ["missing", "extra", "boolean", "blank", "nul", "too-long", "noncanonical", "target"]
)
def test_commands_fail_before_any_comparator(state, case, monkeypatch):
    args = arguments(state)
    value = state["artifact"].copy()
    if case == "missing":
        value.pop("visibility")
    elif case == "extra":
        value["environment_id"] = state["scope"]["environment_id"]
    elif case == "target":
        value["artifact_kind"] = "release_asset"
    else:
        value["repository_resource_id"] = {
            "boolean": True,
            "blank": "",
            "nul": "a\x00b",
            "too-long": "x" * 513,
            "noncanonical": "resource",
        }[case]
    args["raw_artifact_destination_create"] = canonical_json(value)
    if case == "noncanonical":
        args["raw_artifact_destination_create"] += b"\n"

    def forbidden(**kwargs):
        pytest.fail("invalid command reached native comparison")

    monkeypatch.setattr(owner.native_review, "_compare_current_native_profile_review", forbidden)
    with pytest.raises(
        owner.ArtifactDestinationReviewBindingError, match="^artifact_destination_review_binding$"
    ):
        commands(args)
    rejected(args)


@pytest.mark.parametrize("key", sorted(CONNECTION_KEYS))
def test_connection_bundle_rejects_each_omitted_key(state, key):
    args = arguments(state)
    args["connection"].pop(key)
    rejected(args)


@pytest.mark.parametrize("case", ["extra", "subclass", "detached"])
def test_connection_bundle_is_plain_closed_input_not_detached_result(state, case):
    args = arguments(state)
    if case == "extra":
        args["connection"]["native_result"] = {}
    elif case == "subclass":

        class Bundle(dict):
            pass

        args["connection"] = Bundle(args["connection"])
    else:
        args["connection"] = SimpleNamespace(**args["connection"])
    rejected(args)


def test_native_comparison_called_once_with_exact_twenty_inputs(state, monkeypatch):
    args = arguments(state)
    original = owner.native_review._compare_current_native_profile_review
    calls = []

    def observe(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(owner.native_review, "_compare_current_native_profile_review", observe)
    compare(args)
    assert len(calls) == 1
    expected = {
        **args["connection"],
        **{
            key: args[key]
            for key in (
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
    }
    assert len(expected) == 20
    assert calls[0] == expected


@pytest.mark.parametrize(
    "case", ["native", "generation", "review", "identity", "target", "original"]
)
def test_native_and_protected_review_pins_remain_required(state, case):
    if case == "identity":
        native.authentication(state)
    args = arguments(state)
    bundle = args["connection"]
    if case == "native":
        bundle["current_native_revision"] = dataclasses.replace(
            bundle["current_native_revision"], revision=3
        )
    elif case == "generation":
        replace_wire(bundle, "raw_enrollment", expected_generation=2)
    elif case == "review":
        replace_wire(bundle, "raw_enrollment", configuration_review_evidence_id="other")
    elif case == "identity":
        bundle["identity_pins"] = (state["pins"][0], 2, state["pins"][2])
    elif case == "target":
        replace_wire(
            bundle,
            "raw_reservation_request",
            target={"kind": "oci_registry", "definition_id": "other"},
        )
        bundle["reservation_request_sha256"] = sha(bundle["raw_reservation_request"])
    else:
        replace_wire(args, "raw_revision", commit_sha="f" * 40)
    rejected(args)


def test_result_is_frozen_fresh_redacted_and_not_generically_serializable(state):
    observed = compare(arguments(state))
    original = observed.document
    changed = observed.document
    changed["scope"]["tenant_id"] = "other"
    changed["connection"]["target"]["definition_id"] = "other"
    assert observed.document == original
    assert repr(observed) == "<CurrentArtifactDestinationReviewObservation redacted>"
    assert not hasattr(observed, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        observed.metadata_bytes = b"{}"
    for operation in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            operation(observed)
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(observed, qualified_for_runtime=True)
    metadata = observed.document
    metadata["qualified_for_runtime"] = True
    with pytest.raises(owner.ArtifactDestinationReviewBindingError):
        dataclasses.replace(observed, metadata_bytes=canonical_json(metadata))


@pytest.mark.parametrize(
    "path,value",
    [
        (("version",), True),
        (("kind",), "other"),
        (("qualified_for_runtime",), 0),
        (("destination_id",), ""),
        (("destination_revision",), True),
        (("desired_generation",), 1.5),
        (("head_revision",), 2**53),
        (("destination_configuration_digest",), "F" * 64),
        (("import_receipt_sha256",), "x"),
        (("configuration_digest",), None),
        (("release_manifest_digest",), "f" * 63),
        (("review_metadata_sha256",), "f" * 65),
        (("repository_binding_id",), "x" * 513),
        (("review_evidence_id",), "a\x00b"),
        (("evidence_artifact_id",), False),
        (("commit_sha",), "f" * 41),
        (("artifact_kind",), "git"),
        (("scope",), {}),
        (("scope", "tenant_id"), False),
        (("connection",), {}),
        (("connection", "connection_id"), ""),
        (("connection", "generation"), True),
        (("connection", "authorization_generation"), 0),
        (("connection", "integration_profile_id"), ""),
        (("connection", "native_profile_revision"), -1),
        (("connection", "native_configuration_digest"), "x"),
        (("connection", "target"), {}),
        (("connection", "target", "kind"), "provider_api"),
        (("connection", "target", "definition_id"), "x" * 513),
        (("connection", "authentication_profile_id"), None),
        (("connection", "destination_binding_id"), []),
        (("connection", "reviewed_connection_id"), "other"),
        (("connection", "reserved_identity_binding"), {}),
        (
            ("connection", "reserved_identity_binding"),
            {"identity_id": "x", "generation": True, "intent_digest": "f" * 64},
        ),
        (
            ("connection", "reserved_identity_binding"),
            {"identity_id": "", "generation": 1, "intent_digest": "f" * 64},
        ),
        (
            ("connection", "reserved_identity_binding"),
            {"identity_id": "x", "generation": 1, "intent_digest": "bad"},
        ),
    ],
)
def test_result_construction_and_replacement_validate_every_nested_field(state, path, value):
    observed = compare(arguments(state))
    document = observed.document
    parent = document
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    for construct in (
        owner._CurrentArtifactDestinationReviewObservation,
        lambda data: dataclasses.replace(observed, metadata_bytes=data),
    ):
        with pytest.raises(
            owner.ArtifactDestinationReviewBindingError,
            match="^artifact_destination_review_binding$",
        ):
            construct(raw)


@pytest.mark.parametrize(
    "path",
    [
        (),
        ("scope",),
        ("connection",),
        ("connection", "target"),
        ("connection", "reserved_identity_binding"),
    ],
)
def test_result_all_objects_have_closed_key_sets(state, path):
    native.authentication(state)
    document = compare(arguments(state)).document
    parent = document
    for key in path:
        parent = parent[key]
    parent["extra"] = "private"
    with pytest.raises(owner.ArtifactDestinationReviewBindingError):
        owner._CurrentArtifactDestinationReviewObservation(canonical_json(document))


@pytest.mark.parametrize("raw", [b"", b"{}", b"[]", b"null", b" " * (32 * 1024 + 1)])
def test_result_metadata_bound_and_shape(raw):
    with pytest.raises(
        owner.ArtifactDestinationReviewBindingError, match="^artifact_destination_review_binding$"
    ):
        owner._CurrentArtifactDestinationReviewObservation(raw)
