"""Bounded deterministic admission for one native lead's accepted task references.

The caller owns custody, locks, current native identity and lifecycle fencing.
Roster and acceptance records are lead attestations, not independently observed
native execution or product evidence. This module performs no effects.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
import uuid
import zlib
from collections import Counter
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter

MAX_BYTES = 4 * 1024 * 1024
MAX_LOGICAL_BYTES = 32 * 1024 * 1024
MAX_TASKS = 1024
MAX_RECEIPTS = 8192
CLEANUP_BYTES = 32768
CLEANUP_RECEIPTS = 64
# One maximal claim has 64 bounded dependency IDs/digests, a bounded native
# target, and fixed-size attempt/receipt metadata. Reserve conservatively;
# atomic post-publication-candidate validation remains the final size check.
CLAIM_BYTES = 16384
MAX_ATTEMPTS = 64
MAX_REPLANS = 128
MAX_WORKERS = 256
MAX_REVISION = 2**63 - 1
READY_TARGET = 10
PLANNING_LIMIT = 4
IMPLEMENTATION_LIMIT = 16
WORKER_LIMIT = PLANNING_LIMIT + IMPLEMENTATION_LIMIT
LEAD_COUNT = 1
TOTAL_LIMIT = WORKER_LIMIT + LEAD_COUNT
_POOL_LIMITS = {"planning": PLANNING_LIMIT, "implementation": IMPLEMENTATION_LIMIT}
FRESH_SECONDS = 60
DETAIL_LIMIT = 32
_TOKEN = re.compile(r"[0-9a-f]{32}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_BASE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,79}\Z")
_ACTION_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,159}\Z")
_WORKER = re.compile(r"[A-Za-z0-9_/][A-Za-z0-9_./:-]{0,159}\Z")
_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./:#@+\-]{0,255}\Z")
_KEY = re.compile(r"[a-z][a-z0-9-]{0,31}:[A-Za-z0-9_.+\-/]{1,192}\Z")
_SERIAL_KEY = re.compile(r"dispatch:serial\Z", re.IGNORECASE | re.ASCII)
_SESSION = re.compile(r"[A-Za-z0-9._-]{1,80}\Z")
_HELD = {"reserved", "running", "unknown"}
_STATES = {"queued", "proposed", "accepted", "retired", "failed", "cancelled", *_HELD}
_SPEC_FIELDS = {"id", "kind", "contract_ref", "contract_sha256", "base_id", "inputs_sha256",
                "depends_on", "read_keys", "write_keys", "lane", "priority", "hold", "attempt_limit"}
_OPERATIONS = {
    "prepare-delivery": {"inventory_sha256", "planners"},
    "freeze-delivery": {"drafts_sha256"},
    "refresh-delivery": {"previous_sha256", "drafts_sha256", "evidence_ref", "evidence_sha256"},
    "put": {"objective_sha256", "plan_sha256", "prior_queue", "tasks"},
    "reconcile": {"observation_id", "observed_at", "complete", "base_id", "resources_ready", "workers"},
    "observe-native-capacity": {"roster_observation_id", "observed_at", "complete", "limit_total",
                                "lead_id", "open_ids", "evidence_ref", "evidence_sha256"},
    "claim": {"task_id", "worker_id"},
    "bind": {"task_id", "token", "worker_id"},
    "settle": {"task_id", "token", "outcome", "evidence_ref", "evidence_sha256", "quiescence_ref", "unlaunched"},
    "accept": {"task_id", "base_id", "evidence_ref", "evidence_sha256"},
    "retire": {"task_id", "evidence_ref", "evidence_sha256"},
    "archive": {"source_sha256", "evidence_ref", "evidence_sha256"},
    "retry": {"task_id", "reason_ref"},
    "replan": {"task_id", "reason_ref", "spec"},
    "seal": {"handoff_ref"},
    "adopt": {"source_session", "source_revision", "source_sha256", "ownership_ref"},
    "assign-planner": {"task_id", "area_id", "unit_ids", "evidence_ref", "evidence_sha256"},
    "submit-plan": {"task_id", "token", "contracts", "blockers"},
    "decide-plan": {"proposal_id", "decision", "evidence_ref", "evidence_sha256"},
    "open-cycle": {"trigger", "heartbeat_token", "backlog_ref", "backlog_sha256", "eligible_areas", "unit_catalog"},
    "close-cycle": {"cycle_id", "report_ref", "report_sha256", "actions", "resolved", "units"},
}
_ORCHESTRATION = {"assign-planner", "submit-plan", "decide-plan", "open-cycle", "close-cycle"}
_UNIT_STATES = {"complete", "partial", "blocked", "not-started", "unassessed"}
_CAUSES = {"planning_underway", "dependency", "capacity", "resources", "storage", "backlog_exhausted", "scope_review",
           "criterion_work",
           "acceptance_overdue", "unknown", "orchestration_failure", "correction_required"}
_AREA_BLOCKER_CAUSES = {"dependency", "acceptance_overdue", "correction_required", "unknown", "orchestration_failure"}


class QueueError(ValueError):
    """A fixed diagnostic; caller-controlled contents never enter messages."""


def _require(condition, code):
    if not condition:
        raise QueueError(code)


def _fields(value, names):
    _require(isinstance(value, dict) and set(value) == names, "invalid fields")


def _matches(value, pattern):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def _choice(value, choices):
    return isinstance(value, str) and value in choices


def _integer(value, minimum=0, maximum=MAX_REVISION):
    return type(value) is int and minimum <= value <= maximum


def _number(value):
    # JSON integers are unbounded; math.isfinite can overflow while converting
    # one to float. Bound first so malformed queue data remains a fixed error.
    return type(value) in {int, float} and 0 <= value <= MAX_REVISION and math.isfinite(value)


def _reference(value):
    return (_matches(value, _REF) and "://" not in value
            and all(part not in {"", ".", ".."} for part in value.split("/")))


def _key(value):
    if isinstance(value, str) and value.partition(":")[0].casefold() == "dispatch":
        return _matches(value, _SERIAL_KEY)
    return (_matches(value, _KEY)
            and all(part not in {"", ".", ".."} for part in value.split(":", 1)[1].split("/")))


def _unique(values, maximum, check):
    _require(isinstance(values, list) and len(values) <= maximum
             and all(check(value) for value in values) and len(values) == len(set(values)), "invalid list")


def encoded(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise QueueError("invalid data") from exc


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


ARCHIVE_RECEIPTS = 512
ARCHIVE_TASKS = 64
_ARCHIVE_NAMESPACES = {"requests": "receipt", "tasks": "task", "attempts": "attempt"}
_ARCHIVE_KINDS = {"index", "receipt", "task", "attempt", "predecessor", "checkpoint", "chunk",
                  "chunked-receipt", "chunked-task", "chunked-attempt"}


def receipts(state):
    """The sole semantic receipt view; physical suffixes remain append-only."""
    return state.get("carry", []) + state["receipts"]


def archive_reference(value, kinds=None):
    _fields(value, {"segment_id", "kind", "sha256", "bytes"})
    _require(_matches(value["segment_id"], _TOKEN) and _choice(value["kind"], kinds or _ARCHIVE_KINDS)
             and _matches(value["sha256"], _DIGEST) and _integer(value["bytes"], 1, MAX_BYTES),
             "invalid archive reference")
    return value


def _archive_key(namespace, key):
    _require(namespace in _ARCHIVE_NAMESPACES and _matches(key, _ID if namespace == "tasks" else _TOKEN),
             "invalid archive key")
    return key.encode("ascii").hex() + "$"


def _common_prefix(keys):
    first, last = min(keys), max(keys)
    index = 0
    while index < min(len(first), len(last)) and first[index] == last[index]:
        index += 1
    return first[:index]


def archive_node(node, family, namespace):
    _require(isinstance(node, dict) and _choice(node.get("type"), {"leaf", "branch"}), "invalid archive node")
    field = "entries" if node["type"] == "leaf" else "children"
    _fields(node, {"type", "family", "namespace", "prefix", field})
    prefix = node["prefix"]
    _require(node["family"] == family and _matches(family, _DIGEST) and node["namespace"] == namespace
             and namespace in _ARCHIVE_NAMESPACES and isinstance(prefix, str)
             and len(prefix) <= (161 if namespace == "tasks" else 65)
             and re.fullmatch(r"[0-9a-f]*\$?", prefix) is not None, "invalid archive node")
    if field == "entries":
        entries = node[field]
        _require(isinstance(entries, list) and 1 <= len(entries) <= 32 and len(encoded(node)) <= 16384,
                 "invalid archive leaf")
        keys = []
        for entry in entries:
            _fields(entry, {"key", "value"})
            keys.append(_archive_key(namespace, entry["key"]))
            kind = _ARCHIVE_NAMESPACES[namespace]
            archive_reference(entry["value"], {kind, "chunked-" + kind})
        _require(keys == sorted(set(keys)) and prefix == _common_prefix(keys), "invalid archive leaf")
    else:
        children = node[field]
        _require(isinstance(children, dict) and 2 <= len(children) <= 17 and "$" not in prefix
                 and all(symbol in "0123456789abcdef$" and len(symbol) == 1 for symbol in children)
                 and len(encoded(node)) <= 4096, "invalid archive branch")
        for reference in children.values():
            archive_reference(reference, {"index"})
        _require(len({digest(ref) for ref in children.values()}) == len(children), "duplicate archive child")
    return node


def archive_lookup(root, family, namespace, key, read):
    """Authenticated absence or an exact record reference; missing nodes raise."""
    encoded_key = _archive_key(namespace, key)
    if root is None:
        return None
    required_prefix = ""
    for _ in range(162 if namespace == "tasks" else 66):
        archive_reference(root, {"index"})
        node = archive_node(read(root), family, namespace)
        _require(node["prefix"].startswith(required_prefix), "archive prefix does not advance")
        if not encoded_key.startswith(node["prefix"]):
            return None
        if node["type"] == "leaf":
            return next((entry["value"] for entry in node["entries"] if entry["key"] == key), None)
        _require(len(node["prefix"]) < len(encoded_key), "invalid archive prefix")
        symbol = encoded_key[len(node["prefix"])]
        root = node["children"].get(symbol)
        if root is None:
            return None
        required_prefix = node["prefix"] + symbol
    raise QueueError("archive traversal exhausted")


class ArchiveDraft:
    """Pure immutable object construction. The Store owns all actual I/O."""

    def __init__(self, family, segment_id, read):
        _require(_matches(family, _DIGEST) and _matches(segment_id, _TOKEN), "invalid archive draft")
        self.family, self.segment_id, self.reader = family, segment_id, read
        self.objects = {}

    def put_bytes(self, kind, data):
        _require(kind in _ARCHIVE_KINDS and isinstance(data, bytes) and 0 < len(data) <= MAX_LOGICAL_BYTES,
                 "invalid archive object")
        if len(data) > MAX_BYTES:
            _require(kind in {"receipt", "task", "attempt"}, "oversized archive object")
            parts = [self.put_bytes("chunk", data[index:index + MAX_BYTES])
                     for index in range(0, len(data), MAX_BYTES)]
            return self.put("chunked-" + kind, {"type": "chunks", "kind": kind,
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "parts": parts})
        reference = {"segment_id": self.segment_id, "kind": kind,
                     "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        self.objects[(kind, reference["sha256"])] = data
        return reference

    def put(self, kind, value):
        return self.put_bytes(kind, encoded(value))

    def read(self, reference):
        archive_reference(reference)
        if reference["segment_id"] == self.segment_id:
            raw = self.objects.get((reference["kind"], reference["sha256"]))
            _require(raw is not None and len(raw) == reference["bytes"], "archive object unavailable")
            return json.loads(raw)
        return self.reader(reference)

    def insert(self, root, namespace, entries):
        """Batch copy only affected radix paths; never enumerate old membership."""
        pairs = sorted((key, ref) for key, ref in entries)
        _require(len({key for key, _ in pairs}) == len(pairs), "duplicate archive insertion")
        for key, ref in pairs:
            _archive_key(namespace, key)
            kind = _ARCHIVE_NAMESPACES[namespace]
            archive_reference(ref, {kind, "chunked-" + kind})

        def save(node):
            archive_node(node, self.family, namespace)
            return self.put("index", node)

        def leaf(items):
            prefix = _common_prefix([_archive_key(namespace, key) for key, _ in items])
            if len(items) <= 32:
                return save({"type": "leaf", "family": self.family, "namespace": namespace,
                             "prefix": prefix, "entries": [{"key": key, "value": ref} for key, ref in items]})
            groups = {}
            for key, ref in items:
                groups.setdefault(_archive_key(namespace, key)[len(prefix)], []).append((key, ref))
            return save({"type": "branch", "family": self.family, "namespace": namespace,
                         "prefix": prefix, "children": {symbol: leaf(group) for symbol, group in groups.items()}})

        def merge(reference, items, required_prefix="", depth=0):
            if not items:
                return reference
            _require(depth < (162 if namespace == "tasks" else 66), "archive traversal exhausted")
            if reference is None:
                return leaf(items)
            archive_reference(reference, {"index"})
            node = archive_node(self.read(reference), self.family, namespace)
            _require(node["prefix"].startswith(required_prefix), "archive prefix does not advance")
            if node["type"] == "leaf":
                old = [(entry["key"], entry["value"]) for entry in node["entries"]]
                _require(not ({key for key, _ in old} & {key for key, _ in items}), "archive identity already exists")
                return leaf(sorted(old + items))
            prefix = _common_prefix([node["prefix"], *[_archive_key(namespace, key) for key, _ in items]])
            children = (dict(node["children"]) if prefix == node["prefix"] else
                        {node["prefix"][len(prefix)]: reference})
            groups = {}
            for key, ref in items:
                groups.setdefault(_archive_key(namespace, key)[len(prefix)], []).append((key, ref))
            for symbol, group in groups.items():
                children[symbol] = merge(children.get(symbol), group, prefix + symbol, depth + 1)
            return save({"type": "branch", "family": self.family, "namespace": namespace,
                         "prefix": prefix, "children": children})

        return merge(root, pairs)


def archive_family(state, request_id):
    if state["version"] == 2:
        return state["history"]["family"]
    value = {"origin_session": state["identity"]["session_id"], "first_request_id": request_id}
    return {**value, "id": digest({**value, "root": state["identity"]["root"],
                                   "objective_sha256": state["objective_sha256"]})}


def _history_header(state):
    history = state["history"]
    fields = {"family", "receipt_high_water", "roots", "checkpoint"}
    if "checkpoint_root" in history:
        fields.add("checkpoint_root")
        _require(isinstance(history["checkpoint_root"], str) and history["checkpoint_root"].startswith("/"),
                 "invalid archive checkpoint workspace")
    _fields(history, fields)
    family = history["family"]
    fields = {"id", "origin_session", "first_request_id"}
    if "origin_root" in family:
        fields.add("origin_root")
        _require(isinstance(family["origin_root"], str) and family["origin_root"].startswith("/"),
                 "invalid archive workspace")
    _fields(family, fields)
    _require(_matches(family["origin_session"], _SESSION) and family["origin_session"] not in {".", ".."}
             and _matches(family["first_request_id"], _TOKEN)
             and family["id"] == digest({"origin_session": family["origin_session"],
                 "first_request_id": family["first_request_id"], "root": family.get("origin_root", state["identity"]["root"]),
                 "objective_sha256": state["objective_sha256"]})
             and _integer(history["receipt_high_water"], 0, state["revision"] - 1), "invalid archive history")
    _fields(history["roots"], set(_ARCHIVE_NAMESPACES))
    for reference in history["roots"].values():
        if reference is not None:
            archive_reference(reference, {"index"})
    archive_reference(history["checkpoint"], {"checkpoint"})
    _require(isinstance(state["carry"], list) and isinstance(state["dependencies"], dict)
             and len(state["tasks"]) + len(state["dependencies"]) <= MAX_TASKS, "invalid archive projection")
    needed = {dep for task in state["tasks"].values() for dep in task["spec"]["depends_on"]
              if dep not in state["tasks"]}
    _require(needed == set(state["dependencies"]), "invalid dependency witnesses")
    for key, witness in state["dependencies"].items():
        _fields(witness, {"id", "state", "spec_sha256", "output_sha256", "task", "predecessor"})
        _require(key == witness["id"] and _matches(key, _ID) and _choice(witness["state"], {"accepted", "retired"})
                 and _matches(witness["spec_sha256"], _DIGEST)
                 and (_matches(witness["output_sha256"], _DIGEST)
                      or witness["state"] == "retired" and witness["output_sha256"] is None),
                 "invalid dependency witness")
        archive_reference(witness["task"], {"task", "chunked-task"})
        archive_reference(witness["predecessor"], {"predecessor"})


def _dependency(state, task_id):
    if task_id in state["tasks"]:
        return state["tasks"][task_id]
    witness = state.get("dependencies", {}).get(task_id)
    _require(witness is not None, "missing dependency")
    return {"state": witness["state"], "result": {"output_sha256": witness["output_sha256"]}}


def _historical(state, history, namespace, key):
    if state is None or state["version"] == 1:
        return None
    _require(history is not None, "archive history unavailable")
    found = history(namespace, key)
    if found is not None:
        _fields(found, {"reference", "value"})
        kind = _ARCHIVE_NAMESPACES[namespace]
        archive_reference(found["reference"], {kind, "chunked-" + kind})
        validate_archive_record(namespace, key, found["value"])
    return found


def validate_archive_record(namespace, key, value):
    _archive_key(namespace, key)
    if namespace == "requests":
        _fields(value, {"request_id", "digest", "expected_revision", "prior_revision", "result"})
        _require(value["request_id"] == key and _matches(value["digest"], _DIGEST)
                 and _integer(value["prior_revision"]) and _integer(value["expected_revision"], 0, value["prior_revision"]),
                 "invalid archived receipt")
        result = value["result"]
        _require(isinstance(result, dict) and _integer(result.get("revision"), 1)
                 and result["revision"] == value["prior_revision"] + 1, "invalid archived receipt")
        if result.get("status") == "orchestration_recorded":
            _orchestration_record(result, value)
        elif result.get("status") == "native_capacity_observed":
            _fields(result, {"status", "revision", "native_capacity"})
            _native_observation(result["native_capacity"])
        elif result.get("status") == "reconciled":
            _fields(result, {"status", "revision", "observation_id"})
            _require(_matches(result["observation_id"], _TOKEN), "invalid archived receipt")
        else:
            _require({"status", "revision"} <= set(result)
                     and set(result) <= {"status", "revision", "task_id", "token", "attempt_id",
                                         "dispatch_allowed", "target_worker_id"}
                     and _choice(result.get("status"), {"applied", "reserved", "running", "proposed", "failed", "cancelled",
                                                       "accepted", "retired", "queued", "sealed", "adopted", "archived"}),
                     "invalid archived receipt")
            if "task_id" in result:
                _require(_matches(result["task_id"], _ID), "invalid archived receipt")
            if "token" in result:
                _require(_matches(result["token"], _TOKEN) and result.get("attempt_id") == result["token"]
                         and type(result.get("dispatch_allowed")) is bool, "invalid archived receipt")
            if "target_worker_id" in result:
                _fields(result, {"status", "revision", "task_id", "token", "attempt_id", "dispatch_allowed", "target_worker_id"})
                _require(result["status"] == "reserved" and (result["target_worker_id"] is None
                         or _matches(result["target_worker_id"], _WORKER)), "invalid archived receipt")
            if result["status"] == "archived":
                _fields(result, {"status", "revision", "dispatch_allowed"})
                _require(result["dispatch_allowed"] is False, "invalid archived receipt")
    elif namespace == "tasks":
        _fields(value, {"task", "predecessor"})
        archive_reference(value["predecessor"], {"predecessor"})
        task = value["task"]
        _fields(task, {"spec", "state", "attempts", "replans", "result"})
        _spec(task["spec"])
        _require(task["spec"]["id"] == key and _choice(task["state"], {"accepted", "retired"})
                 and isinstance(task["attempts"], list) and len(task["attempts"]) <= MAX_ATTEMPTS
                 and isinstance(task["replans"], list) and len(task["replans"]) <= MAX_REPLANS, "invalid archived task")
        for ordinal, attempt in enumerate(task["attempts"], 1):
            _attempt(attempt, ordinal)
            _require(attempt["state"] not in _HELD, "invalid archived task")
        for replan in task["replans"]:
            _fields(replan, {"prior_spec_sha256", "reason_ref", "revision"})
            _require(_matches(replan["prior_spec_sha256"], _DIGEST) and _reference(replan["reason_ref"])
                     and _integer(replan["revision"], 1), "invalid archived task")
        fields = {"evidence_ref", "evidence_sha256", "output_sha256"}
        if task["state"] == "accepted":
            fields.add("base_id")
        _fields(task["result"], fields)
        if task["state"] == "accepted":
            _require(_matches(task["result"]["base_id"], _BASE) and bool(task["attempts"]), "invalid archived task")
        _require(len({attempt["id"] for attempt in task["attempts"]}) == len(task["attempts"]),
                 "invalid archived task")
        _require(_reference(task["result"]["evidence_ref"]) and _matches(task["result"]["evidence_sha256"], _DIGEST)
                 and ((not task["attempts"] and task["result"]["output_sha256"] is None)
                      or task["attempts"] and task["attempts"][-1]["state"] == "proposed"
                      and task["result"]["output_sha256"] == task["attempts"][-1]["result"]["evidence_sha256"]),
                 "invalid archived task")
    else:
        _fields(value, {"task_id", "task", "attempt"})
        _require(_matches(value["task_id"], _ID) and isinstance(value["attempt"], dict)
                 and value["attempt"].get("id") == key, "invalid archived attempt")
        archive_reference(value["task"], {"task", "chunked-task"})
        _require(_integer(value["attempt"].get("ordinal"), 1, MAX_ATTEMPTS), "invalid archived attempt")
        _attempt(value["attempt"], value["attempt"]["ordinal"])
    return value


def dependency_witness(task_id, found):
    validate_archive_record("tasks", task_id, found["value"])
    task = found["value"]["task"]
    return {"id": task_id, "state": task["state"], "spec_sha256": digest(task["spec"]),
            "output_sha256": task["result"]["output_sha256"], "task": found["reference"],
            "predecessor": found["value"]["predecessor"]}


def _resolve_dependencies(state, history):
    if state["version"] == 1:
        return
    needed = {dep for task in state["tasks"].values() for dep in task["spec"]["depends_on"]
              if dep not in state["tasks"]}
    witnesses = {}
    for task_id in needed:
        if task_id in state["dependencies"]:
            witnesses[task_id] = state["dependencies"][task_id]
        else:
            found = _historical(state, history, "tasks", task_id)
            _require(found is not None, "missing dependency")
            witnesses[task_id] = dependency_witness(task_id, found)
    state["dependencies"] = witnesses


def outstanding_actions(state):
    """Latest closed action map is complete; older resolved blockers stay gone."""
    closes = _records(state, "close-cycle")
    latest = closes[-1]["result"] if closes else None
    actions = {item["id"]: deepcopy(item) for item in latest["payload"]["actions"]} if latest else {}
    floor = latest["revision"] if latest else 0
    for item in _records(state, "submit-plan"):
        if item["result"]["revision"] > floor:
            actions.update((action["id"], deepcopy(action)) for action in item["result"]["payload"]["blockers"])
    return actions


def _archive_closure(state, last_ack_cycle):
    merged = receipts(state)
    high = state.get("history", {}).get("receipt_high_water", 0)
    # The contiguous suffix is still current authority. Its task references
    # must remain current until those receipts themselves enter the archive.
    keep = {item["request_id"] for item in merged
            if item["result"]["revision"] > high + ARCHIVE_RECEIPTS}
    records = _records(state)
    closes = _records(state, "close-cycle")
    opens = _records(state, "open-cycle")
    closed_ids = {item["result"]["payload"]["cycle_id"] for item in closes}
    unclosed = [item for item in opens if item["request_id"] not in closed_ids]
    keep.update(item["request_id"] for item in unclosed)
    if opens:
        keep.add(opens[-1]["request_id"])
    selected_closes = closes[-2:] + [item for item in closes if item["request_id"] == last_ack_cycle]
    for item in selected_closes:
        keep.update((item["request_id"], item["result"]["payload"]["cycle_id"]))
    current_open = [item["result"]["revision"] for item in unclosed
                    if item["result"]["epoch"] == state["epoch"]
                    and item["result"]["generation"] == state["generation"]]
    if current_open:
        keep.update(item["request_id"] for item in merged if item["result"]["revision"] >= min(current_open))
    native = [item for item in merged if item["result"]["status"] == "native_capacity_observed"]
    if native:
        keep.add(native[-1]["request_id"])
    keep.update(item["request_id"] for item in merged if item["result"]["status"] == "reconciled"
                and state["roster"] is not None
                and item["result"]["observation_id"] == state["roster"]["observation_id"])
    floor = closes[-1]["result"]["revision"] if closes else 0
    decided = {item["result"]["payload"]["proposal_id"] for item in _records(state, "decide-plan")}
    keep.update(item["request_id"] for item in _records(state, "submit-plan")
                if item["result"]["revision"] > floor or item["request_id"] not in decided)
    required_tasks = set(_pending_planner_submissions(state))
    for item in merged:
        if item["request_id"] not in keep:
            continue
        result = item["result"]
        if "task_id" in result:
            required_tasks.add(result["task_id"])
        if result.get("operation") in {"assign-planner", "submit-plan"}:
            required_tasks.add(result["payload"]["task_id"])
        if result.get("operation") == "decide-plan":
            proposal_id = result["payload"]["proposal_id"]
            for proposal in _records(state, "submit-plan"):
                if proposal["request_id"] == proposal_id:
                    keep.add(proposal_id)
                    required_tasks.add(proposal["result"]["payload"]["task_id"])
    candidates = []
    graph = {key: task["spec"]["depends_on"] for key, task in state["tasks"].items()}
    graph.update((key, []) for key in state.get("dependencies", {}))
    for task_id in TopologicalSorter(graph).static_order():
        if task_id not in state["tasks"] or len(candidates) >= ARCHIVE_TASKS:
            continue
        task = state["tasks"][task_id]
        if (task["state"] in {"accepted", "retired"} and task_id not in required_tasks
                and all(dep not in state["tasks"] or dep in candidates for dep in task["spec"]["depends_on"])):
            candidates.append(task_id)
    retained = set(state["tasks"]) - set(candidates)
    tokens = {attempt["id"] for key in retained for attempt in state["tasks"][key]["attempts"]}
    proposals = {item["request_id"] for item in _records(state, "submit-plan")
                 if item["result"]["payload"]["task_id"] in retained}
    for item in records:
        result, payload = item["result"], item["result"]["payload"]
        if (result["operation"] in {"assign-planner", "submit-plan"} and payload["task_id"] in retained
                or result["operation"] == "decide-plan" and payload["proposal_id"] in proposals):
            keep.add(item["request_id"])
    # Retained assignments need the definitions the planner actually received.
    basis = None
    closes_by_open = {item["result"]["payload"]["cycle_id"]: item["request_id"] for item in closes}
    for item in records:
        if item["result"]["operation"] == "open-cycle":
            basis = item
        elif (item["result"]["operation"] == "assign-planner" and item["request_id"] in keep
              and basis and "criterion_catalog" in basis["result"]["payload"]):
            keep.add(basis["request_id"])
            if basis["request_id"] in closes_by_open:
                keep.add(closes_by_open[basis["request_id"]])
    for index, item in enumerate(merged):
        if item["result"].get("status") == "reserved" and item["result"].get("token") in tokens:
            keep.add(item["request_id"])
            prior = [old for old in merged[:index] if old["result"]["status"] == "native_capacity_observed"]
            if "target_worker_id" in item["result"]:
                _require(bool(prior), "claim native witness missing")
                keep.add(prior[-1]["request_id"])
    return candidates, keep


def _archive_projection(prior, value, request, draft, source_bytes, last_ack_cycle):
    _require(isinstance(draft, ArchiveDraft) and isinstance(source_bytes, bytes)
             and hashlib.sha256(source_bytes).hexdigest() == request["payload"]["source_sha256"]
             and storage_decoded(json.loads(source_bytes)) == prior, "archive predecessor changed")
    family = archive_family(prior, request["request_id"])
    _require(draft.family == family["id"], "archive family mismatch")
    old_history = prior.get("history")
    high = old_history["receipt_high_water"] if old_history else 0
    limit = min(high + ARCHIVE_RECEIPTS, prior["revision"])
    merged = receipts(prior)
    interval = [item for item in merged if high < item["result"]["revision"] <= limit]
    _require([item["result"]["revision"] for item in interval] == list(range(high + 1, limit + 1)),
             "archive receipt interval missing")
    task_ids, keep = _archive_closure(prior, last_ack_cycle)
    predecessor = draft.put_bytes("predecessor", source_bytes)
    roots = deepcopy(old_history["roots"]) if old_history else dict.fromkeys(_ARCHIVE_NAMESPACES)
    roots["requests"] = draft.insert(roots["requests"], "requests", [
        (item["request_id"], draft.put("receipt", item)) for item in interval])
    task_entries, token_entries, witnesses = [], [], deepcopy(prior.get("dependencies", {}))
    for task_id in task_ids:
        task = value["tasks"].pop(task_id)
        reference = draft.put("task", {"task": task, "predecessor": predecessor})
        task_entries.append((task_id, reference))
        for attempt in task["attempts"]:
            token_entries.append((attempt["id"], draft.put("attempt", {"task_id": task_id,
                "task": reference, "attempt": attempt})))
        witnesses[task_id] = {"id": task_id, "state": task["state"], "spec_sha256": digest(task["spec"]),
            "output_sha256": task["result"]["output_sha256"], "task": reference, "predecessor": predecessor}
    roots["tasks"] = draft.insert(roots["tasks"], "tasks", task_entries)
    roots["attempts"] = draft.insert(roots["attempts"], "attempts", token_entries)
    needed = {dep for task in value["tasks"].values() for dep in task["spec"]["depends_on"]
              if dep not in value["tasks"]}
    value.update(version=2, history={"family": family, "receipt_high_water": limit,
        "roots": roots, "checkpoint": None}, dependencies={key: witnesses[key] for key in needed},
        carry=[deepcopy(item) for item in merged if item["result"]["revision"] <= limit and item["request_id"] in keep],
        receipts=[deepcopy(item) for item in merged if item["result"]["revision"] > limit])
    _require(len(receipts(value)) + 1 < len(merged)
             or len(value["tasks"]) + len(value["dependencies"]) < len(prior["tasks"]) + len(prior.get("dependencies", {})),
             "archive no reclaim")
    _require(outstanding_actions(value) == outstanding_actions(prior), "archive action closure changed")
    return {"version": 1, "family": family["id"], "predecessor": predecessor,
        "predecessor_identity": deepcopy(prior["identity"]), "predecessor_revision": prior["revision"],
        "predecessor_sha256": request["payload"]["source_sha256"], "receipt_first": high + 1,
        "receipt_last": limit, "roots": roots,
        "previous_checkpoint": old_history["checkpoint"] if old_history else None}


_STORAGE_FIELDS = {"open-cycle": {"unit_catalog": MAX_TASKS, "criterion_catalog": MAX_RECEIPTS},
                   "close-cycle": {"actions": 128, "units": MAX_TASKS, "criterion_coverage": MAX_RECEIPTS}}
_ROW_FIELDS = {
    "unit_catalog": {"id", "definition_sha256"},
    "units": {"id", "definition_sha256", "status", "evidence_ref", "evidence_sha256"},
    "actions": {"id", "cause", "owner", "next_action_ref", "revisit_ref", "evidence_ref", "evidence_sha256"},
    "criterion_catalog": {"id", "unit_id", "definition_sha256"},
    "criterion_coverage": {"id", "disposition", "owner", "next_action_ref", "revisit_ref", "evidence_ref", "evidence_sha256"},
}
_COMPRESS_AT_BYTES = 1024 * 1024
_STORAGE_FRAME = "implement-ready-queue-zlib-v1"


def _storage_unframe(state):
    raw = encoded(state)
    _require(len(raw) <= MAX_BYTES, "queue storage exhausted")
    if not isinstance(state, dict) or "storage" not in state:
        return raw
    _fields(state, {"storage", "payload"})
    _require(state["storage"] == _STORAGE_FRAME and isinstance(state["payload"], str),
             "invalid storage data")
    try:
        compressed = base64.b64decode(state["payload"], validate=True)
        _require(base64.b64encode(compressed).decode("ascii") == state["payload"], "invalid storage data")
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, MAX_LOGICAL_BYTES + 1)
        _require(len(raw) <= MAX_LOGICAL_BYTES, "queue storage exhausted")
        _require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
                 "invalid storage data")
        value = json.loads(raw)
    except QueueError:
        raise
    except (ValueError, binascii.Error, zlib.error, RecursionError) as exc:
        raise QueueError("invalid storage data") from exc
    _require(isinstance(value, dict) and "storage" not in value and encoded(value) == raw,
             "invalid storage data")
    return raw


def _storage_rows(value):
    """Only these flat historical rows have a storage reference grammar."""
    _require(isinstance(value, dict), "invalid storage data")
    receipts = value.get("receipts")
    _require(isinstance(receipts, list) and 1 <= len(receipts) <= MAX_RECEIPTS, "invalid receipts")
    for index, receipt in enumerate(receipts):
        _require(isinstance(receipt, dict) and isinstance(receipt.get("result"), dict), "invalid receipt")
        result = receipt["result"]
        if result.get("status") != "orchestration_recorded":
            continue
        operation = result.get("operation")
        _require(isinstance(operation, str), "invalid operation")
        for field, maximum in _STORAGE_FIELDS.get(operation, {}).items():
            payload = result.get("payload")
            _require(isinstance(payload, dict), "invalid payload")
            if field in {"criterion_catalog", "criterion_coverage"} and field not in payload:
                continue
            rows = payload.get(field)
            _require(isinstance(rows, list) and len(rows) <= maximum, "invalid storage rows")
            yield index, field, rows


def _storage_literal(field, row):
    _fields(row, _ROW_FIELDS[field])
    _require(all(isinstance(item, str) and len(item) <= 256 for item in row.values()), "invalid storage row")


def storage_encoded(state):
    """Canonical storage only; requests/digests/results keep literal JSON values."""
    raw_state = encoded(state)
    _require(len(raw_state) <= MAX_LOGICAL_BYTES, "queue storage exhausted")
    # JSON values have independent containers. deepcopy preserves shared lists,
    # which would let replacing a later row rewrite its earlier literal target.
    value, seen = json.loads(raw_state), {}
    for index, field, rows in _storage_rows(value):
        for row_index, row in enumerate(rows):
            _storage_literal(field, row)
            raw = encoded(row)
            key = (field, raw)
            target = seen.get(key)
            if target is not None and target[0] < index:
                reference = {"$repeat": list(target)}
                if len(encoded(reference)) < len(raw):
                    rows[row_index] = reference
                    continue
            seen.setdefault(key, (index, row_index))
    raw = encoded(value)
    if len(raw) >= _COMPRESS_AT_BYTES:
        frame = encoded({"storage": _STORAGE_FRAME,
                         "payload": base64.b64encode(zlib.compress(raw)).decode("ascii")})
        if len(frame) < len(raw):
            return frame
    return raw


def storage_decoded(state):
    """Expand bounded, nonrecursive, same-field references before validation.

    Targets must be earlier literal rows, never another reference. Flat copies
    preserve ordinary JSON's independent-object semantics across receipts.
    This is never called for a request or public tool result.
    """
    raw_state = _storage_unframe(state)
    logical_bytes = len(raw_state)
    _require(logical_bytes <= MAX_LOGICAL_BYTES, "queue storage exhausted")
    value, literals = json.loads(raw_state), {}
    for index, field, rows in _storage_rows(value):
        for row_index, row in enumerate(rows):
            if isinstance(row, dict) and "$repeat" in row:
                _fields(row, {"$repeat"})
                target = row["$repeat"]
                limits = _STORAGE_FIELDS[value["receipts"][index]["result"]["operation"]]
                _require(isinstance(target, list) and len(target) == 2
                         and _integer(target[0], 0, index - 1)
                         and _integer(target[1], 0, limits[field] - 1),
                         "invalid storage reference")
                original = literals.get((field, *target))
                _require(original is not None, "invalid storage reference")
                literal, size = original
                logical_bytes += size - len(encoded(row))
                _require(logical_bytes <= MAX_LOGICAL_BYTES, "queue storage exhausted")
                rows[row_index] = dict(literal)
            else:
                _storage_literal(field, row)
                literals[(field, index, row_index)] = (row, len(encoded(row)))
    _require(logical_bytes <= MAX_LOGICAL_BYTES, "queue storage exhausted")
    return value


def _spec(spec):
    pins = isinstance(spec, dict) and "criterion_pins" in spec
    _fields(spec, _SPEC_FIELDS | {"criterion_pins"} if pins else _SPEC_FIELDS)
    if pins:
        entries = spec["criterion_pins"]
        _require(isinstance(entries, dict) and 0 < len(entries) <= MAX_TASKS
                 and all(_matches(key, _ID) and _matches(value, _DIGEST) for key, value in entries.items()),
                 "invalid task criterion pins")
    _require(_matches(spec["id"], _ID) and _choice(spec["kind"], {"coding", "review", "planning"})
             and _reference(spec["contract_ref"]) and _matches(spec["contract_sha256"], _DIGEST)
             and _matches(spec["base_id"], _BASE) and _matches(spec["inputs_sha256"], _DIGEST)
             and _key(spec["lane"]) and spec["lane"].casefold() != "dispatch:serial"
             and _integer(spec["priority"], 0, 100)
             and (spec["hold"] is None or _matches(spec["hold"], _ID))
             and (spec["attempt_limit"] is None or _integer(spec["attempt_limit"], 1)), "invalid task")
    _unique(spec["depends_on"], 64, lambda item: _matches(item, _ID))
    _unique(spec["read_keys"], 32, _key)
    _unique(spec["write_keys"], 32, _key)
    _require(not any(key.casefold() == "dispatch:serial" for key in spec["read_keys"])
             and sum(key.casefold() == "dispatch:serial" for key in spec["write_keys"]) <= 1,
             "invalid serial declaration")
    _require(spec["id"] not in spec["depends_on"], "self dependency")


def _graph(tasks, dependencies=None):
    graph = {key: item["spec"]["depends_on"] for key, item in tasks.items()}
    graph.update((key, []) for key in (dependencies or {}))
    _require(all(dep in graph for deps in graph.values() for dep in deps), "missing dependency")
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise QueueError("dependency cycle") from exc


def _result(value):
    _fields(value, {"outcome", "evidence_ref", "evidence_sha256", "quiescence_ref", "unlaunched"})
    _require(_choice(value["outcome"], {"proposed", "failed", "cancelled"})
             and _reference(value["evidence_ref"]) and _matches(value["evidence_sha256"], _DIGEST)
             and _reference(value["quiescence_ref"]) and type(value["unlaunched"]) is bool,
             "invalid result")


def _attempt(attempt, ordinal):
    _fields(attempt, {"id", "ordinal", "epoch", "generation", "worker_id", "state", "claimed_at",
                      "base_id", "inputs_sha256", "spec_sha256", "dependency_pins", "quiescence_floor", "result"})
    _require(_matches(attempt["id"], _TOKEN) and attempt["ordinal"] == ordinal
             and type(attempt["ordinal"]) is int
             and _matches(attempt["epoch"], _TOKEN) and _matches(attempt["generation"], _TOKEN)
             and (attempt["worker_id"] is None or _matches(attempt["worker_id"], _WORKER))
             and _choice(attempt["state"], _HELD | {"proposed", "failed", "cancelled"})
             and _number(attempt["claimed_at"]) and _matches(attempt["base_id"], _BASE)
             and _matches(attempt["inputs_sha256"], _DIGEST) and _matches(attempt["spec_sha256"], _DIGEST),
             "invalid attempt")
    pins = attempt["dependency_pins"]
    _require(isinstance(pins, dict) and len(pins) <= 64
             and all(_matches(key, _ID) and _matches(value, _DIGEST) for key, value in pins.items()),
             "invalid dependency pins")
    floor = attempt["quiescence_floor"]
    _fields(floor, {"epoch", "generation", "after"})
    _require(_matches(floor["epoch"], _TOKEN) and _matches(floor["generation"], _TOKEN)
             and _number(floor["after"]), "invalid quiescence floor")
    if attempt["state"] in _HELD:
        _require(attempt["result"] is None, "unfinished result")
    else:
        _result(attempt["result"])
        _require(attempt["result"]["outcome"] == attempt["state"], "result mismatch")


def _roster(value):
    _fields(value, _OPERATIONS["reconcile"] | {"epoch", "generation"})
    _require(_matches(value["observation_id"], _TOKEN) and _number(value["observed_at"])
             and value["complete"] is True and _matches(value["base_id"], _BASE)
             and type(value["resources_ready"]) is bool
             and _matches(value["epoch"], _TOKEN) and _matches(value["generation"], _TOKEN), "invalid roster")
    workers = value["workers"]
    _require(isinstance(workers, list) and len(workers) <= MAX_WORKERS, "invalid workers")
    ids = []
    for worker in workers:
        _fields(worker, {"id", "state"})
        _require(_matches(worker["id"], _WORKER)
                 and _choice(worker["state"], {"active", "quiescent", "unknown"}), "invalid worker")
        ids.append(worker["id"])
    _require(len(ids) == len(set(ids)), "duplicate worker")


def _native_observation(value):
    _fields(value, _OPERATIONS["observe-native-capacity"] | {"epoch", "generation"})
    _require(_matches(value["roster_observation_id"], _TOKEN) and _number(value["observed_at"])
             and type(value["complete"]) is bool and _reference(value["evidence_ref"])
             and _matches(value["evidence_sha256"], _DIGEST)
             and _matches(value["epoch"], _TOKEN) and _matches(value["generation"], _TOKEN),
             "invalid native observation")
    if value["complete"]:
        _require(_integer(value["limit_total"], 1, MAX_WORKERS + LEAD_COUNT)
                 and _matches(value["lead_id"], _WORKER), "invalid native capacity")
        _unique(value["open_ids"], MAX_WORKERS + LEAD_COUNT, lambda item: _matches(item, _WORKER))
        _require(value["lead_id"] in value["open_ids"], "native lead missing")
    else:
        _require(all(value[key] is None for key in ("limit_total", "lead_id", "open_ids")),
                 "incomplete native observation")


def _claim_targets(state):
    # Missing witnesses are historical unresolved obligations, never spawn grants.
    return {receipt["result"]["token"]: receipt["result"]["target_worker_id"]
            for receipt in receipts(state) if "target_worker_id" in receipt["result"]}


def _latest_native(state):
    observations = [receipt for receipt in receipts(state)
                    if receipt["result"]["status"] == "native_capacity_observed"]
    return (max(observations, key=lambda item: item["result"]["revision"])["result"]["native_capacity"]
            if observations else None)


def _claim_inventory(state, token):
    claims = [receipt["result"] for receipt in receipts(state)
              if receipt["result"].get("token") == token and "target_worker_id" in receipt["result"]]
    if not claims:
        return None
    claim = claims[0]
    prior = [receipt["result"] for receipt in receipts(state)
             if receipt["result"]["status"] == "native_capacity_observed"
             and receipt["result"]["revision"] < claim["revision"]]
    _require(bool(prior), "claim native witness missing")
    observation = max(prior, key=lambda item: item["revision"])["native_capacity"]
    _require(observation["complete"], "claim native witness incomplete")
    return observation


def _delivery_spec(delivery, spec):
    return (delivery["phase"] == "PREPARING_DELIVERY"
            and spec["kind"] == "planning" and not spec["write_keys"]
            and spec["id"] in delivery["planners"]
            and spec["inputs_sha256"] == delivery["inventory_sha256"])


def _delivery_guard(state, operation, payload):
    delivery = state.get("delivery")
    if delivery is None:
        _require(operation not in {"freeze-delivery", "refresh-delivery"}, "missing delivery preparation")
        return
    if operation in {"reconcile", "bind", "settle", "archive"}:
        return
    if operation == "seal":
        _require(delivery["phase"] == "DELIVERING"
                 and _reference(payload["handoff_ref"])
                 and payload["handoff_ref"].startswith("milestone/"), "milestone freeze required")
        return
    if operation == "refresh-delivery":
        _require(delivery["phase"] == "DELIVERING"
                 and delivery["drafts_sha256"] == payload["previous_sha256"]
                 and _reference(payload["evidence_ref"]) and _matches(payload["evidence_sha256"], _DIGEST),
                 "invalid replacement review")
        return
    _require(delivery["phase"] == "PREPARING_DELIVERY", "delivery frozen")
    if operation in {"accept", "retire", "submit-plan", "observe-native-capacity",
                     "close-cycle", "freeze-delivery"}:
        return
    if operation == "decide-plan":
        # A stale review may be rejected before retirement. Only acceptance
        # enqueues a batch, and remains unavailable throughout preparation.
        _require(payload["decision"] in ("reject", "correct")
                 and any(item["request_id"] == payload["proposal_id"]
                         and item["result"]["payload"]["task_id"] in delivery["planners"]
                         for item in _records(state, "submit-plan")), "delivery review cannot admit work")
        return
    if operation == "open-cycle":
        _require(payload["trigger"] != "resume", "cannot resume during delivery")
        return
    if operation == "put":
        _require(payload["plan_sha256"] == state["plan_sha256"]
                 and isinstance(payload["tasks"], list), "cannot change plan during delivery")
        for spec in payload["tasks"]:
            _spec(spec)
            _require(_delivery_spec(delivery, spec), "outside delivery inventory")
        return
    _require(operation in {"assign-planner", "claim"}, "delivery preparation only")
    _require(_delivery_spec(delivery, _task(state, payload)["spec"]), "unauthorized delivery planner")


def validate(state, identity):
    """Validate the complete bounded snapshot before deriving any admission."""
    _require(isinstance(state, dict) and type(state.get("version")) is int and state["version"] in {1, 2}, "invalid queue")
    _fields(state, {"version", "identity", "objective_sha256", "plan_sha256", "revision", "epoch",
                    "generation", "context_started", "roster", "tasks", "receipts", "sealed", "lineage"}
            | ({"history", "carry", "dependencies"} if state["version"] == 2 else set())
            | ({"objective_contract_sha256"} if "objective_contract_sha256" in state else set())
            | ({"delivery"} if "delivery" in state else set()))
    if "objective_contract_sha256" in state:
        _require(_matches(state["objective_contract_sha256"], _DIGEST), "invalid objective scope binding")
    if "delivery" in state:
        preparation = state["delivery"]
        _fields(preparation, {"phase", "inventory_sha256", "planners", "drafts_sha256"})
        _unique(preparation["planners"], 4, lambda item: _matches(item, _ID))
        _require(_matches(preparation["inventory_sha256"], _DIGEST)
                 and ((preparation["phase"] == "PREPARING_DELIVERY" and preparation["drafts_sha256"] is None)
                      or (preparation["phase"] == "DELIVERING" and _matches(preparation["drafts_sha256"], _DIGEST))),
                 "invalid delivery preparation")
    _require(state["identity"] == identity
             and _matches(state["objective_sha256"], _DIGEST) and _matches(state["plan_sha256"], _DIGEST)
             and _integer(state["revision"], 1) and _matches(state["epoch"], _TOKEN)
             and _matches(state["generation"], _TOKEN) and _number(state["context_started"]), "invalid queue")
    _fields(identity, {"root", "session_id"})
    _require(isinstance(identity["root"], str) and 0 < len(identity["root"]) <= 4096
             and _matches(identity["session_id"], _SESSION) and identity["session_id"] not in {".", ".."},
             "invalid identity")
    if state["roster"] is not None:
        _roster(state["roster"])
    tasks = state["tasks"]
    _require(isinstance(tasks, dict) and len(tasks) <= MAX_TASKS, "invalid tasks")
    attempt_ids, active_workers = set(), set()
    for task_id, task in tasks.items():
        _fields(task, {"spec", "state", "attempts", "result", "replans"})
        _spec(task["spec"])
        _require(task_id == task["spec"]["id"] and _choice(task["state"], _STATES)
                 and isinstance(task["attempts"], list) and len(task["attempts"]) <= MAX_ATTEMPTS
                 and isinstance(task["replans"], list) and len(task["replans"]) <= MAX_REPLANS,
                 "invalid task state")
        for ordinal, attempt in enumerate(task["attempts"], 1):
            _attempt(attempt, ordinal)
            _require(attempt["id"] not in attempt_ids, "duplicate attempt")
            attempt_ids.add(attempt["id"])
            if ordinal != len(task["attempts"]):
                _require(attempt["state"] not in _HELD, "retained live attempt")
        for replan in task["replans"]:
            _fields(replan, {"prior_spec_sha256", "reason_ref", "revision"})
            _require(_matches(replan["prior_spec_sha256"], _DIGEST) and _reference(replan["reason_ref"])
                     and _integer(replan["revision"], 1, state["revision"]), "invalid replan")
        if task["state"] == "queued":
            _require(task["result"] is None and (not task["attempts"] or task["attempts"][-1]["state"] not in _HELD),
                     "queued live attempt")
        elif task["state"] == "retired":
            _fields(task["result"], {"evidence_ref", "evidence_sha256", "output_sha256"})
            _require(_reference(task["result"]["evidence_ref"])
                     and _matches(task["result"]["evidence_sha256"], _DIGEST)
                     and ((not task["attempts"] and task["result"]["output_sha256"] is None)
                          or (bool(task["attempts"]) and task["attempts"][-1]["state"] == "proposed"
                              and task["result"]["output_sha256"] == task["attempts"][-1]["result"]["evidence_sha256"])),
                     "invalid retirement")
        else:
            _require(bool(task["attempts"]), "missing attempt")
            latest = task["attempts"][-1]
            if task["state"] == "accepted":
                _fields(task["result"], {"evidence_ref", "evidence_sha256", "base_id", "output_sha256"})
                _require(latest["state"] == "proposed" and _reference(task["result"]["evidence_ref"])
                         and _matches(task["result"]["evidence_sha256"], _DIGEST)
                         and _matches(task["result"]["base_id"], _BASE)
                         and task["result"]["output_sha256"] == latest["result"]["evidence_sha256"],
                         "invalid acceptance")
            else:
                _require(latest["state"] == task["state"] and task["result"] == latest["result"],
                         "attempt state mismatch")
            if task["state"] in _HELD and latest["worker_id"] is not None:
                _require(latest["worker_id"] not in active_workers, "duplicate live worker")
                active_workers.add(latest["worker_id"])
    if state["version"] == 2:
        _history_header(state)
    _graph(tasks, state.get("dependencies"))
    _require(isinstance(state["receipts"], list), "invalid receipts")
    journal = receipts(state)
    _require(1 <= len(journal) <= MAX_RECEIPTS, "invalid receipts")
    request_ids, target_tokens, targeted_claims = set(), set(), []
    for receipt in journal:
        _fields(receipt, {"request_id", "digest", "expected_revision", "prior_revision", "result"})
        _require(_matches(receipt["request_id"], _TOKEN) and receipt["request_id"] not in request_ids
                 and _matches(receipt["digest"], _DIGEST)
                 and _integer(receipt["prior_revision"], 0, state["revision"] - 1)
                 and _integer(receipt["expected_revision"], 0, receipt["prior_revision"]), "invalid receipt")
        request_ids.add(receipt["request_id"])
        result = receipt["result"]
        if isinstance(result, dict) and result.get("status") == "orchestration_recorded":
            _orchestration_record(result, receipt)
            continue
        if isinstance(result, dict) and result.get("status") == "reconciled":
            _fields(result, {"status", "revision", "observation_id"})
            _require(_integer(result["revision"], 1) and result["revision"] == receipt["prior_revision"] + 1
                     and _matches(result["observation_id"], _TOKEN), "invalid reconciliation receipt")
            continue
        if isinstance(result, dict) and result.get("status") == "native_capacity_observed":
            _fields(result, {"status", "revision", "native_capacity"})
            _require(type(result["revision"]) is int and result["revision"] == receipt["prior_revision"] + 1,
                     "invalid native receipt")
            _native_observation(result["native_capacity"])
            continue
        _require(isinstance(result, dict) and {"status", "revision"} <= set(result)
                 and set(result) <= {"status", "revision", "task_id", "token", "attempt_id", "dispatch_allowed",
                                     "target_worker_id"}
                 and _choice(result["status"], {"applied", "reserved", "running", "proposed", "failed", "cancelled",
                                                "accepted", "retired", "queued", "sealed", "adopted", "archived"})
                 and type(result["revision"]) is int
                 and result["revision"] == receipt["prior_revision"] + 1, "invalid receipt result")
        if "task_id" in result:
            _require(_matches(result["task_id"], _ID), "invalid receipt task")
        if result["status"] == "archived":
            _fields(result, {"status", "revision", "dispatch_allowed"})
            _require(result["dispatch_allowed"] is False, "invalid archive receipt")
        if "token" in result:
            _require(_matches(result["token"], _TOKEN) and result.get("attempt_id") == result["token"]
                     and type(result.get("dispatch_allowed")) is bool, "invalid receipt attempt")
        if "target_worker_id" in result:
            _fields(result, {"status", "revision", "task_id", "token", "attempt_id", "dispatch_allowed", "target_worker_id"})
            _require(result["status"] == "reserved" and result["token"] not in target_tokens
                     and result["task_id"] in tasks
                     and (result["target_worker_id"] is None or _matches(result["target_worker_id"], _WORKER)),
                     "invalid claim target")
            matching = [attempt for attempt in tasks[result["task_id"]]["attempts"] if attempt["id"] == result["token"]]
            _require(len(matching) == 1 and (result["target_worker_id"] is None
                     or matching[0]["worker_id"] in {None, result["target_worker_id"]}), "claim target mismatch")
            target_tokens.add(result["token"])
            targeted_claims.append((result, matching[0]))
    # Cross-receipt joins run only after every receipt has passed shape checks.
    if state["version"] == 2:
        high = state["history"]["receipt_high_water"]
        carried = [item["result"]["revision"] for item in state["carry"]]
        suffix = [item["result"]["revision"] for item in state["receipts"]]
        _require(carried == sorted(set(carried)) and all(revision <= high for revision in carried)
                 and state["revision"] - high == len(suffix)
                 and suffix == list(range(high + 1, state["revision"] + 1)), "invalid archive receipt coverage")
    for task in tasks.values():
        if task["state"] == "retired":
            _require(_retirement_planning_ready(state, task), "invalid retirement")
    for result, attempt in targeted_claims:
        observation = _claim_inventory(state, result["token"])
        target, bound = result["target_worker_id"], attempt["worker_id"]
        _require(observation["epoch"] == attempt["epoch"] and observation["generation"] == attempt["generation"]
                 and 0 <= attempt["claimed_at"] - observation["observed_at"] <= FRESH_SECONDS,
                 "claim native witness is not current")
        _require(target is None or target in observation["open_ids"] and target != observation["lead_id"],
                 "claim reuse witness missing")
        _require(bound is None or target is not None or bound not in observation["open_ids"],
                 "spawn binding was already open")
    targets, held_handles = _claim_targets(state), set()
    for task in tasks.values():
        if task["state"] in _HELD:
            attempt = task["attempts"][-1]
            handle = attempt["worker_id"] or targets.get(attempt["id"])
            if handle is not None:
                _require(handle not in held_handles, "duplicate reserved worker")
                held_handles.add(handle)
    if state["sealed"] is not None:
        seal = state["sealed"]
        _fields(seal, {"handoff_ref", "revision", "epoch", "generation"})
        _require(_reference(seal["handoff_ref"]) and type(seal["revision"]) is int and seal["revision"] == state["revision"]
                 and seal["epoch"] == state["epoch"] and seal["generation"] == state["generation"]
                 and not any(task["state"] in _HELD for task in tasks.values()), "invalid seal")
    if state["lineage"] is not None:
        lineage = state["lineage"]
        _fields(lineage, _OPERATIONS["adopt"])
        _require(_matches(lineage["source_session"], _SESSION) and lineage["source_session"] not in {".", ".."}
                 and _integer(lineage["source_revision"], 1)
                 and _matches(lineage["source_sha256"], _DIGEST) and _reference(lineage["ownership_ref"]),
                 "invalid lineage")
    _require(len(storage_encoded(state)) <= MAX_BYTES, "queue storage exhausted")
    return state


def _fresh(state, epoch, generation, now):
    roster = state["roster"]
    return bool(roster and roster["epoch"] == epoch and roster["generation"] == generation
                and roster["observed_at"] > state["context_started"]
                and 0 <= now - roster["observed_at"] <= FRESH_SECONDS)


def _overlap(left, right):
    # Conservative case folding also serializes case aliases on common local
    # filesystems. The lead must resolve physical/symlink aliases before naming keys.
    left, right = left.casefold(), right.casefold()
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def _conflict(left, right):
    return (_execution_mode(left) == "serial" or _execution_mode(right) == "serial"
            or _overlap(left["lane"], right["lane"])
            or any(_overlap(a, b) for a in left["write_keys"]
                   for b in right["read_keys"] + right["write_keys"])
            or any(_overlap(a, b) for a in left["read_keys"] for b in right["write_keys"]))


def _execution_mode(spec):
    return "serial" if any(key.casefold() == "dispatch:serial" for key in spec["write_keys"]) else "parallel"


def _pool(spec):
    return "planning" if spec["kind"] == "planning" else "implementation"


def _accounting(state):
    """Charge unresolved obligations, deduplicating only witnessed identities."""
    roster = state["roster"]
    workers = {worker["id"]: worker["state"] for worker in roster["workers"]} if roster else {}
    targets = _claim_targets(state)
    assigned, anonymous = {}, Counter()
    charged, active = Counter(), Counter()
    missing_bound_worker = False
    for task in state["tasks"].values():
        if task["state"] in _HELD:
            attempt = task["attempts"][-1]
            pool = _pool(task["spec"])
            handle = attempt["worker_id"] or targets.get(attempt["id"])
            charged[pool] += 1
            if handle is None:
                anonymous[pool] += 1
            else:
                assigned[handle] = pool
                active[pool] += workers.get(handle) == "active"
                if attempt["worker_id"] is not None and task["state"] == "unknown" and handle not in workers:
                    missing_bound_worker = True
    unassigned = {handle for handle, status in workers.items()
                  if status != "quiescent" and handle not in assigned}
    return {"workers": workers, "assigned": assigned, "anonymous": sum(anonymous.values()),
            "charged": charged, "active": active, "unassigned": unassigned,
            "unknown": missing_bound_worker or bool(unassigned or any(status == "unknown" for status in workers.values())),
            "capacity": sum(charged.values()) + len(unassigned)}


def _capacity(state):
    return _accounting(state)["capacity"]


def _native_context(state, accounting, epoch, generation, now):
    observation = _latest_native(state)
    if not (observation and observation["complete"] and _fresh(state, epoch, generation, now)
            and observation["epoch"] == epoch and observation["generation"] == generation
            and observation["roster_observation_id"] == state["roster"]["observation_id"]
            and observation["observed_at"] > state["context_started"]
            and 0 <= now - observation["observed_at"] <= FRESH_SECONDS):
        return None
    open_ids = set(observation["open_ids"])
    lead = observation["lead_id"]
    # Native inventory includes the primary; the managed roster must not. An
    # open handle without managed lifecycle evidence is not a reusable slot.
    unknown = lead in accounting["workers"] or lead in accounting["assigned"] or bool(open_ids - {lead}
              - set(accounting["workers"]) - set(accounting["assigned"]))
    charged_ids = open_ids | set(accounting["assigned"]) | accounting["unassigned"]
    charged = len(charged_ids) + accounting["anonymous"]
    reusable = sorted(handle for handle in open_ids - {lead} - set(accounting["assigned"])
                      if accounting["workers"].get(handle) == "quiescent")
    return {"limit_total": observation["limit_total"], "open_count": len(open_ids),
            "charged": charged, "spawn_headroom": max(0, observation["limit_total"] - charged),
            "reusable": reusable, "overcommitted": charged > observation["limit_total"], "unknown": unknown}


def _storage_budget(state):
    used = len(storage_encoded(state))
    logical = len(encoded(state))
    receipt_count = len(receipts(state))
    slots = max(0, min((MAX_BYTES - CLEANUP_BYTES - used) // CLAIM_BYTES,
                       (MAX_LOGICAL_BYTES - CLEANUP_BYTES - logical) // CLAIM_BYTES,
                       MAX_RECEIPTS - CLEANUP_RECEIPTS - receipt_count))
    return {"bytes": used, "byte_limit": MAX_BYTES, "receipts": receipt_count,
            "logical_bytes": logical, "logical_byte_limit": MAX_LOGICAL_BYTES,
            "receipt_limit": MAX_RECEIPTS, "task_limit": MAX_TASKS,
            "cleanup_bytes": CLEANUP_BYTES, "cleanup_receipts": CLEANUP_RECEIPTS,
            "claim_bytes": CLAIM_BYTES, "claim_slots": slots}


def _admission_context(state, epoch, generation, now, *, storage=None):
    accounting = _accounting(state)
    native = _native_context(state, accounting, epoch, generation, now)
    fresh = _fresh(state, epoch, generation, now)
    reason = ("sealed" if state["sealed"] else "roster_stale" if not fresh else
              "design_review_required" if not _current_review(state, epoch, generation) else
              "queue_storage_headroom" if not (storage if storage is not None else _storage_budget(state))["claim_slots"] else
              "resources_unavailable" if not state["roster"]["resources_ready"] else
              "native_capacity_unavailable" if native is None else
              "worker_unknown" if accounting["unknown"] or native["unknown"] else
              "capacity_full" if accounting["capacity"] >= WORKER_LIMIT else
              "native_capacity" if native["overcommitted"] or not (native["reusable"] or native["spawn_headroom"]) else None)
    return accounting, native, reason


def _target_reason(accounting, native, spec, target):
    if accounting["charged"][_pool(spec)] >= _POOL_LIMITS[_pool(spec)]:
        return "pool_capacity"
    if target is not None and target not in native["reusable"]:
        return "worker_target_unavailable"
    if native["charged"] + (target is None) > native["limit_total"]:
        return "native_capacity"
    return None


def _criterion_definitions(state):
    cycles = _records(state, "open-cycle")
    return {row["id"]: row["definition_sha256"]
            for row in (cycles[-1]["result"]["payload"].get("criterion_catalog", []) if cycles else [])}


def _current_review(state, epoch, generation):
    cycles = _records(state, "open-cycle")
    if not cycles:
        return True
    last = cycles[-1]["result"]
    return "criterion_catalog" not in last["payload"] or (last["epoch"], last["generation"]) == (epoch, generation)


def design_review_current(state, epoch, generation):
    if state is None:
        return False
    cycles = _records(state, "open-cycle")
    if not cycles:
        return False
    opened = cycles[-1]["result"]
    return bool(opened["payload"].get("criterion_catalog")
                and (opened["epoch"], opened["generation"]) == (epoch, generation))


def _current_spec_scope(spec, definitions):
    if not definitions or spec["kind"] == "planning":
        return True
    pins = spec.get("criterion_pins", {})
    return bool(pins) and all(definitions.get(key) == value for key, value in pins.items())


def _stale_dependency_outputs(state, tasks, definitions, history):
    """Check each reachable producer once, including immutable archived contracts."""
    if not definitions:
        return set()
    pending = [dep for task in tasks for dep in task["spec"]["depends_on"]]
    parents, stale = {}, set()
    while pending:
        key = pending.pop()
        if key in parents:
            continue
        producer = state["tasks"].get(key)
        if producer is None:
            found = _historical(state, history, "tasks", key)
            _require(found is not None, "archived dependency unavailable")
            producer = found["value"]["task"]
        spec = producer["spec"]
        parents[key] = ()
        if producer["state"] == "accepted":
            if any(definitions.get(k) != v for k, v in spec.get("criterion_pins", {}).items()):
                stale.add(key)
            else:
                parents[key] = spec["depends_on"]
                pending.extend(parents[key])
    for key in TopologicalSorter(parents).static_order():
        if any(dep in stale for dep in parents[key]):
            stale.add(key)
    return stale


def unresolved_design(spec, gaps):
    return spec["kind"] != "planning" and ("specification.pair" in gaps
                                           or not gaps.isdisjoint(spec.get("criterion_pins", {})))


def _readiness_reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps):
    if state["sealed"] is not None:
        return "sealed"
    if "delivery" in state and not _delivery_spec(state["delivery"], task["spec"]):
        return "delivery_paused"
    if task["state"] != "queued":
        return "not_queued"
    if not _fresh(state, epoch, generation, now):
        return "roster_stale"
    spec = task["spec"]
    if spec["hold"] is not None:
        return "held"
    if unresolved_design(spec, gaps):
        return "design_review_required"
    if not _current_spec_scope(spec, definitions):
        return "criterion_review_required"
    return _prerequisite_reason(state, task, stale_outputs)


def _prerequisite_reason(state, task, stale_outputs):
    """Report independently checkable blockers even while a lead hold is in force."""
    spec = task["spec"]
    if spec["base_id"] != state["roster"]["base_id"]:
        return "base_stale"
    if spec["attempt_limit"] is not None and len(task["attempts"]) >= spec["attempt_limit"]:
        return "attempt_budget"
    if len(task["attempts"]) >= MAX_ATTEMPTS:
        return "attempt_storage"
    if any(_dependency(state, dep)["state"] != "accepted" for dep in spec["depends_on"]):
        return "dependency_unaccepted"
    if stale_outputs.intersection(spec["depends_on"]):
        return "dependency_criterion_changed"
    return None


def _reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps):
    reason = _readiness_reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps)
    if reason is not None:
        return reason
    spec = task["spec"]
    if spec["kind"] == "planning" and sum(
            item["result"]["payload"]["task_id"] == spec["id"]
            for item in _records(state, "assign-planner")) != 1:
        return "planner_assignment_required"
    if _execution_mode(spec) == "serial" and _capacity(state):
        return "serial_busy"
    conflicts = [other for other in state["tasks"].values()
                 if other["state"] in _HELD and _conflict(spec, other["spec"])]
    if any(_execution_mode(other["spec"]) == "serial" for other in conflicts):
        return "serial_held"
    return "conflict" if conflicts else None


def _pool_summary(accounting, native, fresh):
    known_pools = fresh and not accounting["unknown"] and not (native and native["unknown"])
    return {
        "pools": {pool: {"active": accounting["active"][pool] if known_pools else None,
                         "charged": accounting["charged"][pool] if known_pools else None, "limit": limit}
                  for pool, limit in _POOL_LIMITS.items()},
        "lead_count": LEAD_COUNT, "total_limit": TOTAL_LIMIT,
        "total_active": LEAD_COUNT + sum(status == "active" for status in accounting["workers"].values()) if known_pools else None,
        "total_charged": LEAD_COUNT + accounting["capacity"] if fresh else None,
        "native_capacity": {
            "limit_total": native["limit_total"] if native else None,
            "open_count": native["open_count"] if native else None,
            "charged": native["charged"] if native else None,
            "spawn_headroom": native["spawn_headroom"] if native else None,
            "reusable_handles": len(native["reusable"]) if native else None,
            "overcommitted": native["overcommitted"] if native else None,
        },
    }


def summary(state, *, identity, epoch, generation, now, require_review=False, history=None, gaps=frozenset()):
    """Return bounded metadata only; no tokens, refs, prompts or result bodies."""
    _require(_number(now), "invalid clock")
    if state is None:
        return {"status": "absent", "revision": 0, "counts": None, "state_counts": {}, "ready_ids": [],
                "eligible_ids": [], "dispatchable_ids": [], "dispatchable_all_ids": [],
                "dispatchable_by_pool": {pool: [] for pool in _POOL_LIMITS}, "dispatchable_targets": [],
                "tasks": [], "tasks_truncated": False,
                "ids_truncated": False, "ready_ids_truncated": False, "eligible_ids_truncated": False,
                "dispatchable_ids_truncated": False, "dispatchable_all_ids_truncated": False,
                "dispatchable_targets_truncated": False,
                "shortfall": None, "blocked_reasons": {"queue_uninitialized": 1},
                "capacity_used": None, "worker_limit": WORKER_LIMIT, "admission_ready": False, "storage": None,
                **_pool_summary({"unknown": True, "workers": {}, "capacity": 0}, None, False)}
    validate(state, identity)
    tasks = state["tasks"]
    storage = _storage_budget(state)
    accounting, native, global_reason = _admission_context(state, epoch, generation, now, storage=storage)
    fresh = _fresh(state, epoch, generation, now)
    known = fresh and state["sealed"] is None
    review_due = require_review and not state.get("delivery") and not design_review_current(state, epoch, generation)
    admission = not review_due and global_reason is None and any(accounting["charged"][pool] < limit
                                              for pool, limit in _POOL_LIMITS.items())
    reasons, eligible, ready, dispatchable, details = Counter(), [], [], [], []
    targets, by_pool = [], {pool: [] for pool in _POOL_LIMITS}
    # Every projection spends from this one compatible batch. Review/planning
    # tasks cannot independently spend the same final managed or native slot.
    batch_charged = accounting["charged"].copy()
    batch_native = native["charged"] if native else 0
    reusable = list(native["reusable"]) if native else []
    ordered = sorted((task for task in tasks.values() if task["state"] == "queued"),
                     key=lambda item: (-item["spec"]["priority"], item["spec"]["id"]))
    definitions = _criterion_definitions(state)
    stale_outputs = _stale_dependency_outputs(state, ordered, definitions, history)
    short_buffer = sum(task["spec"]["kind"] == "coding" and
                       _readiness_reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps) is None
                       for task in ordered) < READY_TARGET
    if short_buffer:
        # Planning uses newly free capacity first; healthy running work is untouched.
        assigned = {item["result"]["payload"]["task_id"] for item in _records(state, "assign-planner")}
        ordered.sort(key=lambda item: item["spec"]["id"] not in assigned)
    planned = sum(task["spec"]["kind"] == "coding" for task in ordered)
    for task in ordered:
        spec = task["spec"]
        task_id, pool = spec["id"], _pool(spec)
        target = None
        readiness_reason = ("design_review_required" if review_due else
                            _readiness_reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps))
        launch_reason = "design_review_required" if review_due else _reason(state, task, epoch, generation, now, definitions, stale_outputs, gaps)
        if launch_reason is None:
            eligible.append(task_id)
        if readiness_reason is None and spec["kind"] == "coding":
            ready.append(task_id)
        if readiness_reason is None:
            launch_reason = global_reason or launch_reason
        if launch_reason is None:
            if accounting["charged"][pool] >= _POOL_LIMITS[pool]:
                launch_reason = "pool_capacity"
            elif any(_conflict(spec, tasks[selected]["spec"]) for selected in dispatchable):
                launch_reason = "queued_conflict"
            elif accounting["capacity"] + len(dispatchable) >= WORKER_LIMIT:
                launch_reason = "batch_capacity"
            elif batch_charged[pool] >= _POOL_LIMITS[pool]:
                launch_reason = "batch_pool_capacity"
            elif not reusable and batch_native >= native["limit_total"]:
                launch_reason = "batch_native_capacity"
            elif len(dispatchable) >= storage["claim_slots"]:
                launch_reason = "batch_storage_headroom"
            else:
                target = reusable.pop(0) if reusable else None
                batch_native += target is None
                batch_charged[pool] += 1
                dispatchable.append(task_id)
                by_pool[pool].append(task_id)
                targets.append({"task_id": task_id, "worker_id": target})
        if launch_reason is not None:
            reasons[launch_reason] += 1
        if len(details) < DETAIL_LIMIT:
            waiting = sorted(dep for dep in spec["depends_on"] if dep in stale_outputs or _dependency(state, dep)["state"] != "accepted")
            conflicting = sorted(other["spec"]["id"] for other in tasks.values()
                                 if other["state"] in _HELD and _conflict(spec, other["spec"]))
            details.append({
                "id": task_id, "kind": spec["kind"], "pool": pool, "execution_mode": _execution_mode(spec),
                "ready": readiness_reason is None if known else None,
                "dispatchable": launch_reason is None if known else None, "target_worker_id": target,
                "readiness_reason": readiness_reason, "launch_reason": launch_reason,
                "hold": spec["hold"],
                "prerequisite_reason": (_prerequisite_reason(state, task, stale_outputs)
                                        if readiness_reason == "held" else readiness_reason),
                "waiting_for": waiting[:DETAIL_LIMIT], "waiting_for_count": len(waiting),
                "waiting_for_truncated": len(waiting) > DETAIL_LIMIT,
                "conflicting_tasks": conflicting[:DETAIL_LIMIT], "conflicting_tasks_count": len(conflicting),
                "conflicting_tasks_truncated": len(conflicting) > DETAIL_LIMIT,
            })
    coding = [task_id for task_id in dispatchable if tasks[task_id]["spec"]["kind"] == "coding"]
    return {"status": "sealed" if state["sealed"] else "current" if fresh else "reconciliation_required",
            **({"delivery": deepcopy(state["delivery"])} if "delivery" in state else {}),
            "revision": state["revision"], "state_counts": dict(sorted(Counter(task["state"] for task in tasks.values()).items())),
            "counts": {"tasks": len(tasks), "eligible": len(eligible), "planned_coding": planned,
                       "ready_coding": len(ready) if known else None,
                       "dispatchable_coding": len(coding) if known else None,
                       "dispatchable_total": len(dispatchable) if known else None,
                       "dispatchable_planning": len(by_pool["planning"]) if known else None,
                       "dispatchable_implementation": len(by_pool["implementation"]) if known else None,
                       "target": READY_TARGET},
            "ready_ids": ready[:DETAIL_LIMIT], "eligible_ids": eligible[:DETAIL_LIMIT],
            "dispatchable_ids": coding[:DETAIL_LIMIT], "dispatchable_all_ids": dispatchable[:DETAIL_LIMIT],
            "dispatchable_by_pool": {pool: ids[:DETAIL_LIMIT] for pool, ids in by_pool.items()},
            "dispatchable_targets": targets[:DETAIL_LIMIT], "tasks": details,
            "tasks_truncated": len(ordered) > DETAIL_LIMIT,
            "ready_ids_truncated": len(ready) > DETAIL_LIMIT,
            "eligible_ids_truncated": len(eligible) > DETAIL_LIMIT,
            "dispatchable_ids_truncated": len(coding) > DETAIL_LIMIT,
            "dispatchable_all_ids_truncated": len(dispatchable) > DETAIL_LIMIT,
            "dispatchable_targets_truncated": len(targets) > DETAIL_LIMIT,
            "ids_truncated": any(len(items) > DETAIL_LIMIT for items in (eligible, ready, dispatchable)),
            "shortfall": max(0, READY_TARGET - len(ready)) if known else None,
            "blocked_reasons": dict(sorted(reasons.items())), "capacity_used": accounting["capacity"] if fresh else None,
            "worker_limit": WORKER_LIMIT, "admission_ready": admission, "storage": storage,
            "design_review_required": bool(review_due),
            "orchestration": orchestration_summary(state),
            **_pool_summary(accounting, native, fresh)}


def coordination_status(state, *, identity, epoch, generation, now, require_review=False, history=None, gaps=frozenset()):
    """Derive bounded advisory debt, never admission or canonical queue state.

    Fingerprints cover obligations rather than journal revisions: reconciliation
    and failed cycles must neither spam unchanged debt nor declare it resolved.
    """
    view = summary(state, identity=identity, epoch=epoch, generation=generation, now=now, require_review=require_review, history=history, gaps=gaps)
    debt = {"reconcile": False, "settle": [], "decide": [], "dispatch": [], "plan": [], "unblock": [], "lead": []}
    preparation_areas = set()
    if state is not None and state["sealed"] is None:
        accounting, native, reason = _admission_context(state, epoch, generation, now, storage=view["storage"])
        debt["reconcile"] = (not _fresh(state, epoch, generation, now) or native is None
                             or accounting["unknown"] or native["unknown"])
        if not debt["reconcile"]:
            decisions = _planning_decisions(state)
            closes = _records(state, "close-cycle")
            close = closes[-1]["result"] if closes else None
            current = (close and close["revision"] == state["revision"] and close["epoch"] == epoch
                       and close["generation"] == generation)
            assessed = close["payload"] if current else {}
            external = {hold["task_id"] for hold in assessed.get("external_tasks", [])}
            debt["lead"] = sorted((row["id"], digest(row)) for row in assessed.get("criterion_coverage", [])
                                  if row["disposition"] == "lead")
            debt["settle"] = sorted(task["attempts"][-1]["id"] for task in state["tasks"].values()
                                    if task["state"] in _HELD and task["attempts"][-1]["worker_id"]
                                    and accounting["workers"].get(task["attempts"][-1]["worker_id"]) == "quiescent"
                                    and task["attempts"][-1]["quiescence_floor"]["epoch"] == epoch
                                    and task["attempts"][-1]["quiescence_floor"]["generation"] == generation
                                    and state["roster"]["observed_at"] > task["attempts"][-1]["quiescence_floor"]["after"])
            debt["decide"] = sorted(
                task["attempts"][-1]["id"] for task_id, task in state["tasks"].items()
                if task["state"] == "proposed" and task_id not in external
                and decisions.get((task_id, task["attempts"][-1]["id"])) not in {"reject", "correct"})
            debt["decide"].extend(state["tasks"][task_id]["attempts"][-1]["id"]
                                  for task_id in _pending_planner_submissions(state))
            decided = {item["result"]["payload"]["proposal_id"] for item in _records(state, "decide-plan")}
            debt["decide"].extend(sorted(item["request_id"] for item in _records(state, "submit-plan")
                                         if item["request_id"] not in decided))
            debt["dispatch"] = view["dispatchable_all_ids"]
            opened = _records(state, "open-cycle")
            covered = _active_planning_areas(state)
            # A returned plan awaiting its decision still owns its area,
            # even after the worker task itself was accepted.
            pending_tasks = {item["result"]["payload"]["task_id"] for item in _records(state, "submit-plan")
                             if item["request_id"] not in decided}
            covered.update(item["result"]["payload"]["area_id"] for item in _records(state, "assign-planner")
                           if item["result"]["payload"]["task_id"] in pending_tasks)
            actions = closes[-1]["result"]["payload"]["actions"] if closes else []
            blockers = {item["id"][5:]: item for item in actions if item["id"].startswith("plan:")
                        and item["cause"] in _AREA_BLOCKER_CAUSES}
            eligible = set(opened[-1]["result"]["payload"]["eligible_areas"]) if opened else set()
            if view["shortfall"]:
                # Hold/retired-dependency review needs no free dispatch slot.
                # Fingerprint the cause, not journal revisions or private text.
                for task_id, task in sorted(state["tasks"].items()):
                    spec = task["spec"]
                    if task["state"] == "queued" and spec["kind"] == "coding" and task_id not in external:
                        retired = sorted(dep for dep in spec["depends_on"] if _dependency(state, dep)["state"] == "retired")
                        if spec["hold"] is not None or retired:
                            debt["unblock"].append(("task:" + task_id, digest({"spec": spec, "retired": retired})))
                debt["unblock"].extend(("plan:" + area, digest(blockers[area]))
                                       for area in sorted((eligible & blockers.keys()) - covered))
            if (opened and view["shortfall"] and reason is None
                    and accounting["charged"]["planning"] < PLANNING_LIMIT
                    and not any(task["state"] in _HELD and _execution_mode(task["spec"]) == "serial"
                                for task in state["tasks"].values())):
                # A lead-owned blocker can need delegated preparation even
                # though coding still waits. Preserve the blocker and assess
                # useful work; this is not a claim or permission to clear it.
                preparation_areas = {area for area in eligible - covered
                                     if area in blockers and blockers[area]["owner"] == "lead"}
                debt["plan"] = (sorted(eligible - covered - blockers.keys())
                                + sorted(preparation_areas))
                slots = min(PLANNING_LIMIT - accounting["charged"]["planning"],
                            WORKER_LIMIT - accounting["capacity"], len(native["reusable"]) + native["spawn_headroom"],
                            view["storage"]["claim_slots"])
                debt["plan"] = debt["plan"][:slots]
    if view.get("design_review_required"):
        debt["plan"] = []
        debt["lead"] = [("design-review", "review-assigned-design")]
    counts = {key: int(value) if type(value) is bool else len(value) for key, value in debt.items()}
    actions = {key: [] for key in ("settle", "decide", "dispatch", "plan", "lead", "unblock")}
    if state is not None and not debt["reconcile"]:
        # New results must not disappear behind historical debt sorted by ID.
        # Alternate newest and oldest within a category, then rotate categories.
        tasks = sorted((task for task in state["tasks"].values() if task["attempts"]),
                       key=lambda task: (task["attempts"][-1]["claimed_at"], task["spec"]["id"]), reverse=True)
        proposals = {item["result"]["payload"]["token"]: item for item in _records(state, "submit-plan")}
        assigned = {item["result"]["payload"]["task_id"] for item in _records(state, "assign-planner")}
        for task in tasks:
            attempt = task["attempts"][-1]
            task_id = task["spec"]["id"]
            if attempt["id"] in debt["settle"]:
                actions["settle"].append({"task_id": task_id, "operation": "settle"})
            if attempt["id"] in debt["decide"]:
                operation = "accept"
                if task["spec"]["kind"] == "planning" and attempt["id"] not in proposals:
                    operation = "submit-plan" if task_id in assigned else "review-retirement"
                actions["decide"].append({"task_id": task_id, "operation": operation})
            elif attempt["id"] in proposals and proposals[attempt["id"]]["request_id"] in debt["decide"]:
                actions["decide"].append({"task_id": task_id, "operation": "decide-plan"})
        actions["dispatch"] = [{"task_id": task, "operation": "claim"} for task in debt["dispatch"]]
        actions["plan"] = [{"task_id": area, "operation": (
            "prepare-unblock-plan" if area in preparation_areas else "assign-planner")}
            for area in debt["plan"]]
        actions["unblock"] = [{"task_id": target, "operation": "revisit-blocker"} for target, _ in debt["unblock"]]
        actions["lead"] = [{"task_id": criterion, "operation": (
            "review-assigned-design" if view.get("design_review_required") else "perform-lead-action")}
            for criterion, _ in debt["lead"]]
        for category in ("settle", "decide"):
            items = actions[category]
            if len(items) > 2:
                actions[category] = [items[0], items[-1], *items[1:-1]]
    next_actions = []
    for index in range(8):
        for items in actions.values():
            if index < len(items) and len(next_actions) < 8:
                next_actions.append(items[index])
    return {"counts": counts, "fingerprint": digest(debt), "next_actions": next_actions}


def _records(state, operation=None):
    return [receipt for receipt in receipts(state)
            if receipt["result"].get("status") == "orchestration_recorded"
            and (operation is None or receipt["result"]["operation"] == operation)]


def _evidence(value):
    _require(_reference(value["evidence_ref"]) and _matches(value["evidence_sha256"], _DIGEST),
             "invalid orchestration evidence")


def _actions(actions):
    _require(isinstance(actions, list), "invalid actions")
    _require(len(actions) <= 128, "action limit exceeded")
    ids = []
    for action in actions:
        _fields(action, {"id", "cause", "owner", "next_action_ref", "revisit_ref", "evidence_ref", "evidence_sha256"})
        _require(_matches(action["id"], _ACTION_ID) and _choice(action["cause"], _CAUSES)
                 and _matches(action["owner"], _WORKER) and _reference(action["next_action_ref"])
                 and _reference(action["revisit_ref"]), "invalid action obligation")
        _evidence(action)
        ids.append(action["id"])
    _require(len(ids) == len(set(ids)), "duplicate obligation")


def _contract(value):
    fields = {"spec", "acceptance_ref", "verification_ref", "frozen_inputs_ref", "owned_paths", "unit_ids"}
    if isinstance(value, dict) and "criterion_ids" in value:
        fields.add("criterion_ids")
        _unique(value["criterion_ids"], MAX_TASKS, lambda key: _matches(key, _ID))
        _require(value["criterion_ids"], "missing contract criteria")
    _fields(value, fields)
    _spec(value["spec"])
    _require(value["spec"]["kind"] == "coding" and all(_reference(value[key]) for key in
             ("acceptance_ref", "verification_ref", "frozen_inputs_ref")), "incomplete implementation contract")
    _unique(value["owned_paths"], 32, lambda path: _reference(path) and ":" not in path)
    _unique(value["unit_ids"], 64, lambda unit: _matches(unit, _ID))
    _require(value["owned_paths"] and value["unit_ids"] and value["spec"]["write_keys"],
             "implementation ownership missing")


def _operation_fields(operation, payload):
    fields = _OPERATIONS[operation]
    if operation == "put" and isinstance(payload, dict) and "objective_contract_sha256" in payload:
        _require(_matches(payload["objective_contract_sha256"], _DIGEST), "invalid objective scope binding")
        fields = fields | {"objective_contract_sha256"}
    # Older receipts remain replayable. Only an explicitly reviewed catalog
    # and its matching assessment qualify a new whole-scope stop.
    optional = {"open-cycle": "criterion_catalog", "close-cycle": "criterion_coverage"}.get(operation)
    if isinstance(payload, dict) and optional is not None and optional in payload:
        fields = fields | {optional}
        if operation == "close-cycle" and "external_tasks" in payload:
            fields = fields | {"external_tasks"}
        if operation == "close-cycle" and "acceptance_sha256" in payload:
            _require(_matches(payload["acceptance_sha256"], _DIGEST), "invalid objective acceptance digest")
            fields = fields | {"acceptance_sha256"}
        if operation == "open-cycle" and "retired_criteria" in payload:
            fields = fields | {"retired_criteria"}
    return fields


def _orchestration_payload(operation, payload):
    _fields(payload, _operation_fields(operation, payload))
    if operation == "assign-planner":
        _require(_matches(payload["task_id"], _ID) and _matches(payload["area_id"], _ID), "invalid planning area")
        _unique(payload["unit_ids"], 64, lambda unit: _matches(unit, _ID))
        _require(payload["unit_ids"], "missing acceptance units")
        _evidence(payload)
    elif operation == "submit-plan":
        _require(_matches(payload["task_id"], _ID) and _matches(payload["token"], _TOKEN), "invalid planner result")
        contracts = payload["contracts"]
        _require(isinstance(contracts, list) and len(contracts) <= 3, "planner batch exceeds bound")
        for contract in contracts:
            _contract(contract)
        _require(len({contract["spec"]["id"] for contract in contracts}) == len(contracts), "duplicate contract")
        _actions(payload["blockers"])
        _require(contracts or payload["blockers"], "empty planner result")
    elif operation == "decide-plan":
        _require(_matches(payload["proposal_id"], _TOKEN)
                 and _choice(payload["decision"], {"accept", "reject", "correct"}), "invalid planning decision")
        _evidence(payload)
    elif operation == "open-cycle":
        _require(_choice(payload["trigger"], {"start", "resume", "result", "dependency", "resource", "heartbeat", "before-wait"})
                 and (payload["heartbeat_token"] is None or _matches(payload["heartbeat_token"], _TOKEN))
                 and (payload["trigger"] == "heartbeat") == (payload["heartbeat_token"] is not None)
                 and _reference(payload["backlog_ref"]) and _matches(payload["backlog_sha256"], _DIGEST), "invalid cycle basis")
        _unique(payload["eligible_areas"], 64, lambda area: _matches(area, _ID))
        catalog = payload["unit_catalog"]
        _require(isinstance(catalog, list) and len(catalog) <= MAX_TASKS, "invalid unit catalog")
        for unit in catalog:
            _fields(unit, {"id", "definition_sha256"})
            _require(_matches(unit["id"], _ID) and _matches(unit["definition_sha256"], _DIGEST), "invalid unit definition")
        _require(len({unit["id"] for unit in catalog}) == len(catalog), "duplicate unit definition")
        if "criterion_catalog" in payload:
            criteria = payload["criterion_catalog"]
            units = {unit["id"] for unit in catalog}
            _require(isinstance(criteria, list) and 0 < len(criteria) <= MAX_RECEIPTS, "invalid criterion catalog")
            for row in criteria:
                _fields(row, {"id", "unit_id", "definition_sha256"})
                _require(_matches(row["id"], _ID) and _matches(row["unit_id"], _ID)
                         and _matches(row["definition_sha256"], _DIGEST), "invalid criterion definition")
            _require({row["unit_id"] for row in criteria} == units
                     and len({row["id"] for row in criteria}) == len(criteria), "incomplete criterion catalog")
            retired = payload.get("retired_criteria", [])
            _require(isinstance(retired, list) and len(retired) <= MAX_RECEIPTS, "invalid retired criteria")
            for row in retired:
                _fields(row, {"id", "evidence_ref", "evidence_sha256"})
                _require(_matches(row["id"], _ID), "invalid retired criterion")
                _evidence(row)
            _require(len({row["id"] for row in retired}) == len(retired), "duplicate retired criterion")
    else:
        _require(_matches(payload["cycle_id"], _TOKEN) and _reference(payload["report_ref"])
                 and _matches(payload["report_sha256"], _DIGEST), "invalid cycle report")
        _actions(payload["actions"])
        _require(isinstance(payload["resolved"], list) and len(payload["resolved"]) <= 128, "invalid resolutions")
        for resolved in payload["resolved"]:
            _fields(resolved, {"id", "evidence_ref", "evidence_sha256"})
            _require(_matches(resolved["id"], _ACTION_ID), "invalid resolution")
            _evidence(resolved)
        _require(len({item["id"] for item in payload["resolved"]}) == len(payload["resolved"]), "duplicate resolution")
        _require(isinstance(payload["units"], list) and len(payload["units"]) <= MAX_TASKS, "invalid acceptance units")
        for unit in payload["units"]:
            _fields(unit, {"id", "definition_sha256", "status", "evidence_ref", "evidence_sha256"})
            _require(_matches(unit["id"], _ID) and _matches(unit["definition_sha256"], _DIGEST)
                     and _choice(unit["status"], _UNIT_STATES), "invalid acceptance unit")
            _evidence(unit)
        _require(len({unit["id"] for unit in payload["units"]}) == len(payload["units"]), "duplicate acceptance unit")
        if "criterion_coverage" in payload:
            rows = payload["criterion_coverage"]
            _require(isinstance(rows, list) and 0 < len(rows) <= MAX_RECEIPTS, "invalid criterion coverage")
            for row in rows:
                _fields(row, {"id", "disposition", "owner", "next_action_ref", "revisit_ref",
                              "evidence_ref", "evidence_sha256"})
                _require(_matches(row["id"], _ID) and _matches(row["owner"], _WORKER)
                         and _choice(row["disposition"], {"verified", "task", "plan", "lead", "external"})
                         and _reference(row["next_action_ref"]) and _reference(row["revisit_ref"]),
                         "invalid criterion disposition")
                if row["disposition"] == "external":
                    _require(row["owner"].startswith("external:") and len(row["owner"]) > len("external:"),
                             "external prerequisite needs its owner")
                _evidence(row)
            _require(len({row["id"] for row in rows}) == len(rows), "duplicate criterion disposition")
            holds = payload.get("external_tasks", [])
            _require(isinstance(holds, list) and len(holds) <= MAX_TASKS, "invalid external task holds")
            for hold in holds:
                fields = {"task_id", "criterion_id"}
                if isinstance(hold, dict) and ("contract_sha256" in hold or "output_sha256" in hold):
                    fields |= {"contract_sha256", "output_sha256"}
                _fields(hold, fields)
                _require(_matches(hold["task_id"], _ID) and _matches(hold["criterion_id"], _ID),
                         "invalid external task hold")
                if "contract_sha256" in hold:
                    _require(all(_matches(hold[key], _DIGEST) for key in ("contract_sha256", "output_sha256")),
                             "invalid legacy task evidence")
            _require(len({hold["task_id"] for hold in holds}) == len(holds), "duplicate external task hold")


def _check_criterion_coverage(state, opened, payload):
    catalog = opened.get("criterion_catalog")
    rows = payload.get("criterion_coverage")
    if catalog is None and rows is None:
        return
    _require(catalog is not None and rows is not None, "criterion coverage is missing")
    criteria = {row["id"]: row["unit_id"] for row in catalog}
    definitions = {row["id"]: row["definition_sha256"] for row in catalog}
    _require(set(criteria) == {row["id"] for row in rows}, "criterion coverage is incomplete")
    unfinished = set()
    for row in rows:
        disposition = row["disposition"]
        if disposition != "verified":
            unfinished.add(criteria[row["id"]])
        if disposition == "plan":
            _require(row["next_action_ref"] in opened["eligible_areas"], "criterion planning area is missing")
        elif disposition == "task":
            task = state["tasks"].get(row["next_action_ref"])
            _require(task is not None and task["state"] in {"queued", "reserved", "running", "unknown", "proposed"},
                     "criterion task is missing or terminal")
            _require(task["spec"].get("criterion_pins", {}).get(row["id"]) == definitions[row["id"]],
                     "task does not own current criterion")
    _require(unfinished == {unit["id"] for unit in payload["units"] if unit["status"] != "complete"},
             "criterion coverage contradicts unit status")
    external = {row["id"] for row in rows if row["disposition"] == "external"}
    for hold in payload.get("external_tasks", []):
        task = state["tasks"].get(hold["task_id"])
        key = hold["criterion_id"]
        _require(key in external and task is not None and task["spec"]["kind"] in {"coding", "review"}
                 and (task["state"] == "proposed" or task["state"] == "queued" and task["spec"]["hold"] is not None),
                 "external task hold lacks a current prerequisite")
        pins = task["spec"].get("criterion_pins")
        if pins is None and task["state"] == "proposed":
            _require(hold.get("contract_sha256") == task["spec"]["contract_sha256"]
                     and hold.get("output_sha256") == task["result"]["evidence_sha256"],
                     "historical proposal needs original contract and output")
        else:
            _require("contract_sha256" not in hold and pins and pins.get(key) == definitions[key],
                     "task does not own current criterion")
    if any(action["id"] == "refill" and action["cause"] == "backlog_exhausted" for action in payload["actions"]):
        _require(all(row["disposition"] in {"verified", "external"} for row in rows),
                 "actionable criteria remain")
        external_tasks = {hold["task_id"] for hold in payload.get("external_tasks", [])}
        permitted_actions = {"refill", *("accept:" + key for key in external_tasks)}
        _require(all(task["state"] in {"accepted", "retired"} or key in external_tasks
                     for key, task in state["tasks"].items()), "undispositioned task remains")
        _require(not _pending_planner_submissions(state) and not orchestration_summary(state)["pending_acceptance"]
                 and all(action["id"] in permitted_actions for action in payload["actions"]),
                 "outstanding orchestration obligation remains")


def _orchestration_record(result, receipt):
    _fields(result, {"status", "revision", "operation", "epoch", "generation", "at", "payload", "evidence"})
    _require(_choice(result["operation"], _ORCHESTRATION) and result["revision"] == receipt["prior_revision"] + 1
             and _integer(result["revision"], 1) and _number(result["at"])
             and _matches(result["epoch"], _TOKEN) and _matches(result["generation"], _TOKEN), "invalid cycle receipt")
    _orchestration_payload(result["operation"], result["payload"])
    if result["operation"] == "close-cycle":
        evidence = result["evidence"]
        _fields(evidence, {"start_revision", "end_revision", "reconciled", "assigned", "decided", "accepted_tasks",
                           "dispatch_bindings", "pending_acceptance", "ready", "dispatchable", "failed"})
        _require(_integer(evidence["start_revision"], 1, result["revision"] - 1)
                 and evidence["end_revision"] == result["revision"] - 1
                 and _matches(evidence["reconciled"], _TOKEN) and type(evidence["failed"]) is bool
                 and _integer(evidence["ready"], 0, MAX_TASKS)
                 and _integer(evidence["dispatchable"], 0, MAX_TASKS), "invalid cycle evidence")
        for key in ("assigned", "decided"):
            _unique(evidence[key], MAX_RECEIPTS, lambda item: _matches(item, _TOKEN))
        for key in ("accepted_tasks", "pending_acceptance"):
            _unique(evidence[key], MAX_TASKS, lambda item: _matches(item, _ID))
        _require(isinstance(evidence["dispatch_bindings"], list)
                 and len(evidence["dispatch_bindings"]) <= MAX_TASKS, "invalid dispatch bindings")
        for binding in evidence["dispatch_bindings"]:
            _fields(binding, {"task_id", "token", "worker_id"})
            _require(_matches(binding["task_id"], _ID) and _matches(binding["token"], _TOKEN)
                     and _matches(binding["worker_id"], _WORKER), "invalid native binding")
    else:
        _require(result["evidence"] is None, "unexpected cycle evidence")


def orchestration_summary(state):
    decisions = {item["result"]["payload"]["proposal_id"] for item in _records(state, "decide-plan")}
    pending = [item["request_id"] for item in _records(state, "submit-plan") if item["request_id"] not in decisions]
    closes = _records(state, "close-cycle")
    closed = {item["result"]["payload"]["cycle_id"] for item in closes}
    opened = [item["request_id"] for item in _records(state, "open-cycle") if item["request_id"] not in closed]
    latest = closes[-1]["result"] if closes else None
    progress = None
    coverage = None
    if latest:
        counts = {status: sum(unit["status"] == status for unit in latest["payload"]["units"]) for status in sorted(_UNIT_STATES)}
        previous = closes[-2]["result"]["payload"]["units"] if len(closes) > 1 else None
        progress = {"counts": counts, "total": len(latest["payload"]["units"]),
                    "delta": {status: counts[status] - sum(unit["status"] == status for unit in previous)
                              for status in counts} if previous is not None else None}
        rows = latest["payload"].get("criterion_coverage")
        if rows:
            dispositions = Counter(row["disposition"] for row in rows)
            coverage = {key: dispositions[key] for key in ("verified", "task", "plan", "lead", "external")}
            coverage["total"] = len(rows)
    objective = None
    if (coverage and not opened and latest["revision"] == state["revision"] and
            design_review_current(state, state["epoch"], state["generation"])):
        objective = {"verified": coverage["verified"], "total": coverage["total"]}
    return {"pending_acceptance": len(pending), "pending_proposal_ids": pending[:DETAIL_LIMIT],
            "open_cycles": opened[:DETAIL_LIMIT], "last_cycle_revision": latest["revision"] if latest else None,
            "outstanding_actions": latest["payload"]["actions"][:DETAIL_LIMIT] if latest else [],
            "orchestration_failed": latest["evidence"]["failed"] if latest else None,
            "progress": progress, "criterion_coverage": coverage, "objective_progress": objective}


def _planning_decisions(state):
    proposals = {item["request_id"]: item["result"]["payload"] for item in _records(state, "submit-plan")}
    return {(proposals[item["result"]["payload"]["proposal_id"]]["task_id"],
             proposals[item["result"]["payload"]["proposal_id"]]["token"]): item["result"]["payload"]["decision"]
            for item in _records(state, "decide-plan") if item["result"]["payload"]["proposal_id"] in proposals}


def _retirement_planning_ready(state, task):
    """Disposition cannot erase a planner's actual delivery or decision debt."""
    task_id = task["spec"]["id"]
    proposals = [item for item in _records(state, "submit-plan")
                 if item["result"]["payload"]["task_id"] == task_id]
    decisions = _records(state, "decide-plan")
    decided = {}
    for proposal in proposals:
        matches = [item["result"]["payload"]["decision"] for item in decisions
                   if item["result"]["payload"]["proposal_id"] == proposal["request_id"]]
        if len(matches) != 1:
            return False
        decided[proposal["result"]["payload"]["token"]] = matches[0]
    if task["spec"]["kind"] != "planning":
        return not proposals
    assignments = [item for item in _records(state, "assign-planner")
                   if item["result"]["payload"]["task_id"] == task_id]
    if not assignments:
        return not proposals
    if len(assignments) != 1:
        return False
    if not task["attempts"]:
        return not proposals
    token = task["attempts"][-1]["id"]
    return (sum(item["result"]["payload"]["token"] == token for item in proposals) == 1
            and decided.get(token) in {"reject", "correct"})


