"""Closed project evidence inputs and independently signed review correspondence."""

import asyncio
import copy
import pickle
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.unit import test_configuration_review_evidence as reviews
from tests.unit.test_configuration_assembly import configuration, signed
from tests.unit.test_configuration_evidence import actual_inputs
from tests.unit.test_configuration_native_resources import (
    artifact_revision,
    declaration,
    repository_revision,
    revision,
)
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.native_profiles import review_evidence as owner

SCOPE = ("tenant-a", "project-a", "production")


def replace_project_profile(args, data, profile):
    """Re-sign declared fixture content and serve the exact changed Git blob."""
    assembly = args["assembly_inputs"]
    configuration(assembly, profile)
    revision_record = strict_json(assembly["raw_revision"])
    revision_record.update(commit_sha=reviews.M, review_evidence_id=args["review_evidence_id"])
    raw = canonical_json(revision_record)
    pem, digest, bundle = signed(raw)
    assembly.update(
        raw_revision=raw, configuration_public_key_pem=pem, configuration_bundle_bytes=bundle
    )
    assembly["configuration_trust_policy"]["trusted_keys"][0]["public_key_digest"] = digest
    blob = reviews.git_blob(assembly["raw_payload"])
    data[reviews.P + "/git/blobs/" + blob] = assembly["raw_payload"]
    for row in data[reviews.P + "/git/trees/" + reviews.FINAL]["tree"]:
        if row["path"] == "application.yaml":
            row["sha"] = blob


def project_inputs(
    tmp_path, monkeypatch, ca, *, scope=SCOPE, native=None, identity="project-review"
):
    """Fixture construction precedes the declared product retention workflow."""
    args, data = actual_inputs(tmp_path, monkeypatch, ca)
    review, assembly = args["review_inputs"], args["assembly_inputs"]
    review_scope = {"kind": "project", "tenant_id": scope[0], "application_project_id": scope[1]}
    policy = strict_json(review["raw_policy"])
    policy["review_scope"] = review_scope
    review["raw_policy"] = canonical_json(policy)
    review["raw_expected_review_scope"] = canonical_json(review_scope)
    profile = strict_json(assembly["raw_payload"])
    assert scope[2] == assembly["expected_environment_id"]
    if native is not None:
        profile["spec"]["native_resource_reviews"] = [native]
    args.update(
        operation_id="operation-" + identity,
        review_evidence_id=identity,
        evidence_artifact_id="artifact-" + identity,
    )
    replace_project_profile(args, data, profile)
    return args, data


@pytest.fixture(params=["native_integration_profile", "repository_binding", "artifact_destination"])
def arguments(tmp_path, monkeypatch, request):
    make_revision = {
        "repository_binding": repository_revision,
        "artifact_destination": artifact_revision,
        "native_integration_profile": revision,
    }[request.param]
    binding, observed = make_revision(SCOPE)
    return project_inputs(
        tmp_path, monkeypatch, certificate_material()[0], native=declaration(binding, observed)
    )


def capture(args, *, principal="actor-a", scope=SCOPE):
    admission = SimpleNamespace(tenant=scope[0], project=scope[1], principal=principal)
    return owner._snapshot(
        admission,
        args["operation_id"],
        args["review_evidence_id"],
        args["evidence_artifact_id"],
        scope[2],
        args["assembly_inputs"],
        args["review_inputs"],
    )


def test_actual_original_signatures_and_project_review_join(arguments, monkeypatch):
    args, data = arguments
    calls = reviews.serve(monkeypatch, data)
    assembly, review, blobs, semantic, request_sha = capture(args)
    assembled = asyncio.run(owner._assemble_originals(assembly, cancel_event=threading.Event()))
    observed = asyncio.run(owner.read_configuration_review_evidence(**review))
    retained, evidence, verification = owner._join(assembled, observed, semantic, blobs)
    ContractRegistry().validate("ConfigurationReviewEvidence", evidence)
    assert evidence["review_scope"] == strict_json(review["raw_expected_review_scope"])
    assert evidence["commit_sha"] == reviews.M != verification["review_head_commit_sha"]
    assert len(owner._declarations(blobs["raw_payload"], semantic)) == 1
    assert sum(calls.values()) == 42
    assert request_sha == owner._sha(canonical_json(semantic))
    credential = review["reader_credential"]
    assert credential not in canonical_json(semantic)
    assert all(credential not in raw for raw in retained.values())


