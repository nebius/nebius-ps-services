"""Protected startup fixture controls; no live login or installation authority."""

import asyncio
import json
import os
import secrets
from types import SimpleNamespace

import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from tests.unit.test_application_service_binding import profile

from ai_support.cases import command_control as service
from ai_support.cases.message_application_app import MessageCaseASGIApplication
from ai_support.contracts import canonical_json


def protected(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(canonical_json(value))
    return path


@pytest.fixture
def material(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    for name in tuple(os.environ):
        if name.startswith("PG"):
            monkeypatch.delenv(name)
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    paths = {
        "bindings_file": protected(tmp_path / "domains.json", value["spec"]["domain_databases"]),
        "service_binding_file": protected(tmp_path / "service.json", binding),
        "connection_file": protected(
            tmp_path / "connection.json",
            {
                "secret_ref": binding["case_command_control_secret_ref"],
                "conninfo": make_conninfo(
                    host="127.0.0.1",
                    port=5432,
                    dbname="application_db",
                    user=binding["case_command_control_role"],
                    password=secrets.token_urlsafe(32),
                ),
            },
        ),
        "deployment_id": binding["deployment_id"],
        "environment_id": binding["environment_id"],
    }
    try:
        yield paths, binding
    finally:
        for path in tmp_path.iterdir():
            path.unlink()
        assert not tuple(tmp_path.iterdir())


@pytest.fixture
def factory(monkeypatch):
    calls = []

    def make_pool(conninfo, **kwargs):
        # Do not retain or expose the DSN or password through assertion output.
        parameters = conninfo_to_dict(conninfo)
        calls.append((parameters["user"], kwargs))
        return SimpleNamespace()

    monkeypatch.setattr(service, "AsyncConnectionPool", make_pool)
    return calls


def test_declared_single_pool_is_shared_by_message_handlers(material, factory):
    paths, binding = material
    owner = service.CaseCommandControl(**paths)
    first, second = MessageCaseASGIApplication(owner), MessageCaseASGIApplication(owner)
    assert first._owner is second._owner is owner
    assert len(factory) == 1
    role, options = factory[0]
    assert role == binding["case_command_control_role"]
    assert options["open"] is False and options["min_size"] == 0
    assert options["max_size"] == binding["case_command_control_pool_limit"]
    assert options["max_waiting"] == 16 and options["timeout"] == 2
    assert options["reconnect_timeout"] == 2 and options["num_workers"] == 1
    assert options["kwargs"]["application_name"] == "aep.case-command-control"
    assert options["kwargs"]["autocommit"] is True
    assert options["kwargs"]["prepare_threshold"] is None


@pytest.mark.parametrize(
    "change", ["wrong_role", "wrong_ref", "extra_field", "ambient", "mode", "symlink", "context"]
)
def test_invalid_protected_material_refuses_before_pool(material, factory, monkeypatch, change):
    paths, _ = material
    path = paths["connection_file"]
    if change in {"wrong_role", "wrong_ref", "extra_field"}:
        value = json.loads(path.read_bytes())
        if change == "wrong_role":
            value["conninfo"] = make_conninfo(value["conninfo"], user="different_case_service")
        elif change == "wrong_ref":
            value["secret_ref"] = "different-protected-reference"
        else:
            value["extra"] = True
        path.write_bytes(canonical_json(value))
    elif change == "ambient":
        monkeypatch.setenv("PGAPPNAME", "fixture-ambient")
    elif change == "mode":
        path.chmod(0o644)
    elif change == "symlink":
        target = path.with_name("original.json")
        path.rename(target)
        path.symlink_to(target)
    else:
        paths["environment_id"] = "different-environment"
    with pytest.raises(ValueError):
        service.CaseCommandControl(**paths)
    assert not factory


@pytest.mark.parametrize("field", ["bindings_file", "service_binding_file", "connection_file"])
def test_changed_startup_bytes_refuse_before_pool_open(material, factory, field):
    paths, _ = material
    owner = service.CaseCommandControl(**paths)
    opened = []

    async def open_pool():
        opened.append(True)

    owner._pool.open = open_pool
    paths[field].write_bytes(paths[field].read_bytes() + b" ")
    with pytest.raises(ValueError, match="material changed"):
        asyncio.run(owner.open())
    assert not opened and not owner._opened and not owner._active
    assert len(factory) == 1


def test_handler_rejects_injected_connection_or_owner_double():
    with pytest.raises(TypeError, match="Protected Case command-control owner required"):
        MessageCaseASGIApplication(SimpleNamespace())
