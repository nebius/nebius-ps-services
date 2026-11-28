"""Independent W-01-C16/PC-01 pure profile/option compatibility oracles.

Every authority/qualification observation below is synthetic. A successful pure
predicate result cannot authenticate a provider, verify a qualification record,
activate an option or certify any paid dispatch. Those integrations stay with
W-02/W-04 and the actual qualification owners. Expected native projections are
literal corpus facts, never output from product or design predicate functions.
"""

from __future__ import annotations

import builtins
import io
import json
import os
import socket
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
CORPUS = json.loads((PROJECT / "tests/fixtures/prompt_cache_contracts.json").read_text())
CASES = CORPUS["profile_cases"]


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _mutable_ids(value):
    if isinstance(value, dict):
        return {id(value)} | set().union(*(_mutable_ids(v) for v in value.values()))
    if isinstance(value, list):
        return {id(value)} | set().union(*(_mutable_ids(v) for v in value))
    return set()


def _forbidden(*_args, **_kwargs):
    raise AssertionError("Pure profile-option validation attempted an external effect")


def _invoke(monkeypatch, state):
    from ai_support import prompt_cache_contracts as owner

    before = _json(state)
    with monkeypatch.context() as fence:
        fence.setattr(builtins, "open", _forbidden)
        fence.setattr(io, "open", _forbidden)
        fence.setattr(os, "open", _forbidden)
        fence.setattr(socket, "socket", _forbidden)
        fence.setattr(subprocess, "Popen", _forbidden)
        try:
            return owner.validate_cache_profile_option(
                state["profile"], state["wire"], state["option_id"], state["observation"]
            )
        finally:
            assert _json(state) == before, "profile/wire/observation mutated"


def test_profile_inventory_is_explicit_and_separate_from_shape_acceptance():
    assert len(CASES) == 86
    assert len({case["id"] for case in CASES}) == 86
    assert sum(case["accepted"] for case in CASES) == 8
    assert all(type(case["accepted"]) is bool for case in CASES)
    assert all(case["id"].startswith("profile.") for case in CASES)
    assert all(case["expected_option"] is None for case in CASES if not case["accepted"])
    valid_ids = {case["id"] for case in CASES if case["accepted"]}
    assert valid_ids == {
        "profile.valid.openai_30m",
        "profile.valid.openai_12h",
        "profile.valid.openai_bypass",
        "profile.valid.provider_default",
        "profile.valid.messages_5m",
        "profile.valid.messages_1h",
        "profile.valid.messages_bypass",
        "profile.valid.dedicated_provider_default",
    }


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_profile_option_exact_binding_oracle(case, monkeypatch):
    state = deepcopy(case["input"])
    if not case["accepted"]:
        with pytest.raises(ValueError):
            _invoke(monkeypatch, state)
        return
    result = _invoke(monkeypatch, state)
    assert type(result) is dict
    assert _json(result) == _json(case["expected_option"])
    assert not (_mutable_ids(result) & _mutable_ids(state)), "returned an authoritative input alias"
    result["label"] = "independent mutation after validation"
    assert _json(state) == _json(case["input"])


@pytest.mark.parametrize(
    "target", ["profile", "wire", "observation"], ids=["profile", "wire", "observation"]
)
@pytest.mark.parametrize(
    "bad_value",
    [None, [], "not-an-object", True, 1],
    ids=["null", "list", "string", "boolean", "integer"],
)
def test_profile_boundary_rejects_non_record_inputs(target, bad_value, monkeypatch):
    state = deepcopy(CASES[0]["input"])
    state[target] = bad_value
    with pytest.raises(ValueError):
        _invoke(monkeypatch, state)


def test_profile_does_not_mutate_retained_positive_observations_after_denial(monkeypatch):
    positive = deepcopy(CASES[0]["input"])
    before = _json(positive)
    denied = deepcopy(positive)
    denied["observation"]["current_authorized"] = False
    with pytest.raises(ValueError):
        _invoke(monkeypatch, denied)
    assert _json(positive) == before
    result = _invoke(monkeypatch, positive)
    assert _json(result) == _json(CASES[0]["expected_option"])
    assert _json(positive) == before
