"""Actual PostgreSQL storage with fixture writes, never worker application proof."""

import copy
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime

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
from tests.integration.backend import test_case_application_storage as initial
from tests.integration.backend import test_case_messages as messages
from tests.integration.migration_support import migration_module

from ai_support.cases.authority import sha
from ai_support.cases.message_application_migration import migrate_case_message_application
from ai_support.contracts import ContractRegistry

intake = initial.intake
pytestmark = pytest.mark.local_network
TABLES = (*initial.TABLES, "case_messages")
REJECT = (CheckViolation, ForeignKeyViolation, UniqueViolation, RaiseException)


@pytest.fixture(scope="module")
def database():
    with ExitStack() as resources:
        with pytest.MonkeyPatch.context() as patch:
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
        custody = result.custody.observations()
        intake.prior.prepare(result, intake.connections.fixture, intake.connections.scoped)
        created = initial.create(result)
        pending = admit(result, created)
        with database.connect() as db:
            initial.write(db, result, initial.rows(result, created))
        before = snapshot(result, created)
        seed = seed_bytes(result, created)
        binding = database.bindings["application"]
        ledger = sql.Identifier(*binding["migration_ledger"].split("."))
        with database.connect() as db:
            assert db.execute(
                sql.SQL("SELECT max(version) FROM {} WHERE version<>49").format(ledger)
            ).fetchone() == (32,)
            migrate_case_message_application(db, ledger, binding["runtime_role"])
        result.upgrade_receipts = (created, pending)
        result.upgrade_before = before
        result.upgrade_seed = seed
        result.upgrade_ledger = database.observe(
            sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(ledger).as_string()
        )
        with database.connect() as db:
            migrate_case_message_application(db, ledger, binding["runtime_role"])
        assert (
            database.observe(
                sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
                .format(ledger)
                .as_string()
            )
            == result.upgrade_ledger
        )
        yield result
        assert result.custody.observations() == custody


def admit(protocol, created, text="Additional original evidence"):
    response = messages.message(
        protocol,
        created["case_id"],
        value={"message": text, "generation": 1, "expected_objective_revision": 1},
    )
    assert response.status_code == 202, response.text
    return response.json()


def seed_bytes(protocol, receipt):
    return protocol.database.observe(
        "SELECT message_id,record,canonical_bytes,record_digest FROM aep.case_messages WHERE tenant_id=%s AND case_id=%s ORDER BY message_id",
        (protocol.tenant, receipt["case_id"]),
    )


def snapshot(protocol, receipt):
    return {
        table: protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s AND case_id=%s ORDER BY to_jsonb(t)::text",
            (protocol.tenant, receipt["case_id"]),
        )
        for table in TABLES
    }


def initialized(protocol, status="applied"):
    created = initial.create(protocol)
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial.rows(protocol, created, status))
    return created


