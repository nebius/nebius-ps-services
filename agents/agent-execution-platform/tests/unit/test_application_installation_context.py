"""Pure projection and inert child controls, never signed original or SQL qualification."""

import copy
import json
from contextlib import contextmanager
from dataclasses import FrozenInstanceError
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.fixtures.installation_schema import context_value, synthetic_projection
from tests.unit.test_installation_database_io import payload as payload

from ai_support.contracts import canonical_json
from ai_support.db.application_installation_context import (
    CONTEXT_BYTES,
    _ApplicationInstallationContext,
    _read_context,
    _validate_capture,
    _wire_context,
)
from ai_support.deployment_control import installation_schema_child as child
from ai_support.deployment_control.installation_database_io import validate_payload
from ai_support.local_operators.journal import digest


def context(payload):
    return _ApplicationInstallationContext(canonical_json(context_value(payload)))


def nonapplication(payload, domain):
    value = context_value(payload)
    result = copy.deepcopy(payload)
    result["binding"] = value["domain_databases"][domain]
    result["origin"].update(
        format="aep." + domain + "-installation-database-origin.v1",
        domain=domain + "_db",
        binding_sha256=digest(canonical_json(result["binding"])),
    )
    result["schema"] = synthetic_projection(result["origin"])
    return validate_payload(result)


def test_exact_closed_immutable_projection_and_detached_reads(payload):
    expected = context_value(payload)
    ctx = context(payload)
    assert _wire_context(ctx, payload) == expected
    assert _read_context(expected, payload) == ctx
    assert ctx.raw == canonical_json(expected)
    with pytest.raises(FrozenInstanceError):
        ctx.raw = b"{}"
    exposed = ctx.values(payload)
    exposed["domain_databases"]["memory"]["pool_limit"] = 999
    assert ctx.values(payload) == expected
    assert set(expected) == {
        "format",
        "profile_sha256",
        "deployment_id",
        "environment_id",
        "domain_databases",
        "application_service_database_binding",
        "database_origin",
        "schema",
    }


@pytest.mark.parametrize(
    "fault",
    [
        "profile",
        "service",
        "domain",
        "scope",
        "package",
        "recovery",
        "locator",
        "extra",
        "missing",
        "format",
    ],
)
def test_projection_join_mismatch_refuses_before_connection(payload, monkeypatch, fault):
    value = context_value(payload)
    if fault == "profile":
        value["profile_sha256"] = "f" * 64
    elif fault == "service":
        value["application_service_database_binding"]["environment_id"] = "other"
    elif fault == "domain":
        value["domain_databases"]["memory"]["database_name"] = "knowledge_db"
    elif fault == "scope":
        value["deployment_id"] = "other"
    elif fault == "package":
        value["schema"]["origin"]["package_files_sha256"] = "f" * 64
    elif fault == "recovery":
        value["database_origin"]["identity"]["recovery_generation"] = "other"
    elif fault == "locator":
        value["database_origin"]["installation"]["pin_uid"] = "other"
    elif fault == "extra":
        value["dispatch_allowed"] = True
    elif fault == "missing":
        del value["domain_databases"]
    else:
        value["format"] = "aep.application-installation-context.v2"
    monkeypatch.setattr(child.psycopg, "connect", lambda **_: pytest.fail("connection attempted"))
    with pytest.raises(ValueError):
        child.execute("create", payload, value, b"unit", Path("/ca"), monotonic() + 10)


@pytest.mark.parametrize("supplied", [None, {}, object(), SimpleNamespace(raw=b"{}")])
def test_parent_transport_rejects_arbitrary_context(payload, supplied):
    with pytest.raises(ValueError):
        _wire_context(supplied, payload)


@pytest.mark.parametrize("raw", [b"{}", b" " * (CONTEXT_BYTES + 1), "{}", b'{"a":1,"a":2}'])
def test_closed_canonical_bytes_required(payload, raw):
    with pytest.raises(ValueError):
        _wire_context(_ApplicationInstallationContext(raw), payload)


def test_noncanonical_representation_is_not_retained(payload):
    import json

    raw = json.dumps(context_value(payload), indent=2).encode()
    with pytest.raises(ValueError):
        _wire_context(_ApplicationInstallationContext(raw), payload)


@pytest.mark.parametrize("domain", ["knowledge", "memory"])
def test_nonapplication_requires_explicit_absent_context(payload, domain):
    other = nonapplication(payload, domain)
    assert _wire_context(None, other) is None
    assert _read_context(None, other) is None
    for value in ({}, context(payload)):
        with pytest.raises(ValueError):
            _wire_context(value, other)
        with pytest.raises(ValueError):
            _read_context(value, other)


