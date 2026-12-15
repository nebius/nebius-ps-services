"""Synthetic partition content checks, never signed-map or aggregate authority."""

import pytest
from tests.unit.test_application_funding import (
    DIMENSIONS,
    MAX,
    allocation,
    at,
    changed,
    reject,
    sha,
    sized,
    substitute,
    wire,
)

from ai_support.domain_budgets import project_partition_records as product

PARTITION_SHA = "f078c54158f8ef5fec2116132a3e1b44edceff0d300dab0fede6c68a53346209"


def partition():
    return {
        "format": "aep.domain-project-partition-original.v1",
        "deployment_id": "deployment",
        "tenant_id": "tenant",
        "domain": "application_db",
        "application_project_id": "project",
        "policy_id": "policy",
        "policy_revision": 1,
        "policy_sha256": "1" * 64,
        "global_policy_sha256": "e" * 64,
        "window_id": "window",
        "window_start": "2000-02-29T00:00:00.000000Z",
        "window_end": "2000-03-01T00:00:00.000001Z",
        "recovery_generation": "recovery",
        "allocation_original_sha256": sha(wire(allocation())),
        "source_import": {"environment_id": "imported", "generation": 1, "record_sha256": "2" * 64},
        "limits": {"tokens": 1, "tool_calls": 2, "model_calls": 3, "cost_microunits": 4},
    }


def join(value=None, original=None):
    return product.validate_partition_allocation_link(
        wire(partition() if value is None else value),
        raw_allocation_original=wire(allocation() if original is None else original),
    )


def test_independent_golden_digest_and_detached_output():
    value = partition()
    raw = wire(value)
    assert sha(raw) == PARTITION_SHA == product.partition_original_sha256(raw)
    assert product.partition_original(raw) == value
    changed = product.partition_original(raw)
    changed["source_import"]["generation"] = 99
    assert product.partition_original(raw) == value
    assert join() is None


CLOSED_CASES = [
    (path, key) for path in ((), ("source_import",), ("limits",)) for key in at(partition(), path)
]


@pytest.mark.parametrize("path,key", CLOSED_CASES)
def test_every_object_is_closed(path, key):
    value = partition()
    del at(value, path)[key]
    reject(lambda: product.partition_original(wire(value)), "project_partition_record_input")
    value = partition()
    at(value, path)["self_sha256"] = "a" * 64
    reject(lambda: product.partition_original(wire(value)), "project_partition_record_input")


@pytest.mark.parametrize("parser", [product.partition_original, product.partition_original_sha256])
@pytest.mark.parametrize(
    "raw",
    [
        None,
        "{}",
        bytearray(b"{}"),
        memoryview(b"{}"),
        b"",
        b"[]",
        b"null",
        b"\xff",
        b'{"x":1,"x":2}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b"{} {}",
        rb'{"x":"\ud800"}',
        b"[" * 34 + b"0" + b"]" * 34,
    ],
)
def test_carrier_errors_are_fixed(parser, raw):
    reject(lambda: parser(raw), "project_partition_record_input")


def test_noncanonical_and_exact_byte_bound(monkeypatch):
    reject(
        lambda: product.partition_original(wire(partition()) + b" "),
        "project_partition_record_input",
    )
    paths = [
        (name,)
        for name in ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
    ]
    paths.append(("source_import", "environment_id"))
    record = sized(partition(), 8192, paths)
    assert product.partition_original(wire(record)) == record
    from ai_support.deployment_control import application_funding_records

    def forbidden(*_, **__):
        pytest.fail("oversized partition reached decoder")

    monkeypatch.setattr(application_funding_records, "strict_json", forbidden)
    reject(
        lambda: product.partition_original(wire(sized(partition(), 8193, paths))),
        "project_partition_record_input",
    )


@pytest.mark.parametrize(
    "path",
    [
        ("policy_revision",),
        ("source_import", "generation"),
        *[("limits", name) for name in DIMENSIONS],
    ],
)
@pytest.mark.parametrize("value", [True, False, 1.0, "1", -1, MAX + 1, None])
def test_exact_integer_fields(path, value):
    reject(
        lambda: product.partition_original(wire(changed(partition(), path, value))),
        "project_partition_record_input",
    )


@pytest.mark.parametrize(
    "path",
    [
        (key,)
        for key in (
            "deployment_id",
            "tenant_id",
            "policy_id",
            "window_id",
            "recovery_generation",
            "application_project_id",
        )
    ]
    + [("source_import", "environment_id")],
)
def test_identifier_bounds(path):
    maximum = 128 if path[-1] == "application_project_id" else 512
    for value in (None, "", "x\x00y", "x" * (maximum + 1), 12):
        reject(
            lambda value=value: product.partition_original(wire(changed(partition(), path, value))),
            "project_partition_record_input",
        )
    for value in ("x", "😀" * maximum, "e\u0301"):
        record = changed(partition(), path, value)
        assert at(product.partition_original(wire(record)), path) == value