def message_rows(protocol, receipt, status="applied"):
    """Owner-fixture tuple; its decision digest is identity, never a grant."""
    scope = initial.columns(protocol, receipt)
    command, payload, _, _ = messages.read_command(protocol, receipt["command_id"])
    head = protocol.database.observe(
        "SELECT to_jsonb(h) FROM aep.case_application_heads h WHERE tenant_id=%s AND workflow_binding_id=%s",
        (protocol.tenant, receipt["workflow_binding_id"]),
    )[0][0]
    projected = head["projection_version"] + int(status == "applied")
    transition_sequence = head["last_transition_sequence"] + 1
    final = {**receipt, "status": status, "projection_version": projected}
    if status != "applied":
        final["reason_code"] = "fixture_original_authority_" + status
    decision = {
        "schema_version": 1,
        "operation": "commit_case_message",
        **scope,
        "input_digest": command["payload_digest"],
        "expected_objective_revision": command["expected_objective_revision"],
        "transition_sequence": transition_sequence,
    }
    transition = {
        **scope,
        "transition_sequence": transition_sequence,
        "command_sequence": receipt["sequence"],
        "decision_digest": sha(decision),
        "recovery_generation": "fixture-message-history-epoch",
        "projection_version": projected,
        "event_sequence": projected,
        **initial.canonical(final),
    }
    result = {
        "case_application_heads": {
            **head,
            "last_applied_sequence": receipt["sequence"],
            "last_transition_sequence": transition_sequence,
            "projection_version": projected,
            "event_sequence": projected,
        },
        "case_transitions": transition,
    }
    ContractRegistry().validate("CommandReceipt", final)
    if status != "applied":
        return result
    previous = protocol.database.observe(
        "SELECT record FROM aep.case_projections WHERE tenant_id=%s AND case_id=%s ORDER BY projection_version DESC LIMIT 1",
        (protocol.tenant, receipt["case_id"]),
    )
    # Invalid applied-after-negative candidates still have fully formed tuples.
    previous = (
        previous[0][0]
        if previous
        else protocol.database.observe(
            "SELECT record FROM aep.cases WHERE tenant_id=%s AND case_id=%s",
            (protocol.tenant, receipt["case_id"]),
        )[0][0]
    )
    now = datetime.now(UTC).isoformat()
    projection = {**previous, "projection_version": projected, "updated_at": now}
    event = {
        "schema_version": 1,
        "event_id": "fixture-message-event-" + uuid.uuid4().hex,
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "case_id": receipt["case_id"],
        "generation": 1,
        "workflow_binding_id": receipt["workflow_binding_id"],
        "run_id": None,
        "sequence": projected,
        "event_type": "conversation_changed",
        "observed_at": now,
        "committed_at": now,
        "actor_kind": "workflow",
        "correlation_id": receipt["workflow_binding_id"],
        "causation_id": receipt["command_id"],
        "projection_version": projected,
        "summary": "Fixture-owned message storage tuple",
        "resource_refs": [],
    }
    message_id = "fixture-message-" + uuid.uuid4().hex
    conversation = protocol.database.observe(
        "SELECT max(conversation_sequence)+1 FROM aep.case_messages WHERE tenant_id=%s AND case_id=%s",
        (protocol.tenant, receipt["case_id"]),
    )[0][0]
    record = {
        "message_id": message_id,
        "case_id": receipt["case_id"],
        "principal_id": payload["actor_principal_id"],
        "message": payload["request"]["message"],
        "created_at": payload["received_at"],
    }
    ContractRegistry().validate("Case", projection)
    ContractRegistry().validate("Event", event)
    result.update(
        case_messages={
            **scope,
            "message_id": message_id,
            "conversation_sequence": conversation,
            "transition_sequence": transition_sequence,
            **initial.canonical(record),
        },
        case_projections={
            **scope,
            "transition_sequence": transition_sequence,
            "projection_version": projected,
            **initial.canonical(projection),
        },
        case_events={
            **scope,
            "transition_sequence": transition_sequence,
            "projection_version": projected,
            "event_sequence": projected,
            "event_id": event["event_id"],
            **initial.canonical(event),
        },
    )
    return result


def write(db, protocol, candidate, *, omit=()):
    intake.connections.scoped(db, protocol)
    head = candidate["case_application_heads"]
    # The declared fixture follows the future owner's lock/CAS order, without
    # pretending this SQL connection establishes worker/human authority.
    db.execute(
        "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND case_id=%s FOR UPDATE",
        (protocol.tenant, head["case_id"]),
    ).fetchone()
    db.execute(
        "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s FOR UPDATE",
        (protocol.tenant, head["workflow_binding_id"]),
    ).fetchone()
    if "case_application_heads" not in omit:
        changed = db.execute(
            "UPDATE aep.case_application_heads SET last_applied_sequence=%s,last_transition_sequence=%s,projection_version=%s,event_sequence=%s WHERE tenant_id=%s AND application_project_id=%s AND workflow_binding_id=%s AND last_transition_sequence=%s RETURNING last_transition_sequence",
            (
                head["last_applied_sequence"],
                head["last_transition_sequence"],
                head["projection_version"],
                head["event_sequence"],
                protocol.tenant,
                protocol.project,
                head["workflow_binding_id"],
                head["last_transition_sequence"] - 1,
            ),
        ).fetchone()
        if changed is None:
            return False
    for table, row in candidate.items():
        if table != "case_application_heads" and table not in omit:
            initial.insert(db, table, row)
    if "command_receipts" not in omit:
        transition = candidate["case_transitions"]
        db.execute(
            "UPDATE aep.command_receipts SET record=%s WHERE tenant_id=%s AND command_id=%s",
            (Jsonb(transition["record"]), protocol.tenant, transition["command_id"]),
        )
    return True


