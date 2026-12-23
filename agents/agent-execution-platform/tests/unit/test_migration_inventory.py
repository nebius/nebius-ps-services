"""Closed migration inventory and its actual ordered execution owner."""

import importlib
import json
from dataclasses import FrozenInstanceError
from importlib.resources import files
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.application_migrations import migrate_application
from ai_support.db.migration_inventory import RESOURCE, application_inventory, parse_inventory


def document():
    return json.loads(files("ai_support").joinpath(RESOURCE).read_bytes())


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_domain_inventory_preserves_m1_m2_and_registers_m3(domain):
    from ai_support.db.migration_inventory import domain_inventory
    from ai_support.deployment_control.installation_domain_profiles import domain_profile

    profile = domain_profile(domain)
    value = json.loads(files("ai_support").joinpath(profile.inventory_resource).read_bytes())
    units = domain_inventory(domain)
    assert [unit.version for unit in units] == [1, 2, 3]
    assert units[0].entrypoint.endswith(":migrate_domain_records")
    assert units[1].entrypoint.endswith(":migrate_" + profile.key + "_budgets")
    value["units"][1]["entrypoint"] = (
        "ai_support.domain_budgets.migration:migrate_application_budgets"
    )
    with pytest.raises(ValueError, match="^domain_migration_inventory$"):
        parse_inventory(json.dumps(value).encode(), domain)


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "domain",
        "target",
        "bool",
        "missing",
        "reorder",
        "duplicate",
        "entrypoint",
        "source",
        "traversal",
        "duplicate_source",
        "extra_unit",
    ],
)
def test_rejects_ambiguous_or_unsupported_inventory(fault):
    value = document()
    unit = value["units"][0]
    if fault == "extra":
        value["command"] = "arbitrary"
    elif fault == "domain":
        value["domain"] = "knowledge_db"
    elif fault == "target":
        value["target_version"] = 73
    elif fault == "bool":
        unit["version"] = True
    elif fault == "missing":
        value["units"].pop()
    elif fault == "reorder":
        value["units"][:2] = value["units"][1::-1]
    elif fault == "duplicate":
        value["units"][1]["entrypoint"] = unit["entrypoint"]
    elif fault == "entrypoint":
        unit["entrypoint"] = "os:system"
    elif fault == "source":
        unit["source_paths"] = ["ai_support/other.py"]
    elif fault == "traversal":
        unit["source_paths"].append("ai_support/../outside.py")
    elif fault == "duplicate_source":
        unit["source_paths"] *= 2
    else:
        unit["arguments"] = []
    with pytest.raises(ValueError):
        parse_inventory(json.dumps(value).encode())


def test_immutable_description_and_no_sql_import():
    inventory = application_inventory()
    assert tuple(u.version for u in inventory) == tuple(range(1, 73))
    assert inventory[0].entrypoint == "ai_support.db.foundation_migration:migrate_foundation"
    assert (
        inventory[-1].entrypoint
        == "ai_support.cloud_workspaces.archive_lifecycle_migration:migrate_archive"
    )
    with pytest.raises(FrozenInstanceError):
        inventory[0].version = 4


def test_m65_preserves_all_sixty_four_historical_units_and_closes_new_imports():
    import hashlib

    value = document()
    historical = json.dumps(value["units"][:64], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(historical).hexdigest()
        == "1d704be479a7a0d0048e9b3767ef1c7b51a54fbae601655ce120cdbc0f0ea9e6"
    )
    unit = value["units"][64]
    assert unit["version"] == 65
    assert set(unit["source_paths"]) == {
        "ai_support/__init__.py",
        "ai_support/contracts.py",
        "ai_support/deployment_control/__init__.py",
        *[
            "ai_support/deployment_control/" + name + ".py"
            for name in (
                "inputs",
                "ownership_inputs",
                "worker_inputs",
                "worker_credential_contract",
                "worker_registration_records",
                "worker_registration_schema",
                "worker_registration_migration",
                "worker_registration_forward",
            )
        ],
    }


