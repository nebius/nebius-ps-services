"""Disposable SQL mechanics with synthetic records, not genuine original custody."""

from contextlib import contextmanager

import psycopg
import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase, binding
from tests.unit.test_domain_custody_close import plans, synthetic_records

from ai_support.db.current_source_registration import _NAMES
from ai_support.db.domain_current_custody_schema import verify_catalog, verify_predecessor
from ai_support.db.installation_schema import verify_application_catalog
from ai_support.deployment_control.allocation_current_custody_migration import (
    migrate_allocation_current_custody,
)
from ai_support.domain_budgets import custody_close_store as store
from ai_support.domain_budgets.c10_tail_storage import _capacity
from ai_support.domain_budgets.custody_close_migration import migrate_custody_close
from ai_support.domain_budgets.enrollment import _persist
from ai_support.domain_budgets.enrollment_guard import _enter
from ai_support.domain_budgets.enrollment_predecessor_schema import verify_migration_catalog
from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    EnrollmentError,
    decode,
    digest,
    encode,
)

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as actual:
        for domain in DOMAINS:
            with actual.connect(domain) as connection:
                selected = binding(actual, domain)
                connection.execute("SET LOCAL search_path=pg_catalog")
                if domain == "application_db":
                    migrate_allocation_current_custody(connection, selected)
                verify_predecessor(connection, selected)
                migrate_custody_close(connection, selected)
        yield actual


@contextmanager
def world(database, domain):
    with database.connect(domain) as connection:
        try:
            connection.execute("SET LOCAL search_path=pg_catalog")
            connection.execute("SET LOCAL lock_timeout='2s'")
            connection.execute("SET LOCAL statement_timeout='5s'")
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
            )
            _enter(connection, domain, synthetic_records(domain)[0].record["identity"])
            if domain == "application_db":
                for relation in _NAMES:
                    connection.execute("LOCK TABLE " + relation + " IN SHARE MODE")
            yield connection, binding(database, domain)
        finally:
            connection.rollback()


def persist(connection, domain, plan, *, head_only=False):
    if domain != "application_db" and not head_only:
        return _persist(connection, plan)
    raw = plan.head
    if domain == "application_db":
        values = (raw, *_capacity(raw))
        operation = plan.operation_or_none
        tails = plan.appended_tails
    else:
        capacity = plan.capacity
        values = (
            raw,
            capacity.source_rows,
            capacity.source_bytes,
            capacity.metadata_rows,
            capacity.metadata_bytes,
            capacity.reserved_rows,
            capacity.reserved_bytes,
        )
        operation = plan.operation
        tails = (plan.tail,)
    request = decode(operation)["request"]
    if request["action"] == "enroll":
        connection.execute(
            "INSERT INTO aep.domain_enrollment_head VALUES (true,%s,%s,%s,%s,%s,%s,%s)", values
        )
    else:
        connection.execute(
            "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s WHERE singleton",
            values,
        )
    if head_only:
        return
    connection.execute(
        "INSERT INTO aep.domain_enrollment_operations VALUES (%s,%s,%s)",
        (request["action"], request["operation_id"], operation),
    )
    for tail in tails:
        connection.execute(
            "INSERT INTO aep.domain_enrollment_tail VALUES (%s,%s)",
            (decode(tail)["sequence"], tail),
        )


def ready(connection, selected, *, sealed=True, enrolled=False):
    domain = selected["database_name"]
    _, raw, reservation, denial = synthetic_records(domain)
    ack = store.bind_local(connection, selected, raw)
    assert store.bind_local(connection, selected, raw) == ack
    if sealed:
        seal = store.seal_local(connection, selected, reservation)
        assert store.seal_local(connection, selected, reservation) == seal
    if enrolled:
        persist(connection, domain, plans(domain)[0])
    return raw, reservation, denial


@pytest.mark.parametrize("domain", DOMAINS)
def test_current_migration_replay_and_old_catalog_refusal(database, domain):
    with world(database, domain) as (connection, selected):
        migrate_custody_close(connection, selected)
        verify_catalog(connection, selected)
        with pytest.raises((ValueError, EnrollmentError)):
            (
                verify_application_catalog
                if domain == "application_db"
                else verify_migration_catalog
            )(connection, selected)


