"""Independent synthetic content oracles; these records never grant authority."""

import copy
import datetime
import hashlib
import json

import pytest

from ai_support.deployment_control import application_funding_records as product
from ai_support.deployment_control import budget_allocation_authority as observation
from ai_support.deployment_control import budget_allocation_records as publisher

MAX = 2**53 - 1
DIMENSIONS = ("tokens", "tool_calls", "model_calls", "cost_microunits")
ALLOCATION_SHA = "1b1fe603c36b248ea3b4ccb2d7a283d1f4aac103b47d1b6e43fafa2ea192b007"
PURPOSE_SHA = "0468e9f51f6057257f1cb591bc74ece0fbcd812018c0a343521c5357bd07410d"


def wire(value):
    # Independent encoder: our golden values are integers, strings and objects.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def purpose(*, funding=True):
    return {
        "format": "aep.installation-application-domain-funding.v1"
        if funding
        else "aep.installation-budget-allocation-publisher.v1",
        "purpose": "application-domain-funding-v1" if funding else "c10-allocation-publication-v1",
        "profile": "c10-application-allocation-v1",
        "operation_id": "fund-purpose" if funding else "publisher-purpose",
        "original_authority_sha256": "a" * 64,
        "database_origin_sha256": "b" * 64,
        "schema_origin_sha256": "c" * 64,
        "installation_operation_id": "00000000-0000-0000-0000-000000000000",
        "identity": {
            "deployment_id": "deployment",
            "environment_id": "installed",
            "recovery_generation": "recovery",
        },
        "binding_sha256": "d" * 64,
        "global_policy_sha256": "e" * 64,
        "authority_id": "fund-authority" if funding else "publisher-authority",
        "window_id": "window",
        "window_start": "2000-02-29T00:00:00.000000Z",
        "window_end": "2000-03-01T00:00:00.000001Z",
        "review_sources": [
            {
                "source_environment_id": "source-fund" if funding else "source-publisher",
                "repository_binding_id": "repository\u0000binding",
                "review_policy_digest": "f" * 64,
            }
        ],
    }


def command():
    return {
        "format": "aep.budget-allocation-command.v1",
        "action": "publish",
        "operation_id": "publication:1",
        "authority_sha256": sha(wire(purpose(funding=False))),
        "expected_revision": 0,
        "expected_fence": 1,
        "subject": {
            "tenant_id": "tenant",
            "policy_id": "policy",
            "policy_revision": 1,
            "policy_sha256": "1" * 64,
            "source_environment_id": "imported",
            "import_generation": 1,
            "import_sha256": "2" * 64,
        },
    }


def allocation():
    return {
        "format": "aep.application-domain-allocation-original.v1",
        "deployment_id": "deployment",
        "domain": "application_db",
        "tenant_id": "tenant",
        "publication_operation_id": "publication:1",
        "publication_request_sha256": sha(wire(command())),
        "publisher_authority_sha256": sha(wire(purpose(funding=False))),
        "funding_authority_sha256": sha(wire(purpose())),
        "joint_custody_authority_sha256": "3" * 64,
        "origin": {
            "installation_operation_id": "00000000-0000-0000-0000-000000000000",
            "original_authority_sha256": "a" * 64,
            "database_origin_sha256": "b" * 64,
            "schema_origin_sha256": "c" * 64,
            "binding_sha256": "d" * 64,
        },
        "policy_id": "policy",
        "policy_revision": 1,
        "policy_sha256": "1" * 64,
        "global_policy_sha256": "e" * 64,
        "window_id": "window",
        "window_start": "2000-02-29T00:00:00.000000Z",
        "window_end": "2000-03-01T00:00:00.000001Z",
        "recovery_generation": "recovery",
        "allocation_fence": 1,
        "source_import": {"environment_id": "imported", "generation": 1, "record_sha256": "2" * 64},
        "limits": {"tokens": 10, "tool_calls": 20, "model_calls": 30, "cost_microunits": 40},
    }


def join(value=None, publishing=None, funding=None, request=None):
    return product.validate_allocation_record_links(
        wire(allocation() if value is None else value),
        raw_publisher_purpose=wire(purpose(funding=False) if publishing is None else publishing),
        raw_funding_purpose=wire(purpose() if funding is None else funding),
        raw_publish_command=wire(command() if request is None else request),
    )


def at(value, path):
    for key in path:
        value = value[key]
    return value


def changed(value, path, replacement):
    value = copy.deepcopy(value)
    at(value, path[:-1])[path[-1]] = replacement
    return value