def _pending_planner_submissions(state):
    assigned = {item["result"]["payload"]["task_id"] for item in _records(state, "assign-planner")}
    submitted = {(item["result"]["payload"]["task_id"], item["result"]["payload"]["token"])
                 for item in _records(state, "submit-plan")}
    return sorted(task_id for task_id, task in state["tasks"].items()
                  if task_id in assigned and task["spec"]["kind"] == "planning" and task["state"] == "accepted"
                  and (task_id, task["attempts"][-1]["id"]) not in submitted)


def _active_planning_areas(state, exclude=None):
    decisions = _planning_decisions(state)
    areas = set()
    for item in _records(state, "assign-planner"):
        assignment = item["result"]["payload"]
        if assignment["task_id"] == exclude:
            continue
        task = state["tasks"][assignment["task_id"]]
        last = task["attempts"][-1]["id"] if task["attempts"] else None
        if task["state"] in {"queued", *_HELD} or (task["state"] == "proposed"
                and decisions.get((assignment["task_id"], last)) not in {"reject", "correct"}) or (
                task["state"] == "accepted" and (assignment["task_id"], last) not in decisions):
            areas.add(assignment["area_id"])
    return areas


def _check_planning_area(state, task_id):
    assigned = [item["result"]["payload"]["area_id"] for item in _records(state, "assign-planner")
                if item["result"]["payload"]["task_id"] == task_id]
    _require(not assigned or assigned[0] not in _active_planning_areas(state, exclude=task_id),
             "planning area already assigned")