@pytest.mark.parametrize("domain", DOMAINS)
def test_enroll_close_exact_replay_and_independent_readback(database, domain):
    with world(database, domain) as (connection, selected):
        raw, reservation, denial = ready(connection, selected, enrolled=True)
        before = store.read_local(connection, selected)
        assert store.retain_denial(connection, selected, denial) == denial
        assert store.retain_denial(connection, selected, denial) == denial
        persist(connection, domain, plans(domain)[1])
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
        assert store.read_local(connection, selected) == (raw, before[1], denial)
        assert store.seal_local(connection, selected, reservation) == before[1]
        assert connection.execute(
            "SELECT count(*) FROM aep.domain_enrollment_operations"
        ).fetchone() == (2,)
        assert connection.execute("SELECT count(*) FROM aep.domain_current_binding").fetchone() == (
            1,
        )


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "stage", ("unbound", "unsealed", "close_without_denial", "head_only_close")
)
def test_missing_custody_or_incomplete_close_refused(database, domain, stage):
    with world(database, domain) as (connection, selected):
        if stage != "unbound":
            _, _, denial = ready(
                connection,
                selected,
                sealed=stage != "unsealed",
                enrolled=stage in ("close_without_denial", "head_only_close"),
            )
            if stage == "head_only_close":
                store.retain_denial(connection, selected, denial)
        with pytest.raises(psycopg.Error):
            persist(
                connection,
                domain,
                plans(domain)[1 if stage in ("close_without_denial", "head_only_close") else 0],
                head_only=stage == "head_only_close",
            )
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("kind", ("binding", "seal", "denial"))
@pytest.mark.parametrize("mutation", ("whitespace", "foreign", "extra"))
def test_direct_sql_foreign_and_noncanonical_originals_refused(database, domain, kind, mutation):
    with world(database, domain) as (connection, selected):
        _, raw, reservation, denial = synthetic_records(domain)
        seal = store.prepare_seal(raw, reservation)
        target = dict(binding=raw, seal=seal, denial=denial)[kind]
        value = decode(target, store.LIMIT)
        if mutation == "extra":
            value["extra"] = True
        if mutation == "foreign":
            if kind == "binding":
                value["domain"] = "foreign_db"
            elif kind == "seal":
                value["reservation"]["bindings"][domain] = "0" * 64
            else:
                value["reservation_sha256"] = "0" * 64
        candidate = b" " + target if mutation == "whitespace" else encode(value, store.LIMIT)
        if kind != "binding":
            ready(connection, selected, sealed=kind == "denial", enrolled=kind == "denial")
        with pytest.raises(psycopg.Error):
            if kind == "binding":
                connection.execute(
                    "INSERT INTO aep.domain_current_binding VALUES(true,%s,%s,NULL,NULL)",
                    (candidate, digest(candidate)),
                )
            elif kind == "seal":
                connection.execute(
                    "UPDATE aep.domain_current_binding SET seal=%s,seal_sha256=%s",
                    (candidate, digest(candidate)),
                )
            else:
                connection.execute(
                    "INSERT INTO aep.domain_current_denial VALUES(true,%s,%s)",
                    (candidate, digest(candidate)),
                )


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "statement",
    (
        "ALTER TABLE aep.domain_current_binding NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.domain_current_binding ALTER COLUMN original DROP NOT NULL",
        "ALTER TABLE aep.domain_current_denial DISABLE TRIGGER current_custody",
        "ALTER TABLE aep.domain_enrollment_head DISABLE TRIGGER current_custody_complete",
        "ALTER FUNCTION aep.domain_current_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.domain_current_command(jsonb) SET search_path=public",
        "GRANT SELECT ON aep.domain_current_binding TO PUBLIC",
        "CREATE INDEX foreign_index ON aep.domain_current_binding(original_sha256)",
        "ALTER TABLE aep.domain_current_binding DROP CONSTRAINT domain_current_binding_check3",
        "ALTER POLICY original_owner ON aep.domain_current_denial USING (true) WITH CHECK(true)",
        "GRANT SELECT(original) ON aep.domain_current_binding TO PUBLIC",
    ),
)
def test_frozen_catalog_refuses_drift(database, domain, statement):
    with world(database, domain) as (connection, selected):
        connection.execute(statement)
        with pytest.raises(EnrollmentError, match="domain_current_catalog"):
            verify_catalog(connection, selected)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE aep.domain_current_binding SET seal=seal",
        "DELETE FROM aep.domain_current_binding",
        "TRUNCATE aep.domain_current_binding",
        "UPDATE aep.domain_current_denial SET record=record",
    ),
)
def test_local_records_are_immutable(database, domain, statement):
    with world(database, domain) as (connection, selected):
        _, _, denial = ready(connection, selected, enrolled=True)
        store.retain_denial(connection, selected, denial)
        with pytest.raises(psycopg.Error):
            connection.execute(statement)


