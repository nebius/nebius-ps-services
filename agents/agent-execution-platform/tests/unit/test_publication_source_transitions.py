"""Whole-history publication reserves, replay and preclaim refusal controls."""

from copy import deepcopy

import pytest
from tests.unit.test_publication_source_records import admission, identity, planned
from tests.unit.test_source_tail_transitions import history, refusal, source_step

from ai_support.domain_budgets.c10_tail_transitions import validate_history
from ai_support.domain_budgets.source_tail_records import initial_reserve
from ai_support.domain_budgets.source_tail_transitions import (
    _matches,
    plan_source_transition,
    require_claim_plan,
)


def test_atomic_component_history_preserves_reserves_and_original_replay():
    h = history()
    first = admission()
    before = h.head
    admitted = source_step(h, first)
    second = source_step(h, planned(first, size=131072))
    assert h.head["source_rows"] == before["source_rows"] + 3
    assert h.head["source_operation_count"] == 1
    assert h.head["reserves"]["source_plan_rows"] == 0
    assert (
        h.head["reserves"]["source_plan_bytes"]
        == initial_reserve(first["identity"], first["after"])["plan_bytes"] - 131072
    )
    from ai_support.domain_budgets.c10_tail_records import C10Tail

    request = C10Tail(second.appended_tails[0]).record["body"]["request"]
    replay = plan_source_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_source_tail=admitted.appended_tails[0],
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=second.appended_tails[0],
    )
    assert replay.replay and not replay.appended_tails and replay.head == h.plan.head
    changed = deepcopy(request)
    changed["identity"]["publication_binding"]["desired_generation"] += 1
    with pytest.raises(ValueError):
        plan_source_transition(
            authority=h.authority,
            head=h.plan.head,
            tail_anchor=h.tails[-1],
            request=changed,
            previous_source_tail=admitted.appended_tails[0],
            operations=h.operations,
            tails=h.tails,
            retained_transition_tail=second.appended_tails[0],
        )


def test_publication_claim_membership_uses_original_operation_and_bound_plan():
    h = history()
    first = admission()
    source_step(h, first)
    grant = dict(
        identity=dict(
            deployment_id=first["identity"]["deployment_id"],
            environment_id=first["identity"]["environment_id"],
            operation_id=first["identity"]["operation_id"],
            profile="model-publication-component-v1",
            plan_sha256=first["identity"]["publication_binding"]["plan_sha256"],
        ),
        qualification_binding=None,
    )
    assert _matches(first["identity"], grant)
    with pytest.raises(ValueError):
        require_claim_plan(grant, h.tails)
    source_step(h, planned(first))
    require_claim_plan(grant, h.tails)
    altered = deepcopy(grant)
    altered["identity"]["plan_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        require_claim_plan(altered, h.tails)
    source_step(h, refusal(planned(first)))
    with pytest.raises(ValueError):
        require_claim_plan(grant, h.tails)
    h.validate()


def test_global_operation_collision_and_capacity_do_not_create_second_identity():
    h = history()
    first = admission()
    source_step(h, first)
    duplicate = admission(identity())
    duplicate["identity"]["environment_id"] = "other"
    with pytest.raises(ValueError):
        source_step(h, duplicate)
    too_large = initial_reserve(first["identity"], first["after"])["plan_bytes"] + 1
    with pytest.raises(ValueError):
        source_step(h, planned(first, size=too_large))
    validate_history(
        authority=h.authority, head=h.plan.head, operations=h.operations, tails=h.tails
    )


@pytest.mark.parametrize("state", ("claimed", "unknown"))
def test_refusal_cannot_erase_matching_publication_dispatch_uncertainty(state):
    from tests.unit.test_c10_tail_records import binding, snapshot
    from tests.unit.test_c10_tail_records import identity as grant_identity

    first = admission()
    grant = grant_identity()
    grant.update(
        profile="model-publication-component-v1",
        operation_id=first["identity"]["operation_id"],
        plan_sha256=first["identity"]["publication_binding"]["plan_sha256"],
    )
    h = history([binding(grant, snapshot(grant, state))])
    source_step(h, first)
    source_step(h, planned(first))
    old = h.plan.head, tuple(h.tails)
    with pytest.raises(ValueError):
        source_step(h, refusal(planned(first)))
    assert (h.plan.head, tuple(h.tails)) == old
    h.validate()


def test_publication_completion_remains_closed_instead_of_manufacturing_a_model_qualification():
    from tests.unit.test_c10_tail_records import binding, snapshot
    from tests.unit.test_c10_tail_records import identity as grant_identity

    grant = grant_identity()
    grant["profile"] = "model-publication-component-v1"
    with pytest.raises(ValueError):
        binding(grant, snapshot(grant, "completed"))