def _require_planning_coverage(state, opened, actions, epoch, generation, now):
    """An occupied planning slot does not explain other usable idle slots."""
    accounting, _, reason = _admission_context(state, epoch, generation, now)
    if (reason is not None or accounting["charged"]["planning"] >= PLANNING_LIMIT
            or any(task["state"] in _HELD and _execution_mode(task["spec"]) == "serial"
                   for task in state["tasks"].values())
            or actions["refill"]["cause"] == "orchestration_failure"):
        return
    # Admission already accounts for storage, managed/native slots, reusable
    # handles, resources and unknown obligations. An area label grants no launch.
    covered = set()
    for record in _records(state, "assign-planner"):
        assignment = record["result"]["payload"]
        task = state["tasks"][assignment["task_id"]]
        if (task["state"] == "running"
                and accounting["workers"].get(task["attempts"][-1]["worker_id"]) == "active"):
            covered.add(assignment["area_id"])
    for area in set(opened["payload"]["eligible_areas"]) - covered:
        blocker = actions.get("plan:" + area)
        _require(blocker is not None and blocker["cause"] in _AREA_BLOCKER_CAUSES,
                 "eligible planning area left unexplained")


def _replace_spec(task, spec, reason_ref, revision):
    task["replans"].append({"prior_spec_sha256": digest(task["spec"]), "reason_ref": reason_ref,
                            "revision": revision})
    task.update(spec=deepcopy(spec), state="queued", result=None)