class DispatchConnection:
    def __init__(self, versions=()):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
        self.versions, self.calls = list(versions), []
        self.identity = ("fixture_owner", "fixture_migration", "application_db")
        self.schema_owner = ("fixture_owner",)

    def execute(self, query):
        text = query.as_string() if isinstance(query, sql.Composable) else query
        self.calls.append(text)
        if text.startswith("SELECT version"):
            self.answer = [(n,) for n in self.versions]
        elif text == "SELECT current_user,session_user,current_database()":
            self.answer = self.identity
        elif text.startswith("SELECT pg_get_userbyid"):
            self.answer = self.schema_owner
        else:
            assert text == "SET LOCAL search_path=pg_catalog"
        return self

    def fetchall(self):
        return self.answer

    def fetchone(self):
        return self.answer


def dispatch(connection):
    migrate_application(
        connection,
        sql.Identifier("aep", "application_migrations"),
        {
            "database_name": "application_db",
            "owner_role": "fixture_owner",
            "migration_role": "fixture_migration",
            "runtime_role": "fixture_runtime",
            "migration_ledger": "aep.application_migrations",
        },
    )


def test_actual_dispatch_order_and_failure_stops_later_units(monkeypatch):
    calls = []
    connection = DispatchConnection()
    arguments = (connection, sql.Identifier("aep", "application_migrations"), "fixture_runtime")
    for unit in application_inventory():
        module, name = unit.entrypoint.split(":")

        def record(*args, version=unit.version):
            assert args == arguments
            calls.append(version)
            if version == 4:
                raise RuntimeError("declared migration failure")
            connection.versions.append(version)

        monkeypatch.setattr(importlib.import_module(module), name, record)
    with pytest.raises(RuntimeError, match="declared migration failure"):
        dispatch(connection)
    assert calls == [1, 2, 3, 4]


@pytest.mark.parametrize("versions", [[2], [1, 3], [*range(1, 73)], [1, 1]])
def test_dispatch_rejects_noncontiguous_actual_prefix_before_any_unit(monkeypatch, versions):
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("executed invalid prefix"),
    )
    with pytest.raises(ValueError, match="prefix or binding"):
        dispatch(DispatchConnection(versions))


@pytest.mark.parametrize("fault", ["session", "owner", "database", "schema", "transaction"])
def test_dispatch_requires_actual_current_authority(monkeypatch, fault):
    connection = DispatchConnection()
    if fault == "schema":
        connection.schema_owner = ("other",)
    elif fault == "transaction":
        connection.info.transaction_status = TransactionStatus.IDLE
    else:
        row = list(connection.identity)
        row[{"owner": 0, "session": 1, "database": 2}[fault]] = "other"
        connection.identity = tuple(row)
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("wrong authority executed unit"),
    )
    with pytest.raises(ValueError, match="prefix or binding"):
        dispatch(connection)


@pytest.mark.parametrize("versions", [range(1, 71), range(1, 72)])
def test_dispatch_only_missing_suffix_then_current_catalog(monkeypatch, versions):
    connection, calls = DispatchConnection(versions), []

    def unit(*args):
        calls.append(71)
        connection.versions.append(71)

    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: SimpleNamespace(migrate_current_source=unit),
    )
    monkeypatch.setattr(
        "ai_support.db.current_source_registration_schema.verify_migration_catalog",
        lambda conn, binding: calls.append("catalog"),
    )
    dispatch(connection)
    assert calls == ([71, "catalog"] if len(versions) == 70 else ["catalog"])


@pytest.mark.parametrize("new_versions", [range(1, 71), range(1, 73), [*range(1, 70), 71]])
def test_dispatch_rereads_exact_next_prefix_after_unit(monkeypatch, new_versions):
    connection = DispatchConnection(range(1, 71))

    def unit(*args):
        connection.versions = list(new_versions)

    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: SimpleNamespace(migrate_current_source=unit),
    )
    monkeypatch.setattr(
        "ai_support.db.current_source_registration_schema.verify_migration_catalog",
        lambda *_: pytest.fail("bad next prefix reached final verifier"),
    )
    with pytest.raises(ValueError, match="prefix or binding"):
        dispatch(connection)


