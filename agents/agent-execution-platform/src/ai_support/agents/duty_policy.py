"""Closed packaged duty obligations; correspondence is never publication authority."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass

from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.specialist_contracts import SpecialistContracts

LIMIT = 16 * 1024
POLICY = {
    "schema_version": 1,
    "policy_id": "mandatory-duty-assignment-v1",
    "revision": 1,
    "duties": [
        {"slot": "reviewer", "role": "reviewer", "purpose": "review"},
        {"slot": "verifier", "role": "verifier", "purpose": "verification"},
    ],
    "definition_scope": "same_project",
    "definition_identity_rule": "three_distinct_definitions",
    "author_separation": "publisher_and_duty_authors_differ_from_root_author",
    "run_duty_overrides": False,
    "parent_cancellation": False,
    "execution_separation": [
        "distinct_tasks",
        "distinct_coordinators",
        "distinct_process_authority",
    ],
    "writable_workspace_sharing": False,
    "judge_substitution": False,
    "model_diversity_required": False,
    "assignment_semantics": "authored_intent_only",
}
_EXPECTED = json.dumps(POLICY, sort_keys=True, separators=(",", ":"))


class DutyPolicyError(ValueError):
    """Fixed nonsecret malformed-package or closed-command refusal."""


def require(condition):
    if not condition:
        raise DutyPolicyError("Mandatory duty policy rejected")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class DutyPolicyDefinition:
    raw: bytes
    canonical: bytes
    raw_sha256: str
    canonical_sha256: str
    policy_id: str = "mandatory-duty-assignment-v1"
    revision: int = 1
    qualified_for_runtime: bool = False


def parse_policy(raw: bytes) -> DutyPolicyDefinition:
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    try:
        value = strict_json(raw, max_bytes=LIMIT, max_nodes=128)
        # JSON spelling distinguishes exact integers from integral floats and
        # booleans before RFC8785 can normalize a number's representation.
        require(json.dumps(value, sort_keys=True, separators=(",", ":")) == _EXPECTED)
        canonical = canonical_json(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise DutyPolicyError("Mandatory duty policy rejected") from None
    return DutyPolicyDefinition(raw, canonical, sha(raw), sha(canonical))


def _bounded_file(path, limit):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limit)
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
        require(
            len(raw) == before.st_size
            and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        )
        return raw
    except OSError:
        raise DutyPolicyError("Mandatory duty policy unavailable") from None


def load_duty_policy() -> DutyPolicyDefinition:
    """Read only the installed package's one policy; no caller policy path."""
    return parse_policy(_bounded_file(DATA / "mandatory-duty-policy.json", LIMIT))


def catalog_identity() -> tuple[str, str]:
    """Use the existing catalog validator; hashes establish correspondence only."""
    raw = _bounded_file(DATA / "agent-templates.json", 1024 * 1024)
    try:
        value = strict_json(raw)
        SpecialistContracts()
        return sha(raw), sha(canonical_json(value))
    except (ValueError, TypeError, KeyError, RecursionError):
        raise DutyPolicyError("Mandatory duty catalog unavailable") from None


def command(value):
    require(
        type(value) is dict
        and set(value) == {"action", "expected_head_revision", "expected_policy_sha256"}
    )
    action, revision, digest = (
        value[key] for key in ("action", "expected_head_revision", "expected_policy_sha256")
    )
    require(type(action) is str and action in {"publish", "withdraw"})
    require(type(revision) is int and revision == (0 if action == "publish" else 1))
    require(type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest) is not None)
    return dict(value)