@pytest.mark.parametrize("domain", DOMAINS)
def test_closed_encoders_match_python_oracle(database, domain):
    with world(database, domain) as (connection, _):
        purpose, raw, reservation, denial = synthetic_records(domain)
        for name, original in (
            ("binding_bytes", raw),
            ("reservation", reservation),
            ("seal_bytes", store.prepare_seal(raw, reservation)),
            ("denial_bytes", denial),
            ("original", encode(decode(raw, store.LIMIT)["domain_original"])),
            ("authority", purpose.canonical_bytes),
            ("command", encode(decode(denial, store.LIMIT)["command"])),
        ):
            assert connection.execute(
                sql.SQL("SELECT aep.{}(%s::jsonb)").format(
                    sql.Identifier("domain_current_" + name)
                ),
                (original.decode(),),
            ).fetchone() == (original,)
        assert connection.execute("SELECT aep.domain_current_ack(%s)", (raw,)).fetchone() == (
            store.acknowledgment(raw),
        )


@pytest.mark.parametrize("domain", DOMAINS)
def test_orphan_enrollment_operation_cannot_commit(database, domain):
    with world(database, domain) as (connection, selected):
        ready(connection, selected)
        first, _ = plans(domain)
        raw = first.operation_or_none if domain == "application_db" else first.operation
        request = decode(raw)["request"]
        with pytest.raises(psycopg.Error):
            connection.execute(
                "INSERT INTO aep.domain_enrollment_operations VALUES (%s,%s,%s)",
                (request["action"], request["operation_id"], raw),
            )
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("domain", DOMAINS)
def test_runtime_cannot_read_or_write_custody(database, domain):
    with database.connect(domain, runtime=True) as connection:
        with pytest.raises(psycopg.Error):
            connection.execute("SELECT * FROM aep.domain_current_binding")
        connection.rollback()
        with pytest.raises(psycopg.Error):
            connection.execute("INSERT INTO aep.domain_current_denial VALUES(true,'x','x')")


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "field", ("expected_revision", "expected_fence", "authority_sha256", "enrollment_id")
)
def test_stale_or_foreign_denial_does_not_close(database, domain, field):
    with world(database, domain) as (connection, selected):
        _, _, raw = ready(connection, selected, enrolled=True)
        value = decode(raw, store.LIMIT)
        value["command"][field] = (
            2
            if field.startswith("expected_")
            else ("0" * 64 if field.endswith("sha256") else "foreign")
        )
        candidate = encode(value, store.LIMIT)
        with pytest.raises(psycopg.Error):
            connection.execute(
                "INSERT INTO aep.domain_current_denial VALUES(true,%s,%s)",
                (candidate, digest(candidate)),
            )


@pytest.mark.parametrize("domain", DOMAINS)
def test_original_binding_cannot_be_replaced(database, domain):
    with world(database, domain) as (connection, selected):
        raw, _, _ = ready(connection, selected, sealed=False)
        value = decode(raw, store.LIMIT)
        value["authority_sha256"] = "0" * 64
        changed = encode(value, store.LIMIT)
        with pytest.raises(EnrollmentError, match="domain_current_conflict"):
            store.bind_local(connection, selected, changed)
        with pytest.raises(psycopg.Error):
            connection.execute(
                "UPDATE aep.domain_current_binding SET original=%s,original_sha256=%s",
                (changed, digest(changed)),
            )


def test_actual_commit_rollback_and_independent_original_readbacks():
    # A separate fixture avoids shared committed state across other controls.
    with OwnedDatabase() as actual:
        for domain in DOMAINS:
            selected = binding(actual, domain)
            with actual.connect(domain) as connection:
                connection.execute("SET LOCAL search_path=pg_catalog")
                if domain == "application_db":
                    migrate_allocation_current_custody(connection, selected)
                migrate_custody_close(connection, selected)
            # The real COMMIT fails, and a different observation transaction sees
            # none of the attempted local or enrollment rows.
            with world(actual, domain) as (connection, selected):
                _, _, denial = ready(connection, selected, enrolled=True)
                store.retain_denial(connection, selected, denial)
                persist(connection, domain, plans(domain)[1], head_only=True)
                with pytest.raises(psycopg.Error):
                    connection.commit()
            for table in (
                "domain_current_binding",
                "domain_current_denial",
                "domain_enrollment_head",
                "domain_enrollment_operations",
                "domain_enrollment_tail",
            ):
                assert actual.observe("SELECT count(*) FROM aep." + table, domain=domain) == [(0,)]
            with world(actual, domain) as (connection, selected):
                raw, reservation, denial = ready(connection, selected, enrolled=True)
                store.retain_denial(connection, selected, denial)
                final = plans(domain)[1]
                persist(connection, domain, final)
                seal = store.read_local(connection, selected)[1]
                connection.commit()
            assert actual.observe(
                "SELECT original,seal FROM aep.domain_current_binding", domain=domain
            ) == [(raw, seal)]
            assert actual.observe(
                "SELECT record FROM aep.domain_current_denial", domain=domain
            ) == [(denial,)]
            assert actual.observe(
                "SELECT record FROM aep.domain_enrollment_head", domain=domain
            ) == [(final.head,)]
            with world(actual, domain) as (connection, selected):
                assert store.read_local(connection, selected) == (raw, seal, denial)
                assert store.seal_local(connection, selected, reservation) == seal
                assert store.retain_denial(connection, selected, denial) == denial
                connection.commit()
            assert actual.observe(
                "SELECT count(*) FROM aep.domain_enrollment_operations", domain=domain
            ) == [(2,)]


