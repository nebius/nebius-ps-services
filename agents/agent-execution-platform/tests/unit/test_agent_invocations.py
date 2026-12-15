"""Closed records and private authority boundaries; no fixture grants authority."""

import copy
import json
import pickle
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from ai_support.agents.invocation_records import (
    HEAD_FIELDS,
    HUMAN_FIELDS,
    ORIGINAL_FIELDS,
    AgentInvocationHead,
    AgentInvocationOriginal,
    InvocationError,
    command,
    encode,
    sha,
)
from ai_support.agents.invocations import CurrentAgentInvocationAuthority
from ai_support.contracts import ContractRegistry, canonical_json


@pytest.mark.parametrize(
    "operation,permissions",
    [
        ("activate_project_agent", {"project.agents.manage", "project.agents.read"}),
        ("disable_project_agent", {"project.agents.manage", "project.agents.read"}),
        ("get_agent_activation_invocation", {"project.agents.read"}),
    ],
)
def test_invocation_permissions_match_public_contract_and_packaged_catalog(operation, permissions):
    root = Path(__file__).resolve().parents[2]
    declared = json.loads((root / "docs/contracts/human-access.json").read_bytes())
    packaged = json.loads((root / "src/ai_support/data/current-human-access.json").read_bytes())
    assert declared == packaged
    entries = [row for row in packaged["api_operations"] if row["operation_id"] == operation]
    assert len(entries) == 1
    entry = entries[0]
    api = json.loads((root / "docs/contracts/openapi.json").read_bytes())
    wire = api["paths"][entry["path"]][entry["method"]]
    assert wire["operationId"] == operation
    assert entry["scope"] == wire["x-access-scope"] == "project"
    assert entry["permission_match"] == wire["x-access-match"] == "all"
    assert set(entry["permissions"]) == set(wire["x-access-permissions"]) == permissions


def original_value():
    value = {"expected_revision": 1, "candidate_digest": "a" * 64}
    raw = canonical_json(value)
    return {
        "schema_version": 1,
        "kind": "agent_activation_invocation",
        "invocation_id": "invocation",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "canonical_target": "root",
        "request_bytes": raw,
        "request_sha256": sha(raw),
        **{
            slot: {
                "agent_definition_id": slot,
                "revision": 1,
                "candidate_digest": "a" * 64,
                "author_principal_id": "root-author" if slot == "root" else "duty-author",
            }
            for slot in ("root", "reviewer", "verifier")
        },
        "assignment_id": "assignment",
        "assignment_revision": 1,
        "assignment_original_sha256": "b" * 64,
        "policy_publication_id": "policy",
        "policy_original_sha256": "c" * 64,
        "server_contract_identity_sha256": "d" * 64,
        "human": {
            "principal_id": "caller",
            "session_hash": "e" * 64,
            "identity_provider_id": "provider",
            "provider_revision": 0,
            "principal_authorization_revision": 0,
            "tenant_authorization_revision": 0,
            "project_authorization_revision": 0,
            "recovery_generation": "recovery",
            "original_session_expires_at": "2026-12-13T10:02:00.000000Z",
            "identity_validated_at": "2026-12-13T09:59:00.000000Z",
        },
        "created_at": "2026-12-13T10:00:00.000000Z",
        "expires_at": "2026-12-13T10:02:00.000000Z",
    }


def head_value():
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "invocation_id": "invocation",
        "revision": 1,
        "state": "pending",
        "original_sha256": "a" * 64,
        "cancellation_generation": 0,
        "result_version_id": None,
        "result_version_sha256": None,
        "updated_at": "2026-12-13T10:00:00.000000Z",
    }


def test_detached_original_hash_encoding_and_public_projection():
    value = original_value()
    original = AgentInvocationOriginal.create(value)
    value["root"]["revision"] = 2
    assert original.record["root"]["revision"] == 1
    assert original.request_bytes == canonical_json(
        {"expected_revision": 1, "candidate_digest": "a" * 64}
    )
    record = original.record
    assert record["original_sha256"] == sha(
        canonical_json({k: v for k, v in record.items() if k != "original_sha256"})
    )
    assert record["request_bytes"] == {
        "encoding": "base64",
        "sha256": record["request_sha256"],
        "data": "eyJjYW5kaWRhdGVfZGlnZXN0IjoiYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYSIsImV4cGVjdGVkX3JldmlzaW9uIjoxfQ==",
    }
    record["human"]["principal_id"] = "changed"
    assert original.record["human"]["principal_id"] == "caller"
    assert "human" not in original.receipt and "session" not in repr(original)
    with pytest.raises(FrozenInstanceError):
        original.canonical_bytes = b"x"
    registry = ContractRegistry()
    registry.validate("AgentInvocationOriginal", original.record)
    registry.validate("AgentInvocationReceipt", original.receipt)
    head = AgentInvocationHead.from_mapping(head_value())
    registry.validate("AgentInvocationView", {"receipt": original.receipt, "head": head.public})
    assert not set(head.public) & {"tenant_id", "application_project_id", "original_sha256"}


@pytest.mark.parametrize("field", sorted(ORIGINAL_FIELDS - {"original_sha256"}))
def test_every_original_field_required(field):
    value = original_value()
    del value[field]
    with pytest.raises(InvocationError):
        AgentInvocationOriginal.create(value)


@pytest.mark.parametrize("field", sorted(HUMAN_FIELDS))
def test_every_human_field_required(field):
    value = original_value()
    del value["human"][field]
    with pytest.raises(InvocationError):
        AgentInvocationOriginal.create(value)


