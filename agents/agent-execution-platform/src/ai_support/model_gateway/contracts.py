"""Closed gateway commands. Parsing never establishes identity or authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.inputs import MAX_REVISION, identity

MAX_COMMAND_BYTES = 4096
MAX_MODELS = 256
_COMMON = {"operation_id", "expected_designation_revision", "boot_epoch", "boot_id"}
_DIGESTS = {
    "loaded_configuration_digest",
    "loaded_release_manifest_digest",
    "loaded_mapping_digest",
    "loaded_runtime_digest",
}


class GatewayError(ValueError):
    """Fixed public diagnostic without protected inputs or database details."""


def require(value):
    if not value:
        raise GatewayError("Model gateway request refused")


def digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def text(value):
    require(type(value) is str and 0 < len(value) <= 512 and "\x00" not in value)
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise GatewayError("Model gateway request refused") from None
    return value


def revision(value, *, zero=False):
    require(type(value) is int and (0 if zero else 1) <= value <= MAX_REVISION)
    return value


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class Command:
    action: str
    canonical_bytes: bytes

    @property
    def record(self):
        return strict_json(self.canonical_bytes, max_bytes=MAX_COMMAND_BYTES)

    @property
    def request_digest(self):
        return sha(canonical_json({"action": self.action, "command": self.record}))


def command(action, raw):
    """Reject extra fields, coercion, duplicate keys and caller authority flags."""
    shapes = {
        "boot": {"operation_id", "expected_designation_revision", "expected_boot_epoch", "boot_id"},
        "prepare": _COMMON | {"pending_publication_id"},
        "acknowledge": _COMMON | {"load_id", "load_generation"} | _DIGESTS,
        "status": _COMMON | {"load_id"},
        "inputs": _COMMON | {"load_id"},
        "designate": {
            "operation_id",
            "deployment_id",
            "environment_id",
            "registration_id",
            "expected_registration_revision",
            "expected_designation_revision",
        },
    }
    try:
        require(type(raw) is bytes and 0 < len(raw) <= MAX_COMMAND_BYTES)
        value = strict_json(raw, max_bytes=MAX_COMMAND_BYTES)
        require(action in shapes and type(value) is dict and set(value) == shapes[action])
        for field, item in value.items():
            if field in _DIGESTS:
                digest(item)
            elif field in {"expected_boot_epoch", "expected_designation_revision"}:
                revision(item, zero=field == "expected_boot_epoch" or action == "designate")
            elif field in {"boot_epoch", "load_generation", "expected_registration_revision"}:
                revision(item)
            else:
                identity(item)
        return Command(action, canonical_json(value))
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError):
        raise GatewayError("Model gateway request refused") from None
