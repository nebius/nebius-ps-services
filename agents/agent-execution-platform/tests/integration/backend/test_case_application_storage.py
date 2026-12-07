"""Fixture-owned SQL proves storage, never authenticated command application."""

import copy
import hashlib
import importlib
import importlib.util
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

import pytest
from psycopg import sql
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    RaiseException,
    UniqueViolation,
)
from psycopg.types.json import Jsonb
from tests.integration.migration_support import migration_module

from ai_support.cases.application_migration import TABLES, migrate_case_application
from ai_support.contracts import ContractRegistry, canonical_json


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


intake = load("application_storage_intake", Path(__file__).with_name("test_case_intake.py"))
approval = load(
    "application_storage_approval",
    Path(__file__).parents[1] / "test_task_permissions_oracle.py",
)
pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    # Explicit predecessor construction, before any storage criterion. The root
    # registers migrations through 48; omit later ones only during predecessor setup
    # to retain the exact 29 -> 30 upgrade test. No application writer is patched.
    with ExitStack() as resources:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                migration_module("migrate_case_application"),
                "migrate_case_application",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_configuration_evidence"),
                "migrate_configuration_evidence",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_case_messages"), "migrate_case_messages", lambda *_: None
            )
            patch.setattr(
                migration_module("migrate_case_message_application"),
                "migrate_case_message_application",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_configuration_publication"),
                "migrate_configuration_publication",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_model_qualifications"),
                "migrate_model_qualifications",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_model_gateway"), "migrate_model_gateway", lambda *_: None
            )
            patch.setattr(
                migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_: None
            )
            patch.setattr(
                migration_module("migrate_federation_disablement"),
                "migrate_federation_disablement",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_: None
            )
            patch.setattr(
                migration_module("migrate_model_disablement"),
                "migrate_model_disablement",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_native_profile_disablement"),
                "migrate_native_profile_disablement",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_connection_disconnection"),
                "migrate_connection_disconnection",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_model_connection_disablement"),
                "migrate_model_connection_disablement",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_workspace_lifecycle"),
                "migrate_workspace_lifecycle",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_case_cancellation"),
                "migrate_case_cancellation",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_extension_uploads"),
                "migrate_extension_uploads",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_resource_reservations"),
                "migrate_resource_reservations",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_retained_workspace_lifecycle"),
                "migrate_retained_workspace_lifecycle",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_agent_tool_setup"),
                "migrate_agent_tool_setup",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_task_graphs"), "migrate_task_graphs", lambda *_: None
            )
            patch.setattr(
                migration_module("migrate_model_catalog_checks"),
                "migrate_model_catalog_checks",
                lambda *_: None,
            )
            patch.setattr(
                migration_module("migrate_original_database"),
                "migrate_original_database",
                lambda *_: None,
            )
            # Current HTTPS setup keeps independent session-activity migration 49.
            # This trial qualifies the target-table predecessor, not an old release.
            result = resources.enter_context(intake.connections.ObservedDatabase())
        yield result


@pytest.fixture(scope="module")
def protocol(database):
    with intake.connections.prepared_connection_protocol(database) as result:
        intake.prior.prepare(result, intake.connections.fixture, intake.connections.scoped)
        response = intake.create(result)
        assert response.status_code == 202
        result.predecessor_receipt = response.json()
        result.predecessor_counts = intake.counts(result)
        result.predecessor_rows = admitted_rows(result)
        binding = database.bindings["application"]
        ledger = sql.Identifier(*binding["migration_ledger"].split("."))
        with database.connect() as db:
            assert db.execute(
                sql.SQL("SELECT max(version) FROM {} WHERE version<>49").format(ledger)
            ).fetchone() == (29,)
            migrate_case_application(db, ledger, binding["runtime_role"])
        result.migration_ledger = database.observe(
            sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(ledger).as_string()
        )
        with database.connect() as db:
            migrate_case_application(db, ledger, binding["runtime_role"])
        assert (
            database.observe(
                sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
                .format(ledger)
                .as_string()
            )
            == result.migration_ledger
        )
        assert admitted_rows(result) == result.predecessor_rows
        assert intake.counts(result) == result.predecessor_counts
        yield result


