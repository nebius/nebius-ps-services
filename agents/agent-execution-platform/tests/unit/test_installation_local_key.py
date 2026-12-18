"""Closed metadata and handle mechanics; authentication is a separate native proof."""

import asyncio
import copy
import hashlib
import hmac
import json
import pickle
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_local_key as owner


@pytest.fixture
def inputs(tmp_path):
    tmp_path.chmod(0o700)
    data = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )
    profile = next(
        row["value"] for row in data["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    original = {
        "intent": {
            "deployment_id": profile["metadata"]["name"],
            "control_namespace": profile["spec"]["namespace_bindings"]["control"],
        }
    }
    authority = SimpleNamespace(root=tmp_path, raw=canonical_json(original), value=original)
    raw = canonical_json(profile)
    binding = {
        "format": "aep.original-local-key-authority.v1",
        "original_authority_sha256": hashlib.sha256(authority.raw).hexdigest(),
        "profile_sha256": hashlib.sha256(raw).hexdigest(),
        "secret_ref": copy.deepcopy(profile["spec"]["human_access"]["local_binding_key_ref"]),
        "secret_uid": "fixture-key-uid",
    }
    return authority, raw, binding


@pytest.mark.parametrize(
    "fault",
    [None, "format", "original", "profile", "reference", "uid", "extra", "noncanonical", "public"],
)
def test_closed_original_key_binding(inputs, fault):
    authority, profile, value = inputs
    if fault == "format":
        value["format"] = "unknown"
    if fault == "original":
        value["original_authority_sha256"] = "0" * 64
    if fault == "profile":
        value["profile_sha256"] = "0" * 64
    if fault == "reference":
        value["secret_ref"]["secret_name"] = "other"
    if fault == "uid":
        value["secret_uid"] = ""
    if fault == "extra":
        value["extra"] = True
    raw = canonical_json(value) + (b"\n" if fault == "noncanonical" else b"")
    path = authority.root / "local-key-authority.json"
    path.write_bytes(raw)
    path.chmod(0o644 if fault == "public" else 0o600)
    if fault is None:
        assert owner._binding(authority, profile) == (raw, value)
    else:
        with pytest.raises(ValueError):
            owner._binding(authority, profile)


@pytest.mark.parametrize("fault", ["missing", "namespace", "consumer"])
def test_profile_has_one_explicit_local_key_reference(inputs, fault):
    authority, raw, value = inputs
    profile = json.loads(raw)
    ref = profile["spec"]["human_access"]["local_binding_key_ref"]
    if fault == "missing":
        del profile["spec"]["human_access"]["local_binding_key_ref"]
    if fault == "namespace":
        ref["namespace_ref"] = "worker"
    if fault == "consumer":
        ref["consumer_id"] = "local-operator"
    with pytest.raises(ValueError):
        owner._binding(authority, canonical_json(profile))


def session(monkeypatch):
    value = object.__new__(owner._KeySession)
    value.scope = ("deployment", "environment")
    value.cancel = Event()
    value.expires = datetime.now(UTC) + timedelta(seconds=60)
    value.end = monotonic() + 60
    value.target_expiry = value.expires
    value.closed = False
    value.usable = True
    value.key = None
    value.binding_raw = None
    value.authority = value.runtime = value.witness = None
    monkeypatch.setattr(owner, "_recheck_authority", lambda *args: None)
    return value


def test_handle_preserves_domain_redacts_and_invalidates(monkeypatch):
    value = session(monkeypatch)
    raw = secrets.token_bytes(32)
    value.key = key = owner.OriginalLocalKey(value, raw)
    expected = hmac.new(
        raw, canonical_json(["aep.local.v1", *value.scope, "nonce", "value"]), hashlib.sha256
    ).hexdigest()
    assert key.bind("nonce", "value") == expected
    assert repr(key) == "<OriginalLocalKey redacted>"
    assert key.scope == value.scope
    with pytest.raises(TypeError):
        pickle.dumps(key)
    value.invalidate()
    assert key._raw is None
    with pytest.raises(owner.OriginalLocalKeyError):
        key.bind("nonce", "value")
    with pytest.raises(owner.OriginalLocalKeyError):
        asyncio.run(key.refresh())


@pytest.mark.parametrize("fault", ["wall", "monotonic", "target", "cancel", "closed"])
def test_each_binding_checks_current_lifetime_and_discards_material(monkeypatch, fault):
    value = session(monkeypatch)
    value.key = key = owner.OriginalLocalKey(value, secrets.token_bytes(32))
    if fault == "wall":
        value.expires = datetime.now(UTC) - timedelta(seconds=1)
    if fault == "monotonic":
        value.end = monotonic() - 1
    if fault == "target":
        value.target_expiry = datetime.now(UTC) - timedelta(seconds=1)
    if fault == "cancel":
        value.cancel.set()
    if fault == "closed":
        value.closed = True
    with pytest.raises(owner.OriginalLocalKeyError):
        key.bind("nonce", "value")
    assert key._raw is None and value.closed
