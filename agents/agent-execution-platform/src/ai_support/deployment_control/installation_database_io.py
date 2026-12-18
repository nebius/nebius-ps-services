"""Closed SQL child transport; only the lifecycle owner authorizes a creation send."""

from __future__ import annotations

import ipaddress
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import validate_binding
from ai_support.local_operators.journal import ObjectVersion, digest, sha, shape, text

from ._installation_child import _Attempt, _ChildCustody
from .chart_preview import _write
from .installation_domain_profiles import origin_profile
from .target_inputs import _pin

CONTROL_BYTES = 64 * 1024
ORIGIN_BYTES = 32 * 1024
CA_BYTES = 64 * 1024
PASSWORD_BYTES = 4096
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def validate_target(value):
    shape(value, {"hostname", "port", "ca_sha256"})
    host = value["hostname"]
    if (
        type(host) is not str
        or not 1 <= len(host) <= 253
        or not host.isascii()
        or not all(_LABEL.fullmatch(label) for label in host.split("."))
        or all(label.isdigit() for label in host.split("."))
        or re.fullmatch(
            r"(?:0[xX][0-9a-fA-F]+|[0-9]+)(?:\.(?:0[xX][0-9a-fA-F]+|[0-9]+)){0,3}", host
        )
        or type(value["port"]) is not int
        or not 1 <= value["port"] <= 65535
    ):
        raise ValueError("installation_database_target")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("installation_database_target")
    sha(value["ca_sha256"])
    return dict(value)


def _identity(value):
    shape(value, {"deployment_id", "environment_id", "recovery_generation"})
    for item in value.values():
        text(item)


def validate_payload(payload):
    """Structural binding only; a payload is never proof of dispatch authority."""
    shape(payload, {"binding", "target", "origin", "pin_record", "schema"})
    # Canonical JSON would turn an integral float into an integer; validate
    # this exact caller type before taking the detached canonical snapshot.
    validate_target(payload["target"])
    raw = canonical_json(payload)
    if len(raw) > CONTROL_BYTES:
        raise ValueError("installation_database_input")
    value = strict_json(raw, max_bytes=CONTROL_BYTES)
    binding = validate_binding(value["binding"])
    profile = origin_profile(value["origin"])
    if binding["database_name"] != profile.domain:
        raise ValueError("installation_database_binding")
    target, origin = validate_target(value["target"]), value["origin"]
    shape(
        origin,
        {
            "format",
            *profile.extra_fields,
            "original_authority_sha256",
            "journal_authority_sha256",
            "database_authority_sha256",
            "identity",
            "operation_id",
            "profile_sha256",
            "binding_sha256",
            "target",
            "original_target",
            "installation",
        },
    )
    if len(canonical_json(origin)) > ORIGIN_BYTES:
        raise ValueError("installation_database_origin")
    for field in (
        "original_authority_sha256",
        "journal_authority_sha256",
        "database_authority_sha256",
        "profile_sha256",
        "binding_sha256",
    ):
        sha(origin[field])
    _identity(origin["identity"])
    text(origin["operation_id"])
    if (
        origin["format"] != profile.format("database-origin")
        or origin["target"] != target
        or origin["binding_sha256"] != digest(canonical_json(binding))
    ):
        raise ValueError("installation_database_origin")
    original = origin["original_target"]
    shape(original, {"api_origin", "ca_sha256", "cluster_namespace", "control_namespace"})
    sha(original["ca_sha256"])
    text(original["api_origin"], 2048)
    cluster, control = _pin(original["cluster_namespace"]), _pin(original["control_namespace"])
    if cluster.name != "kube-system" or cluster.name == control.name or cluster.uid == control.uid:
        raise ValueError("installation_database_original_target")
    record, locator = value["pin_record"], origin["installation"]
    shape(record, {"pin", "installation"})
    shape(
        locator,
        {
            "format",
            "identity",
            "kubernetes_api_origin",
            "namespace",
            "pin_uid",
            "pin_sha256",
            "genesis_head",
        },
    )
    _identity(locator["identity"])
    text(locator["pin_uid"])
    sha(locator["pin_sha256"])
    pin = record["pin"]
    shape(
        pin,
        {
            "format",
            "identity",
            "initialization_id",
            "profile_sha256",
            "service_binding_id",
            "endpoint",
            "region",
            "bucket",
            "key_prefix",
            "head_key",
        },
    )
    for field in ("initialization_id", "service_binding_id", "region", "bucket", "key_prefix"):
        text(pin[field])
    text(pin["endpoint"], 2048)
    text(pin["head_key"], 1024)
    ObjectVersion.parse(locator["genesis_head"], pin["head_key"])
    if (
        locator["format"] != "aep.local-journal-installation.v1"
        or pin["format"] != "aep.local-journal-initialization.v1"
        or record["installation"] != locator
        or locator["identity"] != origin["identity"]
        or pin["identity"] != origin["identity"]
        or pin["profile_sha256"] != origin["profile_sha256"]
        or locator["kubernetes_api_origin"] != original["api_origin"]
        or locator["namespace"] != control.name
        or locator["pin_sha256"] != digest(canonical_json(pin))
        or len(canonical_json(record)) > 16384
    ):
        raise ValueError("installation_database_attachment")
    from .installation_schema_authority import validate_projection

    validate_projection(value["schema"], origin)
    return value


