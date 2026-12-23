"""Canonical Application records and pure correspondence checks.

Inputs are bytes, including every referenced original. Matching bytes establish
correspondence only. The database and future issuers own custody, authorization,
access journal joins and peer authentication.
"""

from datetime import datetime, timedelta
from functools import cache
from hashlib import sha256

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.knowledge.corpus_grant_records import SCOPE_FIELDS, _fail, _parse_record

RECOVERY = "application_recovery_generation"
TENANT_REVISION = "tenant_authorization_revision"
PROJECT_REVISION = "project_authorization_revision"
PRINCIPAL_REVISION = "principal_authorization_revision"
_KEY = (*SCOPE_FIELDS, "operation_id")
_LIMITS = {
    "AdmissionOriginal": 131072,
    "DecisionOriginal": 16384,
    "AuthorizationDelivery": 16384,
    "AdmissionObservation": 16384,
    "TailPage": 131072,
}


@cache
def _registry():
    return ContractRegistry()


def digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _require(value):
    if not value:
        _fail("provenance_mismatch")


def _decode(content: bytes, kind: str) -> dict:
    bound = _LIMITS[kind]
    if type(content) is not bytes or not content:
        _fail("invalid_record")
    if len(content) > bound:
        _fail("record_too_large")
    try:
        value = strict_json(content, max_bytes=bound, max_nodes=8192)
        pending = [(value, 0)]
        while pending:
            node, depth = pending.pop()
            if depth > 16 or type(node) is float:
                _fail("invalid_record")
            if type(node) is dict:
                for key, child in node.items():
                    if key.endswith("_at"):
                        datetime.fromisoformat(child)
                    pending.append((child, depth + 1))
            elif type(node) is list:
                pending.extend((child, depth + 1) for child in node)
        if canonical_json(value) != content:
            _fail("invalid_record")
        return _registry().validate("CorpusGrant" + kind, value)
    except (ValueError, TypeError, OverflowError, RecursionError):
        _fail("invalid_record")


def _match(left, right, keys):
    _require(all(left[key] == right[key] for key in keys))


def parse_admission(content: bytes, *, target_apply_bytes: bytes | None = None) -> dict:
    value = _decode(content, "AdmissionOriginal")
    start = datetime.fromisoformat(value["admitted_at"])
    remaining = min(
        datetime.fromisoformat(value[key]) - start
        for key in ("human_expires_at", "idle_expires_at", "request_expires_at")
    )
    duration = datetime.fromisoformat(value["expires_at"]) - start
    _require(timedelta(0) < duration == min(timedelta(seconds=30), remaining))
    if value["purpose"] == "apply":
        _require(target_apply_bytes is None)
        raw = canonical_json(value["command"])
        command = _parse_record(raw, "command")
        _match(command, value, _KEY)
        _require(digest(raw) == value["command_sha256"])
    else:
        _require(target_apply_bytes is not None)
        target = parse_admission(target_apply_bytes)
        _match(value, target, (*_KEY, "actor_user_id", "command_sha256"))
        _require(
            value["target_apply_admission_id"] == target["admission_id"] != value["admission_id"]
        )
        _require(value["target_apply_admission_sha256"] == digest(target_apply_bytes))
    return value


def parse_delivery(content: bytes) -> dict:
    """Check a projection's wire shape. No access producer is registered here."""
    row = _decode(content, "AuthorizationDelivery")
    _require(row[TENANT_REVISION] == row["previous_tenant_authorization_revision"] + 1)
    return row


def _cursor(value, admission, delivery_bytes):
    _match(value, admission, ("admission_id", RECOVERY))
    revision = value["tenant_revision"]
    initial = admission[TENANT_REVISION]
    _require(revision >= initial)
    if revision == initial:
        _require(value["event_sha256"] is None and delivery_bytes is None)
    else:
        event = parse_delivery(delivery_bytes)
        _require(
            event["tenant_id"] == admission["tenant_id"] and event[TENANT_REVISION] == revision
        )
        _require(value["event_sha256"] == digest(delivery_bytes))


def _bind(value, admission, admission_bytes):
    _match(value, admission, ("admission_id", RECOVERY))
    _require(value["admission_sha256"] == digest(admission_bytes))