def admitted_rows(protocol):
    return {
        table: hashlib.sha256(
            canonical_json(
                [
                    row[0]
                    for row in protocol.database.observe(
                        f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
                        (protocol.tenant,),
                    )
                ]
            )
        ).hexdigest()
        for table in (
            "cases",
            "case_intakes",
            "case_messages",
            "commands",
            "command_inputs",
            "command_receipts",
            "workflow_bindings",
            "case_fences",
            "command_handoffs",
        )
    }


def columns(protocol, receipt):
    return {
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        **{
            key: receipt[key]
            for key in ("case_id", "generation", "workflow_binding_id", "command_id")
        },
    }


def insert(db, table, row):
    db.execute(
        sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, row)),
            sql.SQL(",").join(sql.Placeholder() for _ in row),
        ),
        tuple(Jsonb(value) if isinstance(value, dict) else value for value in row.values()),
    )


def canonical(record):
    raw = canonical_json(record)
    return {
        "record": record,
        "canonical_bytes": raw,
        "record_digest": hashlib.sha256(raw).hexdigest(),
    }


def create(protocol):
    response = intake.create(protocol)
    assert response.status_code == 202
    return response.json()


def rows(protocol, receipt, status="applied"):
    """Declared storage fixture data; no worker, current authority or grant."""
    scope = columns(protocol, receipt)
    projected = int(status == "applied")
    final = {**receipt, "status": status, "projection_version": projected}
    if status != "applied":
        final["reason_code"] = "fixture_original_authority_" + status
    ContractRegistry().validate("CommandReceipt", final)
    head = {
        **scope,
        "recovery_generation": "fixture-storage-epoch",
        "last_applied_sequence": 1,
        "last_transition_sequence": 1,
        "projection_version": projected,
        "event_sequence": projected,
    }
    transition = {
        **scope,
        "transition_sequence": 1,
        "command_sequence": 1,
        "decision_digest": hashlib.sha256(canonical_json(final)).hexdigest(),
        "recovery_generation": head["recovery_generation"],
        "projection_version": projected,
        "event_sequence": projected,
        **canonical(final),
    }
    result = {"case_application_heads": head, "case_transitions": transition}
    if projected:
        initial = protocol.database.observe(
            "SELECT record FROM aep.cases WHERE tenant_id=%s AND case_id=%s",
            (protocol.tenant, receipt["case_id"]),
        )[0][0]
        now = datetime.now(UTC).isoformat()
        projection = {**initial, "projection_version": 1, "updated_at": now}
        event = {
            "schema_version": 1,
            "event_id": "fixture-event-" + uuid.uuid4().hex,
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "case_id": receipt["case_id"],
            "generation": 1,
            "workflow_binding_id": receipt["workflow_binding_id"],
            "run_id": None,
            "sequence": 1,
            "event_type": "case_created",
            "observed_at": now,
            "committed_at": now,
            "actor_kind": "workflow",
            "correlation_id": receipt["workflow_binding_id"],
            "causation_id": receipt["command_id"],
            "projection_version": 1,
            "summary": "Fixture-owned storage tuple, not authenticated application",
            "resource_refs": [],
        }
        ContractRegistry().validate("Case", projection)
        ContractRegistry().validate("Event", event)
        result["case_projections"] = {
            **scope,
            "transition_sequence": 1,
            "projection_version": 1,
            **canonical(projection),
        }
        result["case_events"] = {
            **scope,
            "transition_sequence": 1,
            "projection_version": 1,
            "event_sequence": 1,
            "event_id": event["event_id"],
            **canonical(event),
        }
    return result


def write(db, protocol, candidate, *, omit=()):
    intake.connections.scoped(db, protocol)
    for table, row in candidate.items():
        if table not in omit:
            insert(db, table, row)
    if "command_receipts" not in omit:
        final = candidate["case_transitions"]
        db.execute(
            "UPDATE aep.command_receipts SET record=%s WHERE tenant_id=%s "
            "AND application_project_id=%s AND command_id=%s",
            (Jsonb(final["record"]), protocol.tenant, protocol.project, final["command_id"]),
        )