def test_m61_extends_only_the_frozen_first_sixty_units():
    import hashlib

    value = document()
    predecessor = json.dumps(value["units"][:60], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(predecessor).hexdigest()
        == "c9152586fa33af30ae06f76ac5ec9c82bd9c55e00e24680bea92d09b56a4332a"
    )
    assert value["units"][60] == {
        "version": 61,
        "entrypoint": "ai_support.db.allocation_inventory_migration:migrate_allocation_inventory",
        "source_paths": ["ai_support/db/allocation_inventory_migration.py"],
    }
    old = {**value, "target_version": 60, "units": value["units"][:60]}
    with pytest.raises(ValueError):
        parse_inventory(json.dumps(old).encode())


class InventoryConnection:
    """Scripted catalog responses; never evidence of real SQL policy semantics."""

    def __init__(
        self,
        *,
        versions=None,
        identities=("fixture_owner", "fixture_migration", "application_db"),
        mutate=None,
    ):
        self.versions = [(i,) for i in range(1, 61)] if versions is None else versions
        self.identities, self.mutate, self.calls = identities, mutate, []
        self.roles = [
            ("fixture_migration", True, False, False, False, False, False, False),
            ("fixture_owner", False, False, False, False, False, False, False),
        ]

    def execute(self, statement, parameters=None):
        from psycopg import sql

        from ai_support.db import allocation_inventory_migration as product

        text = statement.as_string() if isinstance(statement, sql.Composable) else statement
        self.calls.append((text, parameters))
        if text == "SELECT current_user,session_user,current_database()":
            self.answer = self.identities
        elif text.startswith("SELECT rolname,"):
            self.answer = self.roles
        elif text.startswith("SELECT version "):
            self.answer = self.versions
        elif text.startswith("SELECT oid "):
            self.answer = (42,)
        elif text.startswith("SELECT relkind,"):
            self.answer = ("r", "p", True, True, False, "fixture_owner")
        elif text.startswith("SELECT polname,"):
            table = parameters[0].removeprefix("aep.")
            self.answer = product.expected_policies(
                table, 42, allocation_migration_role="fixture_migration"
            )
        else:
            assert text.startswith(("CREATE POLICY ", "INSERT INTO "))
            self.answer = None
        if self.mutate:
            self.answer = self.mutate(text, parameters, self.answer)
        return self

    def fetchone(self):
        return self.answer

    def fetchall(self):
        return self.answer


def run_m61(connection):
    from psycopg import sql

    from ai_support.db.allocation_inventory_migration import migrate_allocation_inventory

    migrate_allocation_inventory(
        connection, sql.Identifier("aep", "application_migrations"), "fixture_runtime"
    )


def test_m61_emits_exact_fixed_select_policies_with_native_roles_and_no_grants():
    from ai_support.db import allocation_inventory_migration as product

    connection = InventoryConnection()
    run_m61(connection)
    created = [query for query, _ in connection.calls if query.startswith("CREATE POLICY")]
    assert len(created) == 15
    assert product.TABLES == (
        "budget_allocations",
        "budget_envelopes",
        "budget_intents",
        "budget_operations",
        "budget_projects",
        "budget_requests",
        "resource_journal",
        "resource_outbox",
        "resource_pools",
        "resource_project_allocations",
        "resource_release_evidence",
        "resource_reservations",
        "resource_tenant_allocations",
        "resource_vectors",
        "tenant_budget_policies",
    )
    assert created == [
        f'CREATE POLICY "allocation_inventory_original" ON aep."{table}" AS PERMISSIVE FOR SELECT TO "fixture_owner" USING (SESSION_USER = \'fixture_migration\')'
        for table in product.TABLES
    ]
    assert connection.calls[-1] == (
        'INSERT INTO "aep"."application_migrations"(version) VALUES (61)',
        None,
    )
    assert not any(
        token in query
        for query, _ in connection.calls
        for token in (
            "ALTER TABLE",
            "BYPASSRLS",
            "row_security",
            "GRANT ",
            "CREATE ROLE",
            "CREATE TABLE",
            "SET ROLE",
            "WITH CHECK",
        )
    )


@pytest.mark.parametrize("missing", range(1, 61))
def test_m61_requires_every_original_predecessor_before_any_policy(missing):
    connection = InventoryConnection(versions=[(i,) for i in range(1, 61) if i != missing])
    with pytest.raises(ValueError):
        run_m61(connection)
    assert not any(query.startswith(("CREATE", "INSERT")) for query, _ in connection.calls)