def reject(call, code):
    with pytest.raises(ValueError) as caught:
        call()
    assert type(caught.value) is ValueError and str(caught.value) == code
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def sized(value, target, paths):
    """Build a valid record of an independently selected exact byte size."""
    value = copy.deepcopy(value)
    for path in paths:
        remaining = target - len(wire(value))
        if remaining <= 0:
            break
        current = at(value, path)
        count = min(512 - len(current), remaining // 4)
        at(value, path[:-1])[path[-1]] = current + "😀" * count
    for path in paths:
        remaining = target - len(wire(value))
        current = at(value, path)
        count = min(512 - len(current), remaining)
        at(value, path[:-1])[path[-1]] = current + "x" * count
    assert len(wire(value)) == target
    return value


def test_independent_golden_hash_detachment_and_no_authority():
    value = allocation()
    raw = wire(value)
    assert sha(raw) == ALLOCATION_SHA == product.allocation_original_sha256(raw)
    assert product.allocation_original(raw) == value
    returned = product.allocation_original(raw)
    returned["limits"]["tokens"] = 999
    assert product.allocation_original(raw) == value
    assert product.funding_purpose(wire(purpose())) == purpose()
    assert sha(wire(product.funding_purpose(wire(purpose())))) == PURPOSE_SHA
    assert product.FUNDING_PURPOSE_FILE == "application-domain-funding-authority.json"
    # Purpose IDs/review lists differ, source import is not installation scope.
    assert join() is None


SHAPES = [
    ("funding", ()),
    ("funding", ("identity",)),
    ("funding", ("review_sources", 0)),
    ("allocation", ()),
    ("allocation", ("origin",)),
    ("allocation", ("source_import",)),
    ("allocation", ("limits",)),
]
CLOSED_CASES = [
    (kind, path, key)
    for kind, path in SHAPES
    for key in at(purpose() if kind == "funding" else allocation(), path)
]


@pytest.mark.parametrize("kind,path,key", CLOSED_CASES)
def test_every_required_field_and_extra_field(kind, path, key):
    value = purpose() if kind == "funding" else allocation()
    parser = product.funding_purpose if kind == "funding" else product.allocation_original
    del at(value, path)[key]
    reject(lambda: parser(wire(value)), "application_funding_record_input")
    value = purpose() if kind == "funding" else allocation()
    at(value, path)["self_sha256"] = "0" * 64
    reject(lambda: parser(wire(value)), "application_funding_record_input")


@pytest.mark.parametrize("field", tuple(purpose()))
@pytest.mark.parametrize("replacement", [None, True, 1, [], {}])
def test_each_purpose_field_has_its_intrinsic_type(field, replacement):
    reject(
        lambda: product.funding_purpose(wire(purpose() | {field: replacement})),
        "application_funding_record_input",
    )


@pytest.mark.parametrize("kind,path", SHAPES)
@pytest.mark.parametrize("replacement", [None, True, 1, []])
def test_all_declared_objects_require_exact_object_shape(kind, path, replacement):
    value = purpose() if kind == "funding" else allocation()
    parser = product.funding_purpose if kind == "funding" else product.allocation_original
    value = changed(value, path, replacement) if path else replacement
    reject(lambda: parser(wire(value)), "application_funding_record_input")


def test_bytes_subclass_is_not_exact_bytes():
    class Carrier(bytes):
        pass

    for parser, value in (
        (product.funding_purpose, purpose()),
        (product.allocation_original, allocation()),
    ):
        reject(
            lambda parser=parser, value=value: parser(Carrier(wire(value))),
            "application_funding_record_input",
        )


@pytest.mark.parametrize(
    "parser",
    [product.funding_purpose, product.allocation_original, product.allocation_original_sha256],
)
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
        b'{"x":1,"x":2}',
        b"\xff",
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":1} {}',
        rb'{"x":"\ud800"}',
        b"[" * 34 + b"0" + b"]" * 34,
    ],
)
def test_invalid_carriers_are_content_free(parser, raw):
    reject(lambda: parser(raw), "application_funding_record_input")


@pytest.mark.parametrize(
    "parser,factory",
    [(product.funding_purpose, purpose), (product.allocation_original, allocation)],
)
def test_noncanonical_and_oversized_refuse_before_decode(monkeypatch, parser, factory):
    reject(lambda: parser(wire(factory()) + b" "), "application_funding_record_input")

    def forbidden(*_, **__):
        pytest.fail("oversized input reached decoding")

    monkeypatch.setattr(product, "strict_json", forbidden)
    limit = 1024**2 if parser is product.funding_purpose else 8192
    reject(lambda: parser(b"x" * (limit + 1)), "application_funding_record_input")


