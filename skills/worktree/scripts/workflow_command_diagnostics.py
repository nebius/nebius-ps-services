"""Strict, bounded, non-authoritative metadata from complete JSON-line output.

Only fixed enums, line ordinals and integer exit codes leave this module. The
caller must establish process-group quiescence before projecting captured bytes.
"""
from __future__ import annotations

import json
import math

MAX_BYTES = 262144
MAX_LINES = 256
MAX_LINE_BYTES = 65536
MAX_DEPTH = 16
OUTCOMES = frozenset({"passed", "failed", "skipped", "not-run", "unavailable", "cancelled"})


class _Unavailable(ValueError):
    pass


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _Unavailable("duplicate_key")
        result[key] = value
    return result


def _float(value):
    number = float(value)
    if not math.isfinite(number):
        raise _Unavailable("invalid_json")
    return number


def _constant(_value):
    raise _Unavailable("invalid_json")


def _check_depth(line):
    depth = 0
    quoted = escaped = False
    for byte in line:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                raise _Unavailable("depth_limit")
        elif byte in (93, 125):
            depth -= 1
    # JSON's parser validates balance, escapes and complete framing below.


def project(stream):
    """Return safe complete metadata, or one fixed reason with no partial rows."""
    if stream.get("complete") is not True:
        return {"status": "unavailable", "reason": "incomplete_stream"}
    if stream.get("overflow") is True or stream.get("bytes", 0) > MAX_BYTES:
        return {"status": "unavailable", "reason": "byte_limit"}
    data = stream.get("data")
    if not isinstance(data, bytes) or len(data) != stream.get("bytes"):
        return {"status": "unavailable", "reason": "capture_unavailable"}
    if not data:
        return {"status": "unavailable", "reason": "empty_output"}
    try:
        lines = data.split(b"\n")
        if lines[-1] == b"":
            lines.pop()
        if len(lines) > MAX_LINES:
            raise _Unavailable("line_limit")
        records = []
        for ordinal, line in enumerate(lines, 1):
            if len(line) > MAX_LINE_BYTES:
                raise _Unavailable("line_byte_limit")
            _check_depth(line)
            value = json.loads(line.decode("utf-8"), object_pairs_hook=_object,
                               parse_float=_float, parse_constant=_constant)
            if not isinstance(value, dict):
                raise _Unavailable("record_type")
            record = {"ordinal": ordinal}
            if "exit_code" in value:
                code = value["exit_code"]
                if type(code) is not int or not -(2 ** 31) <= code < 2 ** 31:
                    raise _Unavailable("invalid_exit_code")
                record["exit_code"] = code
            for key in ("status", "outcome"):
                if key in value:
                    item = value[key]
                    if not isinstance(item, str) or item not in OUTCOMES:
                        raise _Unavailable("invalid_outcome")
                    record[key] = item
            records.append(record)
        return {"status": "available", "records": records}
    except _Unavailable as error:
        return {"status": "unavailable", "reason": str(error)}
    except UnicodeError:
        return {"status": "unavailable", "reason": "invalid_utf8"}
    except (ValueError, RecursionError):
        return {"status": "unavailable", "reason": "invalid_json"}


def without_capture(observation):
    """Prevent an exception observation from exporting captured output bytes."""
    return {**observation, **{name: {**observation[name], "data": None}
                             for name in ("stdout", "stderr") if name in observation}}