def test_schema_capture_requires_every_fixed_package_join(payload):
    from tests.fixtures.installation_schema import synthetic_capture

    from ai_support.contracts import strict_json

    manifest = strict_json(synthetic_capture("2" * 64).manifest)
    manifest.update(
        domain="application_db",
        format="aep.application-migrations.v1",
        runner="aep.application-schema.v1",
    )
    payload["schema"]["origin"].update(
        migration_manifest_sha256=digest(canonical_json(manifest)),
        package_files_sha256=digest(canonical_json(manifest["files"])),
    )
    _validate_capture(payload, manifest)
    for field in (
        "domain",
        "format",
        "runner",
        "target_version",
        "postconditions_version",
        "runtime_lock_sha256",
        "files",
        "units",
        "wheel",
    ):
        changed = copy.deepcopy(manifest)
        changed[field] = None
        compared = copy.deepcopy(payload)
        # Exercise each inner join independently of the enclosing manifest digest.
        compared["schema"]["origin"]["migration_manifest_sha256"] = digest(canonical_json(changed))
        with pytest.raises((ValueError, TypeError)):
            _validate_capture(compared, changed)


def test_existing_schema_refusal_precedes_contributor_effects(payload, monkeypatch):
    calls = []

    @contextmanager
    def transaction():
        calls.append("begin")
        yield

    connection = SimpleNamespace(transaction=transaction, execute=lambda sql: calls.append(sql))
    for name in ("_bounds", "_owner", "lock_schema"):
        monkeypatch.setattr(child, name, lambda *_: None)

    def refuse(_):
        calls.append("refuse-existing")
        raise ValueError("existing schema")

    monkeypatch.setattr(child, "require_absent", refuse)
    monkeypatch.setattr(child, "create_schema", lambda *_: pytest.fail("creation attempted"))
    with pytest.raises(ValueError, match="existing schema"):
        child.transaction(connection, "create", payload, context(payload), monotonic() + 10)
    assert calls == ["begin", "refuse-existing"]


def test_child_validates_before_parameters_or_connection(payload, monkeypatch):
    seen = []
    monkeypatch.setattr(child, "connection_parameters", lambda *_: seen.append("parameters"))
    monkeypatch.setattr(child.psycopg, "connect", lambda **_: seen.append("connection"))
    with pytest.raises(ValueError):
        child.execute("create", payload, None, b"unit", Path("/ca"), monotonic() + 10)
    assert seen == []


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
def test_fixed_child_interface_reaches_one_owned_connection(payload, monkeypatch, domain):
    if domain != "application":
        payload = nonapplication(payload, domain)
    wire = context_value(payload) if domain == "application" else None
    connection = SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=True))
    calls = []

    @contextmanager
    def connect(**kwargs):
        calls.append(("connect", kwargs))
        yield connection
        calls.append(("close",))

    def transaction(actual, mode, original, ctx, end):
        assert actual is connection and original == payload and mode == "preflight"
        assert _wire_context(ctx, original) == wire
        calls.append(("transaction",))
        return "absent"

    monkeypatch.setattr(child.psycopg, "connect", connect)
    monkeypatch.setattr(child, "transaction", transaction)
    assert (
        child.execute("preflight", payload, wire, b"unit", Path("/ca"), monotonic() + 10)
        == "absent"
    )
    assert [call[0] for call in calls] == ["connect", "transaction", "close"]
    assert calls[0][1]["application_name"] == "aep-" + domain + "-schema"


def test_combined_installation_still_refuses_before_input_access():
    import asyncio

    from ai_support.deployment_control.installation import (
        InstallationUnavailable,
        apply_installation,
    )

    with pytest.raises(InstallationUnavailable):
        asyncio.run(
            apply_installation(
                original_inputs=object(),
                target_path=object(),
                invocation_path=object(),
                private_directory=object(),
                cancel_event=object(),
            )
        )


def test_parent_projection_rejects_boolean_unit_version(payload):
    value = context_value(payload)
    assert value["schema"]["units"][0]["version"] == 1
    value["schema"]["units"][0]["version"] = True
    ctx = _ApplicationInstallationContext(canonical_json(value))
    with pytest.raises(ValueError):
        _wire_context(ctx, payload)


def test_parent_transport_rejects_boolean_version_before_capture(payload, monkeypatch, tmp_path):
    import threading

    from ai_support.deployment_control import installation_schema_io

    value = context_value(payload)
    value["schema"]["units"][0]["version"] = True
    ctx = _ApplicationInstallationContext(canonical_json(value))
    calls = []

    def capture(*args, **kwargs):
        calls.append("capture")
        raise ValueError("inert capture double")

    monkeypatch.setattr(installation_schema_io, "write_capture", capture)
    monkeypatch.setattr(
        installation_schema_io.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("child launch"),
    )
    tmp_path.chmod(0o700)
    parent = installation_schema_io.SchemaChildOwner(tmp_path.resolve())
    try:
        result = parent.run(
            "preflight",
            payload,
            object(),
            ctx,
            b"unit",
            b"unit-ca",
            monotonic() + 10,
            threading.Event(),
        )
        assert result.state == "unresolved" and result.local_quiescent
        assert calls == []
    finally:
        assert parent.close() and not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    "field, supplied",
    [
        ("unit_version", True),
        ("unit_version", 1.0),
        ("target_version", 72.0),
        ("postconditions_version", 22.0),
    ],
)
def test_child_context_rejects_noninteger_versions_before_connection(
    payload, monkeypatch, field, supplied
):
    value = context_value(payload)
    if field == "unit_version":
        value["schema"]["units"][0]["version"] = supplied
    else:
        value["schema"]["origin"][field] = supplied
    calls = []

    def connect(**kwargs):
        calls.append("connection")
        pytest.fail("unvalidated context reached connection")

    monkeypatch.setattr(child.psycopg, "connect", connect)
    with pytest.raises(ValueError):
        child.execute("preflight", payload, value, b"unit", Path("/ca"), monotonic() + 10)
    assert calls == []


