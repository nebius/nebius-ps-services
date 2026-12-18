"""Closed operator input and transport provenance, without database substitutes."""

import json

import pytest
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material

from ai_support.deployment_control.inputs import command, protected_read
from ai_support.deployment_control.transport import peer_from_scope


def register():
    return {
        "command_id": "command-1",
        "registration_id": "registration-1",
        "expected_revision": 0,
        "deployment_id": "deployment-1",
        "environment_id": "staging",
        "service_role": "lifecycle-jobs",
        "instance_id": "job-1",
        "expires_at": "2030-01-01T01:00:00Z",
    }


def test_exact_register_shape():
    assert command("register", json.dumps(register()).encode()) == register()


@pytest.mark.parametrize(
    "field,value",
    [
        ("extra", 1),
        ("expected_revision", True),
        ("expected_revision", 1.0),
        ("expected_revision", 1),
        ("deployment_id", "x\n"),
        ("instance_id", "\ud800"),
        ("service_role", "api"),
        ("expires_at", "2030-01-01"),
        ("expires_at", "2030-02-30T01:00:00Z"),
    ],
)
def test_invalid_register(field, value):
    value_map = {**register(), field: value}
    with pytest.raises(ValueError):
        command("register", json.dumps(value_map).encode())


def test_duplicate_and_oversized_command():
    for raw in (b'{"command_id":"a","command_id":"b"}', b" " * 4097):
        with pytest.raises(ValueError):
            command("register", raw)


def test_fabricated_scope_is_denied():
    for scope in (
        {},
        {"client_cert": "anything"},
        {"lifecycle_peer": object()},
        {"headers": [(b"x-client-certificate", b"forged")]},
    ):
        with pytest.raises(ValueError):
            peer_from_scope(scope)


def test_protected_file_rejects_public_or_symlink(tmp_path):
    path = tmp_path / "input"
    path.write_bytes(b"private")
    path.chmod(0o600)
    assert protected_read(path, 20) == b"private"
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        protected_read(link, 20)
    path.chmod(0o644)
    with pytest.raises(ValueError):
        protected_read(path, 20)


def test_cli_malformed_dsn_never_escapes_or_echoes_material(tmp_path, monkeypatch, capsys):
    from ai_support.deployment_control import registry
    from ai_support.deployment_control.__main__ import main

    binding = {"database_name": "application_db", "migration_role": "aep_migration"}
    monkeypatch.setattr(registry, "_binding", lambda value: value)
    paths = []
    # Nonsecret malformed connection text proves the same libpq diagnostic path.
    for name, raw in (
        ("binding", json.dumps(binding).encode()),
        ("database", b"dbname='diagnostic-sentinel-unclosed"),
        ("command", b"{}"),
    ):
        path = tmp_path / name
        path.write_bytes(raw)
        path.chmod(0o600)
        paths.append(str(path))
    assert (
        main(
            [
                "revoke",
                "--binding-file",
                paths[0],
                "--database-file",
                paths[1],
                "--command-file",
                paths[2],
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "Lifecycle command rejected.\n"


@pytest.mark.parametrize("value", [True, 1.0, 0, -1, 9007199254740992])
def test_revoke_requires_positive_exact_safe_revision(value):
    request = {
        key: register()[key]
        for key in ("command_id", "registration_id", "deployment_id", "environment_id")
    }
    request["expected_revision"] = value
    with pytest.raises(ValueError):
        command("revoke", json.dumps(request).encode())


@pytest.mark.parametrize("kind", ["ca", "wrong_purpose"])
def test_operator_rejects_wrong_purpose_and_ca_leaf(tmp_path, kind):
    from tests.fixtures.lifecycle_identity import Issuer

    from ai_support.deployment_control.inputs import leaf

    certificate = Issuer(tmp_path).issue(**{kind: True})
    with pytest.raises(ValueError):
        leaf(certificate[2], pem=True)


def test_leaf_metadata_matches_exact_der_and_has_safe_representation(tmp_path):
    import hashlib

    from tests.fixtures.lifecycle_identity import Issuer

    from ai_support.deployment_control.inputs import leaf

    certificate = Issuer(tmp_path).issue()
    metadata = leaf(certificate[2], pem=True)
    assert metadata == leaf(certificate[3])
    assert metadata.fingerprint == hashlib.sha256(certificate[3]).hexdigest()
    assert repr(metadata) == "<LifecycleLeaf metadata>"
    with pytest.raises(ValueError):
        leaf(certificate[3] + b"trailing")
    with pytest.raises(ValueError):
        leaf(certificate[2] + certificate[2], pem=True)


@pytest.mark.parametrize("change", ["plaintext", "proxy", "websocket", "trace", "protocol"])
def test_private_listener_rejects_unqualified_configuration(tmp_path, change):
    import asyncio

    import uvicorn
    from tests.fixtures.lifecycle_identity import Issuer
    from uvicorn.server import ServerState

    from ai_support.deployment_control.transport import LifecycleH11Protocol, private_config

    async def app(scope, receive, send):
        pass

    issuer = Issuer(tmp_path)
    certificate = issuer.issue(server=True)
    config = private_config(
        app,
        host="127.0.0.1",
        port=0,
        certificate_file=certificate[0],
        key_file=certificate[1],
        ca_file=issuer.path,
    )
    if change == "plaintext":
        config.ssl = None
    elif change == "proxy":
        config.proxy_headers = True
    elif change == "websocket":
        config.ws = "auto"
    elif change == "trace":
        config.log_level = "trace"
    else:
        config.http = "auto"
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(ValueError):
            LifecycleH11Protocol(config, ServerState(), {}, loop)
    finally:
        loop.close()
    assert uvicorn.__version__ == "0.54.0"


def test_public_api_does_not_import_or_mount_lifecycle_identity():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / "src/ai_support/api.py").read_text())
    imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not any("deployment_control" in name for name in imports if name)
    route_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"get", "post", "put", "patch", "delete", "mount", "add_route"}
    ]
    paths = [
        node.args[0].value
        for node in route_calls
        if node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ]
    project_lifecycle = "/v1/tenants/{tenant_id}/projects/{application_project_id}/lifecycle"
    # Tenant-project suspension does not expose protected deployment identity.
    assert not any(
        "activate" in path or ("lifecycle" in path and path != project_lifecycle) for path in paths
    )
