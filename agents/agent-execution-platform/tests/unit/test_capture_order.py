"""Private proposals only: provider authentication and fenced persistence stay external."""

import hashlib
import socket
import subprocess
import time
from dataclasses import FrozenInstanceError, astuple, fields, replace
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.knowledge.capture_order import (
    CaptureFence,
    CaptureResult,
    Head,
    Observation,
    Policy,
    Scope,
    _classify_capture,
)

SCOPE = Scope("tenant", "project")
FENCE = CaptureFence(SCOPE, "source", "object", "d" * 64, 3, 5, 11, 7)
HEAD = Head(FENCE, 10, "a" * 64, "b" * 64, "c" * 64, "available")
POLICY = Policy("qualified_monotonic_integer", FENCE.capability_digest, "deletion-profile")
OPAQUE = replace(POLICY, version_mode="fenced_opaque")


def observation(**changes):
    return replace(
        Observation(
            FENCE,
            10,
            HEAD.content_digest,
            HEAD.acl_digest,
            HEAD.placement_digest,
            "available",
            True,
            False,
            False,
            None,
            "none",
            None,
            None,
        ),
        **changes,
    )


def classify(obs=None, *, head=HEAD, policy=POLICY, current_fence=FENCE):
    return _classify_capture(
        head,
        observation() if obs is None else obs,
        policy,
        current_fence=current_fence,
    )


def refetched(*, head=HEAD, **changes):
    return observation(
        authoritative_refetch=True,
        proof_id="fresh-observation-evidence",
        expected_head_sha256=head.sha256,
        refetch_head_sha256=head.sha256,
        **changes,
    )


def assert_result(
    result, code, content, acl, availability="available", refetch=False, purge="none"
):
    assert astuple(result) == (code, content, acl, availability, refetch, purge, False)


@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_initial_complete_current_capture_needs_no_old_head_cas(policy):
    assert_result(classify(head=None, policy=policy), "publish", "replace", "refresh")


def test_initial_capture_does_not_claim_historical_version_order():
    assert_result(classify(observation(version=0), head=None), "publish", "replace", "refresh")


@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_unchanged_current_head(policy):
    assert_result(classify(policy=policy), "unchanged", "retain", "retain")


def test_higher_qualified_version_changes_content_and_advances_head():
    assert_result(
        classify(observation(version=11, content_digest="e" * 64)), "publish", "replace", "retain"
    )


def test_higher_qualified_version_with_identical_bytes_still_advances_version_floor():
    assert_result(classify(observation(version=11)), "publish", "retain", "retain")


@pytest.mark.parametrize("field", ["acl_digest", "placement_digest"])
@pytest.mark.parametrize("version,code", [(10, "refresh_acl"), (11, "publish")])
def test_equal_content_does_not_bypass_rights_or_placement_refresh(field, version, code):
    assert_result(
        classify(observation(version=version, **{field: "e" * 64})), code, "retain", "refresh"
    )


def test_content_and_rights_advance_together():
    assert_result(
        classify(observation(version=11, content_digest="e" * 64, acl_digest="f" * 64)),
        "publish",
        "replace",
        "refresh",
    )


@pytest.mark.parametrize("availability", ["unobserved", "inaccessible", "trashed_or_archived"])
def test_current_positive_capture_refreshes_availability_independently(availability):
    head = replace(HEAD, availability=availability)
    assert_result(classify(head=head), "refresh_acl", "retain", "refresh")


@pytest.mark.parametrize("with_refetch", [False, True])
def test_regression_cannot_overwrite_qualified_newer_version(with_refetch):
    obs = refetched(version=9) if with_refetch else observation(version=9)
    assert_result(classify(obs), "version_regressed", "retain", "deny", refetch=True)