@pytest.mark.parametrize(
    "path",
    [(key,) for key in partition() if key.endswith("_sha256")]
    + [("source_import", "record_sha256")],
)
@pytest.mark.parametrize("value", ["A" * 64, "0" * 63, "0" * 65, "z" * 64, None, 0])
def test_digest_grammar(path, value):
    reject(
        lambda: product.partition_original(wire(changed(partition(), path, value))),
        "project_partition_record_input",
    )


@pytest.mark.parametrize(
    "path,value",
    [
        (("policy_revision",), 0),
        (("policy_revision",), 2),
        (("source_import", "generation"), 0),
        (("domain",), "memory_db"),
        (("format",), "aep.application-domain-allocation-original.v1"),
        (("window_start",), "2000-02-30T00:00:00.000000Z"),
        (("window_start",), "2000-02-29T00:00:00Z"),
        (("window_start",), "2000-02-29T00:00:00.000000+00:00"),
        (("window_end",), "2000-02-29T00:00:00.000000Z"),
        (("window_end",), "1999-02-28T00:00:00.000000Z"),
    ],
)
def test_literals_and_window_are_strict(path, value):
    reject(
        lambda: product.partition_original(wire(changed(partition(), path, value))),
        "project_partition_record_input",
    )


@pytest.mark.parametrize(
    "path",
    [
        (key,)
        for key in (
            "deployment_id",
            "tenant_id",
            "domain",
            "policy_id",
            "policy_revision",
            "policy_sha256",
            "global_policy_sha256",
            "window_id",
            "window_start",
            "window_end",
            "recovery_generation",
            "allocation_original_sha256",
        )
    ]
    + [("source_import", key) for key in partition()["source_import"]],
)
def test_every_partition_join_field(path):
    value = partition()
    reject(
        lambda: join(changed(value, path, substitute(path, at(value, path)))),
        "project_partition_record_join",
    )


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_each_component_limit_and_no_aggregate_claim(dimension):
    value, original = partition(), allocation()
    value["limits"][dimension] = original["limits"][dimension] + 1
    reject(lambda: join(value), "project_partition_record_join")
    for vector in (dict.fromkeys(DIMENSIONS, 0), original["limits"], partition()["limits"]):
        assert join(partition() | {"limits": vector}) is None
    # Two independently valid partitions may exceed the allocation in aggregate.
    # This API deliberately neither selects a signed map nor tracks other projects.
    full = partition() | {"limits": original["limits"]}
    assert join(full) is None and join(full | {"application_project_id": "second-project"}) is None


def test_maximum_values_and_import_generation():
    value = partition()
    value["limits"] = dict.fromkeys(DIMENSIONS, MAX)
    value["source_import"]["generation"] = MAX
    assert product.partition_original(wire(value)) == value


def test_allocation_digest_covers_otherwise_uncompared_content():
    original = allocation() | {"joint_custody_authority_sha256": "9" * 64}
    reject(lambda: join(original=original), "project_partition_record_join")
    value = partition() | {"allocation_original_sha256": sha(wire(original))}
    assert join(value, original) is None


@pytest.mark.parametrize("which", ["raw", "raw_allocation_original"])
def test_bad_input_uses_join_diagnostic(which):
    arguments = dict(raw=wire(partition()), raw_allocation_original=wire(allocation()))
    arguments[which] = b"private-test-sentinel"
    reject(
        lambda: product.validate_partition_allocation_link(**arguments),
        "project_partition_record_join",
    )


def test_no_ambient_effects_after_import(monkeypatch):
    import builtins
    import datetime
    import socket
    import subprocess
    import time
    from pathlib import Path

    import psycopg

    from ai_support import contracts
    from ai_support.deployment_control import budget_allocation_authority as authority

    def forbidden(*_, **__):
        pytest.fail("partition content call attempted ambient effects")

    class NoClock(datetime.datetime):
        now = today = utcnow = classmethod(forbidden)

    with monkeypatch.context() as patch:
        for owner, name in (
            (builtins, "open"),
            (Path, "read_bytes"),
            (Path, "read_text"),
            (socket, "socket"),
            (subprocess, "Popen"),
            (time, "time"),
            (time, "monotonic"),
            (psycopg, "connect"),
            (authority, "_load"),
            (authority, "_original_owner"),
            (contracts.ContractRegistry, "__init__"),
        ):
            patch.setattr(owner, name, forbidden)
        patch.setattr(authority, "datetime", NoClock)
        assert product.partition_original(wire(partition())) == partition()
        assert product.partition_original_sha256(wire(partition())) == PARTITION_SHA
        assert join() is None