def _resume_queue(value, request_id, now):
    # Require a new observation while retaining the previous worker inventory.
    value["context_started"] = max(value["context_started"], now)
    for task in value["tasks"].values():
        spec = task["spec"]
        if task["state"] != "queued" or spec["hold"] != "pause":
            continue
        # A full history on one task must not prevent unrelated work resuming.
        if len(task["replans"]) < MAX_REPLANS:
            _replace_spec(task, {**spec, "hold": None}, "resume/" + request_id, value["revision"])


def _assignment_basis(state, assignment_revision):
    for item in reversed(_records(state, "open-cycle")):
        if item["result"]["revision"] < assignment_revision:
            return item["result"]["payload"]
    return {}


def _apply_orchestration(value, operation, payload, request_id, epoch, generation, now, prior, history=None, gaps=frozenset()):
    _orchestration_payload(operation, payload)
    evidence = None
    if operation == "assign-planner":
        task = _task(value, payload)
        _require(task["spec"]["kind"] == "planning" and task["state"] == "queued", "planner is not queued")
        cycles = _records(value, "open-cycle")
        _require(_current_review(value, epoch, generation), "review the design on resume")
        _require(bool(cycles) and payload["area_id"] in cycles[-1]["result"]["payload"]["eligible_areas"]
                 and set(payload["unit_ids"]) <= {unit["id"] for unit in cycles[-1]["result"]["payload"]["unit_catalog"]},
                 "planning units outside frozen backlog")
        assignments = _records(value, operation)
        _require(not any(item["result"]["payload"]["task_id"] == payload["task_id"] for item in assignments),
                 "planner already assigned")
        _require(payload["area_id"] not in _active_planning_areas(value), "planning area already assigned")
    elif operation == "submit-plan":
        task = _task(value, payload)
        _require(bool(task["attempts"]) and task["attempts"][-1]["id"] == payload["token"], "stale planner attempt")
        attempt = task["attempts"][-1]
        _require(task["spec"]["kind"] == "planning" and task["state"] in {"proposed", "accepted"}
                 and attempt["state"] == "proposed", "planner result is not reconciled")
        # Older accepted outputs may still owe delivery. Append a proposal
        # through this same owner without reopening or reaccepting the task.
        if task["state"] == "accepted":
            _require(task["result"]["output_sha256"] == attempt["result"]["evidence_sha256"],
                     "accepted planner output changed")
        assignments = [item for item in _records(value, "assign-planner")
                       if item["result"]["payload"]["task_id"] == payload["task_id"]]
        _require(len(assignments) == 1 and not any(item["result"]["payload"]["token"] == payload["token"]
                 for item in _records(value, operation)), "missing assignment or duplicate planner delivery")
        units = assignments[0]["result"]["payload"]["unit_ids"]
        _require(all(set(contract["unit_ids"]) <= set(units) for contract in payload["contracts"]), "planner exceeded assigned units")
        cycle = _assignment_basis(value, assignments[0]["result"]["revision"])
        if cycle and "criterion_catalog" in cycle:
            for contract in payload["contracts"]:
                allowed = {row["id"] for row in cycle["criterion_catalog"] if row["unit_id"] in contract["unit_ids"]}
                _require(bool(contract.get("criterion_ids")) and set(contract["criterion_ids"]) <= allowed,
                         "contract criteria exceed assigned scope")
    elif operation == "decide-plan":
        proposals = [item for item in _records(value, "submit-plan") if item["request_id"] == payload["proposal_id"]]
        _require(len(proposals) == 1 and not any(item["result"]["payload"]["proposal_id"] == payload["proposal_id"]
                 for item in _records(value, operation)), "proposal missing or already decided")
        proposal = proposals[0]["result"]["payload"]
        planner = value["tasks"][proposal["task_id"]]
        _require(planner["attempts"][-1]["id"] == proposal["token"], "planner proposal superseded")
        if payload["decision"] == "accept":
            _require_fresh(value, epoch, generation, now)
            _require(_current_review(value, epoch, generation), "review the design on resume")
            _require(planner["state"] == "accepted", "planner output requires explicit acceptance")
            definitions = _criterion_definitions(value)
            _require(not _stale_dependency_outputs(value, [planner], definitions, history),
                     "planner dependency criteria changed; review the proposal")
            assignments = [item for item in _records(value, "assign-planner")
                           if item["result"]["payload"]["task_id"] == proposal["task_id"]]
            assigned = _assignment_basis(value, assignments[0]["result"]["revision"]) if assignments else {}
            original = {row["id"]: row["definition_sha256"] for row in assigned.get("criterion_catalog", [])}
            if definitions and proposal["blockers"]:
                units = set(assignments[0]["result"]["payload"]["unit_ids"]) if assignments else set()
                previous_scope = {row["id"]: row["definition_sha256"] for row in assigned.get("criterion_catalog", [])
                                  if row["unit_id"] in units}
                latest = _records(value, "open-cycle")[-1]["result"]["payload"]
                current_scope = {row["id"]: row["definition_sha256"] for row in latest["criterion_catalog"]
                                 if row["unit_id"] in units}
                _require(previous_scope and current_scope == previous_scope, "planner criteria changed; review the proposal")
            for contract in proposal["contracts"]:
                spec = deepcopy(contract["spec"])
                if definitions:
                    keys = contract.get("criterion_ids")
                    _require(keys and all(key in definitions and definitions[key] == original.get(key)
                                          for key in keys), "planner criteria changed; review the proposal")
                    pins = {key: definitions[key] for key in keys}
                    _require(spec.get("criterion_pins", pins) == pins, "contract criterion pins changed")
                    spec["criterion_pins"] = pins
                _require(spec["id"] not in value["tasks"] and _historical(value, history, "tasks", spec["id"]) is None
                         and spec["base_id"] == value["roster"]["base_id"],
                         "planner contract conflicts or is stale")
                value["tasks"][spec["id"]] = {"spec": spec, "state": "queued", "attempts": [], "result": None, "replans": []}
            _resolve_dependencies(value, history)
            _graph(value["tasks"], value.get("dependencies"))
    elif operation == "open-cycle":
        previous = _records(value, operation)
        removed = set()
        if previous:
            last = previous[-1]["result"]["payload"]
            if not _current_review(value, epoch, generation):
                _require(payload["trigger"] == "resume" and "criterion_catalog" in payload, "review the design on resume")
            old_catalog = last.get("criterion_catalog")
            first_review = old_catalog is None and not last["unit_catalog"] and "criterion_catalog" in payload
            changed_review = old_catalog is not None and (
                old_catalog != payload.get("criterion_catalog") or last["unit_catalog"] != payload["unit_catalog"])
            if first_review or changed_review:
                _require("criterion_catalog" in payload and payload["trigger"] == "resume"
                         and (first_review or payload["backlog_sha256"] != last["backlog_sha256"]),
                         "criterion catalog revision requires quiescent reviewed resume")
                require_delivery_quiescence(value, epoch, generation, now)
                accounting = _accounting(value)
                native = _native_context(value, accounting, epoch, generation, now)
                _require(native and not native["unknown"] and not accounting["unknown"],
                         "criterion revision needs fresh native capacity")
                current = {row["id"]: row["unit_id"] for row in payload["criterion_catalog"]}
                removed = {row["id"] for row in old_catalog or []} - current.keys()
                _require(all(row["id"] in removed or current[row["id"]] == row["unit_id"]
                             for row in old_catalog or []), "criterion moved outside its frozen unit")
                _require(not any(removed.intersection(task["spec"].get("criterion_pins", {}))
                                 for task in value["tasks"].values() if task["state"] not in {"accepted", "retired"}),
                         "removed criterion still owns unfinished tasks")
            else:
                _require(payload["unit_catalog"] == last["unit_catalog"], "acceptance scope changed")
        _require(removed == {row["id"] for row in payload.get("retired_criteria", [])},
                 "removed criteria need explicit retirement evidence")
        closed = {item["result"]["payload"]["cycle_id"] for item in _records(value, "close-cycle")}
        _require(not any(item["request_id"] not in closed and item["result"]["epoch"] == epoch
                         and item["result"]["generation"] == generation for item in _records(value, operation)), "cycle already open")
        if payload["trigger"] == "resume":
            _resume_queue(value, request_id, now)
    else:
        opens = [item for item in _records(value, "open-cycle") if item["request_id"] == payload["cycle_id"]]
        _require(len(opens) == 1 and not any(item["result"]["payload"]["cycle_id"] == payload["cycle_id"]
                 for item in _records(value, operation)), "cycle missing or already closed")
        opened = opens[0]["result"]
        _require(opened["epoch"] == epoch and opened["generation"] == generation, "stale cycle")
        _require_fresh(value, epoch, generation, now)
        _require(value["roster"]["observed_at"] >= opened["at"], "cycle reconciliation missing")
        changes = [item for item in receipts(value) if item["result"]["revision"] > opened["revision"]]
        _require(any(item["result"]["status"] == "reconciled"
                     and item["result"]["observation_id"] == value["roster"]["observation_id"]
                     for item in changes), "cycle reconciliation missing")
        # Projection uses the predecessor's valid receipt sequence, before this new receipt exists.
        view = summary(prior, identity=prior["identity"], epoch=epoch, generation=generation, now=now, history=history, gaps=gaps)
        _require(view["counts"] is not None and view["counts"]["ready_coding"] is not None, "cycle observations unknown")
        actions = {action["id"]: action for action in payload["actions"]}
        decisions = _planning_decisions(value)
        pending = [task_id for task_id, task in value["tasks"].items() if task["state"] == "proposed"
                   and decisions.get((task_id, task["attempts"][-1]["id"])) not in {"reject", "correct"}]
        for task_id in pending:
            _require("accept:" + task_id in actions and actions["accept:" + task_id]["cause"] == "acceptance_overdue",
                     "unprocessed completion missing obligation")
        for task_id in _pending_planner_submissions(value):
            _require("submit:" + task_id in actions
                     and actions["submit:" + task_id]["cause"] != "acceptance_overdue",
                     "planner submission missing delivery obligation")
        decided = {item["result"]["payload"]["proposal_id"] for item in _records(value, "decide-plan")}
        for proposal_id in (item["request_id"] for item in _records(value, "submit-plan") if item["request_id"] not in decided):
            _require("proposal:" + proposal_id in actions, "planner decision missing obligation")
        if actions.get("refill", {}).get("cause") == "backlog_exhausted":
            _require(not opened["payload"]["eligible_areas"], "eligible backlog remains")
            _require(bool(opened["payload"].get("criterion_catalog")) and bool(payload.get("criterion_coverage")),
                     "whole-scope coverage required for exhaustion")
        if actions.get("refill", {}).get("cause") == "criterion_work":
            _require(any(row["disposition"] in {"task", "plan", "lead"} for row in payload.get("criterion_coverage", [])),
                     "refill needs a current criterion action")
        if view["shortfall"]:
            _require("refill" in actions, "ready shortfall missing obligation")
            cause = actions["refill"]["cause"]
            if cause == "scope_review":
                _require(not opened["payload"]["eligible_areas"] and "criterion_catalog" not in opened["payload"],
                         "scope review already has an assessed backlog")
            if cause == "planning_underway":
                assigned = {item["result"]["payload"]["task_id"] for item in _records(value, "assign-planner")}
                workers = {worker["id"]: worker["state"] for worker in value["roster"]["workers"]}
                _require(any(task_id in assigned and task["state"] == "running"
                             and workers.get(task["attempts"][-1]["worker_id"]) == "active" for task_id, task in value["tasks"].items()),
                         "refill planning is absent")
            if cause == "capacity":
                pools = view["pools"]
                native = view["native_capacity"]
                _require(pools["planning"]["charged"] is not None and pools["planning"]["charged"] >= PLANNING_LIMIT
                         or native.get("charged") is not None and native["charged"] >= native["limit_total"]
                         and native["reusable_handles"] == 0,
                         "capacity shortfall is not observed")
            if cause == "resources":
                _require(not value["roster"]["resources_ready"], "resource shortfall is not observed")
            if cause == "storage":
                _require(view["storage"]["claim_slots"] == 0, "storage shortfall is not observed")
            if cause == "dependency":
                _require("dependency_criterion_changed" in view["blocked_reasons"] or
                         any(task["state"] == "queued" and any(_dependency(value, dep)["state"] != "accepted"
                             for dep in task["spec"]["depends_on"]) for task in value["tasks"].values()),
                         "dependency shortfall is not observed")
            if cause == "acceptance_overdue":
                _require(bool(pending), "acceptance shortfall is not observed")
            if cause == "unknown":
                _require(view["native_capacity"]["limit_total"] is None or view["pools"]["planning"]["charged"] is None,
                         "unknown shortfall contradicts admission")
            _require(cause != "correction_required", "refill needs a verified cause")
            _require_planning_coverage(prior, opened, actions, epoch, generation, now)
        for item in changes:
            if item["result"].get("operation") == "decide-plan" and item["result"]["payload"]["decision"] == "correct":
                _require("correct:" + item["result"]["payload"]["proposal_id"] in actions, "correction missing obligation")
        if view["counts"]["dispatchable_total"]:
            _require("dispatch" in actions and actions["dispatch"]["cause"] == "orchestration_failure",
                     "dispatchable work left unexplained")
        prior_actions = set(outstanding_actions(value))
        resolved = {item["id"] for item in payload["resolved"]}
        _require(not resolved.intersection(actions) and resolved <= prior_actions
                 and prior_actions <= set(actions) | resolved, "unfinished actions were lost")
        _require({unit["id"]: unit["definition_sha256"] for unit in opened["payload"]["unit_catalog"]}
                 == {unit["id"]: unit["definition_sha256"] for unit in payload["units"]}, "acceptance scope changed")
        _check_criterion_coverage(value, opened["payload"], payload)
        bindings = []
        for item in changes:
            if item["result"]["status"] != "running":
                continue
            task_id = item["result"]["task_id"]
            claims = [prior_item["result"] for prior_item in receipts(value)
                      if prior_item["result"].get("status") == "reserved"
                      and prior_item["result"].get("task_id") == task_id
                      and prior_item["result"]["revision"] < item["result"]["revision"]]
            _require(bool(claims), "native binding lacks reservation")
            attempt = next(attempt for attempt in value["tasks"][task_id]["attempts"] if attempt["id"] == claims[-1]["token"])
            _require(attempt["worker_id"] is not None, "native binding missing")
            bindings.append({"task_id": task_id, "token": attempt["id"], "worker_id": attempt["worker_id"]})
        evidence = {"start_revision": opened["revision"], "end_revision": prior["revision"],
                    "reconciled": value["roster"]["observation_id"],
                    "assigned": [item["request_id"] for item in changes if item["result"].get("operation") == "assign-planner"],
                    "decided": [item["request_id"] for item in changes if item["result"].get("operation") == "decide-plan"],
                    "accepted_tasks": [item["result"]["task_id"] for item in changes if item["result"]["status"] == "accepted"],
                    "dispatch_bindings": bindings, "pending_acceptance": pending,
                    "ready": view["counts"]["ready_coding"], "dispatchable": view["counts"]["dispatchable_total"],
                    "failed": any(action["cause"] in {"orchestration_failure", "acceptance_overdue"} for action in payload["actions"])}
    return {"status": "orchestration_recorded", "revision": value["revision"], "operation": operation,
            "epoch": epoch, "generation": generation, "at": now, "payload": deepcopy(payload), "evidence": evidence}