@pytest.mark.parametrize("with_refetch", [False, True])
def test_equal_version_different_bytes_quarantines_even_with_refetch(with_refetch):
    changes = {"content_digest": "e" * 64, "acl_digest": "f" * 64}
    obs = refetched(**changes) if with_refetch else observation(**changes)
    assert_result(classify(obs), "version_conflict", "quarantine", "deny", refetch=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", Scope("other-tenant", "project")),
        ("scope", Scope("tenant", "other-project")),
        ("source_profile_id", "other-source"),
        ("object_id", "other-object"),
        ("capability_digest", "e" * 64),
        ("connection_epoch", 2),
        ("corpus_epoch", 4),
        ("acquisition_generation", 10),
        ("lease_generation", 6),
        ("lease_generation", None),
    ],
)
def test_observation_must_equal_every_current_fence_field(field, value):
    obs = observation(fence=replace(FENCE, **{field: value}), version=11, content_digest="e" * 64)
    assert_result(classify(obs), "stale_fence", "retain", "deny", refetch=True)


def test_policy_capability_is_part_of_current_admission():
    assert_result(
        classify(policy=replace(POLICY, capability_digest="e" * 64)),
        "stale_fence",
        "retain",
        "deny",
        refetch=True,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", Scope("other-tenant", "project")),
        ("scope", Scope("tenant", "other-project")),
        ("source_profile_id", "other-source"),
        ("object_id", "other-object"),
        ("connection_epoch", 4),
        ("corpus_epoch", 6),
        ("acquisition_generation", 12),
        ("lease_generation", 8),
    ],
)
def test_foreign_or_future_head_cannot_be_replaced_by_current_observation(field, value):
    head = replace(HEAD, fence=replace(FENCE, **{field: value}))
    assert_result(
        classify(refetched(head=head, version=11), head=head),
        "stale_fence",
        "retain",
        "deny",
        refetch=True,
    )


@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_historical_head_acquisition_and_lease_are_normal(policy):
    head = replace(HEAD, fence=replace(FENCE, acquisition_generation=1, lease_generation=1))
    assert_result(classify(head=head, policy=policy), "unchanged", "retain", "retain")


@pytest.mark.parametrize(
    "field,value",
    [
        ("connection_epoch", 2),
        ("corpus_epoch", 4),
        ("capability_digest", "e" * 64),
    ],
)
@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_previous_epoch_cannot_justify_unchanged_or_version_comparison(field, value, policy):
    head = replace(HEAD, fence=replace(FENCE, **{field: value}))
    assert_result(
        classify(head=head, policy=policy), "refetch_required", "retain", "deny", refetch=True
    )
    # A current authenticated refetch starts a new baseline; lower old-domain
    # version numbers do not make a cross-domain ordering claim.
    assert_result(
        classify(refetched(head=head, version=1), head=head, policy=policy),
        "publish",
        "replace",
        "refresh",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("content_digest", "e" * 64),
        ("acl_digest", "e" * 64),
        ("placement_digest", "e" * 64),
        ("availability", "unobserved"),
    ],
)
def test_opaque_facet_changes_need_refetch_bound_to_exact_current_head(field, value):
    head = replace(HEAD, **{field: value})
    # Merely knowing the expected head is not evidence of a fresh provider read.
    obs = observation(expected_head_sha256=head.sha256)
    assert_result(
        classify(obs, head=head, policy=OPAQUE),
        "refetch_required",
        "retain",
        "deny",
        head.availability,
        True,
    )
    expected = (
        ("publish", "replace", "retain")
        if field == "content_digest"
        else (
            "refresh_acl",
            "retain",
            "refresh",
        )
    )
    assert_result(classify(refetched(head=head), head=head, policy=OPAQUE), *expected)


@pytest.mark.parametrize(
    "changes",
    [
        {"authoritative_refetch": False},
        {"proof_id": None},
        {"refetch_head_sha256": None},
        {"refetch_head_sha256": "f" * 64},
    ],
)
def test_opaque_refetch_flag_alone_or_incomplete_binding_is_not_a_refetch(changes):
    obs = replace(refetched(content_digest="e" * 64), **changes)
    assert_result(classify(obs, policy=OPAQUE), "refetch_required", "retain", "deny", refetch=True)


@pytest.mark.parametrize("version", [None, 0, 9, 11, 10**40])
def test_opaque_mode_never_orders_version_numbers(version):
    assert_result(
        classify(observation(version=version), policy=OPAQUE), "unchanged", "retain", "retain"
    )
    assert_result(
        classify(refetched(version=version, content_digest="e" * 64), policy=OPAQUE),
        "publish",
        "replace",
        "retain",
    )


