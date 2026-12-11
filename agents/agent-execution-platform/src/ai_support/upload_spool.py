"""API-owned private bounded spools; adapters only borrow descriptors."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

IO_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class VerifiedSpool:
    """API-owned O_RDONLY regular FD. Consumers use pread, preserving its offset.

    The API seals input and owns closing/unlinking it. Adapters independently
    validate content/descriptor identity and never close the supplied FD.
    """

    fd: int
    sha256: str
    bytes: int


class Spool:
    def __init__(self, maximum):
        self.maximum, self.length = maximum, 0
        self.directory = Path(tempfile.mkdtemp(prefix="aep-upload-"))
        directory_metadata = self.directory.lstat()
        self.directory_identity = directory_metadata.st_dev, directory_metadata.st_ino
        self.path = self.directory / "content"
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except OSError:
            self.directory.rmdir()
            raise
        metadata = os.fstat(self.fd)
        self.identity = metadata.st_dev, metadata.st_ino
        self.readonly = False

    def binding(self):
        return {
            "directory": str(self.directory),
            "file": str(self.path),
            "device": self.identity[0],
            "inode": self.identity[1],
            "max_bytes": self.maximum,
        }

    def write(self, content):
        if self.readonly or self.length + len(content) > self.maximum:
            raise ValueError("Upload exceeds declared length")
        view = memoryview(content)
        while view:
            written = os.write(self.fd, view)
            if written <= 0:
                raise ValueError("Upload spool is unavailable")
            self.length += written
            view = view[written:]

    def seal(self, sha256, size):
        if self.readonly or size > self.maximum:
            raise ValueError("Upload spool cannot be sealed")
        metadata = os.fstat(self.fd)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or (metadata.st_dev, metadata.st_ino) != self.identity
            or metadata.st_nlink != 1
            or metadata.st_size != size
        ):
            raise ValueError("Upload spool identity differs")
        digest, offset = hashlib.sha256(), 0
        while content := os.pread(self.fd, IO_CHUNK_BYTES, offset):
            digest.update(content)
            offset += len(content)
            if offset > size:
                raise ValueError("Upload spool length differs")
        if offset != size or digest.hexdigest() != sha256:
            raise ValueError("Upload spool content differs")
        os.fchmod(self.fd, 0o400)
        os.close(self.fd)
        self.fd = -1
        opened = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        metadata = os.fstat(opened)
        if (metadata.st_dev, metadata.st_ino) != self.identity or metadata.st_size != size:
            os.close(opened)
            raise ValueError("Upload spool identity differs")
        self.fd, self.length, self.readonly = opened, size, True
        return VerifiedSpool(fd=opened, sha256=sha256, bytes=size)

    def read(self, offset, size=IO_CHUNK_BYTES):
        if not self.readonly:
            raise ValueError("Upload spool is not sealed")
        return os.pread(self.fd, size, offset)

    def cleanup(self):
        """Return true only after exact descriptor and filesystem cleanup."""
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        try:
            directory = self.directory.lstat()
            if (
                not stat.S_ISDIR(directory.st_mode)
                or (directory.st_dev, directory.st_ino) != self.directory_identity
            ):
                return False
            metadata = self.path.lstat()
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or (metadata.st_dev, metadata.st_ino) != self.identity
            ):
                return False
            self.path.unlink()
            self.directory.rmdir()
        except OSError:
            return False
        return not self.path.exists() and not self.directory.exists()
