"""Bounded pure parsing for the exact Helm lock serialization subset."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

import yaml

from ai_support import _protected_key
from ai_support.release_archives import _ChartLoader

FORMAT_ID = "helm-v3.19.0-v2-exact-packaged-v1"
_MAX_BYTES = 1024**2
_MAX_EVENTS = 100_000
_MAX_DEPTH = 32
_MAX_STRING = 512
_CODES = frozenset(
    {
        "chart_dependency_format",
        "chart_dependency_lock",
        "chart_dependency_inventory",
        "chart_dependency_graph",
        "chart_dependency_limit",
        "chart_dependency_deadline",
    }
)
_JSON_TAGS = frozenset(
    "tag:yaml.org,2002:" + name for name in ("null", "bool", "int", "float", "str", "seq", "map")
)
_NAME = re.compile(r"[A-Za-z0-9-][A-Za-z0-9._-]*\Z")
_ALIAS = re.compile(r"[A-Za-z0-9_-]+\Z")
_SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z"
)
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_PATH_PART = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@-]+\Z")
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_GENERATED = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt]"
    r"([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]{1,9})?"
    r"(?:[Zz]|([+-])([0-9]{2}):([0-9]{2}))\Z"
)
_REQUIRED = {"name", "version", "repository"}
_OPTIONAL = ("condition", "tags", "enabled", "import-values", "alias")


class ChartDependencyError(ValueError):
    """Only static diagnostics cross this parser and its closure owner's boundary."""

    def __init__(self, code="chart_dependency_format"):
        super().__init__(
            code if type(code) is str and code in _CODES else "chart_dependency_format"
        )


def _require(condition, code="chart_dependency_format"):
    if not condition:
        raise ChartDependencyError(code)


def _guard(cancel_event, deadline):
    _protected_key.check_cancelled(cancel_event)
    if time.monotonic() >= deadline:
        raise ChartDependencyError("chart_dependency_deadline")


def _string(value, *, empty=False):
    _require(type(value) is str and (empty or bool(value)) and len(value) <= _MAX_STRING)
    _require(all(32 <= ord(character) <= 126 for character in value))
    return value


def _name(value):
    _string(value)
    _require(_NAME.fullmatch(value) is not None)
    return value


def _version(value):
    _string(value)
    matched = _SEMVER.fullmatch(value)
    _require(matched is not None)
    if matched[4] is not None:
        for identifier in matched[4].split("."):
            _require(not (identifier.isdigit() and len(identifier) > 1 and identifier[0] == "0"))
    return value


def _repository(value):
    _string(value)
    _require(value.startswith(("https://", "oci://")))
    _require(not any(character in value for character in "?#%\\") and " " not in value)
    parsed = urlsplit(value)
    authority = parsed.netloc
    _require(
        bool(authority) and "@" not in authority and "[" not in authority and "]" not in authority
    )
    pieces = authority.split(":")
    _require(len(pieces) <= 2)
    host = pieces[0]
    if len(pieces) == 2:
        _require(bool(pieces[1]) and pieces[1].isascii() and pieces[1].isdigit())
        _require(1 <= int(pieces[1]) <= 65535)
    if len(host.split(".")) == 4 and all(part.isdigit() for part in host.split(".")):
        _require(str(ipaddress.IPv4Address(host)) == host)
    else:
        labels = host[:-1] if host.endswith(".") else host
        _require(bool(labels) and len(labels) <= 253)
        _require(all(_LABEL.fullmatch(label) is not None for label in labels.split(".")))
    path = parsed.path
    _require(not path or path.startswith("/"))
    if path and path != "/":
        parts = path[1:].split("/")
        if parts[-1] == "":
            parts.pop()
        _require(
            all(
                part not in {".", ".."} and _PATH_PART.fullmatch(part) is not None for part in parts
            )
        )
    return value


def _alias(value):
    _string(value, empty=True)
    _require(not value or _ALIAS.fullmatch(value) is not None)
    return value or None


def _sha(value, cancel_event, deadline):
    digest = hashlib.sha256()
    for offset in range(0, len(value), 64 * 1024):
        _guard(cancel_event, deadline)
        digest.update(value[offset : offset + 64 * 1024])
    _guard(cancel_event, deadline)
    return digest.hexdigest()


def _json_tree(value, cancel_event, deadline):
    pending = [value]
    while pending:
        _guard(cancel_event, deadline)
        item = pending.pop()
        if type(item) is dict:
            _require(all(type(key) is str for key in item))
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is str:
            item.encode("utf-8", errors="strict")
        elif type(item) is float:
            _require(math.isfinite(item))
        else:
            _require(item is None or type(item) in {bool, int})


