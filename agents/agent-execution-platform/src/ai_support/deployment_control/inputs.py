"""Bounded operator inputs and transient certificate parsing."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtendedKeyUsageOID

from ai_support.contracts import strict_json

MAX_COMMAND_BYTES = 4096
MAX_CERTIFICATE_BYTES = 65536
MAX_REGISTRATION_SECONDS = 86400
MAX_REVISION = 9007199254740991
SERVICE_ROLE = "lifecycle-jobs"
MODEL_GATEWAY_ROLE = "model-gateway"
MODEL_PROBE_RELAY_ROLE = "model-probe-relay"


def identity(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value) is None:
        raise ValueError("Invalid lifecycle identity")
    return value


def timestamp(value):
    if (
        type(value) is not str
        or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value) is None
    ):
        raise ValueError("Invalid lifecycle time")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid lifecycle time") from None


def command(action, raw):
    try:
        value = strict_json(raw, max_bytes=MAX_COMMAND_BYTES)
        fields = {
            "command_id",
            "registration_id",
            "expected_revision",
            "deployment_id",
            "environment_id",
        }
        if action == "register":
            fields |= {"service_role", "instance_id", "expires_at"}
        elif action != "revoke":
            raise ValueError("Invalid lifecycle command")
        if type(value) is not dict or set(value) != fields:
            raise ValueError("Invalid lifecycle command")
        for field in fields - {"expected_revision", "expires_at"}:
            identity(value[field])
        revision = value["expected_revision"]
        if type(revision) is not int or not 0 <= revision <= MAX_REVISION:
            raise ValueError("Invalid lifecycle revision")
        if action == "register":
            if revision != 0 or value["service_role"] not in {
                SERVICE_ROLE,
                MODEL_GATEWAY_ROLE,
                MODEL_PROBE_RELAY_ROLE,
            }:
                raise ValueError("Invalid lifecycle registration")
            timestamp(value["expires_at"])
        elif revision < 1:
            raise ValueError("Invalid lifecycle revision")
        return value
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("Invalid lifecycle command") from None


def protected_read(path, limit):
    """Read exactly owned regular protected files; never interpolate their contents."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077
                or metadata.st_size > limit
            ):
                raise ValueError("Invalid protected lifecycle input")
            raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("Invalid protected lifecycle input")
            return raw
    except OSError:
        raise ValueError("Invalid protected lifecycle input") from None


@dataclass(frozen=True, slots=True, repr=False)
class Leaf:
    fingerprint: str
    not_before: datetime
    not_after: datetime

    def __repr__(self):
        return "<LifecycleLeaf metadata>"


def leaf(raw, *, pem=False):
    """No certificate object or DER escapes this transient parser."""
    try:
        if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_CERTIFICATE_BYTES:
            raise ValueError("Invalid lifecycle certificate")
        if pem:
            certificates = x509.load_pem_x509_certificates(raw)
            if len(certificates) != 1:
                raise ValueError("Invalid lifecycle certificate")
            certificate = certificates[0]
        else:
            certificate = x509.load_der_x509_certificate(raw)
            if certificate.public_bytes(Encoding.DER) != raw:
                raise ValueError("Invalid lifecycle certificate")
        if certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError("Invalid lifecycle certificate")
        usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if ExtendedKeyUsageOID.CLIENT_AUTH not in usage:
            raise ValueError("Invalid lifecycle certificate")
        key_usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
        if not key_usage.digital_signature or key_usage.key_cert_sign:
            raise ValueError("Invalid lifecycle certificate")
        return Leaf(
            hashlib.sha256(certificate.public_bytes(Encoding.DER)).hexdigest(),
            certificate.not_valid_before_utc,
            certificate.not_valid_after_utc,
        )
    except (ValueError, TypeError, x509.ExtensionNotFound):
        raise ValueError("Invalid lifecycle certificate") from None