def commit(protocol, candidate):
    with protocol.database.connect() as db:
        return write(db, protocol, candidate)


def test_populated32_upgrade_preserves_original_seed_and_application_history(protocol):
    created, pending = protocol.upgrade_receipts
    assert [row[0] for row in protocol.upgrade_ledger[-2:]] == [33, 49]
    assert seed_bytes(protocol, created) == protocol.upgrade_seed
    after = snapshot(protocol, created)
    assert {k: v for k, v in after.items() if k != "case_messages"} == {
        k: v for k, v in protocol.upgrade_before.items() if k != "case_messages"
    }
    seed = after["case_messages"][0][0]
    assert seed["conversation_sequence"] == 1 and seed["revision_id"] == seed["record_digest"]
    assert all(
        seed[key] is None for key in ("command_id", "workflow_binding_id", "transition_sequence")
    )
    assert commit(protocol, message_rows(protocol, pending))
    assert protocol.client.get("/v1/cases/" + created["case_id"]).json()["projection_version"] == 2


def test_applied_negative_applied_keep_distinct_sequences_and_saved_receipt_versions(protocol):
    created = initialized(protocol)
    outcomes = []
    for status in ("applied", "rejected", "expired", "applied"):
        receipt = admit(protocol, created, text="  Original ü evidence\n" + status)
        candidate = message_rows(protocol, receipt, status)
        assert commit(protocol, candidate)
        outcomes.append((receipt, copy.deepcopy(candidate)))
    before = snapshot(protocol, created)
    head = before["case_application_heads"][0][0]
    assert (
        head["last_applied_sequence"],
        head["last_transition_sequence"],
        head["projection_version"],
        head["event_sequence"],
    ) == (5, 5, 3, 3)
    assert sorted(row[0]["conversation_sequence"] for row in before["case_messages"]) == [1, 2, 3]
    assert sorted(row[0]["transition_sequence"] for row in before["case_events"]) == [1, 2, 5]
    for receipt, candidate in outcomes:
        assert (
            protocol.client.get("/v1/commands/" + receipt["command_id"]).json()
            == candidate["case_transitions"]["record"]
        )
        assert not commit(protocol, candidate)  # Exact predecessor CAS replay changes nothing.
        with pytest.raises(UniqueViolation), protocol.database.connect() as db:
            intake.connections.scoped(db, protocol)
            initial.insert(db, "case_transitions", candidate["case_transitions"])
    # An older receipt remains tied to its own decision, not today's projection.
    older, original = outcomes[0]
    with pytest.raises(REJECT), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_receipts SET record=jsonb_set(record,'{projection_version}',%s) WHERE command_id=%s",
            (Jsonb(head["projection_version"]), older["command_id"]),
        )
    assert protocol.database.observe(
        "SELECT record FROM aep.command_receipts WHERE tenant_id=%s AND command_id=%s",
        (protocol.tenant, older["command_id"]),
    ) == [(original["case_transitions"]["record"],)]
    assert snapshot(protocol, created) == before


