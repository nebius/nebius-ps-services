"""Closed original journal custody, pure content projection and exclusive locator publication."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ai_support.configuration_artifacts import _profile_projection
from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import PROFILE_BYTES, RuntimeScope, parent_descriptor
from ai_support.local_operators.journal import (
    ZERO,
    JournalBinding,
    ObjectVersion,
    digest,
    full_scope,
    identity,
    sha,
    shape,
    text,
    validate_head,
    validate_pin,
)

from .installation_authority import _load_authority, _recheck_authority
from .installation_intent_state import _private, protected, require
from .kubernetes_ownership import _tls_bytes

LOCATOR = "journal-installation.json"


@dataclass(frozen=True, slots=True, repr=False)
class _JournalOriginals:
    installation: object
    raw: bytes
    binding_raw: bytes
    profile: bytes
    scope: RuntimeScope
    binding: JournalBinding
    ca: bytes
    storage_ca: bytes
    pin: bytes
    genesis: bytes

    @property
    def value(self):
        return strict_json(self.raw)

    @property
    def root(self):
        return self.installation.root

    def locator(self, pin_uid, genesis_head):
        text(pin_uid)
        ObjectVersion.parse(genesis_head, self.binding.head_key(self.scope))
        return {
            "format": "aep.local-journal-installation.v1",
            "identity": identity(self.scope),
            "kubernetes_api_origin": self.installation.value["target"]["api_origin"],
            "namespace": self.scope.namespace,
            "pin_uid": pin_uid,
            "pin_sha256": digest(self.pin),
            "genesis_head": genesis_head,
        }


def _existing(root):
    with parent_descriptor(root / LOCATOR) as (parent, name):
        _private(os.fstat(parent), directory=True)
        try:
            os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None
    return protected(root / LOCATOR)


def _locator_preflight(originals):
    raw = _existing(originals.root)
    if raw is not None:
        value = strict_json(raw)
        require(raw == canonical_json(value))
        require(value == originals.locator(value["pin_uid"], value["genesis_head"]))


def _load(root, runtime, witness, original_inputs, selection, review_inputs, verifier):
    installation, original, selection, _ = _load_authority(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier
    )
    raw = protected(root / "journal-authority.json")
    value = strict_json(raw)
    shape(
        value,
        {
            "format",
            "original_authority_sha256",
            "identity",
            "initialization_id",
            "operation_id",
            "profile_sha256",
            "binding_sha256",
        },
    )
    require(value["format"] == "aep.installation-journal-authority.v1")
    require(raw == canonical_json(value))
    require(sha(value["original_authority_sha256"]) == digest(installation.raw))
    for name in ("initialization_id", "operation_id"):
        text(value[name])
    intent = installation.value["intent"]
    require(value["operation_id"] != intent["operation_id"])
    shape(value["identity"], {"deployment_id", "environment_id", "recovery_generation"})
    for item in value["identity"].values():
        text(item)
    require(value["identity"]["deployment_id"] == intent["deployment_id"])
    require(value["identity"]["environment_id"] == intent["environment_id"])
    profile = canonical_json(
        _profile_projection(
            original.raw_payload, digest(original.raw_payload), digest(original.raw_manifest)
        )
    )
    require(sha(value["profile_sha256"]) == digest(profile))
    require(digest(original.raw_payload) == intent["configuration_sha256"])
    require(digest(original.raw_manifest) == intent["release_sha256"])
    scope = RuntimeScope(
        **value["identity"], profile_sha256=digest(profile), namespace=runtime.namespace
    )
    binding_raw = protected(root / "journal-binding.json")
    require(sha(value["binding_sha256"]) == digest(binding_raw))
    binding = JournalBinding.from_profile(profile, scope, binding_raw)
    require(binding.raw == binding_raw)
    ca = protected(runtime.ca_file, 65536)
    require(digest(ca) == installation.value["target"]["ca_sha256"])
    _tls_bytes(ca)
    storage_ca = protected(Path(binding.values()["ca_file"]), PROFILE_BYTES)
    require(digest(storage_ca) == binding.values()["ca_sha256"])
    _tls_bytes(storage_ca)
    pin = canonical_json(
        {
            "format": "aep.local-journal-initialization.v1",
            "identity": identity(scope),
            "initialization_id": value["initialization_id"],
            "profile_sha256": scope.profile_sha256,
            **{
                name: binding.values()[name]
                for name in ("service_binding_id", "region", "bucket", "key_prefix")
            },
            "endpoint": binding.endpoint,
            "head_key": binding.head_key(scope),
        }
    )
    pin_value = validate_pin(pin, scope, binding)
    genesis = canonical_json(
        {
            "format": "aep.local-journal-head.v1",
            "scope": full_scope(scope),
            "initialization_pin": pin_value,
            "revision": 1,
            "phase": "publishing",
            "sequence": 0,
            "event_sha256": ZERO,
            "entry": None,
            "freeze_id": None,
        }
    )
    validate_head(genesis, scope, binding, pin_value)
    originals = _JournalOriginals(
        installation, raw, binding_raw, profile, scope, binding, ca, storage_ca, pin, genesis
    )
    _locator_preflight(originals)
    _recheck(originals, runtime, witness)
    return originals, original, selection


def _recheck(originals, runtime, witness):
    _recheck_authority(originals.installation, runtime, witness)
    require(protected(originals.root / "journal-authority.json") == originals.raw)
    require(protected(originals.root / "journal-binding.json") == originals.binding_raw)
    require(protected(runtime.ca_file, 65536) == originals.ca)
    require(
        protected(Path(originals.binding.values()["ca_file"]), PROFILE_BYTES)
        == originals.storage_ca
    )


def _publish(originals, locator):
    """Exclusive create or exact replay. Partial/uncertain writes remain, never reset."""
    raw = canonical_json(locator)
    require(locator == originals.locator(locator["pin_uid"], locator["genesis_head"]))
    with parent_descriptor(originals.root / LOCATOR) as (parent, name):
        _private(os.fstat(parent), directory=True)
        try:
            fd = os.open(
                name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
            )
        except FileExistsError:
            require(protected(originals.root / LOCATOR) == raw)
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                _private(os.fstat(fd))
                require(os.pread(fd, len(raw) + 1, 0) == raw)
                os.fsync(fd)
            finally:
                os.close(fd)
        else:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        os.fsync(parent)
        require(protected(originals.root / LOCATOR) == raw)
    return raw