def _yaml_document(raw, *, cancel_event, deadline, lock=False):
    _guard(cancel_event, deadline)
    _require(type(raw) is bytes and bool(raw))
    _require(len(raw) <= _MAX_BYTES, "chart_dependency_limit")
    text = raw.decode("utf-8", errors="strict")
    depth = documents = 0
    # A complete event scan bounds work before construction and forbids aliases,
    # including aliases hidden in metadata the dependency parser does not consume.
    for count, event in enumerate(yaml.parse(text, Loader=_ChartLoader), start=1):
        _guard(cancel_event, deadline)
        _require(count <= _MAX_EVENTS, "chart_dependency_limit")
        _require(not isinstance(event, yaml.AliasEvent) and getattr(event, "anchor", None) is None)
        tag = getattr(event, "tag", None)
        _require(tag is None or tag in _JSON_TAGS)
        if isinstance(event, yaml.DocumentStartEvent):
            documents += 1
            _require(documents == 1)
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
            _require(depth <= _MAX_DEPTH, "chart_dependency_limit")
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1
    _require(documents == 1)
    _guard(cancel_event, deadline)
    loader = _ChartLoader(text)
    try:
        node = loader.get_single_node()
        _guard(cancel_event, deadline)
        _require(isinstance(node, yaml.MappingNode))
        if lock:
            generated = [
                value
                for key, value in node.value
                if isinstance(key, yaml.ScalarNode) and key.value == "generated"
            ]
            _require(len(generated) == 1, "chart_dependency_lock")
            _require(
                isinstance(generated[0], yaml.ScalarNode)
                and generated[0].style in {"'", '"'}
                and generated[0].tag == "tag:yaml.org,2002:str",
                "chart_dependency_lock",
            )
        value = loader.construct_document(node)
    finally:
        loader.dispose()
    _guard(cancel_event, deadline)
    _require(type(value) is dict)
    _json_tree(value, cancel_event, deadline)
    return value


def _requested(row):
    _require(type(row) is dict and _REQUIRED <= set(row) <= _REQUIRED | set(_OPTIONAL))
    # Insertion order here is the tagged Go Dependency struct's field order.
    result = {
        "name": _name(row["name"]),
        "version": _version(row["version"]),
        "repository": _repository(row["repository"]),
    }
    for key in _OPTIONAL:
        if key not in row:
            continue
        value = row[key]
        if key == "condition":
            _string(value, empty=True)
        elif key == "alias":
            _alias(value)
        elif key == "enabled":
            _require(type(value) is bool)
        elif key == "tags":
            _require(type(value) is list and len(value) <= _MAX_EVENTS)
            for item in value:
                _string(item, empty=True)
            _require(len(set(value)) == len(value))
        else:
            _require(type(value) is list and len(value) <= _MAX_EVENTS)
            imports = []
            for item in value:
                if type(item) is str:
                    imports.append(_string(item, empty=True))
                else:
                    _require(type(item) is dict and set(item) == {"child", "parent"})
                    # Go sorts map keys, unlike its declaration-ordered struct.
                    imports.append(
                        {name: _string(item[name], empty=True) for name in ("child", "parent")}
                    )
            value = imports
        if value:
            result[key] = value
    return result


def _generated(value):
    _string(value)
    matched = _GENERATED.fullmatch(value)
    _require(matched is not None, "chart_dependency_lock")
    try:
        date(int(matched[1]), int(matched[2]), int(matched[3]))
    except ValueError:
        raise ChartDependencyError("chart_dependency_lock") from None
    _require(
        int(matched[4]) < 24 and int(matched[5]) < 60 and int(matched[6]) < 60,
        "chart_dependency_lock",
    )
    if matched[7] is not None:
        _require(int(matched[8]) < 24 and int(matched[9]) < 60, "chart_dependency_lock")


def _hash_input(requested, locked, cancel_event, deadline):
    _guard(cancel_event, deadline)
    # All consumed strings are printable ASCII. Python's compact string escaping
    # matches that subset after adding Go encoding/json's HTML escapes.
    text = json.dumps(
        [requested, locked], ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )
    raw = (
        text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode("ascii")
    )
    _require(len(raw) <= _MAX_BYTES, "chart_dependency_limit")
    _guard(cancel_event, deadline)
    return raw


@dataclass(frozen=True, slots=True)
class ChartDependency:
    declaration_index: int
    name: str
    version: str
    repository: str
    alias: str | None

    def __post_init__(self):
        try:
            _require(
                type(self.declaration_index) is int and 0 <= self.declaration_index < _MAX_EVENTS
            )
            _name(self.name)
            _version(self.version)
            _repository(self.repository)
            if self.alias is not None:
                _require(_alias(self.alias) == self.alias and bool(self.alias))
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise ChartDependencyError() from None

    @property
    def effective_name(self):
        return self.alias or self.name