def duplicated_origin_number(payload, field, supplied):
    payload["target"]["port"] = 1
    payload["origin"]["target"]["port"] = 1
    payload["schema"] = synthetic_projection(payload["origin"])
    value = context_value(payload)
    if field == "port":
        value["database_origin"]["target"]["port"] = supplied
    else:
        assert value["database_origin"]["installation"]["genesis_head"]["bytes"] == 1
        value["database_origin"]["installation"]["genesis_head"]["bytes"] = supplied
    return value


@pytest.mark.parametrize("field", ["port", "genesis_bytes"])
@pytest.mark.parametrize("supplied", [True, 1.0], ids=["boolean", "integral_float"])
def test_parent_rejects_noninteger_origin_before_capture(
    payload, monkeypatch, tmp_path, field, supplied
):
    import threading

    from ai_support.deployment_control import installation_schema_io

    value = duplicated_origin_number(payload, field, supplied)
    # Keep the malformed numeric type: canonical_json would normalize 1.0.
    ctx = _ApplicationInstallationContext(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    )
    calls = []

    def capture(*args, **kwargs):
        calls.append("capture")
        raise ValueError("inert capture double")

    monkeypatch.setattr(installation_schema_io, "write_capture", capture)
    monkeypatch.setattr(
        installation_schema_io.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("child launch"),
    )
    tmp_path.chmod(0o700)
    parent = installation_schema_io.SchemaChildOwner(tmp_path.resolve())
    try:
        result = parent.run(
            "preflight",
            payload,
            object(),
            ctx,
            b"unit",
            b"unit-ca",
            monotonic() + 10,
            threading.Event(),
        )
        assert result.state == "unresolved" and result.local_quiescent
        assert calls == []
    finally:
        assert parent.close() and not any(tmp_path.iterdir())


@pytest.mark.parametrize("field", ["port", "genesis_bytes"])
@pytest.mark.parametrize("supplied", [True, 1.0], ids=["boolean", "integral_float"])
def test_child_rejects_noninteger_origin_before_connection(payload, monkeypatch, field, supplied):
    value = duplicated_origin_number(payload, field, supplied)
    calls = []

    def connect(**kwargs):
        calls.append("connection")
        pytest.fail("unvalidated context reached connection")

    monkeypatch.setattr(child.psycopg, "connect", connect)
    with pytest.raises(ValueError):
        child.execute("preflight", payload, value, b"unit", Path("/ca"), monotonic() + 10)
    assert calls == []


@pytest.mark.parametrize("port", [1, 5432, 65535])
def test_exact_integer_origin_ports_preserve_parent_child_correspondence(payload, port):
    payload["target"]["port"] = port
    payload["origin"]["target"]["port"] = port
    payload["schema"] = synthetic_projection(payload["origin"])
    value = context_value(payload)
    ctx = context(payload)
    assert _wire_context(ctx, payload) == value
    assert _read_context(value, payload) == ctx
    assert type(ctx.values(payload)["database_origin"]["target"]["port"]) is int


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
def test_current_child_creation_uses_exact_domain_interface(payload, monkeypatch, domain):
    from ai_support.db import domain_installation_schema

    actual = payload if domain == "application" else nonapplication(payload, domain)
    ctx = context(actual) if domain == "application" else None
    events = []

    @contextmanager
    def transaction():
        events.append("begin")
        yield
        events.append("commit")

    connection = SimpleNamespace(transaction=transaction)
    for name in ("_bounds", "_owner", "lock_schema", "require_absent"):
        monkeypatch.setattr(child, name, lambda *args, name=name: events.append(name))
    monkeypatch.setattr(child, "create_schema", lambda *args: events.append(("application", args)))
    monkeypatch.setattr(
        domain_installation_schema, "create_schema", lambda *args: events.append(("domain", args))
    )
    assert child.transaction(connection, "create", actual, ctx, monotonic() + 10) == "present"
    expected = (
        (connection, actual, ctx)
        if domain == "application"
        else (connection, actual["binding"], actual["schema"])
    )
    assert events == [
        "begin",
        "_bounds",
        "_owner",
        "lock_schema",
        "require_absent",
        ("application" if domain == "application" else "domain", expected),
        "commit",
    ]
