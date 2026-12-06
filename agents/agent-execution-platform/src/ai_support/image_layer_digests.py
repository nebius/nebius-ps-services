"""Bounded uncompressed layer hashes; no tar extraction or filesystem qualification."""

from __future__ import annotations

import hashlib
import re
import time
import zlib

_CHUNK = 1024**2
_MAX_LAYER = 4 * 1024**3
_MAX_TOTAL = 16 * 1024**3
_MAX_MEMBERS = 1024
_RAW = {
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.nondistributable.v1.tar",
    "application/vnd.docker.image.rootfs.diff.tar",
}
_GZIP = {
    "application/vnd.oci.image.layer.v1.tar+gzip",
    "application/vnd.oci.image.layer.nondistributable.v1.tar+gzip",
    "application/vnd.docker.image.rootfs.diff.tar.gzip",
    "application/vnd.docker.image.rootfs.foreign.diff.tar.gzip",
}


class LayerDigests:
    """One verification's expansion budget and observations of digest/codec pairs."""

    def __init__(self, deadline):
        self.deadline = deadline
        self.expanded = 0
        self.cache = {}

    def check_time(self):
        if time.monotonic() > self.deadline:
            raise ValueError("payload_deadline")

    def verify(self, digest, media_type, expected_diff_id, read):
        self.check_time()
        if media_type not in _RAW | _GZIP:
            raise ValueError("payload_layer_media_type")
        if (
            type(expected_diff_id) is not str
            or re.fullmatch(r"sha256:[a-f0-9]{64}", expected_diff_id) is None
        ):
            raise ValueError("payload_diff_id")
        codec = "gzip" if media_type in _GZIP else "raw"
        key = (digest, codec)
        if key not in self.cache:
            sink = _Layer(self, codec)
            # The reader must rehash and check file stability on these exact bytes,
            # even if it already cached a descriptor hash before this observation.
            read(consume=sink.feed)
            self.cache[key] = sink.finish()
        if self.cache[key] != expected_diff_id:
            raise ValueError("payload_diff_id")


class _Layer:
    def __init__(self, owner, codec):
        self.owner, self.codec = owner, codec
        self.hasher = hashlib.sha256()
        self.expanded = self.members = 0
        self.decoder = None

    def accept(self, data):
        if self.expanded + len(data) > _MAX_LAYER or self.owner.expanded + len(data) > _MAX_TOTAL:
            raise ValueError("payload_layer_limit")
        self.expanded += len(data)
        self.owner.expanded += len(data)
        self.hasher.update(data)

    def feed(self, data):
        try:
            for offset in range(0, len(data), _CHUNK):
                self.owner.check_time()
                pending = data[offset : offset + _CHUNK]
                if self.codec == "raw":
                    self.accept(pending)
                    continue
                while True:
                    self.owner.check_time()
                    if self.decoder is None:
                        if self.members >= _MAX_MEMBERS:
                            raise ValueError("payload_layer_limit")
                        self.members += 1
                        self.decoder = zlib.decompressobj(wbits=31)
                    remaining = min(_MAX_LAYER - self.expanded, _MAX_TOTAL - self.owner.expanded)
                    limit = min(_CHUNK, remaining + 1)  # Never pass zero: it means unlimited.
                    part = self.decoder.decompress(pending, limit)
                    self.accept(part)
                    pending = self.decoder.unconsumed_tail
                    if self.decoder.eof:
                        pending = self.decoder.unused_data
                        self.decoder = None
                        if not pending:
                            break
                    elif not pending and len(part) < limit:
                        break
        except zlib.error:
            raise ValueError("payload_layer_encoding") from None

    def finish(self):
        self.owner.check_time()
        if self.codec == "gzip" and (self.decoder is not None or not self.members):
            raise ValueError("payload_layer_encoding")
        return "sha256:" + self.hasher.hexdigest()
