"""Closed role/route predicates, not native TLS, SQL or qualification proof."""

import asyncio
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import application
from ai_support.deployment_control.inputs import (
    MODEL_GATEWAY_ROLE,
    MODEL_PROBE_RELAY_ROLE,
    SERVICE_ROLE,
    command,
)
from ai_support.deployment_control.registry import RegisteredLifecycle
from ai_support.model_gateway.contracts import GatewayError
from ai_support.model_gateway.registry import _registration


def registration(role):
    return {
        "command_id": "register",
        "registration_id": "registration",
        "expected_revision": 0,
        "deployment_id": "deployment",
        "environment_id": "test",
        "service_role": role,
        "instance_id": "instance",
        "expires_at": "2030-01-01T01:00:00Z",
    }


@pytest.mark.parametrize("role", [SERVICE_ROLE, MODEL_GATEWAY_ROLE, MODEL_PROBE_RELAY_ROLE])
def test_registrar_accepts_exact_three_selected_roles(role):
    value = registration(role)
    assert command("register", canonical_json(value)) == value


@pytest.mark.parametrize(
    "role",
    [
        "probe-relay",
        "model-probe",
        "api",
        "model-probe-relay ",
        "model-probe-relay,model-gateway",
        True,
        {},
        [],
    ],
)
def test_registrar_rejects_role_aliases_coercion_and_combinations(role):
    with pytest.raises(ValueError):
        command("register", canonical_json(registration(role)))


def test_relay_cannot_construct_a_lifecycle_transaction_owner():
    binding = {
        "database_name": "application_db",
        "cluster_binding_id": "cluster",
        "owner_role": "application_owner",
        "runtime_role": "application_runtime",
        "migration_role": "application_migration",
        "pool_limit": 2,
        "migration_ledger": "aep.application_migrations",
        "object_namespace": "artifacts",
        "runtime_secret_ref": "runtime",
        "migration_secret_ref": "migration",
        "runtime_database_access": ["application_db"],
        "migration_database_access": ["application_db"],
    }
    with pytest.raises(ValueError, match="Invalid lifecycle service role"):
        RegisteredLifecycle(
            SimpleNamespace(binding=binding), "deployment", "test", MODEL_PROBE_RELAY_ROLE
        )


def test_gateway_registration_reader_keeps_its_closed_role_predicate():
    """SQL-selector predicate only: this in-memory row is not a registration."""
    calls = []

    def execute(statement, arguments):
        calls.append((statement, arguments))
        assert "service_role=%s" in statement
        # The fixture contains only an otherwise in-scope relay. The gateway
        # reader must select its own role and therefore receive no such row.
        assert arguments == ("registration", "deployment", "test", MODEL_GATEWAY_ROLE)
        return SimpleNamespace(fetchone=lambda: None)

    with pytest.raises(GatewayError):
        _registration(SimpleNamespace(execute=execute), "deployment", "test", "registration")
    assert len(calls) == 1


def run_app(app, scope):
    output = []

    async def receive():
        raise AssertionError("Refused control request consumed a body")

    async def send(event):
        output.append(event)

    asyncio.run(app(scope, receive, send))
    return output


def http_scope(path):
    return {
        "type": "http",
        "scheme": "https",
        "method": "POST",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
    }


def test_composite_rejects_arbitrary_gateway_callback_before_dependency_loading():
    with pytest.raises(GatewayError):
        application.DeploymentControlApplication(gateway=lambda *_: None, qualification=object())


@pytest.mark.parametrize(
    "path", ["/internal/v1/model-gateway/boot", "/internal/v1/model-qualification/execute"]
)
def test_composite_forged_identity_never_reaches_body_or_owner(path):
    app = object.__new__(application.DeploymentControlApplication)
    scope = http_scope(path)
    scope["headers"] = [
        (b"x-client-certificate", b"forged"),
        (b"x-service-role", b"model-probe-relay"),
    ]
    output = run_app(app, scope)
    assert output[0]["status"] == 403 and output[1]["body"] == b""


@pytest.mark.parametrize(
    "changes",
    [
        {"method": "GET"},
        {"query_string": b"actor=caller"},
        {"scheme": "http"},
        {"raw_path": b"/internal/v1/model-qualification/%65xecute"},
        {"path": "/internal/v1/model-qualification/execute/"},
        {"path": "/internal/v1/dispatch"},
    ],
)
def test_composite_refuses_noncanonical_or_unselected_operations(changes, monkeypatch):
    # Only route selection is modeled; real peer provenance has its own tests.
    monkeypatch.setattr(application, "peer_from_scope", lambda _: object())
    app = object.__new__(application.DeploymentControlApplication)
    scope = {**http_scope("/internal/v1/model-qualification/execute"), **changes}
    if "path" in changes and "raw_path" not in changes:
        scope["raw_path"] = changes["path"].encode("ascii")
    output = run_app(app, scope)
    assert output[0]["status"] == 403 and output[1]["body"] == b""


@pytest.mark.parametrize(
    "path,selected",
    [
        ("/internal/v1/model-qualification/execute", "qualification"),
        ("/internal/v1/model-gateway/boot", "gateway"),
        ("/internal/v1/model-gateway/loads/load/status", "gateway"),
    ],
)
def test_composite_selects_only_the_fixed_operation_owner(path, selected, monkeypatch):
    """In-memory dispatch predicate; does not claim concrete owner construction."""
    monkeypatch.setattr(application, "peer_from_scope", lambda _: object())
    calls = []

    async def gateway(*_args):
        calls.append("gateway")

    async def qualification(*_args):
        calls.append("qualification")

    app = object.__new__(application.DeploymentControlApplication)
    app._gateway, app._qualification = gateway, qualification
    run_app(app, http_scope(path))
    assert calls == [selected]