@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_stale_expected_head_cannot_be_repaired_with_another_matching_refetch(policy):
    obs = replace(refetched(version=11, content_digest="e" * 64), expected_head_sha256="f" * 64)
    assert_result(classify(obs, policy=policy), "refetch_required", "retain", "deny", refetch=True)


def test_refetch_binding_is_sufficient_without_a_separate_expected_head_pin():
    obs = replace(refetched(content_digest="e" * 64), expected_head_sha256=None)
    assert_result(classify(obs, policy=OPAQUE), "publish", "replace", "retain")


def test_refetch_of_identical_bytes_at_an_older_head_generation_is_still_stale():
    old = replace(HEAD, fence=replace(FENCE, acquisition_generation=10))
    obs = replace(refetched(head=old, content_digest="e" * 64), expected_head_sha256=None)
    assert_result(classify(obs, policy=OPAQUE), "refetch_required", "retain", "deny", refetch=True)


@pytest.mark.parametrize("pin", ["expected_head_sha256", "refetch_head_sha256"])
@pytest.mark.parametrize("policy", [POLICY, OPAQUE])
def test_supplied_old_head_pin_mismatch_denies_even_otherwise_unchanged(pin, policy):
    assert_result(
        classify(observation(**{pin: "f" * 64}), policy=policy),
        "refetch_required",
        "retain",
        "deny",
        refetch=True,
    )
    assert_result(
        classify(observation(**{pin: HEAD.sha256}), head=None, policy=policy),
        "refetch_required",
        "retain",
        "deny",
        "unobserved",
        True,
    )


def test_opaque_requires_current_lease_even_on_initial_capture():
    fence = replace(FENCE, lease_generation=None)
    obs = observation(fence=fence)
    for head in (None, replace(HEAD, fence=fence)):
        result = classify(obs, head=head, policy=OPAQUE, current_fence=fence)
        assert_result(
            result,
            "refetch_required",
            "retain",
            "deny",
            "unobserved" if head is None else "available",
            True,
        )


def test_monotonic_mode_does_not_require_opaque_lease():
    fence = replace(FENCE, lease_generation=None)
    assert_result(
        classify(observation(fence=fence), current_fence=fence, head=replace(HEAD, fence=fence)),
        "unchanged",
        "retain",
        "retain",
    )


@pytest.mark.parametrize(
    "field,code,content",
    [
        ("acl_digest", "rights_uncertain", "quarantine"),
        ("placement_digest", "rights_uncertain", "quarantine"),
        ("content_digest", "refetch_required", "retain"),
        ("version", "refetch_required", "retain"),
    ],
)
@pytest.mark.parametrize("head", [None, HEAD])
def test_available_observation_must_have_complete_required_pins(field, code, content, head):
    assert_result(
        classify(observation(**{field: None}), head=head),
        code,
        content,
        "deny",
        "unobserved" if head is None else "available",
        True,
    )


@pytest.mark.parametrize("field", ["content_digest", "acl_digest", "placement_digest", "version"])
def test_incomplete_head_needs_current_refetch_before_a_new_baseline(field):
    head = replace(HEAD, **{field: None})
    assert_result(classify(head=head), "refetch_required", "retain", "deny", refetch=True)
    assert_result(classify(refetched(head=head), head=head), "publish", "replace", "refresh")


@pytest.mark.parametrize("complete", [False, True])
@pytest.mark.parametrize("availability,omitted", [("available", True), ("unobserved", False)])
def test_inventory_omission_never_proves_deletion(complete, availability, omitted):
    obs = observation(
        inventory_complete=complete,
        omitted=omitted,
        availability=availability,
        content_digest=None,
        acl_digest=None,
        placement_digest=None,
        version=None,
    )
    assert_result(classify(obs), "unobserved", "retain", "deny", "unobserved", True)


def test_positive_object_capture_is_independent_of_inventory_completion():
    assert_result(
        classify(observation(inventory_complete=False), head=None), "publish", "replace", "refresh"
    )