def test_existing_history_cannot_be_automatically_adopted():
    with OwnedDatabase() as actual:
        for domain in DOMAINS:
            selected = binding(actual, domain)
            with actual.connect(domain) as connection:
                connection.execute("SET LOCAL search_path=pg_catalog")
                if domain == "application_db":
                    migrate_allocation_current_custody(connection, selected)
            with world(actual, domain) as (connection, selected):
                first, _ = plans(domain)
                # Explicit synthetic predecessor transaction identity, required
                # by the unchanged M71 owner before its first source write.
                connection.execute("SELECT pg_current_xact_id()")
                persist(connection, domain, first)
                connection.commit()
            with actual.connect(domain) as connection:
                migrate_custody_close(connection, selected)
            with (
                world(actual, domain) as (connection, selected),
                pytest.raises(psycopg.Error, match="domain_current_no_adoption"),
            ):
                store.bind_local(connection, selected, synthetic_records(domain)[1])
            assert actual.observe(
                "SELECT record FROM aep.domain_enrollment_head", domain=domain
            ) == [(first.head,)]
            assert actual.observe(
                "SELECT count(*) FROM aep.domain_current_binding", domain=domain
            ) == [(0,)]


@pytest.mark.parametrize("domain", ("knowledge_db", "memory_db"))
@pytest.mark.parametrize("mutation", ("predecessor", "scope", "operation", "inventory", "reserves"))
def test_nonapp_terminal_tuple_rejects_foreign_preimage(database, domain, mutation):
    from dataclasses import replace

    with world(database, domain) as (connection, selected):
        _, _, denial = ready(connection, selected, enrolled=True)
        store.retain_denial(connection, selected, denial)
        final = plans(domain)[1]
        tail = decode(final.tail)
        operation = decode(final.operation)
        head = decode(final.head, 32768)
        if mutation == "predecessor":
            tail["predecessor_sha256"] = "0" * 64
        elif mutation == "scope":
            tail["scope_sha256"] = "0" * 64
        elif mutation == "operation":
            tail["receipt_body"]["operation_id"] = "other-operation"
            operation["receipt"]["operation_id"] = "other-operation"
        elif mutation == "inventory":
            tail["receipt_body"]["inventory_sha256"] = "0" * 64
            operation["receipt"]["inventory_sha256"] = "0" * 64
        else:
            head["close_reserved_rows"] = 1
        raw = encode(tail)
        head["tail_sha256"] = digest(raw)
        operation["receipt"]["tail_sha256"] = digest(raw)
        changed = replace(
            final,
            head=encode(head, 32768),
            tail=raw,
            operation=encode(operation),
            receipt=encode(operation["receipt"]),
        )
        with pytest.raises(psycopg.Error):
            persist(connection, domain, changed)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_application_close_tail_requires_exact_inventory(database):
    from dataclasses import replace

    domain = "application_db"
    with world(database, domain) as (connection, selected):
        _, _, denial = ready(connection, selected, enrolled=True)
        store.retain_denial(connection, selected, denial)
        final = plans(domain)[1]
        tail = decode(final.appended_tails[0])
        operation = decode(final.operation_or_none)
        head = decode(final.head, 32768)
        tail["body"]["inventory_sha256"] = "0" * 64
        raw = encode(tail)
        head["tail_sha256"] = digest(raw)
        operation["receipt"]["tail_sha256"] = digest(raw)
        changed = replace(
            final,
            head=encode(head, 32768),
            appended_tails=(raw,),
            operation_or_none=encode(operation),
            receipt=encode(operation["receipt"]),
        )
        with pytest.raises(psycopg.Error):
            persist(connection, domain, changed)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("domain", DOMAINS)
def test_partial_catalog_cannot_be_repaired_by_replay(database, domain):
    with world(database, domain) as (connection, selected):
        connection.execute("DROP TABLE aep.domain_current_denial")
        with pytest.raises(EnrollmentError, match="domain_current_partial_catalog"):
            migrate_custody_close(connection, selected)