def parse_decision(
    content: bytes,
    admission_bytes: bytes,
    *,
    target_apply_bytes: bytes | None = None,
    cursor_delivery_bytes: bytes | None = None,
) -> dict:
    value = _decode(content, "DecisionOriginal")
    admission = parse_admission(admission_bytes, target_apply_bytes=target_apply_bytes)
    _bind(value, admission, admission_bytes)
    _match(value, admission, ("purpose", "command_sha256"))
    start = datetime.fromisoformat(value["created_at"])
    end = datetime.fromisoformat(value["expires_at"])
    deadline = datetime.fromisoformat(admission["expires_at"])
    _require(value["created_at"] >= admission["admitted_at"])
    if value["outcome"] != "allowed":
        _require(end == min(start, deadline) and cursor_delivery_bytes is None)
        return value
    _require(timedelta(0) < end - start <= timedelta(seconds=2) and end <= deadline)
    _require(value["source_binding"][RECOVERY] == admission[RECOVERY])
    author = value["author_reference"]
    _bind(author, admission, admission_bytes)
    _match(
        author,
        admission,
        (
            "actor_user_id",
            "human_lease_id",
            "human_lease_sha256",
            "identity_provider_id",
            "provider_revision",
        ),
    )
    _require(
        author["authorized_at"] == value["created_at"]
        and author["expires_at"] == value["expires_at"]
    )
    _require(
        all(
            author[key] >= admission[key]
            for key in (PRINCIPAL_REVISION, TENANT_REVISION, PROJECT_REVISION)
        )
    )
    cursor = value["required_tail_cursor"]
    _cursor(cursor, admission, cursor_delivery_bytes)
    _require(author[TENANT_REVISION] == cursor["tenant_revision"])
    return value


def _observation(content, admission):
    obs = _decode(content, "AdmissionObservation")
    _require(obs["original_human_sha256"] == admission["human_lease_sha256"])
    _require(obs["observed_at"] >= admission["admitted_at"])
    if obs["outcome"] == "allowed":
        _require(obs[RECOVERY] == admission[RECOVERY])
        _require(obs["observed_at"] < admission["expires_at"])
        _require(all(obs[k] >= admission[k] for k in (TENANT_REVISION, PROJECT_REVISION)))
    elif obs["reason"] == "recovery_changed":
        _require(obs[RECOVERY] != admission[RECOVERY])
    return obs


def parse_observation(content: bytes, admission_bytes: bytes) -> dict:
    return _observation(content, parse_admission(admission_bytes))


def parse_tail_page(
    content: bytes,
    admission_bytes: bytes,
    *,
    delivery_bytes: tuple[bytes, ...],
    start_delivery_bytes: bytes | None = None,
) -> dict:
    """A page is checked against retained bytes, never a caller's completeness flag."""
    value = _decode(content, "TailPage")
    admission = parse_admission(admission_bytes)
    _bind(value, admission, admission_bytes)
    observed = _observation(canonical_json(value["admission_observation"]), admission)
    head = value["observed_tenant_revision"]
    _require(observed["observed_at"] == value["observed_at"])
    _require(observed[TENANT_REVISION] in (None, head))
    cursor = value["start_cursor"]
    _cursor(cursor, admission, start_delivery_bytes)
    _require(type(delivery_bytes) is tuple and len(delivery_bytes) == len(value["entries"]))
    seen = set()
    if start_delivery_bytes is not None:
        seen.add(parse_delivery(start_delivery_bytes)["event_id"])
    for item, raw in zip(value["entries"], delivery_bytes, strict=True):
        row = parse_delivery(raw)
        _require(raw == canonical_json(item) and row["tenant_id"] == admission["tenant_id"])
        _require(row["event_id"] not in seen)
        seen.add(row["event_id"])
        _require(row["previous_tenant_authorization_revision"] == cursor["tenant_revision"])
        cursor = {**cursor, "tenant_revision": row[TENANT_REVISION], "event_sha256": digest(raw)}
    _require(cursor == value["end_cursor"] and cursor["tenant_revision"] <= head)
    _require(value["complete"] is (cursor["tenant_revision"] == head))
    return value