@pytest.mark.parametrize("availability", ["inaccessible", "out_of_scope", "trashed_or_archived"])
def test_absence_states_stay_distinct_and_deny_without_purge(availability):
    obs = observation(
        availability=availability,
        content_digest=None,
        acl_digest=None,
        placement_digest=None,
        version=None,
    )
    assert_result(classify(obs), "rights_uncertain", "quarantine", "deny", availability, True)


@pytest.mark.parametrize(
    "availability,basis,code",
    [
        ("confirmed_deleted", "provider_confirmed", "confirmed_deletion"),
        ("out_of_scope", "local_corpus_policy", "local_removal"),
    ],
)
@pytest.mark.parametrize("complete,omitted", [(True, False), (False, True)])
def test_only_matching_owner_proof_supplies_the_distinct_purge_basis(
    availability,
    basis,
    code,
    complete,
    omitted,
):
    obs = observation(
        availability=availability,
        deletion_basis=basis,
        proof_id="proof-instance",
        content_digest=None,
        acl_digest=None,
        placement_digest=None,
        version=None,
        inventory_complete=complete,
        omitted=omitted,
    )
    assert obs.proof_id != POLICY.deletion_proof_profile
    assert_result(classify(obs), code, "quarantine", "deny", availability, False, basis)


@pytest.mark.parametrize(
    "availability,basis,proof",
    [
        ("confirmed_deleted", "provider_confirmed", None),
        ("confirmed_deleted", "local_corpus_policy", "proof-instance"),
        ("confirmed_deleted", "none", "proof-instance"),
        ("out_of_scope", "local_corpus_policy", None),
        ("out_of_scope", "provider_confirmed", "proof-instance"),
        ("out_of_scope", "none", "proof-instance"),
        ("inaccessible", "provider_confirmed", "proof-instance"),
        ("trashed_or_archived", "provider_confirmed", "proof-instance"),
        ("available", "provider_confirmed", "proof-instance"),
        ("available", "local_corpus_policy", "proof-instance"),
    ],
)
def test_incomplete_or_wrong_proof_context_never_purges(availability, basis, proof):
    obs = observation(availability=availability, deletion_basis=basis, proof_id=proof)
    reported = "unobserved" if availability == "confirmed_deleted" else availability
    assert_result(classify(obs), "rights_uncertain", "quarantine", "deny", reported, True)


@pytest.mark.parametrize(
    "availability,basis",
    [
        ("confirmed_deleted", "provider_confirmed"),
        ("out_of_scope", "local_corpus_policy"),
    ],
)
def test_proof_does_not_bypass_current_fences_or_expected_head(availability, basis):
    obs = observation(availability=availability, deletion_basis=basis, proof_id="proof-instance")
    assert_result(
        classify(replace(obs, fence=replace(FENCE, connection_epoch=2))),
        "stale_fence",
        "retain",
        "deny",
        refetch=True,
    )
    assert_result(
        classify(replace(obs, expected_head_sha256="f" * 64)),
        "refetch_required",
        "retain",
        "deny",
        refetch=True,
    )


def test_inventory_completion_cannot_turn_a_proof_identifier_into_deletion():
    obs = observation(
        availability="unobserved",
        omitted=True,
        inventory_complete=True,
        proof_id="proof-instance",
        deletion_basis="provider_confirmed",
    )
    assert_result(classify(obs), "unobserved", "retain", "deny", "unobserved", True)


def head_envelope(head):
    """Independent explicit projection, deliberately no production hash helper."""
    fence = head.fence
    return {
        "version": 1,
        "kind": "knowledge-capture-head-v1",
        "value": {
            "fence": {
                "scope": {
                    "tenant_id": fence.scope.tenant_id,
                    "application_project_id": fence.scope.application_project_id,
                },
                "source_profile_id": fence.source_profile_id,
                "object_id": fence.object_id,
                "capability_digest": fence.capability_digest,
                "connection_epoch": str(fence.connection_epoch),
                "corpus_epoch": str(fence.corpus_epoch),
                "acquisition_generation": str(fence.acquisition_generation),
                "lease_generation": None
                if fence.lease_generation is None
                else str(fence.lease_generation),
            },
            "version": None if head.version is None else str(head.version),
            "content_digest": head.content_digest,
            "acl_digest": head.acl_digest,
            "placement_digest": head.placement_digest,
            "availability": head.availability,
        },
    }