@pytest.mark.parametrize("field", ["tenant_id", "application_project_id", "kind", "extra"])
def test_exact_project_review_scope_before_verification(arguments, field):
    args, _ = arguments
    selected = strict_json(args["review_inputs"]["raw_expected_review_scope"])
    selected[field] = "foreign"
    args["review_inputs"]["raw_expected_review_scope"] = canonical_json(selected)
    with pytest.raises(ValueError, match="Project configuration evidence rejected"):
        capture(args)


def test_credential_rotation_and_local_tool_path_preserve_semantic_identity(arguments):
    args, _ = arguments
    before = capture(args)[-1]
    args["review_inputs"]["reader_credential"] = b"rotated-test-reader"
    args["assembly_inputs"]["cosign_executable"] = Path("/protected/different-tool-path")
    assert capture(args)[-1] == before
    assert capture(args, principal="actor-b")[-1] != before


@pytest.mark.parametrize("side", ["assembly_inputs", "review_inputs"])
def test_caller_verification_objects_and_extra_authority_are_rejected(arguments, side):
    args, _ = arguments
    args[side]["approved"] = True
    with pytest.raises(ValueError, match="Configuration evidence inputs rejected"):
        capture(args)


@pytest.mark.parametrize("field", ["operation_id", "review_evidence_id", "evidence_artifact_id"])
def test_changed_evidence_intent_has_distinct_replay_identity(arguments, field):
    args, _ = arguments
    before = capture(args)[-1]
    args[field] += "-changed"
    assert capture(args)[-1] != before


def test_captured_policy_is_detached_and_foreign_declarations_grant_nothing(arguments):
    args, _ = arguments
    _, _, blobs, semantic, _ = capture(args)
    before = copy.deepcopy(semantic)
    args["assembly_inputs"]["configuration_trust_policy"]["trusted_keys"].clear()
    assert semantic == before
    scope = {"tenant_id": SCOPE[0], "application_project_id": "other", "environment_id": SCOPE[2]}
    assert owner._declarations(blobs["raw_payload"], scope) == ()


def test_private_admission_is_not_serializable_or_visible_in_repr():
    admission = owner._Admission(
        None, "private-tenant", "private-project", "private-actor", "secret-hash"
    )
    assert "private-" not in repr(admission) and "secret-hash" not in repr(admission)
    with pytest.raises(TypeError, match="not serializable"):
        pickle.dumps(admission)


@pytest.mark.parametrize("point", ["before", "after"])
@pytest.mark.parametrize("bounded", [False, True])
def test_initial_context_exit_failure_prevents_admission(monkeypatch, point, bounded):
    from contextlib import contextmanager

    from starlette.requests import Request

    from ai_support.domain import Domain

    domain = Domain.__new__(Domain)

    @contextmanager
    def session(*args, **kwargs):
        assert kwargs == {"content": True, "activity": False, "_bounded": bounded}
        if point == "before":
            raise RuntimeError("authority unavailable")
        yield SimpleNamespace(
            authority=SimpleNamespace(
                project_permissions=owner.PERMISSIONS,
                current_session=SimpleNamespace(principal_id="actor"),
            )
        )
        raise RuntimeError("authority unavailable")

    monkeypatch.setattr(domain, "session_context", session)
    request = Request({"type": "http", "headers": []})
    with pytest.raises(RuntimeError, match="authority unavailable"):
        owner._Admission.capture(domain, request, "tenant", "project", _bounded=bounded)
