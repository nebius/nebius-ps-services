"""Runtime custody and identity rejection before any network work."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.db.binding import validate_binding
from ai_support.db.migrate import migrate
from ai_support.db.pool import DomainPool
from ai_support.db.transaction import tenant_transaction


class StringLike(str):
    """Authority inputs must not run caller-defined truth or equality checks."""

    def __bool__(self):
        pytest.fail("Authority coerced a string subclass")


@pytest.mark.parametrize("key", ["tenant_id", "principal_id", "application_project_id"])
@pytest.mark.parametrize("invalid", ["", False, 0, [], {}, b"x", "x\x00", StringLike("x")])
def test_invalid_authority_rejected_before_transaction(key, invalid):
    class NoDatabase:
        def transaction(self):
            pytest.fail("Invalid authority reached the database")

    arguments = {
        "tenant_id": "tenant",
        "principal_id": "actor",
        "application_project_id": "project",
    }
    arguments[key] = invalid
    with pytest.raises(ValueError), tenant_transaction(NoDatabase(), **arguments):
        pytest.fail("Invalid identity entered the transaction")


def bindings():
    fixtures = json.loads(
        (Path(__file__).parents[3] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    return copy.deepcopy(
        next(
            row["value"]["spec"]["domain_databases"]
            for row in fixtures
            if row["name"] == "DeploymentProfile-valid"
        )
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("pool_limit", 0),
        ("pool_limit", True),
        ("runtime_role", "bad;role"),
        ("migration_ledger", "public.ledger"),
        ("runtime_database_access", ["knowledge_db"]),
    ],
)
def test_invalid_runtime_binding_rejected(field, value):
    binding = bindings()["application"]
    binding[field] = value
    with pytest.raises(ValueError):
        validate_binding(binding)


@pytest.mark.parametrize(
    "user,database",
    [
        ("application_migration", "application_db"),
        ("application_runtime", "knowledge_db"),
        ("application_owner", "application_db"),
    ],
)
def test_pool_rejects_foreign_identity_without_connection(user, database):
    with pytest.raises(ValueError):
        DomainPool(bindings()["application"], f"user={user} dbname={database}")


def test_migration_preflight_rejects_runtime_credentials_before_connect(monkeypatch):
    import ai_support.db.migrate as module

    def forbidden(*args, **kwargs):
        pytest.fail("Credential validation must precede connection")

    monkeypatch.setattr(module.psycopg, "connect", forbidden)
    values = bindings()
    urls = {
        row["database_name"]: f"user={row['runtime_role']} dbname={row['database_name']}"
        for row in values.values()
    }
    with pytest.raises(ValueError):
        migrate(urls, values)
