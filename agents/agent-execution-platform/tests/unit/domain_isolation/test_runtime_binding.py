"""Runtime custody and identity rejection before any network work."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.db.binding import validate_binding
from ai_support.db.migrate import migrate
from ai_support.db.pool import DomainPool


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