VOLUNTARY_REASONS = {
    "first_cycle": "Review the assigned design and open the first dispatch cycle.",
    "unassessed": "Reconcile the queue and assess each accepted criterion before stopping.",
    "stale_cycle": "Refresh the worker roster and native capacity, then assess the current design review.",
    "open_review": "Use open-cycle to assess what remains against the current design review.",
    "review_scope": ("Assess the open cycle. Decide worker results and dispatch eligible work as slots open. "
                     "Check planning and integration, record outstanding holds, and submit close-cycle with "
                     "current criterion coverage."),
    "legacy": "Review the assigned design and attach current criterion coverage to a dispatch cycle.",
    "stale_roster": "Refresh the worker roster and native capacity before a voluntary stop.",
    "workers": "Wait on the owned workers and reconcile their results.",
    "dispatch": "Dispatch the next compatible ready assignment.",
    "task": "Reconcile and dispatch the outstanding task.",
    "plan": "Assign planning for the uncovered acceptance criterion.",
    "lead": "Perform the recorded lead action for the unfinished criterion.",
    "settle": "Settle outstanding planner results, corrections and coordination failures.",
    "delivery": "Complete the delivery preparation and record the frozen handoff.",
    "final_delivery": "Finish the authorized local delivery and release the verified candidate.",
    "remaining": "Reassess unfinished queue tasks and record the next action or external prerequisite.",
}


