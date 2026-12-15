"""Closed package semantics and command wire boundaries, without policy approval."""

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from ai_support.agents.duty_policy import (
    POLICY,
    DutyPolicyError,
    command,
    load_duty_policy,
    parse_policy,
)
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]


def test_package_definition_is_exact_detached_and_unqualified():
    result = load_duty_policy()
    assert result.canonical == canonical_json(POLICY)
    assert result.canonical_sha256 == hashlib.sha256(result.canonical).hexdigest()
    assert result.raw_sha256 == hashlib.sha256(result.raw).hexdigest()
    assert result.policy_id == "mandatory-duty-assignment-v1"
    assert result.revision == 1 and result.qualified_for_runtime is False
    with pytest.raises(FrozenInstanceError):
        result.revision = 2
    assert (ROOT / "docs/contracts/mandatory-duty-policy.json").read_bytes() == result.raw


@pytest.mark.parametrize("field", list(POLICY))
def test_every_definition_field_is_required(field):
    value = copy.deepcopy(POLICY)
    del value[field]
    with pytest.raises(DutyPolicyError):
        parse_policy(canonical_json(value))


@pytest.mark.parametrize("value", [None, True, False, 0, 1.0, 2, "1"])
@pytest.mark.parametrize("field", ["revision", "schema_version"])
def test_definition_requires_exact_integer_constants(field, value):
    policy = copy.deepcopy(POLICY)
    policy[field] = value
    with pytest.raises(DutyPolicyError):
        parse_policy(json.dumps(policy).encode())


@pytest.mark.parametrize(
    "change",
    [
        "extra",
        "reorder",
        "duplicate",
        "purpose",
        "override",
        "model_diversity",
        "unicode",
        "duplicate_key",
        "oversize",
    ],
)
def test_semantic_and_raw_policy_mutations_refuse(change):
    value = copy.deepcopy(POLICY)
    if change == "extra":
        value["approval"] = True
    elif change == "reorder":
        value["duties"].reverse()
    elif change == "duplicate":
        value["duties"][1] = value["duties"][0]
    elif change == "purpose":
        value["duties"][0]["purpose"] = "judging"
    elif change == "override":
        value["run_duty_overrides"] = True
    elif change == "model_diversity":
        value["model_diversity_required"] = True
    raw = json.dumps(value).encode()
    if change == "unicode":
        raw = b"\xff"
    elif change == "duplicate_key":
        raw = raw[:-1] + b',"revision":1}'
    elif change == "oversize":
        raw += b" " * 16384
    with pytest.raises(DutyPolicyError):
        parse_policy(raw)


@pytest.mark.parametrize("revision", [True, False, 0.0, 1.0, -1, 2, 2**53, "0"])
def test_command_never_normalizes_revision(revision):
    with pytest.raises(DutyPolicyError):
        command(
            {
                "action": "publish",
                "expected_head_revision": revision,
                "expected_policy_sha256": "a" * 64,
            }
        )


def test_command_is_closed_and_has_exact_action_revision_correspondence():
    for action, revision in (("publish", 0), ("withdraw", 1)):
        value = {
            "action": action,
            "expected_head_revision": revision,
            "expected_policy_sha256": "a" * 64,
        }
        assert command(value) == value
        for changed in (
            {**value, "extra": True},
            {**value, "action": "reactivate"},
            {**value, "expected_policy_sha256": "A" * 64},
            {**value, "expected_head_revision": 1 - revision},
        ):
            with pytest.raises(DutyPolicyError):
                command(changed)


def test_package_loader_refuses_symlink_leaf(tmp_path, monkeypatch):
    from ai_support.agents import duty_policy

    target = tmp_path / "target.json"
    target.write_bytes(canonical_json(POLICY))
    (tmp_path / "mandatory-duty-policy.json").symlink_to(target)
    monkeypatch.setattr(duty_policy, "DATA", tmp_path)
    with pytest.raises(DutyPolicyError):
        load_duty_policy()


@pytest.mark.parametrize("kind", ["missing", "directory", "fifo", "oversize", "empty"])
def test_package_loader_refuses_unbounded_or_nonregular_leaf(tmp_path, monkeypatch, kind):
    import os

    from ai_support.agents import duty_policy

    target = tmp_path / "mandatory-duty-policy.json"
    if kind == "directory":
        target.mkdir()
    elif kind == "fifo":
        os.mkfifo(target)
    elif kind in {"oversize", "empty"}:
        target.write_bytes(b" " * (16385 if kind == "oversize" else 0))
    monkeypatch.setattr(duty_policy, "DATA", tmp_path)
    with pytest.raises(DutyPolicyError):
        load_duty_policy()
