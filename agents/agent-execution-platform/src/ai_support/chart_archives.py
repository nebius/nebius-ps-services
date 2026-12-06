"""Bounded chart structure observations; never extract, render or qualify a chart."""

from __future__ import annotations

import tarfile
import time
import zlib

import yaml

MAX_COMPRESSED = 64 * 1024**2
_MAX_EXPANDED = 256 * 1024**2
_MAX_TOTAL = 512 * 1024**2
_MAX_MEMBERS = 10000
_MAX_YAML = 256 * 1024
_MAX_EVENTS = 20000
_MAX_DEPTH = 64
_CHUNK = 1024**2
_TAG = "tag:yaml.org,2002:"
_SCALARS = {_TAG + name for name in ("str", "null", "bool", "int", "float", "timestamp", "binary")}


def _require(condition):
    if not condition:
        raise ValueError("payload_chart_structure")


class ChartInspector:
    """One verification's expansion budget and shared monotonic deadline."""

    def __init__(self, deadline):
        self.deadline = deadline
        self.expanded = 0

    def check_time(self):
        if time.monotonic() > self.deadline:
            raise ValueError("payload_deadline")

    def expand(self, raw):
        _require(type(raw) is bytes and 0 < len(raw) <= MAX_COMPRESSED)
        decoder = zlib.decompressobj(wbits=31)
        content = bytearray()
        for offset in range(0, len(raw), _CHUNK):
            pending = raw[offset : offset + _CHUNK]
            while pending:
                self.check_time()
                remaining = min(_MAX_EXPANDED - len(content), _MAX_TOTAL - self.expanded)
                part = decoder.decompress(pending, min(_CHUNK, remaining + 1))
                _require(len(part) <= remaining)
                content.extend(part)
                self.expanded += len(part)
                pending = decoder.unconsumed_tail
                _require(not decoder.unused_data)
        self.check_time()
        _require(decoder.eof and not decoder.unconsumed_tail)
        return content

    def padding(self, data, start, end):
        for offset in range(start, end, _CHUNK):
            self.check_time()
            _require(not any(memoryview(data)[offset : min(offset + _CHUNK, end)]))

    def metadata(self, data, artifact):
        _require(0 < len(data) <= _MAX_YAML)
        depth = documents = 0
        for count, event in enumerate(yaml.parse(data, Loader=yaml.SafeLoader), 1):
            self.check_time()
            _require(count <= _MAX_EVENTS and getattr(event, "anchor", None) is None)
            _require(not isinstance(event, yaml.events.AliasEvent))
            if isinstance(event, yaml.events.CollectionStartEvent):
                depth += 1
                _require(depth <= _MAX_DEPTH)
            elif isinstance(event, yaml.events.CollectionEndEvent):
                depth -= 1
            elif isinstance(event, yaml.events.DocumentStartEvent):
                documents += 1
                _require(documents == 1)
        root = yaml.compose(data, Loader=yaml.SafeLoader)
        self.check_time()
        _require(isinstance(root, yaml.MappingNode))
        pending = [root]
        while pending:
            self.check_time()
            node = pending.pop()
            if isinstance(node, yaml.MappingNode):
                _require(node.tag == _TAG + "map")
                keys = set()
                for key, value in node.value:
                    _require(isinstance(key, yaml.ScalarNode) and key.tag == _TAG + "str")
                    _require(key.value not in keys)
                    keys.add(key.value)
                    pending.append(value)
            elif isinstance(node, yaml.SequenceNode):
                _require(node.tag == _TAG + "seq")
                pending.extend(node.value)
            else:
                _require(isinstance(node, yaml.ScalarNode) and node.tag in _SCALARS)
        fields = dict((key.value, value) for key, value in root.value)
        for key in ("name", "version", "apiVersion"):
            value = fields.get(key)
            _require(isinstance(value, yaml.ScalarNode) and value.tag == _TAG + "str")
        _require(fields["name"].value == artifact["name"])
        _require(fields["version"].value == artifact["version"])
        versions = {"v2"} if artifact["origin"] == "first_party" else {"v1", "v2"}
        _require(fields["apiVersion"].value in versions)

    def inspect(self, raw, artifact):
        try:
            self._inspect(raw, artifact)
        except (tarfile.TarError, yaml.YAMLError, zlib.error, UnicodeError, RecursionError):
            # YAML diagnostics can quote archive content; expose only the bounded code.
            raise ValueError("payload_chart_structure") from None

    def _inspect(self, raw, artifact):
        data = self.expand(raw)
        seen, parents = {}, set()
        offset = 0
        metadata = None
        ended = False
        while offset + 512 <= len(data):
            self.check_time()
            header = bytes(data[offset : offset + 512])
            if header == bytes(512):
                _require(offset + 1024 <= len(data) and len(data) % 512 == 0)
                self.padding(data, offset, len(data))
                ended = True
                break
            _require(len(seen) < _MAX_MEMBERS)
            entry = tarfile.TarInfo.frombuf(header, "utf-8", "strict")
            # Do not process GNU/PAX extension headers, links or sparse files.
            _require(entry.type in {tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE})
            name = entry.name
            _require(0 < len(name) <= 4096 and "\\" not in name)
            _require(all(ord(character) >= 32 and ord(character) != 127 for character in name))
            parts = name.split("/")
            _require(all(part not in {"", ".", ".."} for part in parts))
            _require(parts[0] == artifact["name"] and name not in seen)
            ancestors = {"/".join(parts[:index]) for index in range(1, len(parts))}
            _require(not any(seen.get(parent) == "file" for parent in ancestors))
            _require(entry.isdir() or name not in parents)
            _require(0 <= entry.size <= _MAX_EXPANDED)
            _require(not entry.isdir() or entry.size == 0)
            start = offset + 512
            end = start + entry.size
            following = start + ((entry.size + 511) // 512) * 512
            _require(following <= len(data))
            self.padding(data, end, following)
            seen[name] = "directory" if entry.isdir() else "file"
            parents.update(ancestors)
            if name == artifact["name"] + "/Chart.yaml":
                _require(entry.isfile() and entry.size <= _MAX_YAML)
                metadata = bytes(data[start:end])
            offset = following
        _require(ended and metadata is not None)
        self.metadata(metadata, artifact)
