"""Resuming an ordinary route plan costs the same however much of it is verified.

The Single-VM agent drives ``execute`` inside a bounded tick. When a resumed
plan re-observed every already verified request, the work before the next new
request grew with progress until it no longer fit the tick, and the plan never
finished. Verified requests are re-proved once, by the resume admission, and
each new effect costs one admission, which also admits the next request.
"""

import pytest
from tests.sdk_boundary import cloud_client
from tests.unit import test_ordinary_route_plan as route_tests

from nebius_vpngw.deploy.ordinary_route_execute import execute

world = route_tests.world

LEARNED = tuple(f"192.168.{index}.0/24" for index in range(1, 7))
APPROVAL = "a" * 64


def _interrupt_after_verified(world, monkeypatch, verified: int) -> dict:
    """Run the plan until ``verified`` requests are durably verified, then stop."""
    state, journal, _policy, plan, observe = world
    approved = plan(LEARNED)
    assert len(approved["requests"]) == len(LEARNED)
    save = journal.save
    fired = False

    def interrupted_save():
        nonlocal fired
        save()
        if len(journal.state["transaction"]["verified"]) == verified and not fired:
            fired = True
            raise RuntimeError("injected tick boundary")

    monkeypatch.setattr(journal, "save", interrupted_save)
    with pytest.raises(RuntimeError, match="injected tick boundary"):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    monkeypatch.setattr(journal, "save", save)
    assert len(state.effects) == verified
    return approved


def _counting(world):
    """Wrap ``observe`` and record how many effects existed at each observation."""
    state, _journal, _policy, _plan, observe = world
    marks: list[int] = []

    def counted():
        marks.append(len(state.effects))
        return observe()

    return counted, marks


@pytest.mark.parametrize("verified", [1, 2, 4])
def test_resume_reaches_the_next_request_in_constant_observations(world, monkeypatch, verified):
    state, journal, _policy, _plan, _observe = world
    approved = _interrupt_after_verified(world, monkeypatch, verified)
    observe, marks = _counting(world)

    execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    # One resume admission, which also admits the next request; then one
    # admission after each new effect, which also admits the one after it.
    # The count neither grows with the number of already verified requests
    # nor spends more than one discovery pass per new effect.
    assert marks == list(range(verified, len(LEARNED) + 1))
    assert len(state.effects) == len(LEARNED)
    assert set(journal.inventory()) == set(state.routes)
    assert journal.state["transaction"]["phase"] == "complete"


@pytest.mark.parametrize("tamper", ["deleted", "changed"])
def test_resume_still_reproves_every_verified_effect_before_a_new_one(world, monkeypatch, tamper):
    state, journal, _policy, _plan, observe = world
    approved = _interrupt_after_verified(world, monkeypatch, 2)
    victim = next(iter(state.routes))
    if tamper == "deleted":
        del state.routes[victim]
    else:
        state.routes[victim].spec.destination.cidr = "192.168.200.0/24"

    with pytest.raises(RuntimeError, match="readback|changed"):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    assert len(state.effects) == 2
    assert journal.state["transaction"]["phase"] == "pending"
