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
from .transaction_child import REQUEST_BYTES
from .transactions import RESULT_BYTES, validate_action


def validate_result(action, data, result):
    """Closed replies before any parent uses them to choose an external effect."""
    fields = {
        "platform_probe": {"completed_enrollment"},
        "prepare_reserve": {"enrollment_id", "operator_id", "kind", "revision", "expires_at"},
        "factor_stage": {"state"},
        "custody_commit": {"state"},
        "disclosure_claim": {"enrollment_id", "operator_id", "username", "expires_at"},
        "confirmation_reserve": {
            "attempt_id",
            "password_phc",
            "nonce_sha256",
            "seed_hmac",
            "secret_name",
            "secret_uid",
        },
        "confirmation_complete": {"confirmed"},
        "factor_not_started": {"state"},
        "disable": {"operator_id", "revision", "state", "external_acknowledgment"},
    }
    if action in {"status", "abandon"}:
        expected = {
            "enrollment_id",
            "operator_id",
            "state",
            "revision",
            "disclosure_claimed",
            "external_acknowledgment",
        }
    elif action == "enrollment_inspect":
        expected = (
            {"secret_name", "seed_hmac"}
            if data["purpose"] == "reconcile"
            else {"operator_id", "username", "revision"}
        )
    else:
        expected = fields[action]
    shape(result, expected)
    for name in (
        "enrollment_id",
        "operator_id",
        "username",
        "attempt_id",
        "secret_name",
        "secret_uid",
    ):
        if name in result:
            text(result[name])
    if "enrollment_id" in result:
        require(result["enrollment_id"] == data["enrollment_id"])
    if "revision" in result:
        revision(result["revision"])
    for name in ("completed_enrollment", "confirmed", "disclosure_claimed"):
        if name in result:
            require(type(result[name]) is bool)
    for name in ("seed_hmac", "nonce_sha256"):
        if name in result:
            from .journal import sha

            sha(result[name])
    if "password_phc" in result:
        from ai_support.local_factors import PasswordVerifier

        PasswordVerifier(result["password_phc"])
    if "expires_at" in result:
        require(type(result["expires_at"]) is str)
        expiry = datetime.fromisoformat(result["expires_at"])
        require(
            expiry.tzinfo is not None
            and expiry.utcoffset() == UTC.utcoffset(expiry)
            and expiry.isoformat() == result["expires_at"]
        )
    if "external_acknowledgment" in result:
        require(result["external_acknowledgment"] == "pending")
    if action == "prepare_reserve":
        require(
            result["kind"] == data["kind"]
            and result["operator_id"] == data["operator_id"]
            and result["revision"] == data["expected_revision"]
        )
    states = {
        "factor_stage": "unknown",
        "custody_commit": "custodied",
        "factor_not_started": "failed",
        "abandon": "abandoned",
        "disable": "disabled",
    }
    if action in states:
        require(result["state"] == states[action])
    if action == "status":
        require(result["state"] in {"prepared", "unknown", "custodied", "confirmed", "abandoned"})
    if action == "disable":
        require(
            result["operator_id"] == data["operator_id"]
            and result["revision"] == data["expected_revision"] + 1
        )
    return result


@dataclass(frozen=True, slots=True, repr=False)
class OperatorTransactionObservation:
    state: str
    local_quiescent: bool
    result: dict | None = None


class OperatorChildOwner(_ChildCustody):
    """Only this fixed child; protected result never enters ordinary output."""

    def run(self, payload, action, data, password, ca, end, cancel_event):
        if not self._lock.acquire(blocking=False):
            return OperatorTransactionObservation("unresolved", False)
        attempt = None
        result = OperatorTransactionObservation("unresolved", True)
        try:
            if self._pending:
                return OperatorTransactionObservation("unresolved", False)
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
            attempt = _Attempt(Path(tempfile.mkdtemp(prefix="operator-sql-", dir=self.directory)))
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
                        "ai_support.local_operators.transaction_child",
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
                result = OperatorTransactionObservation(observed["state"], True, protected_result)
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
            return OperatorTransactionObservation("unresolved", False)
        if cancel_event.is_set() or time.monotonic() >= end:
            return OperatorTransactionObservation("unresolved", True)
        return result
