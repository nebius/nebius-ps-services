"""Inert source/dispatch oracles; no native SQL, package or original authority proof."""

import inspect
from types import SimpleNamespace

import pytest
from psycopg import sql
from tests.fixtures.installation_schema import synthetic_application_context
from tests.unit.test_installation_database_io import payload as payload
from tests.unit.test_migration_inventory import DispatchConnection, dispatch

from ai_support.db import application_installation_migrations as product
from ai_support.db import application_migrations
from ai_support.db.migration_inventory import MigrationUnit, application_inventory


def test_context_free_dispatch_never_acquires_archive_from_extended_inventory(monkeypatch):
    original = application_inventory()
    extended = (
        original
        if len(original) == 72
        else (
            *original,
            MigrationUnit(
                72,
                "ai_support.cloud_workspaces.archive_lifecycle_migration:migrate_archive",
                ("ai_support/cloud_workspaces/archive_lifecycle_migration.py",),
            ),
        )
    )
    monkeypatch.setattr(application_migrations, "application_inventory", lambda: extended)
    calls = []
    connection = DispatchConnection(range(1, 72))

    def archive(*args):
        calls.append("archive")
        connection.versions.append(72)

    monkeypatch.setattr(
        application_migrations, "import_module", lambda *_: SimpleNamespace(migrate_archive=archive)
    )
    monkeypatch.setattr(
        "ai_support.db.installation_schema.verify_application_catalog", lambda *_: None
    )
    monkeypatch.setattr(
        "ai_support.db.current_source_registration_schema.verify_migration_catalog", lambda *_: None
    )
    dispatch(connection)
    assert calls == []
    assert connection.versions == list(range(1, 72))


def test_current_creation_has_one_context_bound_interface():
    from ai_support.db.installation_schema import create_schema

    assert tuple(inspect.signature(create_schema).parameters) == (
        "connection",
        "payload",
        "application_context",
    )


LEDGER = sql.Identifier("aep", "application_migrations")


def connection_for(payload, versions=()):
    connection = DispatchConnection(versions)
    binding = payload["binding"]
    connection.identity = (binding["owner_role"], binding["migration_role"], "application_db")
    connection.schema_owner = (binding["owner_role"],)
    return connection


def test_empty_fresh_chain_runs_fixed_71_then_archive_once(payload, monkeypatch):
    connection, calls = connection_for(payload), []

    def prefix(conn, ledger, binding):
        assert conn is connection and ledger == LEDGER and binding == payload["binding"]
        calls.append("verified71")
        conn.versions = list(range(1, 72))

    def archive(conn, ledger, runtime):
        assert calls == ["verified71"] and conn is connection
        assert ledger == LEDGER and runtime == payload["binding"]["runtime_role"]
        calls.append("archive72")
        conn.versions.append(72)

    monkeypatch.setattr(product, "migrate_application", prefix)
    monkeypatch.setattr(product, "migrate_archive", archive)
    product.migrate_fresh_application(
        connection, LEDGER, payload, synthetic_application_context(payload)
    )
    assert calls == ["verified71", "archive72"]
    assert connection.versions == list(range(1, 73))


@pytest.mark.parametrize("versions", [[1], list(range(1, 72)), [2], [1, 1], list(range(1, 74))])
def test_partial_or_unknown_ledger_refuses_before_any_contributor(payload, monkeypatch, versions):
    monkeypatch.setattr(product, "migrate_application", lambda *_: pytest.fail("prefix entered"))
    monkeypatch.setattr(product, "migrate_archive", lambda *_: pytest.fail("Archive entered"))
    with pytest.raises(ValueError):
        product.migrate_fresh_application(
            connection_for(payload, versions),
            LEDGER,
            payload,
            synthetic_application_context(payload),
        )


def test_exact_72_replay_uses_complete_installed_verifier_without_contributors(
    payload, monkeypatch
):
    from ai_support.db import installation_schema

    connection = connection_for(payload, range(1, 73))
    seen = []
    monkeypatch.setattr(product, "migrate_application", lambda *_: pytest.fail("prefix replayed"))
    monkeypatch.setattr(product, "migrate_archive", lambda *_: pytest.fail("Archive replayed"))
    monkeypatch.setattr(installation_schema, "verify_schema", lambda *args: seen.append(args))
    product.migrate_fresh_application(
        connection, LEDGER, payload, synthetic_application_context(payload)
    )
    assert seen == [(connection, payload["binding"], payload["schema"])]
    assert connection.versions == list(range(1, 73))


