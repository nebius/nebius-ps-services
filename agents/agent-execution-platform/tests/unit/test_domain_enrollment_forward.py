"""Ordinary registration is frozen data; forward dispatch uses actual prefixes."""

import hashlib
import json
from importlib.resources import files
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.domain_migrations import migrate_domain
from ai_support.db.migration_inventory import application_inventory, domain_inventory
from ai_support.domain_budgets.enrollment_guard import _source_names


def test_m67_preserves_every_historical_inventory_unit():
    raw = files("ai_support").joinpath("data/application-migrations.json").read_bytes()
    document = json.loads(raw)
    historical = json.dumps(document["units"][:66], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(historical).hexdigest()
        == "d5867c1c673d9ace429c48eb5e947c835a76560b9e547f79809c2cdc94a0879b"
    )
    assert document["target_version"] == 72


def test_registered_closure_excludes_mutable_dispatch_and_current_custody():
    unit = next(unit for unit in application_inventory() if unit.version == 67)
    assert unit.version == 67
    assert "ai_support/domain_budgets/enrollment_predecessor_schema.py" in unit.source_paths
    assert not set(unit.source_paths) & {
        "ai_support/db/application_migrations.py",
        "ai_support/db/domain_migrations.py",
        "ai_support/db/installation_schema.py",
        "ai_support/db/domain_installation_schema.py",
        "ai_support/db/migration_inventory.py",
        "ai_support/deployment_control/installation_domain_profiles.py",
        "ai_support/deployment_control/budget_allocation_inventory.py",
    }
    for domain in ("knowledge_db", "memory_db"):
        assert domain_inventory(domain)[-1].source_paths == unit.source_paths


def test_nonapplication_guard_covers_domain_records_and_six_budget_sources():
    for domain in ("knowledge_db", "memory_db"):
        assert set(_source_names(domain)) == {
            "aep.domain_records",
            "aep.budget_allocations",
            "aep.budget_projects",
            "aep.budget_envelopes",
            "aep.budget_requests",
            "aep.budget_intents",
            "aep.budget_operations",
        }
    assert len(_source_names("application_db")) == 23


class Connection:
    info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

    def __init__(self, versions, domain):
        self.versions = list(versions)
        self.domain = domain
        self.answer = None

    def execute(self, query):
        text = query.as_string() if hasattr(query, "as_string") else query
        if text == "SELECT current_user,session_user,current_database()":
            self.answer = ("owner", "migration", self.domain)
        elif "pg_namespace" in text:
            self.answer = ("owner",)
        elif text.startswith("SELECT version"):
            self.answer = [(n,) for n in self.versions]
        elif text != "SET LOCAL search_path=pg_catalog":
            pytest.fail("unexpected SQL")
        return self

    def fetchone(self):
        return self.answer

    def fetchall(self):
        return self.answer


def run(connection):
    migrate_domain(
        connection,
        sql.Identifier("aep", "ledger"),
        {
            "database_name": connection.domain,
            "owner_role": "owner",
            "migration_role": "migration",
            "runtime_role": "runtime",
            "migration_ledger": "aep.ledger",
        },
    )


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize("versions", [[1, 2], [1, 2, 3]])
def test_domain_dispatch_applies_only_missing_suffix_and_checks_replay(
    monkeypatch, domain, versions
):
    connection, calls = Connection(versions, domain), []

    def unit(*_):
        calls.append("M3")
        connection.versions.append(3)

    monkeypatch.setattr(
        "ai_support.db.domain_migrations.import_module",
        lambda _: SimpleNamespace(
            **{
                "migrate_" + domain.removesuffix("_db") + "_enrollment": unit,
            }
        ),
    )
    monkeypatch.setattr(
        "ai_support.domain_budgets.enrollment_predecessor_schema.verify_migration_catalog",
        lambda *_: calls.append("catalog"),
    )
    run(connection)
    assert calls == (["M3", "catalog"] if len(versions) == 2 else ["catalog"])


@pytest.mark.parametrize("versions", [[2], [1, 3], [1, 1], [1, 2, 3, 4]])
def test_domain_dispatch_refuses_unknown_or_noncontiguous_prefix(monkeypatch, versions):
    monkeypatch.setattr(
        "ai_support.db.domain_migrations.import_module",
        lambda *_: pytest.fail("bad prefix executed"),
    )
    with pytest.raises(ValueError, match="prefix or binding"):
        run(Connection(versions, "knowledge_db"))


@pytest.mark.parametrize("versions", [[1, 2], [1, 2, 3, 4], [1, 3]])
def test_domain_dispatch_rereads_exact_next_prefix(monkeypatch, versions):
    connection = Connection([1, 2], "knowledge_db")

    def unit(*_):
        connection.versions = versions

    monkeypatch.setattr(
        "ai_support.db.domain_migrations.import_module",
        lambda _: SimpleNamespace(migrate_knowledge_enrollment=unit),
    )
    monkeypatch.setattr(
        "ai_support.domain_budgets.enrollment_predecessor_schema.verify_migration_catalog",
        lambda *_: pytest.fail("bad publication reached catalog"),
    )
    with pytest.raises(ValueError, match="prefix or binding"):
        run(connection)


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
def test_forward_requires_existing_transaction_before_any_sql(domain):
    from ai_support.domain_budgets import enrollment_forward

    class Idle:
        info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

        def execute(self, *_):
            pytest.fail("idle migration reached SQL")

    with pytest.raises(ValueError, match="domain_enrollment_forward"):
        getattr(enrollment_forward, "migrate_" + domain + "_enrollment")(
            Idle(), sql.Identifier("aep", "ledger"), "runtime"
        )


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("target_version", 2),
        ("postconditions_version", 1),
        ("target_version", True),
        ("postconditions_version", True),
    ],
)
def test_nonapp_obsolete_or_ambiguous_original_fails_before_sql(domain, field, value):
    from tests.fixtures.installation_schema import synthetic_projection

    from ai_support.db.domain_installation_schema import verify_schema

    projection = synthetic_projection({"domain": domain})
    projection["origin"][field] = value

    class NoSQL:
        def execute(self, *_):
            pytest.fail("obsolete original reached SQL")

    with pytest.raises(ValueError, match="domain_installation_schema_unresolved"):
        verify_schema(NoSQL(), {"database_name": domain}, projection)