def validate_password(password):
    if type(password) is not bytes or not 1 <= len(password) <= PASSWORD_BYTES or b"\0" in password:
        raise ValueError("installation_database_credential")
    return password.decode("utf-8", "strict")


@dataclass(frozen=True, slots=True)
class DatabaseObservation:
    state: str
    local_quiescent: bool
    implementation: str | None = None
    libpq_version: int | None = None


class DatabaseChildOwner(_ChildCustody):
    """Own exact SQL children and retain their protected workspace until joined."""

    def run(self, mode, payload, password: bytes, ca: bytes, end: float, cancel_event):
        if not self._lock.acquire(blocking=False):
            return DatabaseObservation("unresolved", False)
        attempt = None
        result = DatabaseObservation("unresolved", True)
        try:
            if self._pending:
                return DatabaseObservation("unresolved", False)
            if mode not in {"preflight", "create", "observe"}:
                raise ValueError("installation_database_mode")
            value = validate_payload(payload)
            validate_password(password)
            if (
                type(ca) is not bytes
                or not 0 < len(ca) <= CA_BYTES
                or digest(ca) != value["target"]["ca_sha256"]
                or type(end) not in (int, float)
                or not math.isfinite(end)
                or end <= time.monotonic()
                or cancel_event.is_set()
            ):
                raise ValueError("installation_database_input")
            attempt = _Attempt(Path(tempfile.mkdtemp(prefix="database-", dir=self.directory)))
            self._pending.append(attempt)
            _write(attempt.root, "ca.pem", ca)
            _write(attempt.root, "empty", b"")
            # Unlinked protected files keep secret material out of argv, environment,
            # durable evidence and pipe buffers. Descriptors are inherited explicitly.
            with (
                tempfile.TemporaryFile(dir=attempt.root) as request,
                tempfile.TemporaryFile(dir=attempt.root) as credential,
            ):
                request.write(canonical_json({"mode": mode, "payload": value, "end": end}))
                request.seek(0)
                credential.write(password)
                credential.seek(0)
                if end <= time.monotonic() or cancel_event.is_set():
                    raise ValueError("installation_database_cancelled")
                attempt.child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-m",
                        "ai_support.deployment_control.installation_database_child",
                        str(request.fileno()),
                        str(credential.fileno()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=attempt.root,
                    close_fds=True,
                    pass_fds=(request.fileno(), credential.fileno()),
                    env={
                        "PATH": os.defpath,
                        "HOME": str(attempt.root),
                        "PSYCOPG_IMPL": "binary",
                        "PGSYSCONFDIR": str(attempt.root),
                        "PGSERVICEFILE": str(attempt.root / "empty"),
                        "PGPASSFILE": str(attempt.root / "empty"),
                    },
                )
                observed = self._receive(attempt.child, end, cancel_event)
                shape(observed, {"state", "implementation", "libpq_version"})
                if (
                    observed["state"] not in {"absent", "present", "unresolved"}
                    or observed["implementation"] not in {"binary", "c", "python"}
                    or type(observed["libpq_version"]) is not int
                    or not 10000 <= observed["libpq_version"] <= 999999
                ):
                    raise ValueError("installation_database_reply")
                if (
                    observed["implementation"] != "binary"
                    or not 180000 <= observed["libpq_version"] < 190000
                ):
                    observed["state"] = "unresolved"
                result = DatabaseObservation(
                    observed["state"], True, observed["implementation"], observed["libpq_version"]
                )
        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            RecursionError,
            subprocess.SubprocessError,
        ):
            pass
        finally:
            try:
                quiet = attempt is None or self._reap(attempt)
                if attempt is not None and quiet:
                    self._pending.remove(attempt)
            finally:
                self._lock.release()
        return (
            result
            if quiet
            else DatabaseObservation(
                "unresolved", False, result.implementation, result.libpq_version
            )
        )
