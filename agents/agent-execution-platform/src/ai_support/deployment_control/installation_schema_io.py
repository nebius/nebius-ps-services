"""Concrete captured SQL child transport with retained package/credential custody."""

import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ai_support.contracts import canonical_json
from ai_support.db.application_installation_context import _validate_capture, _wire_context
from ai_support.local_operators.journal import digest, shape

from ._installation_capture import write_capture
from ._installation_child import _Attempt, _ChildCustody
from .chart_preview import _write
from .installation_database_io import (
    CA_BYTES,
    DatabaseObservation,
    validate_password,
    validate_payload,
)
from .installation_domain_profiles import origin_profile
from .installation_schema_bootstrap import BOOTSTRAP


class SchemaChildOwner(_ChildCustody):
    """One fixed schema command. Captured inputs alone never grant dispatch."""

    def run(self, mode, payload, captured, application_context, password, ca, end, cancel_event):
        if not self._lock.acquire(blocking=False):
            return DatabaseObservation("unresolved", False)
        attempt = None
        result = DatabaseObservation("unresolved", True)
        try:
            if self._pending:
                return DatabaseObservation("unresolved", False)
            if mode not in {"preflight", "create", "observe"}:
                raise ValueError("installation_schema_mode")
            value = validate_payload(payload)
            context = _wire_context(application_context, value)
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
                raise ValueError("installation_schema_input")
            attempt = _Attempt(Path(tempfile.mkdtemp(prefix="schema-", dir=self.directory)))
            self._pending.append(attempt)
            manifest, libraries = write_capture(
                attempt.root,
                captured,
                end,
                cancel_event,
                domain=origin_profile(value["origin"]).domain,
            )
            if digest(captured.manifest) != value["schema"]["origin"]["migration_manifest_sha256"]:
                raise ValueError("installation_schema_manifest")
            _validate_capture(value, manifest)
            _write(attempt.root, "ca.pem", ca)
            _write(attempt.root, "empty", b"")
            with (
                tempfile.TemporaryFile(dir=attempt.root) as request,
                tempfile.TemporaryFile(dir=attempt.root) as credential,
            ):
                control = canonical_json(
                    {
                        "mode": mode,
                        "payload": value,
                        "end": end,
                        "manifest": manifest,
                        "libraries": libraries,
                        "application_context": context,
                    }
                )
                if len(control) > 2 * 1024**2 + 65536:
                    raise ValueError("installation_schema_request_bounds")
                request.write(control)
                request.seek(0)
                credential.write(password)
                credential.seek(0)
                if end <= time.monotonic() or cancel_event.is_set():
                    raise ValueError("installation_schema_cancelled")
                attempt.child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "-c",
                        BOOTSTRAP,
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
            shape(observed, {"state", "implementation", "libpq_version", "package_files_sha256"})
            if (
                observed["state"] not in {"absent", "present", "unresolved"}
                or observed["implementation"] != "binary"
                or type(observed["libpq_version"]) is not int
                or not 180000 <= observed["libpq_version"] < 190000
                or observed["package_files_sha256"]
                != value["schema"]["origin"]["package_files_sha256"]
            ):
                raise ValueError("installation_schema_reply")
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
