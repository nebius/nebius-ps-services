"""Assemble authorized Responses groups and compare protected prefix identities.

The trusted compiler supplies ordered, release-bound instructions and native
groups with their independent approvals. Grouping never grants source access.
An unchanged prefix is not evidence of an upstream cache hit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from ai_support.contracts import canonical_json, strict_json
from ai_support.task_context.inputs import LIMITS

_DIGEST = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, repr=False)
class ResponseGroup:
    items: bytes
    approved_sha256: str
    dependency_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ResponseSequence:
    instructions: tuple[ResponseGroup, ...]
    references: tuple[ResponseGroup, ...]
    history: tuple[ResponseGroup, ...]
    turn: tuple[ResponseGroup, ...]


@dataclass(frozen=True, slots=True, repr=False)
class PrefixIdentity:
    settings_sha256: str
    groups: tuple[str, ...]


def prefix_preserved(previous: PrefixIdentity, current: PrefixIdentity) -> bool:
    """Only compare approved inputs. Never use this to skip reauthorization."""
    for value in (previous, current):
        if (
            type(value) is not PrefixIdentity
            or type(value.groups) is not tuple
            or not value.groups
            or type(value.settings_sha256) is not str
            or not _DIGEST.fullmatch(value.settings_sha256)
            or any(type(pin) is not str or not _DIGEST.fullmatch(pin) for pin in value.groups)
        ):
            return False
    return (
        previous.settings_sha256 == current.settings_sha256
        and current.groups[: len(previous.groups)] == previous.groups
    )


def _coherent(items: list[Any], channel: str, seen: set[str]) -> None:
    pending: set[str] = set()
    for item in items:
        if type(item) is not dict:
            raise ValueError
        kind = item.get("type", "message")
        role = item.get("role")
        if kind == "message":
            allowed = {
                "instructions": ("developer", "system"),
                "references": ("user",),
                "conversation": ("user", "assistant"),
            }
            if role not in allowed[channel] or (role == "user" and pending):
                raise ValueError
            continue
        if channel != "conversation" or "role" in item:
            raise ValueError
        if kind == "reasoning":
            # Opaque native items remain part of their approved group.
            continue
        key = item.get("call_id")
        if type(key) is not str or not key:
            raise ValueError
        if kind == "function_call" and key not in seen:
            seen.add(key)
            pending.add(key)
        elif kind == "function_call_output" and key in pending:
            pending.remove(key)
        else:
            raise ValueError
    if pending:
        raise ValueError


def compile_response_input(
    *,
    sequence: ResponseSequence,
    dependencies: dict[str, str],
    settings_sha256: str,
    maximum_bytes: int,
    maximum_dependencies: int,
) -> tuple[bytes, PrefixIdentity]:
    """Preserve complete ordered groups or refuse the input without trimming."""
    try:
        if (
            type(sequence) is not ResponseSequence
            or type(dependencies) is not dict
            or type(settings_sha256) is not str
            or not _DIGEST.fullmatch(settings_sha256)
            or type(maximum_bytes) is not int
            or not 0 < maximum_bytes <= 2097152
            or type(maximum_dependencies) is not int
            or not 0 < maximum_dependencies <= LIMITS["closure_dependencies"]
            or len(dependencies) > maximum_dependencies
        ):
            raise ValueError
        chunks: list[bytes] = []
        pins: list[str] = []
        seen: set[str] = set()
        used = 2
        for channel, groups in (
            ("instructions", sequence.instructions),
            ("references", sequence.references),
            ("conversation", sequence.history),
            ("conversation", sequence.turn),
        ):
            if type(groups) is not tuple:
                raise ValueError
            for group in groups:
                if (
                    type(group) is not ResponseGroup
                    or type(group.items) is not bytes
                    or type(group.approved_sha256) is not str
                    or type(group.dependency_ids) is not tuple
                    or len(group.dependency_ids) > len(dependencies)
                ):
                    raise ValueError
                used += len(group.items) - 2 + int(bool(chunks))
                if used > maximum_bytes or sha256(group.items).hexdigest() != group.approved_sha256:
                    raise ValueError
                items = strict_json(group.items, max_bytes=maximum_bytes)
                if type(items) is not list or not items or canonical_json(items) != group.items:
                    raise ValueError
                _coherent(items, channel, seen)
                refs = group.dependency_ids
                # A small wire body may repeat a large set of off-wire references.
                maximum_dependencies -= len(refs)
                if maximum_dependencies < 0:
                    raise ValueError
                if (channel == "references" and not refs) or (channel == "instructions" and refs):
                    raise ValueError
                if len(set(refs)) != len(refs) or any(
                    type(k) is not str
                    or type(dependencies[k]) is not str
                    or not _DIGEST.fullmatch(dependencies[k])
                    for k in refs
                ):
                    raise ValueError
                versions = [[key, dependencies[key]] for key in refs]
                pins.append(
                    sha256(canonical_json([channel, group.approved_sha256, versions])).hexdigest()
                )
                chunks.append(group.items[1:-1])
        if not chunks:
            raise ValueError
        return b"[" + b",".join(chunks) + b"]", PrefixIdentity(settings_sha256, tuple(pins))
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ValueError("Responses input rejected") from None