def stored(protocol, receipt):
    return {
        table: protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s AND case_id=%s",
            (protocol.tenant, receipt["case_id"]),
        )
        for table in TABLES
    }


def test_populated_predecessor_preserved_and_runtime_only_reads(protocol):
    assert [row[0] for row in protocol.migration_ledger[-2:]] == [30, 49]
    receipt = protocol.predecessor_receipt
    assert all(not value for value in stored(protocol, receipt).values())
    assert protocol.client.get("/v1/commands/" + receipt["command_id"]).json() == receipt
    candidate = rows(protocol, receipt)
    with protocol.database.connect() as db:
        write(db, protocol, candidate)
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        for table in TABLES:
            assert db.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT'), "
                "has_table_privilege(current_user,%s,'INSERT'), "
                "has_table_privilege(current_user,%s,'UPDATE'), "
                "has_table_privilege(current_user,%s,'DELETE')",
                ("aep." + table,) * 4,
            ).fetchone() == (True, False, False, False)
            assert db.execute(
                sql.SQL("SELECT count(*) FROM aep.{} WHERE case_id=%s").format(
                    sql.Identifier(table)
                ),
                (receipt["case_id"],),
            ).fetchone() == (1,)
            for operation in ("INSERT", "UPDATE", "DELETE"):
                with pytest.raises(InsufficientPrivilege), db.transaction():
                    if operation == "INSERT":
                        insert(db, table, candidate[table])
                    else:
                        statement = (
                            "UPDATE aep.{} SET case_id=case_id"
                            if operation == "UPDATE"
                            else "DELETE FROM aep.{}"
                        )
                        db.execute(sql.SQL(statement).format(sql.Identifier(table)))
        intake.connections.scoped(db, protocol, project="unrelated-project")
        for table in TABLES:
            assert db.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
            ).fetchone() == (0,)
    # The current reader consumes this committed fixture tuple; the write above
    # still proves storage only, not authenticated worker application.
    assert protocol.client.get("/v1/cases/" + receipt["case_id"]).json()["projection_version"] == 1


def test_initial_matrix_immutable_replay_and_missing_evidence(protocol):
    for status in ("applied", "rejected", "expired"):
        receipt = create(protocol)
        candidate = rows(protocol, receipt, status)
        with protocol.database.connect() as db:
            write(db, protocol, candidate)
        before = stored(protocol, receipt)
        assert tuple(bool(before[name]) for name in TABLES) == (
            True,
            True,
            status == "applied",
            status == "applied",
        )
        assert (
            protocol.client.get("/v1/commands/" + receipt["command_id"]).json()
            == candidate["case_transitions"]["record"]
        )
        with protocol.database.connect() as db:
            intake.connections.scoped(db, protocol)
            saved = db.execute(
                "SELECT record,canonical_bytes,record_digest,decision_digest FROM aep.case_transitions "
                "WHERE tenant_id=%s AND workflow_binding_id=%s AND transition_sequence=1",
                (protocol.tenant, receipt["workflow_binding_id"]),
            ).fetchone()
            expected = candidate["case_transitions"]
            assert saved == tuple(
                expected[key]
                for key in ("record", "canonical_bytes", "record_digest", "decision_digest")
            )
            changed = {**expected, "decision_digest": "f" * 64}
            with pytest.raises(UniqueViolation), db.transaction():
                insert(db, "case_transitions", changed)
            for table in candidate:
                # Completed heads and all three history tables cannot be rewritten.
                with (
                    pytest.raises((CheckViolation, RaiseException), match="Immutable Case"),
                    db.transaction(),
                ):
                    db.execute(
                        sql.SQL("UPDATE aep.{} SET command_id='changed' WHERE case_id=%s").format(
                            sql.Identifier(table)
                        ),
                        (receipt["case_id"],),
                    )
        assert stored(protocol, receipt) == before
    unresolved = create(protocol)
    candidate = rows(protocol, unresolved)["case_application_heads"]
    candidate.update(
        last_applied_sequence=0, last_transition_sequence=0, projection_version=0, event_sequence=0
    )
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        insert(db, "case_application_heads", candidate)
    assert protocol.client.get("/v1/commands/" + unresolved["command_id"]).json() == unresolved
    result = stored(protocol, unresolved)
    assert result["case_application_heads"] and all(not result[name] for name in TABLES[1:])


