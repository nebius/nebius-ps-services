"""Bounded command encoding. PostgreSQL owns authoritative graph validation."""

import re

from ai_support.contracts import canonical_json

MAX_BYTES = 16 * 1024 * 1024


def _identity(value):
    if type(value) is not str or not 1 <= len(value) <= 512 or "\x00" in value:
        raise ValueError("Invalid graph identity")


def request_bytes(request):
    if type(request) is not dict or set(request) != {
        "operation_id",
        "run_id",
        "expected_revision",
        "original_policy_digest",
        "current_policy_digest",
        "tasks",
    }:
        raise ValueError("Invalid graph command")
    for key in ("operation_id", "run_id"):
        _identity(request[key])
    for key in ("original_policy_digest", "current_policy_digest"):
        if type(request[key]) is not str or re.fullmatch("[a-f0-9]{64}", request[key]) is None:
            raise ValueError("Invalid graph policy digest")
    if (
        type(request["expected_revision"]) is not int
        or not 0 <= request["expected_revision"] <= 100
    ):
        raise ValueError("Invalid graph revision")
    tasks = request["tasks"]
    if type(tasks) is not list or not 1 <= len(tasks) <= 10000:
        raise ValueError("Invalid graph task count")
    seen = set()
    normalized = []
    edges = 0
    for task in tasks:
        if type(task) is not dict or set(task) != {
            "task_id",
            "group_id",
            "assignment_digest",
            "dependencies",
        }:
            raise ValueError("Invalid graph task")
        for key in ("task_id", "group_id"):
            _identity(task[key])
        if task["task_id"] in seen:
            raise ValueError("Duplicate graph task")
        seen.add(task["task_id"])
        if (
            type(task["assignment_digest"]) is not str
            or re.fullmatch("[a-f0-9]{64}", task["assignment_digest"]) is None
        ):
            raise ValueError("Invalid assignment digest")
        dependencies = task["dependencies"]
        if type(dependencies) is not list or len(dependencies) > 1000:
            raise ValueError("Invalid dependency count")
        for dependency in dependencies:
            _identity(dependency)
        if len(set(dependencies)) != len(dependencies):
            raise ValueError("Duplicate dependency")
        edges += len(dependencies)
        if edges > 40000:
            raise ValueError("Graph edges exceed limit")
        normalized.append({**task, "dependencies": sorted(dependencies)})
    raw = canonical_json({**request, "tasks": sorted(normalized, key=lambda task: task["task_id"])})
    if len(raw) > MAX_BYTES:
        raise ValueError("Graph command exceeds limit")
    return raw