def voluntary_stop(state, *, identity, epoch, generation, now, history=None, gaps=frozenset()):
    """Return one fixed next action, or None for an evidenced, quiescent end."""
    if state is None:
        return VOLUNTARY_REASONS["first_cycle"]
    validate(state, identity)
    if state["sealed"] is not None or state.get("delivery", {}).get("phase") == "DELIVERING":
        return None
    if "delivery" in state:
        return VOLUNTARY_REASONS["delivery"]
    closes = _records(state, "close-cycle")
    if not closes:
        return VOLUNTARY_REASONS["unassessed"]
    close = closes[-1]["result"]
    if (close["epoch"] != epoch or close["generation"] != generation
            or close["revision"] != state["revision"]):
        return VOLUNTARY_REASONS["stale_cycle"]
    rows = close["payload"].get("criterion_coverage")
    if not rows:
        return VOLUNTARY_REASONS["legacy"]
    view = summary(state, identity=identity, epoch=epoch, generation=generation, now=now, history=history, gaps=gaps)
    if (view["native_capacity"]["charged"] is None or view["native_capacity"]["overcommitted"]
            or any(pool["charged"] is None for pool in view["pools"].values())):
        return VOLUNTARY_REASONS["stale_roster"]
    if view["total_charged"] > LEAD_COUNT:
        return VOLUNTARY_REASONS["workers"]
    if view["counts"]["dispatchable_total"]:
        return VOLUNTARY_REASONS["dispatch"]
    for row in rows:
        if row["disposition"] in {"task", "plan", "lead"}:
            return VOLUNTARY_REASONS[row["disposition"]]
    external_tasks = {hold["task_id"] for hold in close["payload"].get("external_tasks", [])}
    if (set(close["evidence"]["pending_acceptance"]) - external_tasks or _pending_planner_submissions(state)
            or orchestration_summary(state)["pending_acceptance"]
            or any(action["cause"] in {"orchestration_failure", "correction_required"}
                   for action in close["payload"]["actions"])):
        return VOLUNTARY_REASONS["settle"]
    if any(task["state"] not in {"accepted", "retired"} and key not in external_tasks
           for key, task in state["tasks"].items()):
        return VOLUNTARY_REASONS["remaining"]
    if not any(action["id"] == "refill" and action["cause"] == "backlog_exhausted"
               for action in close["payload"]["actions"]):
        return VOLUNTARY_REASONS["unassessed"]
    if all(row["disposition"] == "verified" for row in rows) and not close["payload"].get("acceptance_sha256"):
        return VOLUNTARY_REASONS["lead"]
    return None