@pytest.mark.parametrize(
    "fault", ["type", "scope", "profile", "schema", "units", "checksum", "bytes", "source"]
)
def test_context_and_source_mismatch_refuse_before_any_sql(payload, monkeypatch, fault):
    import copy

    from tests.fixtures.installation_schema import context_value

    from ai_support.contracts import canonical_json
    from ai_support.db.application_installation_context import _ApplicationInstallationContext

    ctx = synthetic_application_context(payload)
    changed = copy.deepcopy(payload)
    if fault == "type":
        ctx = ctx.values(payload)
    elif fault == "scope":
        changed["origin"]["identity"]["deployment_id"] = "foreign"
    elif fault == "profile":
        changed["origin"]["profile_sha256"] = "0" * 64
    elif fault in ("schema", "units", "checksum"):
        if fault == "schema":
            changed["schema"]["origin"]["target_version"] = 71
        elif fault == "units":
            changed["schema"]["units"].pop()
        else:
            changed["schema"]["units"][-1]["checksum"] = "0" * 64
        ctx = _ApplicationInstallationContext(canonical_json(context_value(changed)))
    elif fault == "bytes":
        ctx = _ApplicationInstallationContext(ctx.raw + b" ")
    else:
        real = product.files

        class Changed:
            def joinpath(self, path):
                selected = real("ai_support").joinpath(path)
                return SimpleNamespace(
                    read_bytes=lambda: selected.read_bytes() + b"\n# substituted\n"
                )

        monkeypatch.setattr(product, "files", lambda _: Changed())
    connection = SimpleNamespace(execute=lambda *_: pytest.fail("invalid inputs reached SQL"))
    with pytest.raises(ValueError):
        product.migrate_fresh_application(connection, LEDGER, changed, ctx)


@pytest.mark.parametrize(
    "fault", ["transaction", "owner", "session", "database", "schema", "ledger"]
)
def test_adapter_checks_actual_connection_identity(payload, monkeypatch, fault):
    from psycopg.pq import TransactionStatus

    connection = connection_for(payload)
    ledger = LEDGER
    if fault == "transaction":
        connection.info.transaction_status = TransactionStatus.IDLE
    elif fault == "schema":
        connection.schema_owner = ("foreign",)
    elif fault == "ledger":
        ledger = sql.Identifier("aep", "foreign")
    else:
        identity = list(connection.identity)
        identity[{"owner": 0, "session": 1, "database": 2}[fault]] = "foreign"
        connection.identity = tuple(identity)
    monkeypatch.setattr(
        product, "migrate_application", lambda *_: pytest.fail("wrong identity reached DDL")
    )
    with pytest.raises(ValueError):
        product.migrate_fresh_application(
            connection, ledger, payload, synthetic_application_context(payload)
        )


@pytest.mark.parametrize("stage", ["prefix", "archive"])
def test_exact_next_prefix_is_checked_after_each_fixed_contributor(payload, monkeypatch, stage):
    connection = connection_for(payload)
    monkeypatch.setattr(
        product,
        "migrate_application",
        lambda *args: setattr(
            connection, "versions", list(range(1, 71 if stage == "prefix" else 72))
        ),
    )
    if stage == "prefix":
        monkeypatch.setattr(
            product, "migrate_archive", lambda *_: pytest.fail("bad predecessor reached Archive")
        )
    else:
        monkeypatch.setattr(product, "migrate_archive", lambda *_: None)
    with pytest.raises(ValueError):
        product.migrate_fresh_application(
            connection, LEDGER, payload, synthetic_application_context(payload)
        )


def test_invalid_context_precedes_all_creation_sql(payload):
    from ai_support.db.installation_schema import create_schema

    connection = SimpleNamespace(execute=lambda *_: pytest.fail("invalid context reached DDL"))
    with pytest.raises(ValueError):
        create_schema(connection, payload, None)


