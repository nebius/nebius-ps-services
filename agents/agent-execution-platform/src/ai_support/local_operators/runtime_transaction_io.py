"""Protected fixed-action IPC with concrete SQL child custody."""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control._installation_child import _Attempt, _ChildCustody
from ai_support.deployment_control.chart_preview import _write
from ai_support.deployment_control.installation_database_io import (
    CA_BYTES,
    validate_password,
    validate_payload,
)

from .inputs import require, revision, text
from .journal import digest, shape
from .runtime_transaction_child import REQUEST_BYTES
from .runtime_transactions import RESULT_BYTES, validate_action


def validate_result(action, data, result):
    """Closed, bounded replies before any verifier or custody effect is selected."""
    from ai_support import local_factors as factors

    from .journal import sha

    require(type(result) is dict and len(canonical_json(result)) <= RESULT_BYTES)
    if action == "password_begin":
        require(type(result.get("reserved")) is bool)
        expected = {"reserved"}
        if result["reserved"]:
            expected |= {"attempt_id", "password_phc", "expires_at"}
    elif action == "factor_finish":
        require(type(result.get("accepted")) is bool)
        expected = {"accepted"}
        if result["accepted"]:
            expected |= {"authority", "expires_at"}
    elif action == "factor_begin":
        expected = {"attempt_id", "enrollment_id"}
        expected |= (
            {"recovery_verifiers"}
            if data["recovery"]
            else {"secret_name", "secret_uid", "seed_hmac"}
        )
    else:
        expected = {
            "challenge": {"challenge_id", "expires_at", "stage"},
            "password_finish": {"accepted"},
            "not_started": {"state"},
            "current_session": {"operator_id", "authority", "revision", "expires_at"},
        }[action]
    shape(result, expected)
    for name in (
        "challenge_id",
        "attempt_id",
        "enrollment_id",
        "operator_id",
        "secret_name",
        "secret_uid",
    ):
        if name in result:
            text(result[name])
    if "revision" in result:
        revision(result["revision"])
    if "seed_hmac" in result:
        sha(result["seed_hmac"])
    if "password_phc" in result and result["password_phc"] is not None:
        factors.PasswordVerifier(result["password_phc"])
    if "recovery_verifiers" in result:
        records = result["recovery_verifiers"]
        require(type(records) is list and len(records) == 10)
        for index, record in enumerate(records):
            shape(record, {"slot_id", "salt", "digest"})
            require(type(record["slot_id"]) is int and record["slot_id"] == index)
            factors.RecoveryVerifier(**record)
    if "expires_at" in result:
        require(type(result["expires_at"]) is str)
        expiry = datetime.fromisoformat(result["expires_at"])
        require(
            expiry.tzinfo is not None
            and expiry.utcoffset() == UTC.utcoffset(expiry)
            and expiry.isoformat() == result["expires_at"]
        )
    if action == "challenge":
        require(result["stage"] == "password_required")
    if action == "password_finish":
        require(type(result["accepted"]) is bool)
    if action == "not_started":
        require(result["state"] == "failed")
    if "authority" in result:
        require(result["authority"] in {"authenticated", "recovery_only"})
        if action == "factor_finish":
            require(
                result["authority"] == ("recovery_only" if data["recovery"] else "authenticated")
            )
        elif data["sensitive"]:
            require(result["authority"] == "authenticated")
    return result


@dataclass(frozen=True, slots=True, repr=False)
class RuntimeAuthenticationObservation:
    state: str
    local_quiescent: bool
    result: dict | None = None


class RuntimeAuthenticationChildOwner(_ChildCustody):
    """Only this fixed child; protected result never enters ordinary output."""

    def run(self, payload, action, data, password, ca, end, cancel_event):
        deadline_valid = type(end) in (int, float) and math.isfinite(end)
        if not self._lock.acquire(blocking=False):
            return RuntimeAuthenticationObservation("unresolved", False)
        attempt = None
        result = RuntimeAuthenticationObservation("unresolved", True)
        try:
            if self._pending:
                return RuntimeAuthenticationObservation("unresolved", False)
            value = validate_payload(payload)
            validate_action(action, data)
            validate_password(password)
            require(
                type(ca) is bytes
                and 0 < len(ca) <= CA_BYTES
                and digest(ca) == value["target"]["ca_sha256"]
            )
            require(
                type(end) in (int, float)
                and math.isfinite(end)
                and end > time.monotonic()
                and not cancel_event.is_set()
            )
            raw = canonical_json({"payload": value, "action": action, "data": data, "end": end})
            require(len(raw) <= REQUEST_BYTES)
            attempt = _Attempt(
                Path(tempfile.mkdtemp(prefix="runtime-auth-sql-", dir=self.directory))
            )
            self._pending.append(attempt)
            _write(attempt.root, "ca.pem", ca)
            _write(attempt.root, "empty", b"")
            with (
                tempfile.TemporaryFile(dir=attempt.root) as request,
                tempfile.TemporaryFile(dir=attempt.root) as credential,
                tempfile.TemporaryFile(dir=attempt.root) as reply,
            ):
                request.write(raw)
                request.seek(0)
                credential.write(password)
                credential.seek(0)
                require(end > time.monotonic() and not cancel_event.is_set())
                attempt.child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-m",
                        "ai_support.local_operators.runtime_transaction_child",
                        str(request.fileno()),
                        str(credential.fileno()),
                        str(reply.fileno()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=attempt.root,
                    close_fds=True,
                    pass_fds=(request.fileno(), credential.fileno(), reply.fileno()),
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
                require(
                    observed["state"] in {"completed", "capacity", "unresolved"}
                    and observed["implementation"] == "binary"
                    and type(observed["libpq_version"]) is int
                    and 180000 <= observed["libpq_version"] < 190000
                )
                protected_result = None
                if observed["state"] == "completed":
                    require(0 < os.fstat(reply.fileno()).st_size <= RESULT_BYTES)
                    reply.seek(0)
                    encoded = reply.read(RESULT_BYTES + 1)
                    protected_result = strict_json(encoded, max_bytes=RESULT_BYTES)
                    require(canonical_json(protected_result) == encoded)
                    validate_result(action, data, protected_result)
                result = RuntimeAuthenticationObservation(observed["state"], True, protected_result)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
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
        if not quiet:
            return RuntimeAuthenticationObservation("unresolved", False)
        if not deadline_valid or cancel_event.is_set() or time.monotonic() >= end:
            return RuntimeAuthenticationObservation("unresolved", True)
        return result
