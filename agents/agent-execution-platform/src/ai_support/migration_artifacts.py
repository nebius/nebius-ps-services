"""Deterministic migration descriptions bound to one complete ordinary wheel."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import stat
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser

from ai_support.configuration_support_instruction_sources import (
    _FILE_BYTES as _INSTRUCTION_BYTES,
)
from ai_support.configuration_support_instruction_sources import (
    _FILES as _INSTRUCTION_COUNT,
)
from ai_support.configuration_support_instruction_sources import (
    _TOTAL_BYTES as _INSTRUCTION_TOTAL,
)
from ai_support.configuration_support_instruction_sources import (
    _path as _instruction_path,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.historical_migration_data import (
    HISTORICAL_PERMISSION_RESOURCE,
    verify_historical_permission_input,
)
from ai_support.db.migration_inventory import parse_inventory
from ai_support.deployment_control.installation_domain_profiles import domain_profile

# An ordinary 313-member wheel measured 1,006,917 compressed / 4,640,134
# uncompressed bytes, largest member 1,285,028 bytes. These are explicit ceilings.
WHEEL_LIMIT = 32 * 1024**2
PACKAGE_LIMIT = 64 * 1024**2
MEMBER_LIMIT = 8 * 1024**2
MEMBER_COUNT = 4096
MANIFEST_LIMIT = 2 * 1024**2
RUNTIME_LOCK = "ai_support/data/agent-runtime.uv.lock"
_INSTRUCTION_ROOT = "ai_support/data/support-agent-skills/"
_DIST = re.compile(r"agent_execution_platform-[A-Za-z0-9.+_]+\.dist-info")
_PATH = re.compile(r"[A-Za-z0-9_.+/-]+")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,254}")


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class CapturedMigrationWheel:
    """Immutable bytes; authentication remains the installation owner's duty."""

    wheel_sha256: str
    files: tuple[tuple[str, bytes], ...]


def inspect_migration_wheel(raw: bytes, domain: str = "application_db") -> CapturedMigrationWheel:
    profile = domain_profile(domain)
    resource = profile.inventory_resource
    if type(raw) is not bytes or not 0 < len(raw) <= WHEEL_LIMIT:
        raise ValueError("migration_wheel_limit")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if not 0 < len(entries) <= MEMBER_COUNT:
                raise ValueError("migration_wheel_members")
            names, folded, roots, total = set(), set(), set(), 0
            instruction_count = instruction_total = 0
            for entry in entries:
                path = entry.filename
                mode = entry.external_attr >> 16
                parts = path.split("/")
                if (
                    _PATH.fullmatch(path) is None
                    or any(part in {"", ".", ".."} for part in parts)
                    or path != entry.orig_filename
                    or path in names
                    or path.casefold() in folded
                    or entry.is_dir()
                    or entry.flag_bits & 1
                    or stat.S_IFMT(mode) not in {0, stat.S_IFREG}
                    or entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                    or not 0 <= entry.file_size <= MEMBER_LIMIT
                    or not 0 <= entry.compress_size <= WHEEL_LIMIT
                ):
                    raise ValueError("migration_wheel_member")
                if parts[0] != "ai_support" and _DIST.fullmatch(parts[0]) is None:
                    raise ValueError("migration_wheel_layout")
                if parts[0] == "ai_support":
                    if path.startswith(_INSTRUCTION_ROOT) and path.endswith(".md"):
                        _instruction_path(path.removeprefix(_INSTRUCTION_ROOT))
                        instruction_count += 1
                        instruction_total += entry.file_size
                        if (
                            stat.S_IFMT(mode) != stat.S_IFREG
                            or mode & 0o111
                            or not 0 < entry.file_size <= _INSTRUCTION_BYTES
                            or instruction_count > _INSTRUCTION_COUNT
                            or instruction_total > _INSTRUCTION_TOTAL
                        ):
                            raise ValueError("migration_wheel_instruction_member")
                    elif not (
                        path.endswith((".py", ".json", ".uv.lock")) or path == "ai_support/py.typed"
                    ):
                        raise ValueError("migration_wheel_package_file")
                total += entry.file_size
                if total > PACKAGE_LIMIT:
                    raise ValueError("migration_wheel_limit")
                names.add(path)
                folded.add(path.casefold())
                roots.add(parts[0])
            if len(roots) != 2 or "ai_support" not in roots:
                raise ValueError("migration_wheel_layout")
            # Reject file/directory collisions before creating any output directory.
            if any(
                "/".join(path.split("/")[:n]).casefold() in folded
                for path in names
                for n in range(1, len(path.split("/")))
            ):
                raise ValueError("migration_wheel_collision")
            dist = next(root for root in roots if root != "ai_support")
            contents = {}
            for entry in entries:
                with archive.open(entry) as stream:
                    value = stream.read(MEMBER_LIMIT + 1)
                if len(value) != entry.file_size:
                    raise ValueError("migration_wheel_member")
                contents[entry.filename] = value
            metadata = BytesParser().parsebytes(contents[dist + "/WHEEL"])
            for key, expected in {
                "Wheel-Version": ["1.0"],
                "Root-Is-Purelib": ["true"],
                "Tag": ["py3-none-any"],
            }.items():
                if metadata.get_all(key) != expected:
                    raise ValueError("migration_wheel_metadata")
            package_metadata = BytesParser().parsebytes(contents[dist + "/METADATA"])
            if package_metadata.get_all("Name") != ["agent-execution-platform"]:
                raise ValueError("migration_wheel_metadata")
            record_name = dist + "/RECORD"
            rows = list(csv.reader(io.StringIO(contents[record_name].decode("utf-8"))))
            recorded = set()
            for row in rows:
                if len(row) != 3 or row[0] not in contents or row[0] in recorded:
                    raise ValueError("migration_wheel_record")
                recorded.add(row[0])
                if row[0] == record_name:
                    if row[1:] != ["", ""]:
                        raise ValueError("migration_wheel_record")
                else:
                    encoded = (
                        base64.urlsafe_b64encode(hashlib.sha256(contents[row[0]]).digest())
                        .rstrip(b"=")
                        .decode("ascii")
                    )
                    if row[1:] != ["sha256=" + encoded, str(len(contents[row[0]]))]:
                        raise ValueError("migration_wheel_record")
            if recorded != names:
                raise ValueError("migration_wheel_record")
            required = {"ai_support/__init__.py", "ai_support/" + resource, RUNTIME_LOCK}
            if not required <= names or not 0 < len(contents[RUNTIME_LOCK]) <= 1024**2:
                raise ValueError("migration_wheel_closure")
            if domain == "application_db":
                try:
                    verify_historical_permission_input(
                        contents.get("ai_support/" + HISTORICAL_PERMISSION_RESOURCE, b"")
                    )
                except ValueError:
                    raise ValueError("migration_wheel_historical_permission_input") from None
            parse_inventory(contents["ai_support/" + resource], domain)
            return CapturedMigrationWheel(
                _digest(raw),
                tuple(
                    (path, contents[path])
                    for path in sorted(names)
                    if path.startswith("ai_support/")
                ),
            )
    except (zipfile.BadZipFile, OSError, RuntimeError, UnicodeError, KeyError, csv.Error):
        raise ValueError("migration_wheel_invalid") from None