def test_exact_original_and_purpose_byte_limits():
    paths = [
        (name,)
        for name in ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
    ]
    paths.append(("source_import", "environment_id"))
    value = sized(allocation(), 8192, paths)
    assert product.allocation_original(wire(value)) == value
    reject(
        lambda: product.allocation_original(wire(sized(allocation(), 8193, paths))),
        "application_funding_record_input",
    )
    value = purpose()
    value["review_sources"] = [
        {
            "source_environment_id": f"source-{i:03}",
            "repository_binding_id": "r",
            "review_policy_digest": "f" * 64,
        }
        for i in range(256)
    ]
    paths = [
        ("review_sources", i, field)
        for i in range(256)
        for field in ("source_environment_id", "repository_binding_id")
    ]
    for size in (1024**2, 1024**2 + 1):
        large = sized(value, size, paths)
        large["review_sources"].sort(
            key=lambda row: wire(
                [
                    row["source_environment_id"],
                    row["repository_binding_id"],
                    row["review_policy_digest"],
                ]
            )
        )
        if size == 1024**2:
            assert product.funding_purpose(wire(large)) == large
        else:
            reject(
                lambda large=large: product.funding_purpose(wire(large)),
                "application_funding_record_input",
            )


@pytest.mark.parametrize(
    "path",
    [
        ("policy_revision",),
        ("allocation_fence",),
        ("source_import", "generation"),
        *[("limits", key) for key in DIMENSIONS],
    ],
)
@pytest.mark.parametrize("value", [True, False, 1.0, "1", -1, MAX + 1, None])
def test_exact_integer_bounds(path, value):
    reject(
        lambda: product.allocation_original(wire(changed(allocation(), path, value))),
        "application_funding_record_input",
    )


@pytest.mark.parametrize("key", DIMENSIONS)
def test_zero_and_maximum_dimensions_are_content_valid(key):
    for value in (0, MAX):
        record = changed(allocation(), ("limits", key), value)
        assert product.allocation_original(wire(record)) == record


@pytest.mark.parametrize(
    "path,value",
    [
        (("publication_operation_id",), "bad operation"),
        (("publication_operation_id",), "-bad"),
        (("publication_operation_id",), "x" * 129),
        (("origin", "installation_operation_id"), "A0000000-0000-0000-0000-000000000000"),
        (("origin", "installation_operation_id"), "00000000-0000-0000-0000-00000000000"),
        (("window_start",), "2000-02-30T00:00:00.000000Z"),
        (("window_start",), "2000-02-29T00:00:00Z"),
        (("window_start",), "2000-02-29T00:00:00.000000+00:00"),
        (("window_end",), "2000-02-29T00:00:00.000000Z"),
        (("window_end",), "1999-02-28T00:00:00.000000Z"),
        (("window_start",), "0000-02-29T00:00:00.000000Z"),
        (("domain",), "knowledge_db"),
        (("format",), "aep.domain-project-partition-original.v1"),
        (("source_import", "generation"), 0),
        (("policy_revision",), 2),
        (("allocation_fence",), 2),
    ],
)
def test_scalar_grammar_refusals(path, value):
    reject(
        lambda: product.allocation_original(wire(changed(allocation(), path, value))),
        "application_funding_record_input",
    )


@pytest.mark.parametrize(
    "path",
    [(key,) for key in allocation() if key.endswith("_sha256")]
    + [("origin", key) for key in allocation()["origin"] if key.endswith("_sha256")]
    + [("source_import", "record_sha256")],
)
@pytest.mark.parametrize("value", ["A" * 64, "0" * 63, "0" * 65, "z" * 64, None, 0])
def test_all_digest_grammars(path, value):
    reject(
        lambda: product.allocation_original(wire(changed(allocation(), path, value))),
        "application_funding_record_input",
    )


@pytest.mark.parametrize(
    "path",
    [
        (key,)
        for key in ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
    ]
    + [("source_import", "environment_id")],
)
def test_text_boundaries_and_no_normalization(path):
    for value in ("", "x\x00y", "x" * 513, 1, None):
        reject(
            lambda value=value: product.allocation_original(
                wire(changed(allocation(), path, value))
            ),
            "application_funding_record_input",
        )
    for value in ("x", "é" * 512, "e\u0301"):
        record = changed(allocation(), path, value)
        assert at(product.allocation_original(wire(record)), path) == value