@pytest.mark.parametrize("domain", DOMAINS)
def test_migration_waits_for_real_old_enrollment_guard(database, domain):
    from concurrent.futures import ThreadPoolExecutor

    def attempt():
        with (
            database.connect(domain) as connection,
            pytest.raises(psycopg.errors.LockNotAvailable),
        ):
            migrate_custody_close(connection, binding(database, domain))
        return True

    with database.connect(domain) as old_connection:
        old_connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('aep.domain.enrollment.v1',0))"
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(attempt).result(timeout=8) is True
    with world(database, domain) as (connection, selected):
        verify_catalog(connection, selected)


@pytest.mark.parametrize("value", (True, False, -1, 1.5, 9007199254740992, "1", None))
def test_closed_command_encoder_refuses_out_of_domain_numbers(database, value):
    import json

    with world(database, "knowledge_db") as (connection, _):
        command = decode(synthetic_records("knowledge_db")[3], store.LIMIT)["command"]
        command["expected_revision"] = value
        with pytest.raises(psycopg.Error):
            connection.execute(
                "SELECT aep.domain_current_command(%s::jsonb)", (json.dumps(command),)
            )


def test_fixed_renderer_unicode_and_safe_integer_boundaries(database):
    import json

    from ai_support.domain_budgets.enrollment_records import EnrollmentCommand

    with world(database, "knowledge_db") as (connection, _):
        raw = synthetic_records("knowledge_db")[1]
        value = decode(raw, store.LIMIT)
        value["identity"]["deployment_id"] = 'Unicode π 雪\n\t"\\\b\f\r'
        raw = encode(value, store.LIMIT)
        assert store.parse_binding(raw) == value
        assert connection.execute(
            "SELECT aep.domain_current_binding_bytes(%s::jsonb)", (raw.decode(),)
        ).fetchone() == (raw,)
        escaped = json.dumps(
            value, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode()
        assert escaped != raw
        with pytest.raises(psycopg.Error):
            connection.execute(
                "INSERT INTO aep.domain_current_binding VALUES(true,%s,%s,NULL,NULL)",
                (escaped, digest(escaped)),
            )
    with world(database, "knowledge_db") as (connection, _):
        command = decode(synthetic_records("knowledge_db")[3], store.LIMIT)["command"]
        command["enrollment_id"] = 'π\n"\\'
        for value in (1, 9007199254740991):
            command["expected_revision"] = value
            command["expected_fence"] = value
            raw = EnrollmentCommand(encode(command)).canonical_bytes
            assert connection.execute(
                "SELECT aep.domain_current_command(%s::jsonb)", (raw.decode(),)
            ).fetchone() == (raw,)


@pytest.mark.parametrize("domain", DOMAINS)
def test_initial_enrollment_head_digest_mismatch_refuses_commit(database, domain):
    from dataclasses import replace

    with world(database, domain) as (connection, selected):
        ready(connection, selected)
        initial = plans(domain)[0]
        value = decode(initial.head, 32768)
        value["tail_sha256"] = "0" * 64
        changed = replace(initial, head=encode(value, 32768))
        persist(connection, domain, changed)
        with pytest.raises(
            psycopg.errors.RaiseException, match="domain_current_enroll_correspondence"
        ):
            connection.commit()
    for table in (
        "domain_current_binding",
        "domain_enrollment_head",
        "domain_enrollment_operations",
        "domain_enrollment_tail",
    ):
        assert database.observe("SELECT count(*) FROM aep." + table, domain=domain) == [(0,)]


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "mutation",
    (
        "head_inventory",
        "receipt_request",
        "receipt_authority",
        "receipt_action",
        "receipt_identity",
        "tail_scope",
        "tail_inventory",
        "tail_before",
        "tail_revision",
        "tail_predecessor",
    ),
)
def test_initial_enrollment_tuple_is_complete(database, domain, mutation):
    from dataclasses import replace

    with world(database, domain) as (connection, selected):
        ready(connection, selected)
        initial = plans(domain)[0]
        app = domain == "application_db"
        head = decode(initial.head, 32768)
        operation = decode(initial.operation_or_none if app else initial.operation)
        tail = decode(initial.appended_tails[-1] if app else initial.tail)
        receipt = operation["receipt"]
        body = tail["body"] if app else tail["receipt_body"]
        if mutation == "head_inventory":
            head["inventory_sha256"] = "0" * 64
        elif mutation == "receipt_request":
            receipt["request_sha256"] = "0" * 64
        elif mutation == "receipt_authority":
            receipt["authority_sha256"] = "0" * 64
        elif mutation == "receipt_action":
            receipt["kind" if app else "action"] = "close"
        elif mutation == "receipt_identity":
            receipt["enrollment_id" if app else "operation_id"] = "foreign"
        elif mutation == "tail_scope":
            tail["authority_sha256" if app else "scope_sha256"] = "0" * 64
        elif mutation == "tail_inventory":
            body["inventory_sha256"] = "0" * 64
        elif mutation == "tail_before":
            body["before_revision"] = 1
        elif mutation == "tail_revision":
            body["revision"] = 2
        else:
            tail["predecessor_sha256"] = "0" * 64
        raw = encode(tail)
        head["tail_sha256"] = digest(raw)
        receipt["tail_sha256"] = digest(raw)
        common = dict(head=encode(head, 32768), receipt=encode(receipt))
        changed = (
            replace(initial, **common, operation_or_none=encode(operation), appended_tails=(raw,))
            if app
            else replace(initial, **common, operation=encode(operation), tail=raw)
        )
        with pytest.raises(psycopg.Error):
            persist(connection, domain, changed)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_application_initial_anchor_and_later_c10_progression_commit():
    from tests.unit.test_c10_tail_records import binding as c10_binding
    from tests.unit.test_c10_tail_transitions import History

    for initial_bindings in ((), (c10_binding(),)):
        with application_database() as actual:
            history = History(initial_bindings)
            initial = history.plan
            enrollment_tail = initial.appended_tails[-1]
            with world(actual, "application_db") as (connection, selected):
                _, _, denial = ready(connection, selected)
                persist(connection, "application_db", initial)
                connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
                connection.execute("SET CONSTRAINTS ALL DEFERRED")
                if not initial_bindings:
                    edges = [history.transition("bind"), history.transition("hold")]
                else:
                    edges = [history.transition("hold")]
                for edge in edges:
                    connection.execute(
                        "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s WHERE singleton",
                        (edge.head, *_capacity(edge.head)),
                    )
                    for raw in edge.appended_tails:
                        connection.execute(
                            "INSERT INTO aep.domain_enrollment_tail VALUES(%s,%s)",
                            (decode(raw)["sequence"], raw),
                        )
                    connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    connection.execute("SET CONSTRAINTS ALL DEFERRED")
                assert decode(history.plan.head, 32768)["tail_sha256"] != digest(enrollment_tail)
                assert history.plan.head != initial.head
                connection.commit()
            assert actual.observe("SELECT record FROM aep.domain_enrollment_head") == [
                (history.plan.head,)
            ]
            with world(actual, "application_db") as (connection, selected):
                store.retain_denial(connection, selected, denial)
                closed = history.close()
                persist(connection, "application_db", closed)
                connection.commit()
            assert actual.observe("SELECT record FROM aep.domain_enrollment_head") == [
                (closed.head,)
            ]
            assert actual.observe(
                "SELECT record FROM aep.domain_enrollment_operations WHERE action='enroll'"
            ) == [(initial.operation_or_none,)]


