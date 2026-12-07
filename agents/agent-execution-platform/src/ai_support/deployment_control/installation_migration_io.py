"""Concrete non-SQL child description of captured first-party migration bytes."""

from __future__ import annotations

import hashlib
import math
import os
import subprocess
import sys
import sysconfig
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ai_support.contracts import canonical_json, strict_json
from ai_support.migration_artifacts import describe_migration_wheel

from ._installation_child import _Attempt, _ChildCustody
from .installation_migration_bootstrap import BOOTSTRAP
from .installation_migration_inputs import capture_application_migrations


def _sha(value):
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
class MigrationDescription:
    state: str
    local_quiescent: bool
    inventory_sha256: str | None = None
    package_files_sha256: str | None = None
    runtime_lock_sha256: str | None = None
    origins: tuple[tuple[str, str], ...] = ()


class MigrationChildOwner(_ChildCustody):
    """Custody for one fixed child, not an executor or SQL authority owner."""

    _reply_limit = 16 * 1024

    def run(
        self,
        original,
        selection,
        migration_artifact_id,
        wheel_artifact_id,
        cosign,
        end,
        cancel_event,
    ):
        if not self._lock.acquire(blocking=False):
            return MigrationDescription("unresolved", False)
        attempt = None
        result = MigrationDescription("unresolved", True)
        try:
            if self._pending:
                return MigrationDescription("unresolved", False)
            if (
                type(end) not in (int, float)
                or not math.isfinite(end)
                or end <= time.monotonic()
                or cancel_event.is_set()
            ):
                raise ValueError("migration_description_input")
            captured = capture_application_migrations(
                original,
                selection,
                migration_artifact_id,
                wheel_artifact_id,
                cosign,
                cancel_event=cancel_event,
            )
            if end <= time.monotonic() or cancel_event.is_set():
                raise ValueError("migration_description_cancelled")
            manifest = strict_json(captured.manifest, max_bytes=2 * 1024**2)
            if captured.manifest != describe_migration_wheel(
                captured.wheel, manifest["wheel"]["artifact_id"]
            ):
                raise ValueError("migration_description_input")
            attempt = _Attempt(Path(tempfile.mkdtemp(prefix="migration-", dir=self.directory)))
            self._pending.append(attempt)
            package = attempt.root / "package"
            package.mkdir(mode=0o700)
            for relative, raw in captured.wheel.files:
                if end <= time.monotonic() or cancel_event.is_set():
                    raise ValueError("migration_description_cancelled")
                destination = package / relative
                # Captured records originate in the wheel validator. Recheck the
                # component boundary before writes even for direct component use.
                parts = relative.split("/")
                if (
                    parts[0] != "ai_support"
                    or any(p in {"", ".", ".."} for p in parts)
                    or "\\" in relative
                ):
                    raise ValueError("migration_description_path")
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                descriptor = os.open(
                    destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400
                )
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
            libraries = sorted(
                {
                    str(Path(sysconfig.get_path(key)).resolve(strict=True))
                    for key in ("purelib", "platlib")
                }
            )
            with tempfile.TemporaryFile(dir=attempt.root) as request:
                request.write(
                    canonical_json({"manifest": manifest, "libraries": libraries, "end": end})
                )
                request.seek(0)
                if end <= time.monotonic() or cancel_event.is_set():
                    raise ValueError("migration_description_cancelled")
                attempt.child = subprocess.Popen(
                    [sys.executable, "-I", "-B", "-S", "-c", BOOTSTRAP, str(request.fileno())],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=attempt.root,
                    close_fds=True,
                    pass_fds=(request.fileno(),),
                    env={"PATH": os.defpath, "HOME": str(attempt.root)},
                )
                observed = self._receive(attempt.child, end, cancel_event)
            units = [
                {key: row[key] for key in ("version", "entrypoint", "source_paths")}
                for row in manifest["units"]
            ]
            expected = {
                "state": "described",
                "inventory_sha256": _sha(canonical_json(units)),
                "package_files_sha256": _sha(canonical_json(manifest["files"])),
                "runtime_lock_sha256": manifest["runtime_lock_sha256"],
            }
            if type(observed) is not dict or set(observed) != {*expected, "origins"}:
                raise ValueError("migration_description_reply")
            if any(observed[key] != value for key, value in expected.items()):
                raise ValueError("migration_description_reply")
            origins = observed["origins"]
            file_paths = {row["path"] for row in manifest["files"]}
            if type(origins) is not list or not 1 <= len(origins) <= 100:
                raise ValueError("migration_description_reply")
            for row in origins:
                if (
                    type(row) is not list
                    or len(row) != 2
                    or any(type(v) is not str for v in row)
                    or row[1] not in file_paths
                    or not (row[0] == "ai_support" or row[0].startswith("ai_support."))
                ):
                    raise ValueError("migration_description_reply")
            if (
                origins != sorted(origins)
                or len({row[0] for row in origins}) != len(origins)
                or "ai_support.db.migration_inventory" not in {row[0] for row in origins}
            ):
                raise ValueError("migration_description_reply")
            result = MigrationDescription(
                "described",
                True,
                expected["inventory_sha256"],
                expected["package_files_sha256"],
                expected["runtime_lock_sha256"],
                tuple(map(tuple, origins)),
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
            or result.state == "described"
            and (cancel_event.is_set() or time.monotonic() >= end)
        ):
            return MigrationDescription("unresolved", quiet)
        return result
