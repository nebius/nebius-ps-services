"""Bounded inspection of an external manifest and an instruction-only upload ZIP."""

from __future__ import annotations

import hashlib
import heapq
import re
import stat
import struct
import zlib
from dataclasses import dataclass, field

from ai_support.boundaries._text import contains_secret
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_MANIFEST_BYTES = 1024**2
_ZIP_BYTES = 8 * 1024**2
_EXPANDED_BYTES = 16 * 1024**2
_FILE_BYTES = 1024**2
_FILES = 500
_DEPTH = 16
_CHUNK = 65536
# PKWARE APPNOTE 4.3.7, 4.3.12 and 4.3.16, little-endian fixed headers.
_LOCAL = struct.Struct("<4s5H3I2H")
_CENTRAL = struct.Struct("<4s6H3I5H2I")
_END = struct.Struct("<4s4H2IH")
_PATH = re.compile(r"[A-Za-z0-9_./-]{1,512}")


@dataclass(frozen=True, slots=True)
class InspectedSkillFile:
    path: str
    skill_id: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class InspectedExtensionPackage:
    """Structural observations only; all manifest declarations remain unverified."""

    manifest_digest: str
    carrier_digest: str
    manifest_json: bytes = field(repr=False)
    files: tuple[InspectedSkillFile, ...]
    skill_order: tuple[str, ...]
    scope: str = field(default="instruction-only-upload-structure", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class _Member:
    path: str
    offset: int
    compressed_size: int
    size: int
    method: int
    crc: int


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise ValueError("extension_" + code)


def _metadata(value: object) -> None:
    """Inspect decoded strings in the already bounded, validated manifest."""
    if isinstance(value, str):
        _require(not contains_secret(value), "secret")
    elif isinstance(value, dict):
        for key, item in value.items():
            _metadata(key)
            _metadata(item)
    elif isinstance(value, list):
        for item in value:
            _metadata(item)


def _path(value: str) -> None:
    parts = value.split("/")
    _require(
        _PATH.fullmatch(value) is not None
        and len(parts) <= _DEPTH
        and all(part not in {"", ".", ".."} for part in parts)
        and value.endswith((".md", ".txt")),
        "path",
    )


def _inventory(manifest: dict, digest: str) -> tuple[dict[str, tuple[str, str]], tuple[str, ...]]:
    source = manifest["source"]
    _require(source["kind"] == "upload" and source["commit"] is None, "source")
    _require(manifest["artifact_digest"] == source["digest"] == digest, "carrier_digest")
    skills: dict[str, set[str]] = {}
    files: dict[str, tuple[str, str]] = {}
    for skill in manifest["components"]:
        _require("skill_id" in skill, "component")
        _require(
            skill["content_kind"] == "instruction_only"
            and "execution_profile_id" not in skill
            and not skill["required_tool_profile_ids"],
            "execution_unsupported",
        )
        _require(
            skill["artifact_id"] == source["reference"]
            and skill["artifact_digest"] == digest
            and skill["metadata"]["source_commit"] is None,
            "component_identity",
        )
        identity = skill["skill_id"]
        _require(identity not in skills, "skill_duplicate")
        skills[identity] = set(skill["depends_on_skill_ids"])
        _path(skill["entrypoint"])
        _require(skill["entrypoint"].split("/")[-1] == "SKILL.md", "entrypoint")
        owned = set()
        for declaration in skill["files"]:
            path = declaration["path"]
            _path(path)
            _require(path not in files, "file_duplicate")
            _require(len(files) < _FILES, "file_limit")
            files[path] = (identity, declaration["sha256"])
            owned.add(path)
        _require(skill["entrypoint"] in owned, "entrypoint")

    dependents: dict[str, list[str]] = {identity: [] for identity in skills}
    remaining = {}
    for identity, dependencies in skills.items():
        _require(identity not in dependencies and dependencies <= skills.keys(), "dependency")
        remaining[identity] = len(dependencies)
        for dependency in dependencies:
            dependents[dependency].append(identity)
    ready = [identity for identity, count in remaining.items() if count == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        identity = heapq.heappop(ready)
        order.append(identity)
        for dependent in dependents[identity]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(ready, dependent)
    _require(len(order) == len(skills), "dependency_cycle")
    return files, tuple(order)


def _members(archive: bytes) -> tuple[_Member, ...]:
    """Check every header and complete byte coverage before decoding any content."""
    _require(len(archive) >= _END.size, "zip_layout")
    end = len(archive) - _END.size
    signature, disk, central_disk, on_disk, count, size, offset, comment = _END.unpack_from(
        archive, end
    )
    _require(
        signature == b"PK\x05\x06"
        and disk == central_disk == comment == 0
        and on_disk == count
        and 1 <= count <= _FILES
        and offset + size == end,
        "zip_layout",
    )
    cursor = offset
    local_ranges = []
    members = []
    folded = set()
    advertised_total = 0
    for _ in range(count):
        _require(cursor + _CENTRAL.size <= end, "zip_layout")
        values = _CENTRAL.unpack_from(archive, cursor)
        (
            signature,
            made,
            needed,
            flags,
            method,
            time,
            date,
            crc,
            compressed,
            expanded,
            name_length,
            extra_length,
            comment_length,
            disk,
            internal,
            external,
            local,
        ) = values
        _require(
            signature == b"PK\x01\x02"
            and extra_length == comment_length == disk == 0
            and needed in {10, 20}
            and method in {0, 8}
            and (method != 8 or needed == 20)
            and flags & ~(0x800 | (6 if method == 8 else 0)) == 0
            and internal in {0, 1}
            and made >> 8 in {0, 3},
            "zip_profile",
        )
        _require(expanded <= _FILE_BYTES and compressed <= _ZIP_BYTES, "file_limit")
        _require(method != 0 or compressed == expanded, "file_size")
        advertised_total += expanded
        _require(advertised_total <= _EXPANDED_BYTES, "expanded_limit")
        mode = external >> 16
        _require(
            external & 0xFFFF & ~0x27 == 0
            and stat.S_IFMT(mode) in {0, stat.S_IFREG}
            and mode & 0o7111 == 0
            and (made >> 8 == 3 or mode == 0),
            "file_mode",
        )
        start = cursor + _CENTRAL.size
        cursor = start + name_length
        _require(1 <= name_length <= 512 and cursor <= end, "zip_layout")
        raw_name = archive[start:cursor]
        try:
            path = raw_name.decode("ascii", errors="strict")
        except UnicodeError:
            raise ValueError("extension_path") from None
        _path(path)
        _require(path.casefold() not in folded, "file_alias")
        folded.add(path.casefold())
        _require(local + _LOCAL.size <= offset, "zip_layout")
        header = _LOCAL.unpack_from(archive, local)
        _require(
            header
            == (
                b"PK\x03\x04",
                needed,
                flags,
                method,
                time,
                date,
                crc,
                compressed,
                expanded,
                name_length,
                0,
            ),
            "zip_local_identity",
        )
        data_offset = local + _LOCAL.size + name_length
        data_end = data_offset + compressed
        _require(
            data_end <= offset and archive[local + _LOCAL.size : data_offset] == raw_name,
            "zip_local_identity",
        )
        local_ranges.append((local, data_end))
        members.append(_Member(path, data_offset, compressed, expanded, method, crc))
    _require(cursor == end, "zip_layout")
    covered = 0
    for start, stop in sorted(local_ranges):
        _require(start == covered, "zip_coverage")
        covered = stop
    _require(covered == offset, "zip_coverage")
    for path in folded:
        parts = path.split("/")
        _require(
            not any("/".join(parts[:index]) in folded for index in range(1, len(parts))),
            "file_alias",
        )
    return tuple(members)


def _content(archive: bytes, member: _Member, remaining: int) -> bytes:
    # Do not use ZipExtFile's advertised-size stopping condition. Raw DEFLATE
    # must reach EOF and consume the complete bounded compressed region.
    compressed = memoryview(archive)[member.offset : member.offset + member.compressed_size]
    limit = min(_FILE_BYTES, remaining)
    output = bytearray()
    decoder = zlib.decompressobj(-15) if member.method == 8 else None
    try:
        for start in range(0, len(compressed), _CHUNK):
            pending: bytes | memoryview = compressed[start : start + _CHUNK]
            while pending:
                piece = decoder.decompress(pending, limit - len(output) + 1) if decoder else pending
                output.extend(piece)
                _require(len(output) <= limit, "expanded_limit")
                if decoder:
                    _require(not decoder.unused_data, "compressed_stream")
                    pending = decoder.unconsumed_tail
                else:
                    break
        if decoder:
            _require(
                decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
                "compressed_stream",
            )
    except zlib.error:
        raise ValueError("extension_compressed_stream") from None
    _require(len(output) == member.size, "file_size")
    _require(zlib.crc32(output) == member.crc, "file_crc")
    try:
        text = output.decode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError("extension_text") from None
    _require(
        not text.startswith(("#!", "\ufeff#!"))
        and all(
            character in "\t\r\n" or not (ord(character) < 32 or 127 <= ord(character) <= 159)
            for character in text
        ),
        "text",
    )
    _require(not contains_secret(text), "secret")
    return bytes(output)


def _manifest(manifest_bytes: bytes) -> tuple[dict, bytes]:
    _require(type(manifest_bytes) is bytes, "input")
    _require(len(manifest_bytes) <= _MANIFEST_BYTES, "input_limit")
    try:
        manifest = strict_json(manifest_bytes, max_bytes=_MANIFEST_BYTES)
        ContractRegistry().validate("ExtensionPackage", manifest)
        _require(type(manifest["schema_version"]) is int, "manifest")
        encoded = canonical_json(manifest)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError("extension_manifest") from None
    _metadata(manifest)
    return manifest, encoded


def project_instruction_inventory(
    manifest_bytes: bytes, file_sizes: list[int], carrier_digest: str
) -> tuple[list[dict], list[str]]:
    """Reconstruct the manifest-bound projection, never qualification authority.

    The caller must compare its digests with independent byte inspection. Sizes
    arrive in path order from that bounded inspection; raw bodies stay in the child.
    """
    manifest, encoded = _manifest(manifest_bytes)
    _require(encoded == manifest_bytes, "manifest")
    inventory, order = _inventory(manifest, carrier_digest)
    _require(type(file_sizes) is list and len(file_sizes) == len(inventory), "inventory")
    _require(
        all(type(size) is int and 0 <= size <= _FILE_BYTES for size in file_sizes)
        and sum(file_sizes) <= _EXPANDED_BYTES,
        "file_limit",
    )
    files = [
        {"path": path, "skill_id": inventory[path][0], "sha256": inventory[path][1], "size": size}
        for path, size in zip(sorted(inventory), file_sizes, strict=True)
    ]
    return files, list(order)


def inspect_upload_package(
    manifest_bytes: bytes, archive_bytes: bytes
) -> InspectedExtensionPackage:
    """Inspect exact bytes without extraction, execution, trust or installation effects.

    Errors use fixed codes only; callers must not log the untrusted input.
    """
    _require(type(manifest_bytes) is bytes and type(archive_bytes) is bytes, "input")
    _require(
        len(manifest_bytes) <= _MANIFEST_BYTES and len(archive_bytes) <= _ZIP_BYTES, "input_limit"
    )
    manifest, encoded = _manifest(manifest_bytes)
    digest = hashlib.sha256(archive_bytes).hexdigest()
    inventory, order = _inventory(manifest, digest)
    members = _members(archive_bytes)
    _require(set(inventory) == {member.path for member in members}, "inventory")
    files = []
    total = 0
    for member in members:
        content = _content(archive_bytes, member, _EXPANDED_BYTES - total)
        total += len(content)
        identity, expected = inventory[member.path]
        actual = hashlib.sha256(content).hexdigest()
        _require(actual == expected, "file_digest")
        files.append(InspectedSkillFile(member.path, identity, actual, len(content)))
        del content
    return InspectedExtensionPackage(
        hashlib.sha256(encoded).hexdigest(),
        digest,
        encoded,
        tuple(sorted(files, key=lambda item: item.path)),
        order,
    )