@contextmanager
def application_database():
    """One exact fixture owner for fresh current-Application commit controls."""
    with OwnedDatabase() as actual:
        selected = binding(actual, "application_db")
        with actual.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            migrate_allocation_current_custody(connection, selected)
            migrate_custody_close(connection, selected)
        yield actual


def persist_tail(connection, plan):
    """Persist an inert accepted-plan fixture through the actual SQL guards."""
    assert plan.operation_or_none is None
    connection.execute(
        "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s WHERE singleton",
        (plan.head, *_capacity(plan.head)),
    )
    for raw in plan.appended_tails:
        connection.execute(
            "INSERT INTO aep.domain_enrollment_tail VALUES(%s,%s)",
            (decode(raw)["sequence"], raw),
        )


@pytest.mark.parametrize("action", ("unknown", "complete", "revoke"))
def test_post_close_reconciliation_commits_and_original_close_replays(action):
    from tests.fixtures.domain_enrollment import command
    from tests.unit.test_c10_tail_records import binding as c10_binding
    from tests.unit.test_c10_tail_records import snapshot
    from tests.unit.test_c10_tail_transitions import History

    from ai_support.domain_budgets.c10_tail_transitions import plan_close

    history = History([c10_binding(snap=snapshot(state="claimed"))])
    initial = history.plan
    with application_database() as actual:
        with world(actual, "application_db") as (connection, selected):
            _, _, denial = ready(connection, selected)
            persist(connection, "application_db", initial)
            store.retain_denial(connection, selected, denial)
            closed = history.close()
            persist(connection, "application_db", closed)
            connection.commit()
        with world(actual, "application_db") as (connection, selected):
            edge = history.transition(action, completion_rows=1 if action == "complete" else 0)
            persist_tail(connection, edge)
            connection.commit()
        assert actual.observe("SELECT record FROM aep.domain_enrollment_head") == [(edge.head,)]
        assert actual.observe("SELECT record FROM aep.domain_current_denial") == [(denial,)]
        retained = actual.observe(
            "SELECT record FROM aep.domain_enrollment_operations WHERE action='close'"
        )[0][0]
        assert retained == closed.operation_or_none
        replay = plan_close(
            authority=history.authority,
            operations=history.operations,
            tails=history.tails,
            command=command(history.authority, "close"),
            head=edge.head,
            tail_anchor=history.tails[-1],
            retained_close_operation=retained,
        )
        assert replay.replay and replay.head == edge.head and replay.receipt == closed.receipt
        assert replay.appended_tails == () and replay.operation_or_none is None
        with world(actual, "application_db") as (connection, selected):
            assert store.retain_denial(connection, selected, denial) == denial
            assert store.read_local(connection, selected)[2] == denial
            connection.commit()