@pytest.mark.parametrize(
    "head",
    [
        HEAD,
        replace(
            HEAD,
            version=None,
            content_digest=None,
            acl_digest=None,
            placement_digest=None,
            availability="unobserved",
            fence=replace(FENCE, lease_generation=None),
        ),
        replace(
            HEAD,
            version=2**80 + 3,
            fence=replace(
                FENCE, connection_epoch=2**80 + 1, corpus_epoch=0, acquisition_generation=2**80 + 2
            ),
        ),
    ],
)
def test_head_hash_covers_exact_canonical_private_envelope(head):
    expected = hashlib.sha256(canonical_json(head_envelope(head))).hexdigest()
    assert head.sha256 == expected


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 11),
        ("content_digest", "e" * 64),
        ("acl_digest", "e" * 64),
        ("placement_digest", "e" * 64),
        ("availability", "inaccessible"),
    ],
)
def test_each_head_facet_changes_cas_identity(field, value):
    assert replace(HEAD, **{field: value}).sha256 != HEAD.sha256


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", Scope("other-tenant", "project")),
        ("scope", Scope("tenant", "other-project")),
        ("source_profile_id", "other-source"),
        ("object_id", "other-object"),
        ("capability_digest", "e" * 64),
        ("connection_epoch", 4),
        ("corpus_epoch", 6),
        ("acquisition_generation", 12),
        ("lease_generation", 8),
        ("lease_generation", None),
    ],
)
def test_every_fence_field_changes_cas_identity(field, value):
    assert replace(HEAD, fence=replace(FENCE, **{field: value})).sha256 != HEAD.sha256


def test_unbounded_integers_hash_without_changing_process_conversion_limits():
    huge = 10**5000
    head = replace(
        HEAD,
        version=huge,
        fence=replace(
            FENCE,
            connection_epoch=huge,
            corpus_epoch=huge,
            acquisition_generation=huge,
            lease_generation=huge,
        ),
    )
    envelope = head_envelope(HEAD)
    envelope["value"]["version"] = "1" + "0" * 5000
    for name in ("connection_epoch", "corpus_epoch", "acquisition_generation", "lease_generation"):
        envelope["value"]["fence"][name] = "1" + "0" * 5000
    assert head.sha256 == hashlib.sha256(canonical_json(envelope)).hexdigest()


def test_identifiers_preserve_unicode_codepoints_and_do_not_normalize():
    assert Scope("🙂" * 512, "project").tenant_id == "🙂" * 512
    composed = replace(HEAD, fence=replace(FENCE, object_id="é"))
    decomposed = replace(HEAD, fence=replace(FENCE, object_id="e\u0301"))
    assert composed.sha256 != decomposed.sha256
    # Accepted schema bounds are codepoints, not an invented printable-ASCII grammar.
    assert Scope("\x00", "project").tenant_id == "\x00"


class IntLike(int):
    pass


class StrLike(str):
    pass