def test_installed_relation_declaration_is_exact_and_independent_of_case_owner():
    import ast
    import hashlib
    from pathlib import Path

    from ai_support.contracts import canonical_json
    from ai_support.db import installation_schema

    names = installation_schema.APPLICATION_RELATIONS
    assert len(names) == 184 and names == tuple(sorted(set(names)))
    assert (
        hashlib.sha256(canonical_json(list(names))).hexdigest()
        == "a61a0c6189aba2e4391cd8c42af9ec8eceeeb41f6c603da7d95deeab448fa6dc"
    )
    tree = ast.parse(Path(installation_schema.__file__).read_text())
    assert not any(
        isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ai_support.cases")
        for node in ast.walk(tree)
    )


def test_fresh_owner_appends_source_checksums_and_provenance_before_final_verifier(
    payload, monkeypatch
):
    from contextlib import contextmanager

    from psycopg.pq import TransactionStatus

    from ai_support.db import installation_schema as schema

    events = []

    class Connection:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def execute(self, query, args=None):
            text = query.as_string() if isinstance(query, sql.Composable) else query
            events.append((text, args))
            return SimpleNamespace(
                fetchone=lambda: (
                    (
                        payload["binding"]["owner_role"],
                        payload["binding"]["migration_role"],
                        "application_db",
                    )
                    if text.startswith("SELECT current_user")
                    else None
                )
            )

        @contextmanager
        def cursor(self):
            yield SimpleNamespace(executemany=lambda query, rows: events.append((query, rows)))

    connection = Connection()
    ctx = synthetic_application_context(payload)

    def migration(conn, ledger, actual, context):
        assert conn is connection and ledger == LEDGER and actual is payload and context is ctx
        events.append(("verified-archive72", None))

    monkeypatch.setattr(schema, "migrate_fresh_application", migration)
    monkeypatch.setattr(schema, "create_seal", lambda *_: events.append(("seal", None)))
    monkeypatch.setattr(
        schema, "verify_schema", lambda *args: events.append(("complete-installed", args))
    )
    schema.create_schema(connection, payload, ctx)
    assert events[-1] == ("complete-installed", (connection, payload["binding"], payload["schema"]))
    checksums = next(
        rows
        for query, rows in events
        if query == "INSERT INTO aep.application_migration_checksums VALUES (%s,%s)"
    )
    assert checksums == [(u["version"], u["checksum"]) for u in payload["schema"]["units"]]
    assert len(checksums) == 72
    assert any("CHECK(version BETWEEN 1 AND 72)" in query for query, _ in events)
    assert [query for query, _ in events].index("verified-archive72") < next(
        i
        for i, (q, _) in enumerate(events)
        if q.startswith("CREATE TABLE aep.application_migration_checksums")
    )


@pytest.mark.parametrize("fault", ["later_envelope", "missing", "metadata"])
def test_current_inventory_must_be_exact_72_not_only_an_archive_prefix(payload, monkeypatch, fault):
    from ai_support.contracts import canonical_json, strict_json
    from ai_support.db import migration_inventory

    real = migration_inventory.files("ai_support")
    value = strict_json(real.joinpath(migration_inventory.RESOURCE).read_bytes())
    if fault == "later_envelope":
        value["target_version"] = 73
        value["units"].append(
            {
                "version": 73,
                "entrypoint": "ai_support.other:migrate",
                "source_paths": ["ai_support/other.py"],
            }
        )
    elif fault == "missing":
        value["units"].pop()
    else:
        value["units"][-1]["entrypoint"] = (
            "ai_support.cloud_workspaces.archive_lifecycle_migration:other"
        )
    monkeypatch.setattr(
        migration_inventory,
        "files",
        lambda _: SimpleNamespace(
            joinpath=lambda _: SimpleNamespace(read_bytes=lambda: canonical_json(value))
        ),
    )
    no_sql = SimpleNamespace(execute=lambda *_: pytest.fail("inventory mismatch reached SQL"))
    with pytest.raises(ValueError):
        product.migrate_fresh_application(
            no_sql, LEDGER, payload, synthetic_application_context(payload)
        )