@pytest.mark.parametrize("kind", ("probe", "activate"))
def test_post_close_source_refusal_commits_with_retained_close_anchor(kind):
    from tests.unit.test_c10_tail_transitions import History
    from tests.unit.test_source_tail_records import admission
    from tests.unit.test_source_tail_transitions import plan_request, refusal, source_step

    if kind == "activate":
        from tests.unit.test_publication_source_records import admission
        from tests.unit.test_publication_source_records import planned as plan_request

    history = History()
    initial = history.plan
    first = admission()
    second = plan_request(first)
    edges = [source_step(history, first), source_step(history, second)]
    with application_database() as actual:
        with world(actual, "application_db") as (connection, selected):
            _, _, denial = ready(connection, selected)
            persist(connection, "application_db", initial)
            for edge in edges:
                persist_tail(connection, edge)
            store.retain_denial(connection, selected, denial)
            closed = history.close()
            persist(connection, "application_db", closed)
            connection.commit()
        with world(actual, "application_db") as (connection, selected):
            refused = source_step(history, refusal(second))
            persist_tail(connection, refused)
            connection.commit()
        assert actual.observe("SELECT record FROM aep.domain_enrollment_head") == [(refused.head,)]
        assert actual.observe(
            "SELECT record FROM aep.domain_enrollment_operations WHERE action='close'"
        ) == [(closed.operation_or_none,)]
        assert actual.observe("SELECT record FROM aep.domain_current_denial") == [(denial,)]


def altered_tail(plan, change):
    """Deliberately corrupt a detached fixture while retaining SQL head correspondence."""
    from dataclasses import replace

    tail = decode(plan.appended_tails[0])
    change(tail)
    raw = encode(tail)
    head = decode(plan.head, 32768)
    head["tail_sha256"] = digest(raw)
    return replace(plan, head=encode(head, 32768), appended_tails=(raw,))