def test_m61_replay_is_inert_but_does_not_accept_an_orphan_target_ledger():
    connection = InventoryConnection(versions=[(i,) for i in range(1, 62)])
    run_m61(connection)
    assert not any(query.startswith(("CREATE", "INSERT")) for query, _ in connection.calls)
    with pytest.raises(ValueError):
        run_m61(InventoryConnection(versions=[(61,)]))


@pytest.mark.parametrize(
    "identities",
    (
        ("fixture_owner", "fixture_migration", "knowledge_db"),
        ("fixture_owner", "fixture_migration", "memory_db"),
        ("fixture_owner", "fixture_owner", "application_db"),
        ("fixture_owner", "fixture_runtime", "application_db"),
        ("Owner", "fixture_migration", "application_db"),
        ("fixture_owner", "x' OR true", "application_db"),
        (True, "fixture_migration", "application_db"),
        ("fixture_owner", "a" * 64, "application_db"),
    ),
)
def test_m61_rejects_wrong_or_non_native_connected_identities_without_effects(identities):
    connection = InventoryConnection(identities=identities)
    with pytest.raises(ValueError):
        run_m61(connection)
    assert not any(query.startswith(("CREATE", "INSERT")) for query, _ in connection.calls)


@pytest.mark.parametrize("row_index", (0, 1))
@pytest.mark.parametrize("column", range(1, 8))
def test_m61_rechecks_original_role_privilege_properties(row_index, column):
    connection = InventoryConnection()
    row = list(connection.roles[row_index])
    row[column] = not row[column]
    connection.roles[row_index] = tuple(row)
    with pytest.raises(ValueError):
        run_m61(connection)
    assert not any(query.startswith(("CREATE", "INSERT")) for query, _ in connection.calls)


@pytest.mark.parametrize(
    "table",
    (
        "budget_allocations",
        "budget_envelopes",
        "budget_intents",
        "budget_operations",
        "budget_projects",
        "budget_requests",
        "resource_journal",
        "resource_outbox",
        "resource_pools",
        "resource_project_allocations",
        "resource_release_evidence",
        "resource_reservations",
        "resource_tenant_allocations",
        "resource_vectors",
        "tenant_budget_policies",
    ),
)
@pytest.mark.parametrize(
    "fault",
    (
        "name",
        "command",
        "permissive",
        "roles",
        "predicate",
        "with_check",
        "extra",
        "missing_old",
        "old_predicate",
    ),
)
def test_complete_policy_set_refuses_each_table_and_each_catalog_drift(table, fault):
    from ai_support.db.allocation_inventory_migration import verify_policies

    def mutate(query, parameters, answer):
        if not query.startswith("SELECT polname,") or parameters != ("aep." + table,):
            return answer
        if fault == "extra":
            return [*answer, ("extra", "r", True, [0], "true", None)]
        if fault == "missing_old":
            return answer[:1]
        index, replacement = {
            "name": (0, "wrong"),
            "command": (1, "*"),
            "permissive": (2, False),
            "roles": (3, [0]),
            "predicate": (4, "true"),
            "with_check": (5, "true"),
            "old_predicate": (4, "true"),
        }[fault]
        answer = list(answer)
        row_index = 1 if fault == "old_predicate" else 0
        changed = list(answer[row_index])
        changed[index] = replacement
        answer[row_index] = tuple(changed)
        return answer

    with pytest.raises(ValueError):
        verify_policies(InventoryConnection(mutate=mutate), "fixture_owner", "fixture_migration")


def test_domain_verifier_requires_explicit_current_or_historical_cohort():
    import inspect

    from ai_support.db.allocation_inventory_migration import expected_policies
    from ai_support.domain_budgets.schema import verify_schema

    parameter = inspect.signature(verify_schema).parameters["allocation_migration_role"]
    assert (
        parameter.kind is inspect.Parameter.KEYWORD_ONLY
        and parameter.default is inspect.Parameter.empty
    )
    with pytest.raises(TypeError):
        verify_schema(None, "fixture_owner", "fixture_runtime")
    old = expected_policies("budget_allocations", None, allocation_migration_role=None)
    assert old == [
        (
            "scoped",
            "*",
            True,
            [0],
            "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text))",
            "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text))",
        )
    ]
    current = expected_policies(
        "budget_allocations", 42, allocation_migration_role="fixture_migration"
    )
    assert current == [
        (
            "allocation_inventory_original",
            "r",
            True,
            [42],
            "(SESSION_USER = 'fixture_migration'::name)",
            None,
        ),
        *old,
    ]