def test_review_source_order_count_and_purpose_separation():
    value = purpose()
    row = value["review_sources"][0]
    assert (
        product.funding_purpose(wire(value))["review_sources"][0]["repository_binding_id"]
        == "repository\x00binding"
    )
    for sources in ([], [row, row], [row] * 257, [row | {"source_environment_id": "z"}, row]):
        reject(
            lambda sources=sources: product.funding_purpose(
                wire(value | {"review_sources": sources})
            ),
            "application_funding_record_input",
        )
    reject(
        lambda: product.funding_purpose(
            wire(changed(value, ("review_sources", 0, "source_environment_id"), "x\x00y"))
        ),
        "application_funding_record_input",
    )
    old = value | {
        "format": "aep.installation-budget-allocation-authority.v1",
        "purpose": "configuration-verification-allocation-v1",
        "profile": "configuration-verification-only-v1",
    }
    for other in (old, purpose(funding=False)):
        reject(
            lambda other=other: product.funding_purpose(wire(other)),
            "application_funding_record_input",
        )
    for parser in (observation._purpose, publisher.purpose):
        with pytest.raises(ValueError):
            parser(wire(value))


JOIN_PATHS = [
    (key,)
    for key in (
        "deployment_id",
        "tenant_id",
        "publication_operation_id",
        "publication_request_sha256",
        "publisher_authority_sha256",
        "funding_authority_sha256",
        "policy_id",
        "policy_sha256",
        "global_policy_sha256",
        "window_id",
        "window_start",
        "window_end",
        "recovery_generation",
    )
]
JOIN_PATHS += [("origin", key) for key in allocation()["origin"]] + [
    ("source_import", key) for key in allocation()["source_import"]
]


def substitute(path, value):
    if isinstance(value, int):
        return value + 1
    if path[-1] == "installation_operation_id":
        return "00000000-0000-0000-0000-000000000001"
    if path[-1] in ("window_start", "window_end"):
        return value.replace("00:00:00", "00:00:01")
    if len(value) == 64:
        return "9" * 64
    return "other"


@pytest.mark.parametrize("path", JOIN_PATHS)
def test_each_allocation_join_field_refuses(path):
    value = allocation()
    reject(
        lambda: join(changed(value, path, substitute(path, at(value, path)))),
        "application_funding_record_join",
    )


PURPOSE_LINKS = [
    (key,)
    for key in (
        *allocation()["origin"],
        "global_policy_sha256",
        "window_id",
        "window_start",
        "window_end",
    )
]
PURPOSE_LINKS += [("identity", key) for key in purpose()["identity"]]


@pytest.mark.parametrize("path", PURPOSE_LINKS)
def test_each_purpose_comparison_after_rehashing(path):
    funding = changed(purpose(), path, substitute(path, at(purpose(), path)))
    value = allocation() | {"funding_authority_sha256": sha(wire(funding))}
    reject(lambda: join(value, funding=funding), "application_funding_record_join")


@pytest.mark.parametrize(
    "field", ["authority_sha256", "operation_id", "action", *command()["subject"]]
)
def test_each_command_comparison_after_rehashing(field):
    value, request = allocation(), command()
    if field == "action":
        request.update(action="revoke", subject=None)
    else:
        path = (field,) if field in request else ("subject", field)
        request = changed(request, path, substitute(path, at(request, path)))
    value["publication_request_sha256"] = sha(wire(request))
    reject(lambda: join(value, request=request), "application_funding_record_join")


@pytest.mark.parametrize(
    "field", ["raw", "raw_publisher_purpose", "raw_funding_purpose", "raw_publish_command"]
)
def test_bad_join_input_always_uses_join_diagnostic(field):
    args = dict(
        raw=wire(allocation()),
        raw_publisher_purpose=wire(purpose(funding=False)),
        raw_funding_purpose=wire(purpose()),
        raw_publish_command=wire(command()),
    )
    args[field] = b"private-test-sentinel"
    reject(
        lambda: product.validate_allocation_record_links(**args), "application_funding_record_join"
    )


def test_no_ambient_effects_after_import(monkeypatch):
    import builtins
    import socket
    import subprocess
    import time
    from pathlib import Path

    import psycopg

    from ai_support import contracts

    def forbidden(*_, **__):
        pytest.fail("pure record call attempted an ambient effect")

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
            (observation, "_load"),
            (observation, "_original_owner"),
            (contracts.ContractRegistry, "__init__"),
        ):
            patch.setattr(owner, name, forbidden)
        patch.setattr(observation, "datetime", NoClock)
        patch.setattr(publisher, "datetime", NoClock)
        assert product.funding_purpose(wire(purpose())) == purpose()
        assert product.allocation_original(wire(allocation())) == allocation()
        assert product.allocation_original_sha256(wire(allocation())) == ALLOCATION_SHA
        assert join() is None