@pytest.mark.parametrize(
    "base,field,value",
    [
        (SCOPE, "tenant_id", ""),
        (SCOPE, "application_project_id", "x" * 513),
        (SCOPE, "tenant_id", "\ud800"),
        (SCOPE, "tenant_id", b"tenant"),
        (SCOPE, "tenant_id", StrLike("tenant")),
        (SCOPE, "tenant_id", None),
        (FENCE, "scope", {"tenant_id": "tenant", "application_project_id": "project"}),
        (FENCE, "source_profile_id", ""),
        (FENCE, "object_id", []),
        (FENCE, "capability_digest", "D" * 64),
        (FENCE, "capability_digest", "d" * 63),
        (FENCE, "capability_digest", None),
        (FENCE, "connection_epoch", True),
        (FENCE, "corpus_epoch", -1),
        (FENCE, "acquisition_generation", IntLike(1)),
        (FENCE, "acquisition_generation", 1.0),
        (FENCE, "lease_generation", False),
        (FENCE, "lease_generation", "7"),
        (HEAD, "fence", None),
        (HEAD, "version", "10"),
        (HEAD, "version", False),
        (HEAD, "version", -1),
        (HEAD, "content_digest", "not-a-digest"),
        (HEAD, "acl_digest", b"b" * 64),
        (HEAD, "placement_digest", StrLike("c" * 64)),
        (HEAD, "availability", "out-of-scope"),
        (HEAD, "availability", "deleted"),
        (POLICY, "version_mode", "monotonic"),
        (POLICY, "version_mode", []),
        (POLICY, "deletion_proof_profile", ""),
        (POLICY, "deletion_proof_profile", None),
        (POLICY, "capability_digest", "g" * 64),
        (observation(), "inventory_complete", 1),
        (observation(), "omitted", None),
        (observation(), "authoritative_refetch", "true"),
        (observation(), "proof_id", 401),
        (observation(), "proof_id", True),
        (observation(), "proof_id", ""),
        (observation(), "deletion_basis", "provider_deleted"),
        (observation(), "expected_head_sha256", "F" * 64),
        (observation(), "refetch_head_sha256", ""),
        (observation(), "availability", 401),
        (observation(), "availability", 403),
        (observation(), "availability", 404),
        (observation(), "availability", "404"),
    ],
)
def test_malformed_fields_fail_with_one_fixed_diagnostic(base, field, value):
    with pytest.raises(ValueError, match="^knowledge_capture_order$") as caught:
        replace(base, **{field: value})
    assert caught.value.__cause__ is None


def corrupted(value, **changes):
    """Simulate a malformed supplied snapshot after constructor validation."""
    result = object.__new__(type(value))
    for field in fields(value):
        object.__setattr__(result, field.name, changes.get(field.name, getattr(value, field.name)))
    return result


@pytest.mark.parametrize("target", ["observation", "head", "policy", "current_fence"])
def test_all_supplied_fields_revalidate_before_an_ordinary_stale_denial(target):
    obs = observation(fence=replace(FENCE, connection_epoch=2))
    values = {"head": HEAD, "observation": obs, "policy": POLICY, "current_fence": FENCE}
    field = {
        "observation": "refetch_head_sha256",
        "head": "placement_digest",
        "policy": "deletion_proof_profile",
        "current_fence": "lease_generation",
    }[target]
    values[target] = corrupted(values[target], **{field: ["private-invalid-value"]})
    with pytest.raises(ValueError, match="^knowledge_capture_order$") as caught:
        _classify_capture(
            values["head"],
            values["observation"],
            values["policy"],
            current_fence=values["current_fence"],
        )
    assert "private-invalid-value" not in str(caught.value)


@pytest.mark.parametrize("base", [SCOPE, FENCE, HEAD, observation(), POLICY])
def test_snapshot_subclasses_are_not_accepted(base):
    derived = type("Derived", (type(base),), {})
    with pytest.raises(ValueError, match="^knowledge_capture_order$"):
        derived(**{field.name: getattr(base, field.name) for field in fields(base)})


@pytest.mark.parametrize("target", ["head", "observation", "policy", "current_fence"])
def test_mapping_snapshots_are_not_implicitly_adapted(target):
    values = {"head": HEAD, "observation": observation(), "policy": POLICY, "current_fence": FENCE}
    values[target] = {
        field.name: getattr(values[target], field.name) for field in fields(values[target])
    }
    with pytest.raises(ValueError, match="^knowledge_capture_order$"):
        _classify_capture(
            values["head"],
            values["observation"],
            values["policy"],
            current_fence=values["current_fence"],
        )


def test_all_snapshots_and_results_are_frozen_slotted_and_do_not_render_inputs():
    values = (SCOPE, FENCE, HEAD, observation(), POLICY, classify())
    for value in values:
        assert not hasattr(value, "__dict__")
        first = fields(value)[0].name
        with pytest.raises(FrozenInstanceError):
            setattr(value, first, getattr(value, first))
        rendered = repr(value)
        assert "deletion-profile" not in rendered
        assert "tenant" not in rendered
        assert HEAD.content_digest not in rendered
    with pytest.raises((AttributeError, TypeError)):
        HEAD.sha256 = "e" * 64