@pytest.mark.parametrize(
    "fault", ("target", "postconditions", "missing_unit", "extra_unit", "boolean_version")
)
def test_current_schema_rejects_obsolete_or_ambiguous_provenance_before_sql(fault):
    from tests.fixtures.installation_schema import synthetic_projection

    from ai_support.db.installation_schema import verify_schema

    projection = synthetic_projection({})
    if fault == "target":
        projection["origin"]["target_version"] = 60
    elif fault == "postconditions":
        projection["origin"]["postconditions_version"] = 10
    elif fault == "missing_unit":
        projection["units"].pop()
    elif fault == "extra_unit":
        projection["units"].append({"version": 62, "checksum": "a" * 64})
    else:
        projection["units"][0]["version"] = True

    class NoSQL:
        def execute(self, *args):
            pytest.fail("obsolete provenance reached SQL")

    with pytest.raises(ValueError, match="installation_schema_unresolved"):
        verify_schema(
            NoSQL(), {"owner_role": "fixture_owner", "runtime_role": "fixture_runtime"}, projection
        )


def test_m62_appends_exact_human_owner_and_preserves_all_previous_units():
    import hashlib

    value = document()
    predecessor = json.dumps(value["units"][:61], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(predecessor).hexdigest()
        == "4ee9a7eee43bf2828e5a199e513d1be0d1c3dfc4e7246bd1a0e9cd003e980070"
    )
    assert value["units"][61] == {
        "version": 62,
        "entrypoint": "ai_support.db.human_leases_migration:migrate_human_leases",
        "source_paths": ["ai_support/db/human_leases_migration.py"],
    }
    for target in (60, 61):
        with pytest.raises(ValueError):
            parse_inventory(
                json.dumps(
                    {**value, "target_version": target, "units": value["units"][:target]}
                ).encode()
            )


def test_current_projection_rejects_historical_targets_and_postconditions():
    from ai_support.contracts import canonical_json
    from ai_support.deployment_control.installation_schema_authority import (
        ORIGIN_FIELDS,
        validate_projection,
    )
    from ai_support.local_operators.journal import digest

    origin = {key: "a" * 64 for key in ORIGIN_FIELDS if key.endswith("_sha256")}
    origin.update(
        format="aep.installation-schema-origin.v1",
        operation_id="schema-operation",
        migration_artifact_id="schema:application-migrations",
        wheel_artifact_id="wheel:aep-python",
        database_origin_sha256=digest(
            canonical_json(
                {
                    "format": "aep.installation-database-origin.v1",
                    "operation_id": "database-operation",
                }
            )
        ),
        target_version=72,
        postconditions_version=22,
    )
    projection = {
        "origin": origin,
        "units": [{"version": i, "checksum": "b" * 64} for i in range(1, 73)],
    }
    assert (
        validate_projection(
            projection,
            {"format": "aep.installation-database-origin.v1", "operation_id": "database-operation"},
        )
        == projection
    )
    for key, value in (
        ("target_version", 61),
        ("target_version", True),
        ("postconditions_version", 11),
        ("postconditions_version", True),
    ):
        with pytest.raises(ValueError):
            validate_projection(
                {**projection, "origin": {**origin, key: value}},
                {
                    "format": "aep.installation-database-origin.v1",
                    "operation_id": "database-operation",
                },
            )
    with pytest.raises(ValueError):
        validate_projection(
            {**projection, "units": projection["units"][:-1]},
            {"format": "aep.installation-database-origin.v1", "operation_id": "database-operation"},
        )