@pytest.mark.parametrize(
    "mutation",
    (
        "bind",
        "hold",
        "claim",
        "grant",
        "predecessor",
        "grant_predecessor",
        "close_replay_tail",
        "revoked_complete",
        "revision",
        "fence",
    ),
)
def test_post_close_invalid_c10_progression_cannot_commit(database, mutation):
    from tests.unit.test_c10_tail_records import binding as c10_binding
    from tests.unit.test_c10_tail_records import snapshot
    from tests.unit.test_c10_tail_transitions import History

    history = History(
        [c10_binding(snap=snapshot(state="claimed", revoked=mutation == "revoked_complete"))]
    )
    initial = history.plan
    with world(database, "application_db") as (connection, selected):
        _, _, denial = ready(connection, selected)
        persist(connection, "application_db", initial)
        store.retain_denial(connection, selected, denial)
        closed = history.close()
        persist(connection, "application_db", closed)
        edge = history.transition("unknown")

        def change(tail):
            request = tail["body"]["request"]
            if mutation in ("bind", "hold", "claim"):
                request["transition"] = mutation
            elif mutation == "grant":
                request["identity"]["verification_id"] = "foreign"
            elif mutation == "predecessor":
                tail["predecessor_sha256"] = "0" * 64
            elif mutation == "grant_predecessor":
                tail["body"]["previous_grant_tail_sha256"] = "0" * 64
            elif mutation == "close_replay_tail":
                sequence = tail["sequence"]
                tail.update(decode(closed.appended_tails[0]))
                tail["sequence"] = sequence
                tail["predecessor_sha256"] = digest(closed.appended_tails[0])
            elif mutation == "revoked_complete":
                request["transition"] = "complete"
                request["after"]["state"] = "completed"
                request["after"]["completion_terminal_revision"] = request["after"][
                    "reservation_revision"
                ]

        edge = altered_tail(edge, change)
        if mutation in ("revision", "fence"):
            from dataclasses import replace

            head = decode(edge.head, 32768)
            head[mutation] += 1
            # Raw values reach SQL rather than the Python capacity parser.
            edge = replace(edge, head=encode(head, 32768))
            with pytest.raises(psycopg.Error):
                connection.execute("UPDATE aep.domain_enrollment_head SET record=%s", (edge.head,))
        else:
            with pytest.raises(psycopg.Error):
                persist_tail(connection, edge)
                connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize(
    "mutation",
    (
        "sequence",
        "digest",
        "request",
        "source_rows",
        "source_bytes",
        "source_rows_later",
        "source_bytes_later",
    ),
)
def test_close_operation_anchor_tampering_refused(database, mutation):
    from dataclasses import replace

    from tests.unit.test_c10_tail_records import binding as c10_binding
    from tests.unit.test_c10_tail_records import snapshot
    from tests.unit.test_c10_tail_transitions import History

    history = History([c10_binding(snap=snapshot(state="claimed"))])
    initial = history.plan
    with world(database, "application_db") as (connection, selected):
        _, _, denial = ready(connection, selected)
        persist(connection, "application_db", initial)
        store.retain_denial(connection, selected, denial)
        closed = history.close()
        operation = decode(closed.operation_or_none)
        if mutation == "sequence":
            operation["receipt"]["sequence"] -= 1
        elif mutation == "digest":
            operation["receipt"]["tail_sha256"] = "0" * 64
        elif mutation == "request":
            operation["receipt"]["request_sha256"] = "0" * 64
        else:
            field = mutation.removesuffix("_later")
            closed = altered_tail(
                closed, lambda tail: tail["body"].__setitem__(field, tail["body"][field] + 1)
            )
            operation["receipt"]["tail_sha256"] = digest(closed.appended_tails[0])
        closed = replace(closed, operation_or_none=encode(operation))
        with pytest.raises(psycopg.Error):
            persist(connection, "application_db", closed)
            if mutation.endswith("_later"):
                later = altered_tail(
                    history.transition("unknown"),
                    lambda tail: tail.__setitem__(
                        "predecessor_sha256", digest(closed.appended_tails[0])
                    ),
                )
                persist_tail(connection, later)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("mutation", ("admit", "plan", "predecessor", "phase", "claim"))
def test_post_close_source_refusal_prerequisites_cannot_be_bypassed(database, mutation):
    from tests.unit.test_c10_tail_records import binding as c10_binding
    from tests.unit.test_c10_tail_records import snapshot
    from tests.unit.test_c10_tail_transitions import History
    from tests.unit.test_source_tail_records import admission
    from tests.unit.test_source_tail_transitions import plan_request, refusal, source_step

    history = History([c10_binding(snap=snapshot(state="claimed"))] if mutation == "claim" else ())
    initial = history.plan
    first = admission()
    second = plan_request(first)
    edges = [source_step(history, first), source_step(history, second)]
    with world(database, "application_db") as (connection, selected):
        _, _, denial = ready(connection, selected)
        persist(connection, "application_db", initial)
        for edge in edges:
            persist_tail(connection, edge)
        store.retain_denial(connection, selected, denial)
        persist(connection, "application_db", history.close())
        if mutation == "claim":
            with pytest.raises(EnrollmentError):
                source_step(history, refusal(second))
            # Build an inert refused tail from a matching no-grant history, then
            # graft only its request/body onto the actual claimed-grant chain.
            other = History()
            source_step(other, first)
            source_step(other, second)
            other.close()
            body = decode(source_step(other, refusal(second)).appended_tails[0])["body"]
            body["previous_source_tail_sha256"] = digest(edges[-1].appended_tails[0])
            body["request"]["source_before_sha256"] = history.head["source_sha256"]
            edge = history.transition("unknown")
            edge = altered_tail(edge, lambda tail: tail.update(kind="source", body=body))
        else:
            edge = source_step(history, refusal(second))

            def change(tail):
                request = tail["body"]["request"]
                if mutation in ("admit", "plan"):
                    request["transition"] = mutation
                elif mutation == "predecessor":
                    tail["body"]["previous_source_tail_sha256"] = "0" * 64
                else:
                    request["after"]["phase"] = "planned"

            edge = altered_tail(edge, change)
        with pytest.raises(psycopg.Error):
            persist_tail(connection, edge)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
