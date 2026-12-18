"""Closed private child protocol; bounded file measurements confer no authority."""

from __future__ import annotations

import json

from . import resource_measurements as reader

INPUT_LIMIT = 8192
OUTPUT_LIMIT = 256 * 1024
FIELDS = {
    "directory_identity",
    "started_ns",
    "completed_ns",
    "memory_bytes",
    "memory_limit_bytes",
    "pids",
    "pid_limit",
    "cpu_quota_usec",
    "cpu_period_usec",
    "cpu_ranges",
    "settings",
    "tables",
}


def require(condition):
    if not condition:
        raise reader.MeasurementUnavailable("cgroup_measurement_protocol")


def integer(value):
    require(type(value) is int and 0 <= value <= reader._MAX_INTEGER)
    return value


def pairs(rows):
    result = {}
    for key, value in rows:
        require(key not in result)
        result[key] = value
    return result


def decode(raw, limit):
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    try:
        value = json.loads(raw, object_pairs_hook=pairs)
    except (UnicodeError, ValueError, RecursionError):
        pass
    else:
        return value
    raise reader.MeasurementUnavailable("cgroup_measurement_protocol")


def request(directory, expected_identity, max_duration_ms):
    require(type(directory) is str and 0 < len(directory) <= 4096)
    require(directory.startswith("/") and "\0" not in directory)
    parts = directory.split("/")[1:]
    require(0 < len(parts) <= 64 and all(p not in ("", ".", "..") for p in parts))
    require(type(expected_identity) is tuple and len(expected_identity) == 2)
    for value in expected_identity:
        integer(value)
    require(type(max_duration_ms) is int and 1 <= max_duration_ms <= 1000)
    raw = json.dumps(
        {
            "directory": directory,
            "expected_identity": expected_identity,
            "max_duration_ms": max_duration_ms,
        },
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode()
    require(len(raw) <= INPUT_LIMIT)
    return raw


def parse_request(raw):
    value = decode(raw, INPUT_LIMIT)
    require(
        type(value) is dict
        and value.keys()
        == {
            "directory",
            "expected_identity",
            "max_duration_ms",
        }
    )
    require(type(value["expected_identity"]) is list)
    expected = tuple(value["expected_identity"])
    request(value["directory"], expected, value["max_duration_ms"])
    return value["directory"], expected, value["max_duration_ms"]


def encode_result(result):
    require(type(result) is reader.CgroupMeasurements)
    raw = json.dumps(
        {name: getattr(result, name) for name in sorted(FIELDS)},
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    require(len(raw) <= OUTPUT_LIMIT)
    return raw


def ordered_pairs(value, names):
    require(type(value) is list and len(value) == len(names))
    require(all(type(row) is list and len(row) == 2 for row in value))
    require([row[0] for row in value] == list(names))
    return value


def parse_result(raw, expected, started_ns, ended_ns, max_duration_ms):
    value = decode(raw, OUTPUT_LIMIT)
    require(type(value) is dict and value.keys() == FIELDS)
    identity = value["directory_identity"]
    require(type(identity) is list and len(identity) == 2)
    require(tuple(integer(n) for n in identity) == expected)
    start, end = integer(value["started_ns"]), integer(value["completed_ns"])
    require(started_ns <= start < end <= ended_ns)
    require(end - start <= max_duration_ms * 1_000_000)
    settings = ordered_pairs(value["settings"], reader._SETTINGS)
    for _, text in settings:
        require(type(text) is str and len(text) < reader._MAX_FILE_BYTES and text.isascii())
        require(not any(c in text for c in ("\0", "\r", "\n")))
    settings = tuple((name, text) for name, text in settings)
    configured = dict(settings)
    require(configured["cgroup.type"] == "domain")
    memory_limit = reader._limit(configured["memory.max"])
    pid_limit = reader._limit(configured["pids.max"])
    cpu = configured["cpu.max"].split(" ")
    require(len(cpu) == 2)
    quota, period = reader._limit(cpu[0]), reader._integer(cpu[1])
    require(period > 0 and (quota is None or quota > 0))
    for name, expected_value in (
        ("memory_limit_bytes", memory_limit),
        ("pid_limit", pid_limit),
        ("cpu_quota_usec", quota),
        ("cpu_period_usec", period),
    ):
        actual = value[name]
        if actual is not None:
            integer(actual)
        require(actual == expected_value)
    ranges = reader._cpu_ranges(configured["cpuset.cpus.effective"])
    encoded_ranges = value["cpu_ranges"]
    require(type(encoded_ranges) is list and len(encoded_ranges) == len(ranges))
    for row, expected_range in zip(encoded_ranges, ranges, strict=True):
        require(type(row) is list and len(row) == 2)
        require(tuple(integer(n) for n in row) == expected_range)
    tables = []
    for name, rows in ordered_pairs(value["tables"], reader._TABLES):
        require(type(rows) is list and 0 < len(rows) <= 256)
        text = []
        for row in rows:
            require(type(row) is list and len(row) == 2)
            key, number = row
            require(type(key) is str and reader._KEY.fullmatch(key) is not None)
            text.append(f"{key} {integer(number)}")
        rendered = "\n".join(text)
        require(len(rendered) < reader._MAX_FILE_BYTES)
        parsed = reader._table(rendered, reader._TABLES[name])
        require(tuple(tuple(row) for row in rows) == parsed)
        tables.append((name, parsed))
    events = dict(dict(tables)["cgroup.events"])
    require(events["populated"] in (0, 1) and events["frozen"] in (0, 1))
    return reader.CgroupMeasurements(
        expected,
        start,
        end,
        integer(value["memory_bytes"]),
        memory_limit,
        integer(value["pids"]),
        pid_limit,
        quota,
        period,
        ranges,
        settings,
        tuple(tables),
    )