class HumanCatalogConnection:
    """Scripted catalog mutations; native deparser/enforcement proof is separate."""

    def __init__(self, mutate=None):
        self.calls = []
        self.mutate = mutate

    def execute(self, query, parameters=None):
        from ai_support.db import human_leases_migration as source
        from ai_support.db import installation_schema as catalog

        self.calls.append((query, parameters))
        relation = parameters[0] if parameters else None
        table = relation.removeprefix("aep.") if relation else None
        expected = catalog._human_constraint_definitions()
        if query.startswith("SELECT count(*) FROM pg_index"):
            unique = sum(
                clause.startswith(("PRIMARY KEY", "UNIQUE"))
                for _, clause in source.TABLE_CONSTRAINTS[table]
            )
            answer = (unique + (table == "human_identity_leases"),)
        elif query.startswith("SELECT count(*)"):
            answer = (0,)
        elif query.startswith("SELECT conname,pg_get_constraintdef"):
            answer = [
                (name, definition, True, True, False, False)
                for name, definition in sorted(expected[table].items())
            ]
        elif query.startswith("SELECT c.conname,i.indisunique"):
            answer = [
                (name, True, True, True, True, True, True, True, False)
                for name, clause in sorted(expected[table].items())
                if clause.startswith(("PRIMARY KEY", "UNIQUE"))
            ]
        elif query.startswith("SELECT t.tgrelid=c.conrelid"):
            answer = [
                (
                    child,
                    True,
                    "pg_catalog",
                    function,
                    mask,
                    True,
                    True,
                    False,
                    False,
                    True,
                    0,
                    "",
                    True,
                )
                for child, function, mask in (
                    (True, "RI_FKey_check_ins", 5),
                    (True, "RI_FKey_check_upd", 17),
                    (False, "RI_FKey_noaction_del", 9),
                    (False, "RI_FKey_noaction_upd", 17),
                )
            ]
        elif query.startswith("SELECT t.tgname,t.tgfoid"):
            answer = sorted(
                (name, True, "aep", "", False, False, None, None)
                for target, name, *_ in source.TRIGGERS
                if target == table
            )
        elif query.startswith("SELECT p.proretset"):
            answer = (False, "u", 0, None, "f", "fixture_owner")
        elif query.startswith("SELECT pg_get_userbyid(a.grantee)"):
            answer = (
                [("fixture_runtime", "EXECUTE", False)]
                if table == "advance_human_lease_floor(text,text)"
                else []
            )
        else:
            assert query.startswith("SELECT pg_get_indexdef")
            definitions = {
                "human_lease_user_originals": "CREATE INDEX human_lease_user_originals ON aep.human_identity_leases USING btree (tenant_id, user_id, lease_id)",
                "human_lease_revoke_source": "CREATE INDEX human_lease_revoke_source ON aep.tenant_access_denials USING btree (tenant_id, user_id, (((record ->> 'principal_authorization_revision'::text))::bigint) DESC, event_id) WHERE ((group_id IS NULL) AND (user_id IS NOT NULL) AND ((record ->> 'operation'::text) = 'revoke_access_user_sessions'::text))",
            }
            keys = 3 if table == "human_lease_user_originals" else 4
            answer = (
                definitions[table],
                False,
                True,
                True,
                True,
                True,
                "fixture_owner",
                "p",
                "i",
                None,
                keys,
                keys,
            )
        self.answer = self.mutate(query, parameters, answer) if self.mutate else answer
        return self

    def fetchone(self):
        return self.answer

    def fetchall(self):
        return self.answer


def test_human_catalog_calls_frozen_leaf_and_checks_complete_export_closure(monkeypatch):
    from ai_support.db import human_leases_migration as source
    from ai_support.db import installation_schema as catalog

    connection = HumanCatalogConnection()
    leaves = []
    monkeypatch.setattr(source, "verify_schema", lambda *args: leaves.append(args))
    catalog._human_leases(connection, "fixture_owner", "fixture_runtime")
    assert leaves == [(connection, "fixture_runtime")]
    assert set(source.TABLES) <= set(catalog.RLS_TABLES)
    assert (
        len(source.TABLES) == 5
        and len(source.TRIGGERS) == 9
        and len(source.function_bodies("fixture_runtime")) == 7
    )
    for table, clauses in source.TABLE_CONSTRAINTS.items():
        assert set(catalog._human_constraint_definitions()[table]) == {name for name, _ in clauses}
    assert all(query.startswith("SELECT ") for query, _ in connection.calls)
    assert not any("row_security" in query or "NO FORCE" in query for query, _ in connection.calls)


