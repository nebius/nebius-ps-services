"""Closed authored assignment wire; no caller assertion establishes independence."""

import re

from ai_support.agents.duty_policy import require
from ai_support.contracts import canonical_json

LIMIT = 16384
MAX_REVISION = 2**53 - 1


def identifier(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    require(not any(0xD800 <= ord(char) <= 0xDFFF for char in value))
    return value


def revision(value, *, minimum=1):
    require(type(value) is int and minimum <= value <= MAX_REVISION)
    return value


def digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def reference(value, *, author=False):
    keys = {"agent_definition_id", "revision", "candidate_digest"}
    if author:
        keys.add("author_principal_id")
    require(type(value) is dict and set(value) == keys)
    result = {
        "agent_definition_id": identifier(value["agent_definition_id"]),
        "revision": revision(value["revision"]),
        "candidate_digest": digest(value["candidate_digest"]),
    }
    if author:
        result["author_principal_id"] = identifier(value["author_principal_id"])
    return result


def command(root_id, value):
    identifier(root_id)
    require(
        type(value) is dict
        and set(value)
        == {
            "expected_assignment_revision",
            "root_revision",
            "root_candidate_digest",
            "expected_policy_publication_id",
            "expected_policy_head_revision",
            "expected_policy_sha256",
            "reviewer",
            "verifier",
        }
    )
    result = {
        "expected_assignment_revision": revision(value["expected_assignment_revision"], minimum=0),
        "root_revision": revision(value["root_revision"]),
        "root_candidate_digest": digest(value["root_candidate_digest"]),
        "expected_policy_publication_id": identifier(value["expected_policy_publication_id"]),
        "expected_policy_head_revision": revision(value["expected_policy_head_revision"]),
        "expected_policy_sha256": digest(value["expected_policy_sha256"]),
        "reviewer": reference(value["reviewer"]),
        "verifier": reference(value["verifier"]),
    }
    require(
        len(
            {
                root_id,
                result["reviewer"]["agent_definition_id"],
                result["verifier"]["agent_definition_id"],
            }
        )
        == 3
    )
    require(len(canonical_json(result)) <= LIMIT)
    return result


def receipt(value):
    require(
        type(value) is dict
        and set(value)
        == {
            "assignment_id",
            "tenant_id",
            "application_project_id",
            "assignment_revision",
            "root",
            "reviewer",
            "verifier",
            "policy_publication_id",
            "policy_head_revision",
            "policy_sha256",
            "publisher_principal_id",
            "recorded_at",
            "state",
        }
    )
    for key in (
        "assignment_id",
        "tenant_id",
        "application_project_id",
        "policy_publication_id",
        "publisher_principal_id",
        "recorded_at",
    ):
        identifier(value[key])
    revision(value["assignment_revision"])
    require(revision(value["policy_head_revision"]) == 1)
    digest(value["policy_sha256"])
    refs = [reference(value[key], author=True) for key in ("root", "reviewer", "verifier")]
    require(len({ref["agent_definition_id"] for ref in refs}) == 3)
    require(
        all(
            refs[0]["author_principal_id"] != author
            for author in (
                value["publisher_principal_id"],
                refs[1]["author_principal_id"],
                refs[2]["author_principal_id"],
            )
        )
    )
    require(type(value["state"]) is str and value["state"] == "assigned_intent")
    raw = canonical_json(value)
    require(len(raw) <= LIMIT)
    return raw