def test_negative_initialization_allows_only_ordered_negatives_and_unresolved_blocks(protocol):
    unresolved = initial.create(protocol)
    pending_initial = admit(protocol, unresolved)
    untouched = snapshot(protocol, unresolved)
    assert len(untouched["case_messages"]) == 1 and all(
        not untouched[name] for name in initial.TABLES
    )
    with pytest.raises(REJECT), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_receipts SET record=%s WHERE command_id=%s",
            (
                Jsonb({**pending_initial, "status": "applied", "projection_version": 1}),
                pending_initial["command_id"],
            ),
        )
    assert snapshot(protocol, unresolved) == untouched
    assert protocol.client.get("/v1/commands/" + unresolved["command_id"]).json() == unresolved
    for status in ("rejected", "expired"):
        created = initialized(protocol, status)
        receipt = admit(protocol, created)
        before = snapshot(protocol, created)
        with pytest.raises(REJECT):
            commit(protocol, message_rows(protocol, receipt))
        assert snapshot(protocol, created) == before
        assert commit(protocol, message_rows(protocol, receipt, "rejected"))
        stored = snapshot(protocol, created)
        assert (
            len(stored["case_messages"]) == 1
            and not stored["case_events"]
            and not stored["case_projections"]
        )
        assert (
            protocol.client.get("/v1/commands/" + created["command_id"]).json()[
                "projection_version"
            ]
            == 0
        )
    created = initialized(protocol)
    pending = admit(protocol, created)
    later = admit(protocol, created)
    before = snapshot(protocol, created)
    with pytest.raises(REJECT):
        commit(protocol, message_rows(protocol, later))
    assert snapshot(protocol, created) == before
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_receipts SET record=jsonb_set(record,'{status}','\"reconciliation_required\"') WHERE command_id=%s",
            (pending["command_id"],),
        )
    with pytest.raises(REJECT):
        commit(protocol, message_rows(protocol, later, "expired"))
    assert commit(protocol, message_rows(protocol, pending, "expired"))
    assert commit(protocol, message_rows(protocol, later))


def test_incomplete_and_mismatched_message_tuples_roll_back_all_owners(protocol):
    created = initialized(protocol)
    receipt = admit(protocol, created)
    candidate = message_rows(protocol, receipt)
    before = snapshot(protocol, created)
    for omitted in (*TABLES, "command_receipts"):
        with pytest.raises(REJECT), protocol.database.connect() as db:
            write(db, protocol, candidate, omit=(omitted,))
        assert snapshot(protocol, created) == before
        assert protocol.client.get("/v1/commands/" + receipt["command_id"]).json() == receipt
    changes = (
        ("case_messages", "conversation_sequence", 3),
        ("case_messages", "command_id", created["command_id"]),
        ("case_messages", "transition_sequence", 1),
        ("case_transitions", "decision_digest", "f" * 64),
        ("case_transitions", "command_sequence", 3),
        ("case_events", "event_sequence", 3),
        ("case_projections", "record_digest", "0" * 64),
    )
    for table, field, value in changes:
        changed = copy.deepcopy(candidate)
        changed[table][field] = value
        with pytest.raises(REJECT):
            commit(protocol, changed)
        assert snapshot(protocol, created) == before
    for field, value in (
        ("message", "Normalized replacement"),
        ("principal_id", "other"),
        ("created_at", "2030-01-01T00:00:00Z"),
    ):
        changed = copy.deepcopy(candidate)
        changed["case_messages"].update(
            initial.canonical({**changed["case_messages"]["record"], field: value})
        )
        with pytest.raises(REJECT):
            commit(protocol, changed)
    other = initialized(protocol)
    changed = copy.deepcopy(candidate)
    changed["case_messages"]["case_id"] = other["case_id"]
    changed["case_messages"].update(
        initial.canonical({**changed["case_messages"]["record"], "case_id": other["case_id"]})
    )
    with pytest.raises(REJECT):
        commit(protocol, changed)
    changed = copy.deepcopy(candidate)
    changed["case_messages"]["application_project_id"] = "foreign-project"
    with pytest.raises(InsufficientPrivilege):
        commit(protocol, changed)
    assert snapshot(protocol, created) == before
    assert commit(protocol, candidate)