@dataclass(frozen=True, slots=True)
class ChartDependencyContract:
    format_id: str = field(default=FORMAT_ID, init=False)
    chart_name: str
    chart_version: str
    chart_yaml_sha256: str
    chart_lock_sha256: str | None
    lock_digest: str | None
    hash_input: bytes | None = field(repr=False)
    dependencies: tuple[ChartDependency, ...]

    def __post_init__(self):
        try:
            _name(self.chart_name)
            _version(self.chart_version)
            _require(
                type(self.chart_yaml_sha256) is str
                and _DIGEST.fullmatch(self.chart_yaml_sha256) is not None
            )
            _require(type(self.dependencies) is tuple and len(self.dependencies) <= _MAX_EVENTS)
            _require(
                all(
                    type(item) is ChartDependency and item.declaration_index == index
                    for index, item in enumerate(self.dependencies)
                )
            )
            _require(
                len({item.effective_name for item in self.dependencies}) == len(self.dependencies)
            )
            if self.dependencies:
                _require(
                    type(self.chart_lock_sha256) is str
                    and _DIGEST.fullmatch(self.chart_lock_sha256) is not None
                )
                _require(type(self.hash_input) is bytes and 0 < len(self.hash_input) <= _MAX_BYTES)
                _require(
                    self.lock_digest == "sha256:" + hashlib.sha256(self.hash_input).hexdigest()
                )
            else:
                _require(self.chart_lock_sha256 is self.lock_digest is self.hash_input is None)
        except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):
            raise ChartDependencyError() from None


def parse_chart_dependency_contract(
    *,
    raw_chart_yaml: bytes,
    raw_chart_lock: bytes | None,
    cancel_event: threading.Event,
    deadline: float,
) -> ChartDependencyContract:
    """Parse declared exact dependencies, never resolve or authenticate a repository."""
    try:
        _protected_key.check_cancelled(cancel_event)
        _require(type(deadline) is float and math.isfinite(deadline))
        _guard(cancel_event, deadline)
        chart = _yaml_document(raw_chart_yaml, cancel_event=cancel_event, deadline=deadline)
        _require(chart.get("apiVersion") == "v2")
        name, version = _name(chart.get("name")), _version(chart.get("version"))
        rows = chart.get("dependencies", [])
        _require(type(rows) is list and len(rows) <= _MAX_EVENTS)
        requested, dependencies, names = [], [], set()
        for index, row in enumerate(rows):
            _guard(cancel_event, deadline)
            request = _requested(row)
            dependency = ChartDependency(
                index,
                request["name"],
                request["version"],
                request["repository"],
                request.get("alias"),
            )
            _require(dependency.effective_name not in names)
            names.add(dependency.effective_name)
            requested.append(request)
            dependencies.append(dependency)
        lock_sha = lock_digest = hash_input = None
        if not dependencies:
            _require(raw_chart_lock is None, "chart_dependency_lock")
        else:
            _require(raw_chart_lock is not None, "chart_dependency_lock")
            lock = _yaml_document(
                raw_chart_lock, cancel_event=cancel_event, deadline=deadline, lock=True
            )
            _require(set(lock) == {"generated", "digest", "dependencies"}, "chart_dependency_lock")
            _generated(lock["generated"])
            lock_digest = lock["digest"]
            _require(
                type(lock_digest) is str
                and lock_digest.startswith("sha256:")
                and _DIGEST.fullmatch(lock_digest[7:]) is not None,
                "chart_dependency_lock",
            )
            locked_rows = lock["dependencies"]
            _require(
                type(locked_rows) is list and len(locked_rows) == len(requested),
                "chart_dependency_lock",
            )
            locked = []
            for request, row in zip(requested, locked_rows, strict=True):
                _guard(cancel_event, deadline)
                _require(type(row) is dict and set(row) == _REQUIRED, "chart_dependency_lock")
                expected = {key: request[key] for key in ("name", "version", "repository")}
                _require(row == expected, "chart_dependency_lock")
                locked.append(expected)
            hash_input = _hash_input(requested, locked, cancel_event, deadline)
            _require(
                lock_digest == "sha256:" + _sha(hash_input, cancel_event, deadline),
                "chart_dependency_lock",
            )
            lock_sha = _sha(raw_chart_lock, cancel_event, deadline)
        result = ChartDependencyContract(
            name,
            version,
            _sha(raw_chart_yaml, cancel_event, deadline),
            lock_sha,
            lock_digest,
            hash_input,
            tuple(dependencies),
        )
        _guard(cancel_event, deadline)
        return result
    except ChartDependencyError:
        raise
    except (
        yaml.YAMLError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        raise ChartDependencyError() from None