@pytest.mark.parametrize("field", sorted(HEAD_FIELDS))
def test_every_head_field_required(field):
    value = head_value()
    del value[field]
    with pytest.raises(InvocationError):
        AgentInvocationHead.from_mapping(value)


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.0, 2**53, "1", None])
@pytest.mark.parametrize("field", ["schema_version", "assignment_revision", "root_revision"])
def test_exact_positive_integer_input(value, field):
    selected = original_value()
    if field == "root_revision":
        selected["root"]["revision"] = value
    else:
        selected[field] = value
    with pytest.raises(InvocationError):
        AgentInvocationOriginal.create(selected)


@pytest.mark.parametrize(
    "field",
    [
        "provider_revision",
        "principal_authorization_revision",
        "tenant_authorization_revision",
        "project_authorization_revision",
    ],
)
@pytest.mark.parametrize("value", [True, False, -1, 0.0, 1.0, 2**53, "0", None])
def test_zero_human_revision_is_valid_but_coercion_is_not(field, value):
    selected = original_value()
    AgentInvocationOriginal.create(selected)
    selected["human"][field] = value
    with pytest.raises(InvocationError):
        AgentInvocationOriginal.create(selected)


@pytest.mark.parametrize(
    "mode",
    [
        "extra",
        "duplicate",
        "wrong_hash",
        "wrong_target",
        "same_definition",
        "same_author",
        "bad_base64",
        "request_changed",
        "request_float",
        "noncanonical",
        "large",
        "early_expiry",
        "late_expiry",
        "session_expiry",
        "unicode",
        "nul",
    ],
)
def test_malformed_original_refused(mode):
    value = AgentInvocationOriginal.create(original_value()).record
    if mode == "extra":
        value["extra"] = None
    if mode == "wrong_hash":
        value["original_sha256"] = "f" * 64
    if mode == "wrong_target":
        value["canonical_target"] = "other"
    if mode == "same_definition":
        value["verifier"]["agent_definition_id"] = "reviewer"
    if mode == "same_author":
        value["reviewer"]["author_principal_id"] = "root-author"
    if mode == "bad_base64":
        value["request_bytes"]["data"] += "="
    if mode == "request_changed":
        value["request_sha256"] = "f" * 64
    if mode == "early_expiry":
        value["expires_at"] = value["created_at"]
    if mode == "late_expiry":
        value["expires_at"] = "2026-12-13T10:02:00.000001Z"
    if mode == "session_expiry":
        value["human"]["original_session_expires_at"] = "2026-12-13T10:01:00.000000Z"
    if mode == "unicode":
        value["invocation_id"] = "\ud800"
    if mode == "nul":
        value["invocation_id"] = "bad\0id"
    if mode == "request_float":
        native = original_value()
        native["request_bytes"] = native["request_bytes"].replace(
            b'"expected_revision":1', b'"expected_revision":1.0'
        )
        native["request_sha256"] = sha(native["request_bytes"])
        with pytest.raises(InvocationError):
            AgentInvocationOriginal.create(native)
        return
    if mode not in {"wrong_hash", "unicode"}:
        value["original_sha256"] = sha(
            canonical_json({k: v for k, v in value.items() if k != "original_sha256"})
        )
    if mode == "unicode":
        with pytest.raises(ValueError):
            canonical_json(value)
        return
    raw = canonical_json(value)
    if mode == "duplicate":
        raw = raw[:-1] + b',"schema_version":1}'
    if mode == "noncanonical":
        raw += b" "
    if mode == "large":
        raw += b" " * 65536
    with pytest.raises(InvocationError):
        AgentInvocationOriginal(raw)


@pytest.mark.parametrize("state", ["applied", "rejected", "expired", "canceled"])
def test_terminal_parsing_is_not_a_producer(state):
    value = head_value()
    value.update(revision=2, state=state)
    if state == "applied":
        value.update(result_version_id="a" * 64, result_version_sha256="b" * 64)
    if state == "canceled":
        value["cancellation_generation"] = 1
    record = AgentInvocationHead.from_mapping(value)
    assert record.public["state"] == state
    value["revision"] = 1
    with pytest.raises(InvocationError):
        AgentInvocationHead.from_mapping(value)


@pytest.mark.parametrize("value", [True, 1.0, 0, 2**53])
def test_head_and_command_preserve_raw_integer_types(value):
    selected = head_value()
    selected["revision"] = value
    with pytest.raises(InvocationError):
        AgentInvocationHead.from_mapping(selected)
    with pytest.raises(InvocationError):
        command({"expected_revision": value, "candidate_digest": "a" * 64})


def test_no_public_issuer_or_serializable_authority():
    with pytest.raises(InvocationError):
        CurrentAgentInvocationAuthority(object(), object())
    assert "__reduce__" in CurrentAgentInvocationAuthority.__dict__
    original = AgentInvocationOriginal.create(original_value())
    assert pickle.loads(pickle.dumps(original)).canonical_bytes == original.canonical_bytes


def test_pure_records_do_not_open_or_fetch(monkeypatch):
    import builtins
    import socket

    def denied(*args, **kwargs):
        raise AssertionError("unexpected I/O")

    monkeypatch.setattr(builtins, "open", denied)
    monkeypatch.setattr(socket, "socket", denied)
    original = AgentInvocationOriginal.create(original_value())
    assert AgentInvocationOriginal(original.canonical_bytes).receipt == original.receipt
    with pytest.raises(InvocationError):
        encode({"field": [1]})


@pytest.mark.parametrize("error", [MemoryError, KeyboardInterrupt, SystemExit])
def test_unrelated_errors_propagate(monkeypatch, error):
    import ai_support.agents.invocation_records as module

    def failed(*args, **kwargs):
        raise error("sentinel")

    monkeypatch.setattr(module, "canonical_json", failed)
    with pytest.raises(error, match="sentinel"):
        AgentInvocationOriginal.create(copy.deepcopy(original_value()))
