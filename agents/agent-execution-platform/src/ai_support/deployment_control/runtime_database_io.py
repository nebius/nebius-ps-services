"""Protected transport for the fixed runtime-original readback child."""

import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import digest, shape

from ._installation_child import _Attempt, _ChildCustody
from .chart_preview import _write
from .installation_database_io import (
    CA_BYTES,
    DatabaseObservation,
    validate_password,
    validate_payload,
)


class RuntimeDatabaseChildOwner(_ChildCustody):
    """One fixed runtime readback command; input data never grants authority."""

    def run(self, payload, password: bytes, ca: bytes, end: float, cancel_event):
        if not self._lock.acquire(blocking=False):
            return DatabaseObservation("unresolved", False)
        attempt = None
        result = DatabaseObservation("unresolved", True)
        try:
            if self._pending:
                return DatabaseObservation("unresolved", False)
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
                raise ValueError("runtime_database_input")
            attempt = _Attempt(
                Path(tempfile.mkdtemp(prefix="runtime-database-", dir=self.directory))
            )
            self._pending.append(attempt)
            _write(attempt.root, "ca.pem", ca)
            _write(attempt.root, "empty", b"")
            # Unlinked protected files keep secret material out of argv, environment,
            # durable evidence and pipe buffers. Descriptors are inherited explicitly.
            with (
                tempfile.TemporaryFile(dir=attempt.root) as request,
                tempfile.TemporaryFile(dir=attempt.root) as credential,
            ):
                request.write(canonical_json({"payload": value, "end": end}))
                request.seek(0)
                credential.write(password)
                credential.seek(0)
                if end <= time.monotonic() or cancel_event.is_set():
                    raise ValueError("runtime_database_cancelled")
                attempt.child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-m",
                        "ai_support.deployment_control.runtime_database_child",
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
                    observed["state"] not in {"present", "unresolved"}
                    or observed["implementation"] not in {"binary", "c", "python"}
                    or type(observed["libpq_version"]) is not int
                    or not 10000 <= observed["libpq_version"] <= 999999
                ):
                    raise ValueError("runtime_database_reply")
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
            KeyError,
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
        if (
            not quiet
            or result.state != "unresolved"
            and (cancel_event.is_set() or time.monotonic() >= end)
        ):
            return DatabaseObservation("unresolved", quiet)
        return result