@pytest.mark.parametrize(
    "fault",
    [
        "constraint_body",
        "fk_parent",
        "not_valid",
        "not_enforced",
        "deferrable",
        "default",
        "column_grant",
        "index_ready",
        "index_definition",
        "index_predicate",
        "extra_index",
        "fk_disabled",
        "fk_function",
        "trigger_namespace",
        "trigger_columns",
        "function_parallel",
        "function_defaults",
        "function_public_default",
        "rule",
    ],
)
def test_shared_human_catalog_rejects_semantic_and_enforcement_drift(monkeypatch, fault):
    from ai_support.db import human_leases_migration as source
    from ai_support.db import installation_schema as catalog

    changed = []

    def mutate(query, parameters, answer):
        if changed:
            return answer
        if query.startswith("SELECT conname,pg_get_constraintdef") and fault in {
            "constraint_body",
            "fk_parent",
            "not_valid",
            "not_enforced",
            "deferrable",
        }:
            rows = list(answer)
            index = next(
                i
                for i, row in enumerate(rows)
                if row[1].startswith("FOREIGN KEY" if fault == "fk_parent" else "CHECK")
            )
            row = list(rows[index])
            position = {
                "constraint_body": 1,
                "fk_parent": 1,
                "not_valid": 2,
                "not_enforced": 3,
                "deferrable": 4,
            }[fault]
            row[position] = (
                row[1].replace("aep.tenants", "aep.principals")
                if fault == "fk_parent"
                else "CHECK (true)"
                if fault == "constraint_body"
                else fault == "deferrable"
            )
            rows[index] = tuple(row)
            answer = rows
        elif (
            query.startswith("SELECT count(*) FROM pg_attribute WHERE")
            and fault == "default"
            or query.startswith("SELECT count(*) FROM pg_attribute col")
            and fault == "column_grant"
        ):
            answer = (1,)
        elif query.startswith("SELECT count(*) FROM pg_index") and fault == "extra_index":
            answer = (answer[0] + 1,)
        elif query.startswith("SELECT c.conname,i.indisunique") and fault == "index_ready":
            row = list(answer[0])
            row[3] = False
            answer = [tuple(row), *answer[1:]]
        elif query.startswith("SELECT t.tgrelid=c.conrelid") and fault in {
            "fk_disabled",
            "fk_function",
        }:
            row = list(answer[0])
            row[6 if fault == "fk_disabled" else 3] = (
                False if fault == "fk_disabled" else "RI_FKey_cascade_del"
            )
            answer = [tuple(row), *answer[1:]]
        elif query.startswith("SELECT t.tgname,t.tgfoid") and fault in {
            "trigger_namespace",
            "trigger_columns",
        }:
            row = list(answer[0])
            row[2 if fault == "trigger_namespace" else 3] = (
                "public" if fault == "trigger_namespace" else "1"
            )
            answer = [tuple(row), *answer[1:]]
        elif query.startswith("SELECT p.proretset") and fault in {
            "function_parallel",
            "function_defaults",
        }:
            row = list(answer)
            row[1 if fault == "function_parallel" else 2] = (
                "s" if fault == "function_parallel" else 1
            )
            answer = tuple(row)
        elif (
            query.startswith("SELECT pg_get_userbyid(a.grantee)")
            and fault == "function_public_default"
        ):
            assert "coalesce(p.proacl,acldefault" in query
            answer = [("PUBLIC", "EXECUTE", False)]
        elif query.startswith("SELECT count(*) FROM pg_rewrite") and fault == "rule":
            answer = (1,)
        elif (
            query.startswith("SELECT pg_get_indexdef")
            and fault in {"index_definition", "index_predicate"}
            and parameters[0].endswith("human_lease_revoke_source")
        ):
            row = list(answer)
            row[0] = (
                row[0].replace(" DESC", "")
                if fault == "index_definition"
                else row[0].replace("revoke_access_user_sessions", "other_operation")
            )
            answer = tuple(row)
        else:
            return answer
        changed.append(fault)
        return answer

    monkeypatch.setattr(source, "verify_schema", lambda *args: None)
    with pytest.raises(ValueError, match="^installation_schema_unresolved$"):
        catalog._human_leases(HumanCatalogConnection(mutate), "fixture_owner", "fixture_runtime")
    assert changed == [fault]


