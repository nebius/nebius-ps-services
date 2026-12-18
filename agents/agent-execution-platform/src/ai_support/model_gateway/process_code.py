"""Bounded CPython code-object declarations, without executing target code.

The format describes code objects, not adaptive instruction memory. Helpers in
this module also own the one JSON/byte/value encoding used by process_records.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import math
import re
import struct
import sys
import types

from ai_support.contracts import canonical_json, strict_json

CODE_LIMIT = 2 * 1024**2
CONSTANT_LIMIT = 256 * 1024
NODE_LIMIT = 100000
DEPTH_LIMIT = 32
_CODE_FIELDS = (
    "format",
    "argcount",
    "posonlyargcount",
    "kwonlyargcount",
    "nlocals",
    "stacksize",
    "flags",
    "code_bytes",
    "consts",
    "names",
    "varnames",
    "freevars",
    "cellvars",
    "filename",
    "name",
    "qualname",
    "firstlineno",
    "linetable",
    "exceptiontable",
)
_COUNTS = ("argcount", "posonlyargcount", "kwonlyargcount", "nlocals", "stacksize", "flags")
_NAMES = ("names", "varnames", "freevars", "cellvars")
_BLOBS = ("code_bytes", "linetable", "exceptiontable")


def _require(ok):
    if not ok:
        raise ValueError("gateway_process_input")


def _text(value, maximum=256, *, empty=False):
    _require(type(value) is str)
    _require((0 if empty else 1) <= len(value) <= maximum and "\0" not in value)
    try:
        _require(len(value.encode("utf-8")) <= maximum)
    except UnicodeError:
        raise ValueError("gateway_process_input") from None
    return value


def _digest(value):
    _require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def _quoted_size(value):
    size = 2
    for char in value:
        n = ord(char)
        _require(not 0xD800 <= n <= 0xDFFF)
        if char in ('"', "\\", "\b", "\t", "\n", "\f", "\r"):
            size += 2
        elif n < 32:
            size += 6
        else:
            size += 1 if n < 128 else 2 if n < 2048 else 3 if n < 65536 else 4
    return size


class _Budget:
    """Count occurrences and encoded expansion before allocating output."""

    def __init__(self, limit):
        self.limit = limit
        self.size = 0
        self.nodes = 0

    def add(self, size, depth, nodes=1):
        self.size += size
        self.nodes += nodes
        _require(depth <= DEPTH_LIMIT and self.nodes <= NODE_LIMIT and self.size <= self.limit)

    def obj(self, keys, depth):
        self.add(2 + max(0, len(keys) - 1) + sum(_quoted_size(k) + 1 for k in keys), depth)

    def array(self, count, depth):
        _require(type(count) is int and 0 <= count <= NODE_LIMIT)
        self.add(2 + max(0, count - 1), depth)

    def string(self, value, depth):
        self.add(_quoted_size(value), depth)
        return value

    def scalar(self, value, depth):
        _require(value is None or type(value) in (bool, int))
        if type(value) is int:
            _require(abs(value) <= 2**53 - 1)
            size = len(str(value))
        else:
            size = 4 if value is None or value is True else 5
        self.add(size, depth)
        return value


def _blob(raw, budget, depth, maximum):
    _require(type(raw) is bytes and len(raw) <= maximum)
    budget.obj(("encoding", "sha256", "data"), depth)
    budget.string("base64", depth + 1)
    budget.add(66, depth + 1)
    budget.add(2 + 4 * ((len(raw) + 2) // 3), depth + 1)
    return {
        "encoding": "base64",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "data": base64.b64encode(raw).decode("ascii"),
    }


def _closed(value, fields):
    _require(type(value) is dict and len(value) == len(fields))
    _require(all(type(k) is str for k in value))
    _require(set(value) == set(fields))


def _unblob(value, maximum):
    _closed(value, ("encoding", "sha256", "data"))
    _require(type(value["encoding"]) is str and value["encoding"] == "base64")
    _digest(value["sha256"])
    data = value["data"]
    _require(type(data) is str and len(data) <= 4 * ((maximum + 2) // 3))
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("gateway_process_input") from None
    _require(len(raw) <= maximum and base64.b64encode(raw).decode("ascii") == data)
    _require(hashlib.sha256(raw).hexdigest() == value["sha256"])
    return raw


def _scan(raw, maximum):
    """Bound raw JSON before its parser allocates a value tree."""
    _require(type(raw) is bytes and 0 < len(raw) <= maximum)
    depth = nodes = 0
    quoted = escaped = token = False
    for i, byte in enumerate(raw):
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
                j = i + 1
                while j < len(raw) and raw[j] in b" \r\n\t":
                    j += 1
                if j == len(raw) or raw[j] != 58:
                    nodes += 1
                    _require(depth <= DEPTH_LIMIT)
        elif byte == 34:
            quoted = True
            token = False
        elif byte in (123, 91):
            nodes += 1
            _require(depth <= DEPTH_LIMIT)
            depth += 1
            token = False
        elif byte in (125, 93):
            depth -= 1
            _require(depth >= 0)
            token = False
        elif byte in b",: \r\n\t":
            token = False
        elif not token:
            nodes += 1
            _require(depth <= DEPTH_LIMIT)
            token = True
        _require(nodes <= NODE_LIMIT)
    _require(depth == 0 and not quoted)


def _json_tree(value, budget, depth=0):
    """Exact builtins only; also rejects JSON floats and charges every alias."""
    if type(value) is dict:
        _require(all(type(k) is str for k in value))
        budget.obj(value.keys(), depth)
        for item in value.values():
            _json_tree(item, budget, depth + 1)
    elif type(value) is list:
        budget.array(len(value), depth)
        for item in value:
            _json_tree(item, budget, depth + 1)
    elif type(value) is str:
        budget.string(value, depth)
    else:
        budget.scalar(value, depth)


def _parse(raw, maximum):
    try:
        _scan(raw, maximum)
        value = strict_json(raw, max_bytes=maximum, max_nodes=NODE_LIMIT)
        _json_tree(value, _Budget(maximum))
        _require(canonical_json(value) == raw)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("gateway_process_input") from None


def _encode(value, maximum):
    _json_tree(value, _Budget(maximum))
    raw = canonical_json(value)
    _require(len(raw) <= maximum)
    return raw


def _tag(value, budget, depth):
    """Capture exact immutable constants without invoking their hooks."""
    kind = type(value)
    if value is None or value is Ellipsis:
        budget.obj(("tag",), depth)
        return {"tag": budget.string("none" if value is None else "ellipsis", depth + 1)}
    if kind is bool:
        budget.obj(("tag", "value"), depth)
        return {"tag": budget.string("bool", depth + 1), "value": budget.scalar(value, depth + 1)}
    if kind is int:
        _require(value.bit_length() <= 4096)
        tag, captured = "int", str(value)
    elif kind is float:
        _require(math.isfinite(value))
        tag, captured = "float", struct.pack(">d", value).hex()
    elif kind is complex:
        _require(math.isfinite(value.real) and math.isfinite(value.imag))
        budget.obj(("tag", "real", "imag"), depth)
        return {
            "tag": budget.string("complex", depth + 1),
            "real": budget.string(struct.pack(">d", value.real).hex(), depth + 1),
            "imag": budget.string(struct.pack(">d", value.imag).hex(), depth + 1),
        }
    elif kind is str:
        _require(len(value) <= CONSTANT_LIMIT)
        try:
            _require(len(value.encode("utf-8")) <= CONSTANT_LIMIT)
        except UnicodeError:
            raise ValueError("gateway_process_input") from None
        tag, captured = "str", value
    elif kind is bytes:
        budget.obj(("tag", "value"), depth)
        return {
            "tag": budget.string("bytes", depth + 1),
            "value": _blob(value, budget, depth + 1, CONSTANT_LIMIT),
        }
    elif kind in (tuple, frozenset):
        budget.obj(("tag", "items"), depth)
        tag = budget.string("tuple" if kind is tuple else "frozenset", depth + 1)
        budget.array(len(value), depth + 1)
        items = [_tag(item, budget, depth + 2) for item in value]
        if kind is frozenset:
            encoded = [(canonical_json(item), item) for item in items]
            encoded.sort(key=lambda item: item[0])
            _require(all(a[0] != b[0] for a, b in zip(encoded, encoded[1:], strict=False)))
            items = [item for _, item in encoded]
        return {"tag": tag, "items": items}
    elif kind is types.CodeType:
        budget.obj(("tag", "value"), depth)
        return {"tag": budget.string("code", depth + 1), "value": _code(value, budget, depth + 1)}
    else:
        raise ValueError("gateway_process_input")
    budget.obj(("tag", "value"), depth)
    return {"tag": budget.string(tag, depth + 1), "value": budget.string(captured, depth + 1)}


def _code(value, budget, depth):
    _require(type(value) is types.CodeType)
    budget.obj(_CODE_FIELDS, depth)
    output = {"format": budget.string("aep.cpython312-code.v1", depth + 1)}
    for name, item in (
        ("argcount", value.co_argcount),
        ("posonlyargcount", value.co_posonlyargcount),
        ("kwonlyargcount", value.co_kwonlyargcount),
        ("nlocals", value.co_nlocals),
        ("stacksize", value.co_stacksize),
        ("flags", value.co_flags),
    ):
        _require(type(item) is int and 0 <= item <= 2**31 - 1)
        output[name] = budget.scalar(item, depth + 1)
    for name, items in (
        ("names", value.co_names),
        ("varnames", value.co_varnames),
        ("freevars", value.co_freevars),
        ("cellvars", value.co_cellvars),
    ):
        _require(type(items) is tuple)
        budget.array(len(items), depth + 1)
        output[name] = [budget.string(_text(item, empty=True), depth + 2) for item in items]
    for name, raw in (
        ("code_bytes", value.co_code),
        ("linetable", value.co_linetable),
        ("exceptiontable", value.co_exceptiontable),
    ):
        output[name] = _blob(raw, budget, depth + 1, CODE_LIMIT)
    for name, text in (
        ("filename", value.co_filename),
        ("name", value.co_name),
        ("qualname", value.co_qualname),
    ):
        item = _text(text, 4096 if name == "filename" else 256, empty=True)
        output[name] = budget.string(item, depth + 1)
    _require(type(value.co_firstlineno) is int and -(2**31) <= value.co_firstlineno < 2**31)
    output["firstlineno"] = budget.scalar(value.co_firstlineno, depth + 1)
    _require(type(value.co_consts) is tuple)
    budget.array(len(value.co_consts), depth + 1)
    output["consts"] = [_tag(item, budget, depth + 2) for item in value.co_consts]
    return output


def _float_hex(value):
    _require(type(value) is str and re.fullmatch(r"[0-9a-f]{16}", value) is not None)
    _require(math.isfinite(struct.unpack(">d", bytes.fromhex(value))[0]))


def _validate_tag(value):
    _require(type(value) is dict and type(value.get("tag")) is str)
    tag = value["tag"]
    if tag in ("none", "ellipsis"):
        _closed(value, ("tag",))
    elif tag in ("tuple", "frozenset"):
        _closed(value, ("tag", "items"))
        _require(type(value["items"]) is list)
        for item in value["items"]:
            _validate_tag(item)
        if tag == "frozenset":
            previous = None
            for item in value["items"]:
                raw = canonical_json(item)
                _require(previous is None or previous < raw)
                previous = raw
    elif tag == "complex":
        _closed(value, ("tag", "real", "imag"))
        _float_hex(value["real"])
        _float_hex(value["imag"])
    else:
        _closed(value, ("tag", "value"))
        item = value["value"]
        if tag == "bool":
            _require(type(item) is bool)
        elif tag == "int":
            _require(type(item) is str and len(item) <= 1235)
            _require(re.fullmatch(r"0|-?[1-9][0-9]*", item) is not None)
            _require(int(item).bit_length() <= 4096)
        elif tag == "float":
            _float_hex(item)
        elif tag == "str":
            _require(type(item) is str and len(item) <= CONSTANT_LIMIT)
            _require(len(item.encode("utf-8")) <= CONSTANT_LIMIT)
        elif tag == "bytes":
            _unblob(item, CONSTANT_LIMIT)
        elif tag == "code":
            _validate_code(item)
        else:
            raise ValueError("gateway_process_input")


def _validate_code(value):
    _closed(value, _CODE_FIELDS)
    _require(type(value["format"]) is str and value["format"] == "aep.cpython312-code.v1")
    for name in _COUNTS:
        _require(type(value[name]) is int and 0 <= value[name] <= 2**31 - 1)
    _require(value["posonlyargcount"] <= value["argcount"])
    _require(type(value["firstlineno"]) is int and -(2**31) <= value["firstlineno"] < 2**31)
    for name in _NAMES:
        _require(type(value[name]) is list)
        for item in value[name]:
            _text(item, empty=True)
    for name in _BLOBS:
        _unblob(value[name], CODE_LIMIT)
    for name in ("filename", "name", "qualname"):
        _text(value[name], 4096 if name == "filename" else 256, empty=True)
    _require(type(value["consts"]) is list)
    for item in value["consts"]:
        _validate_tag(item)


def _code_record(raw):
    value = _parse(raw, CODE_LIMIT)
    _validate_code(value)
    return value


def _value_record(raw, *, slot=False):
    value = _parse(raw, CODE_LIMIT)
    if slot:
        _closed(value, ("tag", "type"))
        _require(value["tag"] == "runtime_slot" and type(value["type"]) is str)
        _require(value["type"] in ("dict", "list", "set", "bytearray"))
    else:
        _validate_tag(value)
    return value


def canonicalize_code_object(code: types.CodeType) -> bytes:
    """Serialize an exact CPython 3.12 code object without executing it."""
    try:
        _require(sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12))
        value = _code(code, _Budget(CODE_LIMIT), 0)
        _validate_code(value)
        return _encode(value, CODE_LIMIT)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("gateway_process_input") from None