def cycle_for_ack(state, identity, epoch, generation, token, cycle_id, *, replay=False):
    validate(state, identity)
    matches = [item for item in _records(state, "close-cycle") if item["request_id"] == cycle_id]
    _require(len(matches) == 1, "completed cycle required")
    close = matches[0]["result"]
    opens = [item for item in _records(state, "open-cycle") if item["request_id"] == close["payload"]["cycle_id"]]
    _require(len(opens) == 1 and opens[0]["result"]["payload"]["heartbeat_token"] == token
             and close["epoch"] == epoch and close["generation"] == generation
             and (replay or close["revision"] == state["revision"]), "cycle acknowledgment is stale")
    return close


def _task(state, payload):
    _require(_matches(payload.get("task_id"), _ID) and payload["task_id"] in state["tasks"], "unknown task")
    return state["tasks"][payload["task_id"]]


def _current_attempt(task, payload):
    _require(task["state"] in _HELD and bool(task["attempts"])
             and _matches(payload.get("token"), _TOKEN)
             and task["attempts"][-1]["id"] == payload["token"], "stale attempt")
    return task["attempts"][-1]


def _require_fresh(state, epoch, generation, now):
    _require(_fresh(state, epoch, generation, now), "roster reconciliation required")


def require_delivery_quiescence(state, epoch, generation, now):
    """Check the same current observation at freeze, inactive recovery and seal."""
    _require_fresh(state, epoch, generation, now)
    _require(_capacity(state) == 0 and all(w["state"] == "quiescent" for w in state["roster"]["workers"])
             and not any(task["state"] in _HELD for task in state["tasks"].values()),
             "handoff quiescence unconfirmed")


def milestone_complete(state):
    """Only the latest assessed catalog can qualify final closure."""
    closes = _records(state, "close-cycle")
    opens = _records(state, "open-cycle")
    if not closes or not opens:
        return False
    close = closes[-1]["result"]["payload"]
    rows = close.get("criterion_coverage", [])
    return (close["cycle_id"] == opens[-1]["request_id"] and bool(rows)
            and bool(close.get("acceptance_sha256"))
            and all(row["disposition"] == "verified" for row in rows)
            and all(task["state"] in {"accepted", "retired"} for task in state["tasks"].values())
            and not _pending_planner_submissions(state)
            and not orchestration_summary(state)["pending_acceptance"])


def relocate_paused(source, identity):
    """Change only the storage identity of a quiescent, manually paused queue."""
    original = source["identity"]
    validate(source, original)
    _require(original["session_id"] == identity["session_id"] and original["root"] != identity["root"]
             and source["sealed"] is None and not source.get("delivery")
             and _capacity(source) == 0
             and not any(task["state"] in _HELD for task in source["tasks"].values()),
             "paused relocation requires an unsealed quiescent queue outside delivery")
    value = deepcopy(source)
    if value["version"] == 2:
        value["history"]["family"].setdefault("origin_root", original["root"])
        value["history"].setdefault("checkpoint_root", original["root"])
    value["identity"] = dict(identity)
    validate(value, identity)
    _require(len(storage_encoded(value)) <= MAX_BYTES and len(encoded(value)) <= MAX_LOGICAL_BYTES,
             "queue storage exhausted")
    return value


def restore_milestone(source, identity, snapshot, key, *, source_root=None):
    """Commit-owner-only transition. A normal handoff stays irreversible."""
    original = source_root or identity["root"]
    validate(source, {"root": original, "session_id": snapshot["source_session"]})
    _require(_matches(key, _DIGEST) and source["sealed"] is not None
             and source["sealed"]["handoff_ref"] == "milestone/" + key
             and source["revision"] == snapshot["source_revision"] < MAX_REVISION,
             "invalid milestone seal")
    value = deepcopy(source)
    value.pop("delivery", None)
    if value["version"] == 2 and identity["root"] != original:
        value["history"]["family"].setdefault("origin_root", original)
        value["history"].setdefault("checkpoint_root", original)
    value.update(identity=identity, roster=None, sealed=None, revision=source["revision"] + 1,
                 lineage={**snapshot, "ownership_ref": "milestone/" + key})
    value["receipts"].append({"request_id": key[:32], "digest": digest(value["lineage"]),
                              "expected_revision": source["revision"], "prior_revision": source["revision"],
                              "result": {"status": "adopted", "revision": value["revision"]}})
    validate(value, identity)
    _require(len(storage_encoded(value)) <= MAX_BYTES and len(encoded(value)) <= MAX_LOGICAL_BYTES,
             "queue storage exhausted")
    return value