def describe_migration_wheel(
    captured: CapturedMigrationWheel, wheel_artifact_id: str, domain: str = "application_db"
) -> bytes:
    profile = domain_profile(domain)
    resource = profile.inventory_resource
    if type(wheel_artifact_id) is not str or _ID.fullmatch(wheel_artifact_id) is None:
        raise ValueError("migration_wheel_selector")
    contents = dict(captured.files)
    records = {
        path: {"path": path, "bytes": len(raw), "sha256": _digest(raw)}
        for path, raw in captured.files
    }
    units = []
    for unit in parse_inventory(contents["ai_support/" + resource], domain):
        if any(path not in records for path in unit.source_paths):
            raise ValueError("migration_wheel_closure")
        inputs = [records[path] for path in unit.source_paths]
        units.append(
            {
                "version": unit.version,
                "entrypoint": unit.entrypoint,
                "source_paths": list(unit.source_paths),
                "checksum": _digest(
                    canonical_json(
                        {"version": unit.version, "entrypoint": unit.entrypoint, "inputs": inputs}
                    )
                ),
            }
        )
    result = canonical_json(
        {
            "format": profile.manifest_format,
            "domain": profile.domain,
            "predecessor": "absent",
            "target_version": profile.target_version,
            "runner": profile.runner,
            "wheel": {"artifact_id": wheel_artifact_id, "sha256": captured.wheel_sha256},
            "runtime_lock_sha256": _digest(contents[RUNTIME_LOCK]),
            "files": list(records.values()),
            "units": units,
            "postconditions_version": profile.postconditions_version,
        }
    )
    if len(result) > MANIFEST_LIMIT:
        raise ValueError("migration_manifest_limit")
    return result


def produce_migration_artifact(
    wheel_bytes: bytes, wheel_artifact_id: str, domain: str = "application_db"
) -> bytes:
    return describe_migration_wheel(
        inspect_migration_wheel(wheel_bytes, domain), wheel_artifact_id, domain
    )


def validate_migration_artifact(
    raw: bytes, wheel_bytes: bytes, wheel_artifact_id: str, domain: str = "application_db"
) -> CapturedMigrationWheel:
    if type(raw) is not bytes or not 0 < len(raw) <= MANIFEST_LIMIT:
        raise ValueError("migration_manifest_limit")
    # Exact canonical equality also rejects unknown fields, reorderings and stale checksums.
    strict_json(raw, max_bytes=MANIFEST_LIMIT)
    captured = inspect_migration_wheel(wheel_bytes, domain)
    if raw != describe_migration_wheel(captured, wheel_artifact_id, domain):
        raise ValueError("migration_manifest_join")
    return captured