def test_caller_cannot_construct_a_runtime_qualified_result():
    with pytest.raises(TypeError):
        CaptureResult(
            "publish", "replace", "refresh", "available", False, "none", qualified_for_runtime=True
        )


def test_classification_does_not_mutate_or_retain_caller_snapshots():
    obs = refetched(content_digest="e" * 64)
    before = astuple(HEAD), astuple(obs), astuple(OPAQUE), astuple(FENCE)
    result = classify(obs, policy=OPAQUE)
    assert before == (astuple(HEAD), astuple(obs), astuple(OPAQUE), astuple(FENCE))
    assert all(type(getattr(result, field.name)) in (str, bool) for field in fields(result))


def test_classifier_and_head_hash_do_not_use_external_effects_or_implicit_time(monkeypatch):
    obs = refetched(content_digest="e" * 64)
    head_hash = HEAD.sha256

    def forbidden(*args, **kwargs):
        raise AssertionError("private kernel attempted an external effect")

    with monkeypatch.context() as context:
        context.setattr("builtins.open", forbidden)
        context.setattr(Path, "open", forbidden)
        context.setattr(socket, "socket", forbidden)
        context.setattr(subprocess, "Popen", forbidden)
        context.setattr(time, "time", forbidden)
        context.setattr(time, "monotonic", forbidden)
        assert HEAD.sha256 == head_hash
        assert_result(classify(obs, policy=OPAQUE), "publish", "replace", "retain")


@pytest.mark.parametrize("field", ["content_digest", "acl_digest", "placement_digest"])
def test_authenticated_refetch_cannot_lower_known_version_when_another_facet_is_missing(field):
    head = replace(HEAD, **{field: None})
    assert_result(
        classify(refetched(head=head, version=9), head=head),
        "version_regressed",
        "retain",
        "deny",
        refetch=True,
    )


@pytest.mark.parametrize("field", ["acl_digest", "placement_digest"])
def test_refetch_of_conflicting_content_does_not_reset_known_equal_version(field):
    head = replace(HEAD, **{field: None})
    assert_result(
        classify(refetched(head=head, content_digest="e" * 64), head=head),
        "version_conflict",
        "quarantine",
        "deny",
        refetch=True,
    )


@pytest.mark.parametrize("with_refetch", [True, False])
def test_delayed_provider_deletion_cannot_purge_a_newer_qualified_version(with_refetch):
    obs = (refetched if with_refetch else observation)(
        availability="confirmed_deleted",
        deletion_basis="provider_confirmed",
        version=9,
        content_digest=None,
        acl_digest=None,
        placement_digest=None,
    )
    assert_result(
        classify(replace(obs, proof_id="deletion-proof")),
        "version_regressed",
        "retain",
        "deny",
        refetch=True,
    )


def test_equal_version_different_observed_content_cannot_support_deletion():
    obs = observation(
        availability="confirmed_deleted",
        deletion_basis="provider_confirmed",
        proof_id="deletion-proof",
        content_digest="f" * 64,
    )
    assert_result(classify(obs), "version_conflict", "quarantine", "deny", refetch=True)


@pytest.mark.parametrize(
    "mode", ["opaque", "other_connection", "newer", "versionless", "local_removal"]
)
def test_only_a_comparable_provider_version_establishes_a_floor_for_deletion(mode):
    local = mode == "local_removal"
    availability = "out_of_scope" if local else "confirmed_deleted"
    basis = "local_corpus_policy" if local else "provider_confirmed"
    head = (
        replace(HEAD, fence=replace(FENCE, connection_epoch=2))
        if mode == "other_connection"
        else HEAD
    )
    obs = observation(
        availability=availability,
        deletion_basis=basis,
        version={"newer": 11, "versionless": None}.get(mode, 9),
        proof_id="deletion-proof",
        content_digest=None,
        acl_digest=None,
        placement_digest=None,
    )
    assert_result(
        classify(obs, policy=OPAQUE if mode == "opaque" else POLICY, head=head),
        "local_removal" if local else "confirmed_deletion",
        "quarantine",
        "deny",
        availability,
        False,
        basis,
    )