def apply(state, request, *, expected_revision, identity, epoch, generation, now,
          generation_started=0.0, active=True, token_factory=lambda: uuid.uuid4().hex, adopted=None,
          history=None, archive=None, relocated_boundary=False, gaps=frozenset()):
    """Return a new snapshot and receipt. Never mutate caller objects or dispatch."""
    _require(_integer(expected_revision) and _matches(epoch, _TOKEN)
             and _matches(generation, _TOKEN) and _number(now)
             and _number(generation_started) and generation_started <= now
             and type(active) is bool, "invalid operation binding")
    _fields(request, {"request_id", "operation", "payload"})
    operation, payload = request["operation"], request["payload"]
    _require(_matches(request["request_id"], _TOKEN) and isinstance(operation, str), "invalid operation")
    request_bytes = encoded(request)
    _require(len(request_bytes) <= MAX_BYTES, "request storage exhausted")
    request_digest = hashlib.sha256(request_bytes).hexdigest()
    if state is not None:
        validate(state, identity)
        for receipt in receipts(state):
            if receipt["request_id"] == request["request_id"]:
                _require(receipt["digest"] == request_digest and receipt["expected_revision"] == expected_revision,
                         "changed replay")
                result = {**deepcopy(receipt["result"]), "replayed": True, "dispatch_allowed": False}
                return deepcopy(state), result
        found = _historical(state, history, "requests", request["request_id"])
        if found is not None:
            receipt = found["value"]
            _require(receipt["digest"] == request_digest and receipt["expected_revision"] == expected_revision,
                     "changed replay")
            return deepcopy(state), {**deepcopy(receipt["result"]), "replayed": True, "dispatch_allowed": False}
        _require(state["sealed"] is None, "queue sealed")
    # Historical byte-identical receipts remain readable even when a new
    # operation schema has narrowed. Every new mutation uses only today's shape.
    _require(operation in _OPERATIONS, "invalid operation")
    # A revoked preparation cannot claim or accept work. Its existing seal
    # operation must bind the lead's review and preserve all unfinished debt.
    recovered_seal = (not active and operation == "seal" and state is not None
                      and state.get("delivery", {}).get("phase") == "PREPARING_DELIVERY")
    _fields(payload, _operation_fields(operation, payload) | ({"drafts_sha256"} if recovered_seal else set()))
    # Exact receipts above remain readable after interruption, including a lost
    # claim response. They never rewrite state or grant a second native launch.
    # New inactive operations are limited to existing obligation cleanup.
    _require(active or state is not None and operation in {"reconcile", "bind", "settle", "seal"},
             "inactive queue permits recovery only")
    if relocated_boundary:
        _require(not active and operation == "reconcile" and payload["complete"] is True,
                 "relocated recovery requires a complete fresh roster")
    prior_revision = state["revision"] if state else 0
    _require(expected_revision == prior_revision and prior_revision < MAX_REVISION, "stale queue revision")
    revision = prior_revision + 1
    result = {"status": "applied", "revision": revision}
    if state is None:
        _require(operation in {"put", "adopt"}, "queue missing")
        if operation == "adopt":
            _require(isinstance(adopted, dict) and set(adopted) == {"state", "sha256"}, "handoff source missing")
            source = adopted["state"]
            source_identity = {"root": identity["root"], "session_id": payload["source_session"]}
            validate(source, source_identity)
            _require(payload["source_session"] != identity["session_id"] and source["sealed"] is not None
                     and not source["sealed"]["handoff_ref"].startswith("milestone/")
                     and _integer(payload["source_revision"], 1) and source["revision"] == payload["source_revision"]
                     and _matches(payload["source_sha256"], _DIGEST) and adopted["sha256"] == payload["source_sha256"]
                     and _reference(payload["ownership_ref"]), "invalid sealed handoff")
            value = deepcopy(source)
            # Preserve the receipt sequence as well as every task and attempt.
            # A new owner continues the logical queue revision rather than resets it.
            revision = source["revision"] + 1
            _require(revision <= MAX_REVISION, "queue revision exhausted")
            value.update(identity=deepcopy(identity), roster=None, sealed=None, lineage=deepcopy(payload),
                         context_started=generation_started)
            result.update(status="adopted", revision=revision)
        else:
            _require(_matches(payload["objective_sha256"], _DIGEST) and _matches(payload["plan_sha256"], _DIGEST)
                     and payload["prior_queue"] is None, "predecessor reconciliation required")
            value = {"version": 1, "identity": deepcopy(identity), "objective_sha256": payload["objective_sha256"],
                     "plan_sha256": payload["plan_sha256"], "revision": 0, "epoch": epoch, "generation": generation,
                     "context_started": generation_started, "roster": None, "tasks": {},
                     "receipts": [], "sealed": None, "lineage": None}
            if "objective_contract_sha256" in payload:
                value["objective_contract_sha256"] = payload["objective_contract_sha256"]
    else:
        _require(operation != "adopt", "destination queue exists")
        value = deepcopy(state)
    if relocated_boundary or value["epoch"] != epoch or value["generation"] != generation:
        # Inactive cleanup cannot revive a timer just to obtain a new clock
        # origin. Its first current-epoch mutation establishes a recovery floor;
        # a subsequent native observation must occur strictly after that floor.
        value["context_started"] = generation_started if active else now
    value.update(epoch=epoch, generation=generation, revision=revision)
    if recovered_seal:
        _require(_matches(payload["drafts_sha256"], _DIGEST), "missing recovery review")
        value["delivery"].update(phase="DELIVERING", drafts_sha256=payload["drafts_sha256"])
    _delivery_guard(value, operation, payload)
    if operation == "prepare-delivery":
        _unique(payload["planners"], 4, lambda name: _matches(name, _ID))
        _require(all(name not in value["tasks"] and not _historical(value, history, "tasks", name)
                     for name in payload["planners"]), "use distinct delivery planners")
        value["delivery"] = {**deepcopy(payload), "phase": "PREPARING_DELIVERY", "drafts_sha256": None}
    elif operation in {"freeze-delivery", "refresh-delivery"}:
        require_delivery_quiescence(value, epoch, generation, now)
        # A failed attempt remains visible. The lead covers it in the bound review.
        _require(all(name not in value["tasks"] or value["tasks"][name]["state"] in
                     {"accepted", "retired", "failed", "cancelled"}
                     for name in value["delivery"]["planners"]), "unreviewed delivery planner")
        value["delivery"].update(phase="DELIVERING", drafts_sha256=payload["drafts_sha256"])
    elif operation == "put":
        _require("objective_contract_sha256" not in payload or
                 payload["objective_contract_sha256"] == value.get("objective_contract_sha256"),
                 "objective scope cannot change")
        _require(payload["objective_sha256"] == value["objective_sha256"]
                 and _matches(payload["plan_sha256"], _DIGEST) and payload["prior_queue"] is None
                 and isinstance(payload["tasks"], list) and len(payload["tasks"]) <= MAX_TASKS, "invalid refill")
        seen = set()
        for spec in payload["tasks"]:
            _spec(spec)
            _require(spec["id"] not in seen, "duplicate task")
            seen.add(spec["id"])
            prior = value["tasks"].get(spec["id"])
            if prior is not None:
                _require(prior["spec"] == spec, "task requires explicit replan")
            else:
                archived = _historical(value, history, "tasks", spec["id"])
                if archived is not None:
                    _require(archived["value"]["task"]["spec"] == spec, "archived task identity changed")
                else:
                    value["tasks"][spec["id"]] = {"spec": deepcopy(spec), "state": "queued", "attempts": [], "result": None, "replans": []}
        value["plan_sha256"] = payload["plan_sha256"]
        _resolve_dependencies(value, history)
        _graph(value["tasks"], value.get("dependencies"))
    elif operation == "reconcile":
        roster = {**deepcopy(payload), "epoch": epoch, "generation": generation}
        _roster(roster)
        _require(generation_started <= roster["observed_at"] <= now
                 and now - roster["observed_at"] <= FRESH_SECONDS, "stale roster observation")
        prior_roster = value["roster"]
        _require(not prior_roster or prior_roster["observation_id"] != roster["observation_id"]
                 or prior_roster == roster, "changed observation")
        _require(not prior_roster or prior_roster["epoch"] != epoch or prior_roster["generation"] != generation
                 or roster["observed_at"] >= prior_roster["observed_at"], "regressing observation")
        observed_ids = {worker["id"] for worker in roster["workers"]}
        if prior_roster:
            # Disappearance from native inventory is not proof that a worker's
            # descendants or owned jobs ended, including workers predating this
            # queue. Retain that uncertainty until the lead attests quiescence.
            roster["workers"].extend({"id": worker["id"], "state": "unknown"}
                                     for worker in prior_roster["workers"]
                                     if worker["state"] != "quiescent" and worker["id"] not in observed_ids)
            _roster(roster)
        value["roster"] = roster
        result.update(status="reconciled", observation_id=roster["observation_id"])
        workers = {worker["id"]: worker["state"] for worker in roster["workers"]}
        for task in value["tasks"].values():
            if task["state"] in _HELD:
                attempt = task["attempts"][-1]
                floor = attempt["quiescence_floor"]
                new_generation = floor["epoch"] != epoch or floor["generation"] != generation
                if new_generation:
                    # Original attempt times may belong to another boot. Keep
                    # them, but require a new observation after this recovery
                    # boundary instead of comparing clocks across generations.
                    attempt["quiescence_floor"] = {"epoch": epoch, "generation": generation, "after": now}
                if (new_generation or attempt["worker_id"] is not None
                        and workers.get(attempt["worker_id"]) in {None, "unknown"}):
                    task["state"] = attempt["state"] = "unknown"
    elif operation == "observe-native-capacity":
        observation = {**deepcopy(payload), "epoch": epoch, "generation": generation}
        _native_observation(observation)
        _require_fresh(value, epoch, generation, now)
        _require(observation["roster_observation_id"] == value["roster"]["observation_id"]
                 and value["context_started"] < observation["observed_at"] <= now
                 and now - observation["observed_at"] <= FRESH_SECONDS, "stale native observation")
        previous = _latest_native(value)
        _require(previous is None or previous["epoch"] != epoch or previous["generation"] != generation
                 or observation["observed_at"] >= previous["observed_at"], "regressing native observation")
        # An explicit unknown or lower ceiling replaces the last observation;
        # overcommit is reportable evidence, never a reason to retain an old cap.
        result.update(status="native_capacity_observed", native_capacity=observation)
    elif operation == "claim":
        task = _task(value, payload)
        _check_planning_area(value, payload["task_id"])
        if task["spec"]["kind"] != "planning":
            projected = summary(state, identity=identity, epoch=epoch, generation=generation, now=now, history=history, gaps=gaps)
            assigned = {item["result"]["payload"]["task_id"] for item in _records(state, "assign-planner")}
            if projected["shortfall"] and assigned.intersection(projected["dispatchable_by_pool"]["planning"]):
                _require(payload["task_id"] in projected["dispatchable_all_ids"], "planning capacity reserved")
        target = payload["worker_id"]
        _require(target is None or _matches(target, _WORKER), "invalid worker target")
        accounting, native, reason = _admission_context(value, epoch, generation, now)
        _require(reason != "queue_storage_headroom", "queue cleanup headroom reserved")
        _require(reason is None, "capacity or observation unavailable")
        definitions = _criterion_definitions(value)
        stale_outputs = _stale_dependency_outputs(value, [task], definitions, history)
        _require(not unresolved_design(task["spec"], gaps), "unresolved design criterion")
        _require(_reason(value, task, epoch, generation, now, definitions, stale_outputs, gaps) is None,
                 "task is not ready")
        _require(_target_reason(accounting, native, task["spec"], target) is None,
                 "worker target or pool unavailable")
        token = token_factory()
        _require(_matches(token, _TOKEN) and not any(token == attempt["id"] for item in value["tasks"].values()
                                                    for attempt in item["attempts"])
                 and _historical(value, history, "attempts", token) is None, "invalid attempt token")
        spec = task["spec"]
        attempt = {"id": token, "ordinal": len(task["attempts"]) + 1, "epoch": epoch, "generation": generation,
                   "worker_id": None, "state": "reserved", "claimed_at": now, "base_id": spec["base_id"],
                   "inputs_sha256": spec["inputs_sha256"], "spec_sha256": digest(spec),
                   "dependency_pins": {dep: _dependency(value, dep)["result"]["output_sha256"] for dep in spec["depends_on"]},
                   "quiescence_floor": {"epoch": epoch, "generation": generation, "after": now},
                   "result": None}
        task["attempts"].append(attempt)
        task["state"] = "reserved"
        result.update(status="reserved", task_id=spec["id"], token=token, attempt_id=token,
                      target_worker_id=target, dispatch_allowed=True)
    elif operation == "bind":
        task = _task(value, payload)
        attempt = _current_attempt(task, payload)
        _require(_matches(payload["worker_id"], _WORKER)
                 and attempt["worker_id"] in {None, payload["worker_id"]}, "changed worker binding")
        latest_native = _latest_native(value)
        _require(not latest_native or not latest_native["complete"]
                 or payload["worker_id"] != latest_native["lead_id"], "lead cannot be a worker")
        targets = _claim_targets(value)
        if attempt["id"] in targets:
            target = targets[attempt["id"]]
            observation = _claim_inventory(value, attempt["id"])
            _require(payload["worker_id"] == target if target is not None
                     else payload["worker_id"] not in observation["open_ids"], "changed claim target")
        _require(not any(other is not task and other["state"] in _HELD
                         and (other["attempts"][-1]["worker_id"]
                              or targets.get(other["attempts"][-1]["id"])) == payload["worker_id"]
                         for other in value["tasks"].values()), "worker already assigned")
        floor = attempt["quiescence_floor"]
        if (attempt["worker_id"] is None or attempt["state"] != "running"
                or floor["epoch"] != epoch or floor["generation"] != generation):
            attempt["quiescence_floor"] = {"epoch": epoch, "generation": generation, "after": now}
        attempt["worker_id"] = payload["worker_id"]
        task["state"] = attempt["state"] = "running"
        result.update(status="running", task_id=payload["task_id"])
    elif operation == "settle":
        task = _task(value, payload)
        attempt = _current_attempt(task, payload)
        _require_fresh(value, epoch, generation, now)
        floor = attempt["quiescence_floor"]
        _require(floor["epoch"] == epoch and floor["generation"] == generation
                 and value["roster"]["observed_at"] > floor["after"], "quiescence observation predates dispatch")
        settled = {key: payload[key] for key in ("outcome", "evidence_ref", "evidence_sha256", "quiescence_ref", "unlaunched")}
        _result(settled)
        workers = {worker["id"]: worker["state"] for worker in value["roster"]["workers"]}
        if attempt["worker_id"] is None:
            _require(settled["unlaunched"] and settled["outcome"] != "proposed"
                     and all(status == "quiescent" for status in workers.values()), "unconfirmed launch outcome")
        else:
            _require(not settled["unlaunched"] and workers.get(attempt["worker_id"]) == "quiescent",
                     "worker quiescence unconfirmed")
        task["state"] = attempt["state"] = settled["outcome"]
        task["result"] = deepcopy(settled)
        attempt["result"] = deepcopy(settled)
        result.update(status=settled["outcome"], task_id=payload["task_id"])
    elif operation == "accept":
        task = _task(value, payload)
        _require_fresh(value, epoch, generation, now)
        _require(_current_review(value, epoch, generation), "review the design on resume")
        definitions = _criterion_definitions(value)
        _require(task["state"] == "proposed" and _matches(payload["base_id"], _BASE)
                 and ("criterion_pins" not in task["spec"] or _current_spec_scope(task["spec"], definitions))
                 and payload["base_id"] == value["roster"]["base_id"] == task["spec"]["base_id"]
                 and _reference(payload["evidence_ref"]) and _matches(payload["evidence_sha256"], _DIGEST),
                 "acceptance is not current")
        attempt = task["attempts"][-1]
        _require(not _stale_dependency_outputs(value, [task], definitions, history),
                 "dependency criteria changed; review the contract")
        _require(attempt["base_id"] == task["spec"]["base_id"] and attempt["inputs_sha256"] == task["spec"]["inputs_sha256"]
                 and attempt["spec_sha256"] == digest(task["spec"])
                 and attempt["dependency_pins"] == {dep: _dependency(value, dep)["result"]["output_sha256"]
                                                    for dep in task["spec"]["depends_on"] if _dependency(value, dep)["state"] == "accepted"}
                 and all(_dependency(value, dep)["state"] == "accepted" for dep in task["spec"]["depends_on"]),
                 "acceptance inputs changed")
        if task["spec"]["kind"] == "planning":
            _require(any(item["result"]["payload"]["task_id"] == payload["task_id"]
                         and item["result"]["payload"]["token"] == attempt["id"]
                         for item in _records(value, "submit-plan")), "planner submission required before acceptance")
        task["state"] = "accepted"
        task["result"] = {"evidence_ref": payload["evidence_ref"], "evidence_sha256": payload["evidence_sha256"],
                          "base_id": payload["base_id"], "output_sha256": attempt["result"]["evidence_sha256"]}
        result.update(status="accepted", task_id=payload["task_id"])
    elif operation == "retire":
        task = _task(value, payload)
        _require_fresh(value, epoch, generation, now)
        _require((task["state"] == "proposed" or (task["state"] == "queued" and not task["attempts"]))
                 and _retirement_planning_ready(value, task)
                 and _reference(payload["evidence_ref"]) and _matches(payload["evidence_sha256"], _DIGEST),
                 "retirement is not eligible")
        # Disposition changes only the lead's task result; any worker proposal,
        # contract, cumulative attempt budget and all earlier receipts stay intact.
        task["state"] = "retired"
        task["result"] = {"evidence_ref": payload["evidence_ref"], "evidence_sha256": payload["evidence_sha256"],
                          "output_sha256": task["attempts"][-1]["result"]["evidence_sha256"] if task["attempts"] else None}
        result.update(status="retired", task_id=payload["task_id"])
    elif operation in {"retry", "replan"}:
        task = _task(value, payload)
        _check_planning_area(value, payload["task_id"])
        allowed = {"queued", "proposed", "failed", "cancelled"} if operation == "replan" else {"proposed", "failed", "cancelled"}
        _require(task["state"] in allowed and _reference(payload["reason_ref"]), "unresolved or accepted task")
        spec = payload["spec"] if operation == "replan" else task["spec"]
        _spec(spec)
        prior = task["spec"]
        _require(all(spec[key] == prior[key] for key in ("id", "kind", "contract_ref", "contract_sha256", "attempt_limit")),
                 "task contract or budget changed")
        _replace_spec(task, spec, payload["reason_ref"], revision)
        _resolve_dependencies(value, history)
        _graph(value["tasks"], value.get("dependencies"))
        result.update(status="queued", task_id=payload["task_id"])
    elif operation in _ORCHESTRATION:
        result = _apply_orchestration(value, operation, payload, request["request_id"], epoch, generation, now, state, history, gaps)
    elif operation == "archive":
        _require_fresh(value, epoch, generation, now)
        _require(all(worker["state"] == "quiescent" for worker in value["roster"]["workers"])
                 and not any(task["state"] in _HELD for task in value["tasks"].values()), "archive quiescence unconfirmed")
        _require(_matches(payload["source_sha256"], _DIGEST) and _reference(payload["evidence_ref"])
                 and _matches(payload["evidence_sha256"], _DIGEST), "invalid archive evidence")
        _require(isinstance(archive, dict) and set(archive) == {"draft", "source_bytes", "last_ack_cycle"},
                 "archive context unavailable")
        checkpoint = _archive_projection(state, value, request, archive["draft"],
                                          archive["source_bytes"], archive["last_ack_cycle"])
        result.update(status="archived", dispatch_allowed=False)
    elif operation == "seal":
        require_delivery_quiescence(value, epoch, generation, now)
        _require(_reference(payload["handoff_ref"]), "invalid handoff reference")
        value["sealed"] = {"handoff_ref": payload["handoff_ref"], "revision": revision, "epoch": epoch, "generation": generation}
        result["status"] = "sealed"
    # Adopt keeps source revisions, but this destination's CAS predecessor is 0.
    receipt_prior = revision - 1 if operation == "adopt" else prior_revision
    value["receipts"].append({"request_id": request["request_id"], "digest": request_digest,
                              "expected_revision": expected_revision, "prior_revision": receipt_prior,
                              "result": deepcopy(result)})
    if operation == "archive":
        checkpoint["projected_state_sha256"] = digest(value)
        value["history"]["checkpoint"] = archive["draft"].put("checkpoint", checkpoint)
    validate(value, identity)
    if operation == "seal" and payload["handoff_ref"].startswith("milestone/"):
        # Never seal irreversibly if even the next ownership receipt cannot fit.
        key = payload["handoff_ref"].removeprefix("milestone/")
        _require(_matches(key, _DIGEST) and revision < MAX_REVISION
                 and len(receipts(value)) < MAX_RECEIPTS
                 and not any(item["request_id"] == key[:32] for item in receipts(value))
                 and len(storage_encoded(value)) <= MAX_BYTES - CLEANUP_BYTES
                 and len(encoded(value)) <= MAX_LOGICAL_BYTES - CLEANUP_BYTES,
                 "queue cleanup headroom reserved")
    if operation in {"put", "observe-native-capacity", "claim", "retry", "replan", "adopt",
                     "prepare-delivery", "freeze-delivery", "refresh-delivery"} | _ORCHESTRATION:
        _require(len(receipts(value)) <= MAX_RECEIPTS - CLEANUP_RECEIPTS
                 and len(storage_encoded(value)) <= MAX_BYTES - CLEANUP_BYTES
                 and len(encoded(value)) <= MAX_LOGICAL_BYTES - CLEANUP_BYTES,
                 "queue cleanup headroom reserved")
    return value, result