def test_old_owner_only_changes_and_runtime_insert_cannot_publish_or_rewrite(protocol):
    created = initialized(protocol)
    receipt = admit(protocol, created)
    candidate = message_rows(protocol, receipt)
    before = snapshot(protocol, created)
    with pytest.raises(REJECT), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        initial.insert(db, "case_messages", candidate["case_messages"])
    with pytest.raises(REJECT), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_receipts SET record=%s WHERE command_id=%s",
            (Jsonb(candidate["case_transitions"]["record"]), receipt["command_id"]),
        )
    with pytest.raises(REJECT), protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_application_heads SET last_applied_sequence=2,last_transition_sequence=2 WHERE workflow_binding_id=%s",
            (receipt["workflow_binding_id"],),
        )
    assert snapshot(protocol, created) == before
    assert commit(protocol, candidate)
    saved = snapshot(protocol, created)
    for statement in (
        "UPDATE aep.command_receipts SET record=jsonb_set(record,'{projection_version}','99') WHERE command_id=%s",
        "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{run_id}','\"unadmitted\"') WHERE workflow_binding_id=%s",
    ):
        identity = (
            receipt["command_id"]
            if "command_receipts" in statement
            else receipt["workflow_binding_id"]
        )
        with pytest.raises(REJECT), protocol.database.connect(runtime=True) as db:
            intake.connections.scoped(db, protocol)
            db.execute(statement, (identity,))
    for table in TABLES:
        for operation in ("UPDATE", "DELETE"):
            with pytest.raises(REJECT), protocol.database.connect() as db:
                intake.connections.scoped(db, protocol)
                statement = (
                    f"UPDATE aep.{table} SET case_id='different' WHERE case_id=%s"
                    if operation == "UPDATE"
                    else f"DELETE FROM aep.{table} WHERE case_id=%s"
                )
                db.execute(statement, (created["case_id"],))
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        for table in initial.TABLES:
            assert db.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT'),has_table_privilege(current_user,%s,'INSERT'),has_table_privilege(current_user,%s,'UPDATE'),has_table_privilege(current_user,%s,'DELETE')",
                ("aep." + table,) * 4,
            ).fetchone() == (True, False, False, False)
        assert db.execute(
            "SELECT has_table_privilege(current_user,'aep.case_messages','INSERT')"
        ).fetchone() == (True,)
        with pytest.raises(InsufficientPrivilege), db.transaction():
            initial.insert(db, "case_transitions", candidate["case_transitions"])
        intake.connections.scoped(db, protocol, project="foreign-project")
        for table in TABLES:
            assert db.execute(f"SELECT count(*) FROM aep.{table}").fetchone() == (0,)
    # Current invalidation and legitimate admission cursor changes remain legal.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE case_id=%s",
            (
                Jsonb({"admission_open": False, "recovery_generation": "new-current-epoch"}),
                created["case_id"],
            ),
        )
        db.execute(
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}','4') WHERE workflow_binding_id=%s",
            (created["workflow_binding_id"],),
        )
    assert snapshot(protocol, created) == saved


def test_two_owner_transactions_use_same_expected_head_and_rollback_preserves_seed(protocol):
    created = initialized(protocol)
    receipt = admit(protocol, created)
    candidate = message_rows(protocol, receipt)
    before = snapshot(protocol, created)
    with protocol.database.connect() as db:
        assert write(db, protocol, candidate)
        db.rollback()
    assert snapshot(protocol, created) == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: commit(protocol, copy.deepcopy(candidate)), range(2)))
    assert sorted(results) == [False, True]
    saved = snapshot(protocol, created)
    assert len(saved["case_messages"]) == 2 and len(saved["case_transitions"]) == 2
    initial.test_existing_approval_admission_still_updates_its_stream(protocol)
