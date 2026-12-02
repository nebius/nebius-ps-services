"""Inspect selected bytes in memory; never extract or execute payloads."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import stat
import struct
import tarfile
import zipfile

from ._common import entries, file_map, opened, read_file, relative_name, require, strings

SECRET = re.compile(
    r"""(?ix)(?<![\w])(?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|passwd|client[_-]?secret|secret[_-]?key)["']?\s*[:=]\s*["']?([^\s,"';}\r\n]+)"""
)
PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
EXECUTABLE_SUFFIXES = {
    ".py",
    ".pyc",
    ".sh",
    ".bash",
    ".js",
    ".ts",
    ".mjs",
    ".exe",
    ".dll",
    ".so",
    ".wasm",
    ".jar",
}
TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


class Scanner:
    def __init__(self, request, budget):
        self.budget = budget
        self.mode = request.get("mode", "public")
        require(self.mode in {"public", "private-git", "private-application"})
        identifiers = request.get("private_identifiers", [])
        require(strings(identifiers, nonempty=False))
        self.identifiers = set(identifiers)
        self.identifiers.update(
            item[len("registry-") :]
            for item in identifiers
            if item.startswith("registry-") and len(item) > len("registry-")
        )
        self.allowlist = request.get("application_allowlist", [])
        require(strings(self.allowlist, nonempty=False) and all(map(relative_name, self.allowlist)))
        require("application_allowlist" not in request or self.mode == "private-application")
        require(self.mode != "private-application" or "application_allowlist" in request)
        self.mirrors = file_map(request.get("mirror_files", {}))
        require("mirror_files" not in request or self.mode == "private-git")
        require(all(name.startswith(".ci/") for name in self.mirrors))
        self.seen_mirrors = set()
        self.seen_files = set()
        if "rights_review" in request:
            require(request["rights_review"] in {"approved", "pending", "denied"})
            require(request["rights_review"] == "approved", "RIGHTS")

    def text(self, text, location):
        require(not any(item in text for item in self.identifiers), "PRIVATE_IDENTIFIER", location)
        require(not PRIVATE_KEY.search(text), "SECRET", location)
        for match in SECRET.finditer(text):
            value = match.group(1)
            reference = value.startswith(("<", "${", "secret:", "secret://"))
            require(
                reference or value.lower() in {"null", "none", "placeholder"}, "SECRET", location
            )

    def path(self, name, location, *, directory=False):
        require(relative_name(name), "UNSAFE_PATH", location)
        self.text(name, location)
        parts = name.lower().split("/")
        leaf = parts[-1]
        protected = (
            any(part in {".git", ".terraform"} for part in parts)
            or leaf
            in {
                "kubeconfig",
                "config.kubeconfig",
                "terraform.tfstate",
                "terraform.tfstate.backup",
                "terraform.tfplan",
            }
            or leaf.endswith((".tfstate", ".tfstate.backup", ".tfplan", ".dump", ".sql", ".log"))
        )
        require(not protected, "PRIVATE_PAYLOAD", location)
        if self.mode == "private-application":
            require(
                not any(part in {".ci", "infrastructure", "terraform"} for part in parts),
                "PRIVATE_PAYLOAD",
                location,
            )
            require(
                not leaf.endswith((".tf", ".tf.json", ".tfvars", ".tfvars.json")),
                "PRIVATE_PAYLOAD",
                location,
            )
            allowed = (
                any(item.startswith(name + "/") for item in self.allowlist)
                if directory
                else name in self.allowlist
            )
            require(allowed, "PRIVATE_PAYLOAD", location)
        elif self.mode == "private-git" and ".ci" in parts:
            allowed = (
                any(item.startswith(name + "/") for item in self.mirrors)
                if directory
                else name in self.mirrors
            )
            require(allowed, "PRIVATE_PAYLOAD", location)

    def payload(self, data, name, mode, depth, location, *, filesystem=False):
        self.path(name, location)
        if filesystem:
            self.seen_files.add(name)
        pinned = filesystem and name in self.mirrors
        if pinned:
            require(hashlib.sha256(data).hexdigest() == self.mirrors[name], "MIRROR", location)
            self.seen_mirrors.add(name)
        suffix = os.path.splitext(name.lower())[1]
        if self.mode != "public" and not pinned:
            require(
                not (mode & 0o111 or data.startswith(b"#!") or suffix in EXECUTABLE_SUFFIXES),
                "PRIVATE_PAYLOAD",
                location,
            )
        if name.lower().endswith(".zip") or data.startswith(b"PK"):
            self.zip(data, depth, location)
        elif name.lower().endswith(TAR_SUFFIXES) or data[257:262] == b"ustar":
            self.tar(data, name, depth, location)
        else:
            require(b"\x00" not in data, "UNINSPECTABLE", location)
            self.text(data.decode("utf-8"), location)

    def walk(self, descriptor, info, name, depth=0):
        if stat.S_ISREG(info.st_mode):
            location = self.budget.member(depth)
            content = read_file(descriptor, info, self.budget, location)
            self.payload(content, name, info.st_mode, depth, location, filesystem=True)
            return
        before = os.fstat(descriptor)
        for child in entries(descriptor, self.budget, "input"):
            relative = name + "/" + child if name else child
            with opened(child, parent=descriptor) as (child_fd, child_info):
                if stat.S_ISDIR(child_info.st_mode):
                    location = self.budget.member(depth + 1)
                    self.path(relative, location, directory=True)
                self.walk(child_fd, child_info, relative, depth + 1)
        after = os.fstat(descriptor)
        require(
            (before.st_mtime_ns, before.st_ctime_ns) == (after.st_mtime_ns, after.st_ctime_ns),
            "UNINSPECTABLE",
            "input",
        )

    def run(self, root):
        with opened(root) as (descriptor, info):
            name = os.path.basename(root.rstrip("/")) if stat.S_ISREG(info.st_mode) else ""
            self.walk(descriptor, info, name)
        require(self.seen_mirrors == set(self.mirrors), "MIRROR", "input")
        if self.mode == "private-application":
            require(self.seen_files == set(self.allowlist), "PRIVATE_PAYLOAD", "input")

    def zip(self, data, depth, location):
        # Check the central-directory allocation before constructing ZipInfo objects.
        end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
        require(end >= 0 and len(data) >= end + 22, "UNINSPECTABLE", location)
        disk, start_disk, disk_count, count, size, offset, comment = struct.unpack_from(
            "<4H2LH", data, end + 4
        )
        require(
            disk == start_disk == 0 and count == disk_count and count != 65535,
            "UNINSPECTABLE",
            location,
        )
        require(end + 22 + comment == len(data) and offset + size == end, "UNINSPECTABLE", location)
        require(count <= self.budget.limits["max_members"] - self.budget.members, "LIMIT", location)
        seen = set()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.text(archive.comment.decode("utf-8"), location)
            require(len(archive.infolist()) == count, "UNINSPECTABLE", location)
            for entry in archive.infolist():
                place = self.budget.member(depth + 1)
                name = entry.filename.rstrip("/") if entry.is_dir() else entry.filename
                self.path(name, place, directory=entry.is_dir())
                require(name not in seen, "UNSAFE_PATH", place)
                seen.add(name)
                mode = entry.external_attr >> 16
                kind = stat.S_IFMT(mode)
                require(kind in {0, stat.S_IFREG, stat.S_IFDIR}, "UNSAFE_PATH", place)
                require(not entry.flag_bits & 1 and not entry.extra, "UNINSPECTABLE", place)
                # ZIP's LZMA reader has no decompressor-memory limit. Fail closed.
                require(
                    entry.compress_type
                    in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2},
                    "UNINSPECTABLE",
                    place,
                )
                self.text(entry.comment.decode("utf-8"), place)
                if entry.is_dir():
                    require(entry.file_size == 0, "UNINSPECTABLE", place)
                    continue
                require(kind != stat.S_IFDIR, "UNSAFE_PATH", place)
                self.budget.size(entry.file_size, place)
                with archive.open(entry) as source:
                    content = source.read(self.budget.remaining + 1)
                self.budget.take(len(content), place)
                require(len(content) == entry.file_size, "UNINSPECTABLE", place)
                self.payload(content, name, mode, depth + 1, place)

    def tar(self, data, name, depth, location):
        compression = None
        if data.startswith(b"\x1f\x8b"):
            compression = gzip.GzipFile
        elif data.startswith(b"BZh"):
            # BZ2File ignores invalid trailing bytes. Require one complete stream.
            decoder = bz2.BZ2Decompressor()
            data = decoder.decompress(data, max_length=self.budget.remaining + 1)
            self.budget.take(len(data), location)
            require(decoder.eof and not decoder.unused_data, "UNINSPECTABLE", location)
        elif data.startswith(b"\xfd7zXZ\x00"):
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 * 1024 * 1024)
            data = decoder.decompress(data, max_length=self.budget.remaining + 1)
            self.budget.take(len(data), location)
            require(decoder.eof and not decoder.unused_data, "UNINSPECTABLE", location)
        if compression:
            with compression(fileobj=io.BytesIO(data)) as source:
                data = source.read(self.budget.remaining + 1)
            self.budget.take(len(data), location)
        seen = set()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            for entry in archive:
                place = self.budget.member(depth + 1)
                name = entry.name.rstrip("/") if entry.isdir() else entry.name
                self.path(name, place, directory=entry.isdir())
                require(name not in seen, "UNSAFE_PATH", place)
                seen.add(name)
                require(entry.isfile() or entry.isdir(), "UNSAFE_PATH", place)
                require(not entry.sparse, "UNINSPECTABLE", place)
                self.text(json.dumps([entry.uname, entry.gname, entry.pax_headers]), place)
                if entry.isdir():
                    require(entry.size == 0, "UNINSPECTABLE", place)
                    continue
                self.budget.size(entry.size, place)
                with archive.extractfile(entry) as source:
                    content = source.read(self.budget.remaining + 1)
                self.budget.take(len(content), place)
                require(len(content) == entry.size, "UNINSPECTABLE", place)
                self.payload(content, name, entry.mode, depth + 1, place)
            # Iteration stops at a zero or invalid header. Only complete zero
            # padding may remain; never silently accept a concatenated archive.
            padding = memoryview(data)[archive.offset :]
            require(
                len(padding) >= 1024 and len(padding) % 512 == 0 and not any(padding),
                "UNINSPECTABLE",
                location,
            )