def test_m63_appends_defaults_without_rewriting_the_first_sixty_two_units():
    import hashlib

    value = document()
    raw = json.dumps(value["units"][:62], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "e02c34f7c98352cff54d388c9a9ea0d1924d28fc9eee1cbdc2d27bbd20cd3105"
    )
    assert value["units"][62] == {
        "version": 63,
        "entrypoint": "ai_support.model_defaults_migration:migrate_model_defaults",
        "source_paths": ["ai_support/model_defaults_migration.py"],
    }
    with pytest.raises(ValueError):
        parse_inventory(
            json.dumps({**value, "target_version": 62, "units": value["units"][:62]}).encode()
        )


def test_m66_preserves_all_sixty_five_historical_units_and_exact_new_closure():
    import hashlib

    value = document()
    assert (
        hashlib.sha256(
            json.dumps(value["units"][:65], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == "618f8db2b47cd5600a3a5e80311a5fabb8bb8f8fcd2960df81ede184ea528e48"
    )
    assert value["units"][65] == {
        "version": 66,
        "entrypoint": "ai_support.agents.duty_assignment_forward:migrate_duty_assignment_forward",
        "source_paths": [
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_assignment_forward.py",
            "ai_support/agents/duty_assignment_schema.py",
            "ai_support/contracts.py",
        ],
    }


@pytest.mark.parametrize("count,accepted", [(64, True), (128, True), (129, False)])
def test_current_unit_source_closure_has_an_exact_finite_bound(count, accepted):
    value = document()
    unit = value["units"][-1]
    owner = unit["entrypoint"].split(":")[0].replace(".", "/") + ".py"
    unit["source_paths"] = sorted([owner, *[f"ai_support/closed_{n}.py" for n in range(count - 1)]])
    raw = json.dumps(value).encode()
    assert len(raw) <= 64 * 1024
    if accepted:
        assert len(parse_inventory(raw)[-1].source_paths) == count
    else:
        with pytest.raises(ValueError, match="application_migration_inventory"):
            parse_inventory(raw)


def test_m71_preserves_all_seventy_entries_and_all_historical_source_bytes():
    import hashlib

    value = document()
    original = value["units"][:70]
    assert (
        hashlib.sha256(
            json.dumps(original, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == "26a46cb5546997044a629ef4edb3294b1c161fca7c031863775ed4f487a017bf"
    )
    paths = sorted({p for unit in original for p in unit["source_paths"]})
    assert len(paths) == 116
    records = {}
    for path in paths:
        raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
        records[path] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    assert (
        hashlib.sha256(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == "2e0d21b3e49bbbe3f53063f4360dd9dc96bd6c0e6f42bede05424accf6e524db"
    )


def test_m71_declares_the_complete_conservative_local_import_closure():
    import ast
    from pathlib import Path

    root = Path(str(files("ai_support"))).parent

    def source(module):
        path = root.joinpath(*module.split("."))
        return (
            path.with_suffix(".py") if path.with_suffix(".py").is_file() else path / "__init__.py"
        )

    seen = set()
    pending = ["ai_support.db.current_source_registration"]

    def add(module):
        if module.startswith("ai_support") and source(module).is_file() and module not in seen:
            pending.append(module)

    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        path = source(module)
        pieces = module.split(".")
        for i in range(1, len(pieces)):
            add(".".join(pieces[:i]))
        package = pieces if path.name == "__init__.py" else pieces[:-1]
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                name = (
                    ".".join(
                        package[: len(package) - node.level + 1]
                        + (node.module.split(".") if node.module else [])
                    )
                    if node.level
                    else node.module or ""
                )
                add(name)
                for alias in node.names:
                    add(name + "." + alias.name)
    closure = sorted(source(module).relative_to(root).as_posix() for module in seen)
    assert len(closure) == 56
    assert document()["units"][70]["source_paths"] == closure
    assert not set(closure) & {
        "ai_support/db/installation_schema.py",
        "ai_support/db/migration_inventory.py",
        "ai_support/deployment_control/c10_source_guard.py",
        "ai_support/deployment_control/configuration_model_control.py",
        "ai_support/deployment_control/domain_enrollment.py",
        "ai_support/deployment_control/c10_source_footprint.py",
    }
