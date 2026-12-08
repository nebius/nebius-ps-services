"""Protected fixed-action IPC with concrete SQL child custody."""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control._installation_child import _Attempt, _ChildCustody
from ai_support.deployment_control.chart_preview import _write
from ai_support.deployment_control.installation_database_io import (
    CA_BYTES,
    validate_password,
    validate_payload,
)

from .inputs import require
from .journal import digest, shape
from .migration_journal_child import REQUEST_BYTES
from .migration_journal_transactions import RESULT_BYTES, validate_action, validate_result


@dataclass(frozen=True, slots=True, repr=False)
class MigrationJournalObservation:
    state: str
    local_quiescent: bool
    result: dict | None = None


class MigrationJournalChildOwner(_ChildCustody):
    """Only this fixed child; protected result never enters ordinary output."""

    def run(self, payload, action, data, password, ca, end, cancel_event):
        deadline_valid = type(end) in (int, float) and math.isfinite(end)
        if not self._lock.acquire(blocking=False):
            return MigrationJournalObservation("unresolved", False)
        attempt = None
        result = MigrationJournalObservation("unresolved", True)
        try:
            if self._pending:
                return MigrationJournalObservation("unresolved", False)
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
                Path(tempfile.mkdtemp(prefix="migration-journal-sql-", dir=self.directory))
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
                        "ai_support.local_operators.migration_journal_child",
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
                    observed["state"] in {"completed", "unresolved"}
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
                    validate_result(value, action, data, protected_result)
                result = MigrationJournalObservation(observed["state"], True, protected_result)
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
            return MigrationJournalObservation("unresolved", False)
        if not deadline_valid or cancel_event.is_set() or time.monotonic() >= end:
            return MigrationJournalObservation("unresolved", True)
        return result
