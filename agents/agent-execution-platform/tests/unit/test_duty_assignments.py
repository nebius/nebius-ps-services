"""Strict wire types precede canonical-number normalization and replay."""

from copy import deepcopy

import pytest

from ai_support.agents.duty_assignments import command, identifier, receipt
from ai_support.agents.duty_policy import DutyPolicyError


def valid():
    def ref(name):
        return {"agent_definition_id": name, "revision": 1, "candidate_digest": "1" * 64}

    return {
        "expected_assignment_revision": 0,
        "root_revision": 1,
        "root_candidate_digest": "1" * 64,
        "expected_policy_publication_id": "policy",
        "expected_policy_head_revision": 1,
        "expected_policy_sha256": "2" * 64,
        "reviewer": ref("reviewer"),
        "verifier": ref("verifier"),
    }


@pytest.mark.parametrize(
    "path",
    [
        ("expected_assignment_revision",),
        ("root_revision",),
        ("expected_policy_head_revision",),
        ("reviewer", "revision"),
        ("verifier", "revision"),
    ],
)
@pytest.mark.parametrize("value", [True, False, 1.0, -1, 2**53, "1", None])
def test_exact_revision_types(path, value):
    body = valid()
    target = body if len(path) == 1 else body[path[0]]
    target[path[-1]] = value
    with pytest.raises(DutyPolicyError):
        command("root", body)


@pytest.mark.parametrize("value", ["", "a" * 513, "bad\x00id", "\ud800", 7, True])
def test_bounded_plain_identity(value):
    with pytest.raises(DutyPolicyError):
        identifier(value)


@pytest.mark.parametrize(
    "kind", ["extra", "missing", "author", "duplicate", "root_alias", "upper_digest"]
)
def test_closed_command(kind):
    value = valid()
    if kind == "extra":
        value["policy"] = {}
    if kind == "missing":
        del value["root_revision"]
    if kind == "author":
        value["reviewer"]["author_principal_id"] = "forged"
    if kind == "duplicate":
        value["verifier"] = deepcopy(value["reviewer"])
    if kind == "root_alias":
        value["reviewer"]["agent_definition_id"] = "root"
    if kind == "upper_digest":
        value["root_candidate_digest"] = "A" * 64
    with pytest.raises(DutyPolicyError):
        command("root", value)


def test_detached_command_and_safe_integer_limits():
    value = valid()
    result = command("root", value)
    result["reviewer"]["revision"] = 2
    assert value["reviewer"]["revision"] == 1
    value["expected_assignment_revision"] = 2**53 - 1
    value["root_revision"] = 2**53 - 1
    assert command("root", value) == value


def test_receipt_requires_separation_but_allows_same_two_duty_authors():
    value = valid()
    result = {
        "assignment_id": "assignment",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "assignment_revision": 1,
        "root": {
            "agent_definition_id": "root",
            "revision": 1,
            "candidate_digest": "1" * 64,
            "author_principal_id": "root-author",
        },
        "reviewer": {**value["reviewer"], "author_principal_id": "duty-author"},
        "verifier": {**value["verifier"], "author_principal_id": "duty-author"},
        "policy_publication_id": "policy",
        "policy_head_revision": 1,
        "policy_sha256": "2" * 64,
        "publisher_principal_id": "publisher",
        "recorded_at": "2026-12-12T00:00:00Z",
        "state": "assigned_intent",
    }
    assert type(receipt(result)) is bytes
    result["publisher_principal_id"] = "root-author"
    with pytest.raises(DutyPolicyError):
        receipt(result)