def test_partial_tuples_scope_digest_and_old_owner_mutations_roll_back(protocol):
    receipt = create(protocol)
    candidate = rows(protocol, receipt)
    # An old-table-only final receipt cannot manufacture an application head.
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_receipts SET record=%s WHERE command_id=%s",
            (Jsonb(candidate["case_transitions"]["record"]), receipt["command_id"]),
        )
    for omitted in (*TABLES, "command_receipts"):
        with (
            pytest.raises((CheckViolation, ForeignKeyViolation)),
            protocol.database.connect() as db,
        ):
            write(db, protocol, candidate, omit=(omitted,))
        assert all(not value for value in stored(protocol, receipt).values())
        assert protocol.client.get("/v1/commands/" + receipt["command_id"]).json() == receipt
    other = create(protocol)
    for table, field, value, error in (
        ("case_application_heads", "case_id", other["case_id"], ForeignKeyViolation),
        (
            "case_application_heads",
            "workflow_binding_id",
            other["workflow_binding_id"],
            ForeignKeyViolation,
        ),
        ("case_transitions", "command_id", other["command_id"], ForeignKeyViolation),
        ("case_events", "application_project_id", "foreign-project", InsufficientPrivilege),
        ("case_events", "tenant_id", "foreign-tenant", InsufficientPrivilege),
        ("case_events", "workflow_binding_id", other["workflow_binding_id"], ForeignKeyViolation),
        ("case_transitions", "record_digest", "0" * 64, CheckViolation),
        ("case_application_heads", "event_sequence", 0, CheckViolation),
        ("case_application_heads", "last_applied_sequence", 0, CheckViolation),
    ):
        changed = copy.deepcopy(candidate)
        changed[table][field] = value
        with pytest.raises(error), protocol.database.connect() as db:
            write(db, protocol, changed)
        assert all(not value for value in stored(protocol, receipt).values())
    with protocol.database.connect() as db:
        write(db, protocol, candidate)
    before = stored(protocol, receipt)
    for statement, value in (
        ("UPDATE aep.command_receipts SET record=%s WHERE command_id=%s", Jsonb(receipt)),
        (
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{case_id}',%s) "
            "WHERE workflow_binding_id=%s",
            Jsonb(other["case_id"]),
        ),
        (
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{run_id}',%s) "
            "WHERE workflow_binding_id=%s",
            Jsonb("unadmitted-run"),
        ),
    ):
        identity = (
            receipt["command_id"]
            if "command_receipts" in statement
            else receipt["workflow_binding_id"]
        )
        with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
            intake.connections.scoped(db, protocol)
            db.execute(statement, (value, identity))
        assert stored(protocol, receipt) == before
    # Current authority can be invalidated without rewriting historical pins.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE case_id=%s",
            (
                Jsonb({"admission_open": False, "recovery_generation": "new-recovery"}),
                receipt["case_id"],
            ),
        )
        db.execute(
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}','3') "
            "WHERE workflow_binding_id=%s",
            (receipt["workflow_binding_id"],),
        )
    assert stored(protocol, receipt) == before


def test_existing_approval_admission_still_updates_its_stream(protocol):
    with approval.fixture.World(protocol.database) as world:
        challenge = world.review["approval_challenges"][0]
        actor = "full"
        response = world.request(actor, challenge["purpose"])
        receipt = approval.command_proof(world, response, actor, challenge["purpose"])
        assert world.database.observe(
            "SELECT record->>'next_sequence' FROM aep.workflow_bindings "
            "WHERE tenant_id=%s AND workflow_binding_id=%s",
            (world.tenant, receipt["workflow_binding_id"]),
        ) == [("2",)]
        for table in TABLES:
            assert world.database.observe(
                f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (world.tenant,)
            ) == [(0,)]
