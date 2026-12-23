"""Local signed-login/draft producers and fixture SQL; no provider/runtime proof."""

import hashlib
import importlib
import json
import math
import os
import random
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.integration.backend import test_model_qualification as operations
from tests.integration.backend import test_project_model_configurations as models
from tests.unit.test_model_defaults import selection, update

from ai_support.contracts import canonical_json
from ai_support.db.migrate import migrate
from ai_support.model_defaults_migration import TABLES, verify_schema

pytestmark = pytest.mark.local_network
PROTECTED_FILE = models.fixture.protected_file


def evidence(value):
    directory = os.environ.get("AEP_DEFAULTS_EVIDENCE")
    if directory:
        with (Path(directory) / "resources.jsonl").open("a") as output:
            output.write(json.dumps(value, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def database(request):
    predecessor = getattr(request, "param", 66)
    resource = models.fixture.DatabaseFixture()
    evidence({"kind": "database_planned", "owner": resource.owner})
    try:
        # Declared historical fixture setup executes the unchanged inventory
        # prefix. Restore the real current dispatcher before the product trial.
        with pytest.MonkeyPatch.context() as setup:
            if predecessor < 66:
                from ai_support.db.migration_inventory import application_inventory

                def historical_prefix(connection, ledger, binding):
                    for unit in application_inventory()[:predecessor]:
                        module, name = unit.entrypoint.split(":")
                        getattr(importlib.import_module(module), name)(
                            connection, ledger, binding["runtime_role"]
                        )
                    assert connection.execute(
                        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
                    ).fetchall() == [(n,) for n in range(1, predecessor + 1)]

                setup.setattr(
                    importlib.import_module("ai_support.db.migrate"),
                    "migrate_application",
                    historical_prefix,
                )
            resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
                "fixture_predecessor": predecessor,
            }
        )
        yield resource
    finally:
        resource.close()
        evidence({"kind": "database_closed", "owner": resource.owner})


@pytest.fixture
def protocol(database, monkeypatch, request):
    generator = models.protocol.__wrapped__(database, monkeypatch, request)
    resource = next(generator)
    directory = str(resource.directory)
    evidence({"kind": "protocol", "directory": directory})
    try:
        yield resource
    finally:
        with pytest.raises(StopIteration):
            next(generator)
        evidence(
            {
                "kind": "protocol_closed",
                "directory": directory,
                "absent": not Path(directory).exists(),
            }
        )


def path(protocol):
    return protocol.base.replace("model-configurations", "agent-defaults")


def save(protocol, value=None, headers=None):
    return models.post(protocol, path(protocol), update() if value is None else value, headers)


def draft(protocol, purpose="general"):
    response = models.create(protocol, purpose=purpose)
    assert response.status_code == 200, response.status_code
    assert response.json()["state"] == "draft"
    return response.json()


def counts(protocol):
    result = {
        table: protocol.database.observe(
            "SELECT count(*) FROM aep."
            + table
            + " WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )[0][0]
        for table in TABLES
    }
    result["receipts"] = protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s "
        "AND operation='set_project_agent_defaults'",
        (protocol.tenant,),
    )[0][0]
    return result


def test_absent_get_is_read_only_and_all_null_is_an_explicit_revision(protocol):
    before = counts(protocol)
    assert before == dict.fromkeys((*TABLES, "receipts"), 0)
    assert protocol.client.get(path(protocol)).status_code == 404
    assert protocol.client.get(path(protocol) + "?limit=10").status_code == 400
    assert counts(protocol) == before
    created = save(protocol)
    assert created.status_code == 200
    assert created.json()["revision"] == 1
    assert created.json()["purpose_defaults"] == update()["purpose_defaults"]
    after = counts(protocol)
    assert after == {TABLES[0]: 1, TABLES[1]: 8, TABLES[2]: 1, "receipts": 1}
    assert protocol.client.get(path(protocol)).json() == created.json()
    assert counts(protocol) == after


def test_genuine_draft_pins_complete_replacement_and_exact_original_replay(protocol):
    original = draft(protocol)
    value = update()
    value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    value["purpose_defaults"]["general"]["settings"]["temperature"] = 0.5
    headers = protocol.headers(protocol.session)
    first = save(protocol, value, headers)
    assert first.status_code == 200
    pinned = protocol.database.observe(
        "SELECT configuration_id,configuration_revision,candidate_digest FROM "
        "aep.project_agent_default_members WHERE tenant_id=%s AND purpose='general'",
        (protocol.tenant,),
    )
    assert pinned == [
        (original["configuration_id"], original["revision"], original["candidate_digest"])
    ]
    second = save(protocol, update(1))
    assert second.status_code == 200 and second.json()["revision"] == 2
    assert second.json()["purpose_defaults"]["general"] is None
    before = counts(protocol)
    replay = save(protocol, value, headers)
    assert replay.status_code == 200 and replay.content == first.content
    for header in ("location", "idempotency-key-expires-at"):
        assert replay.headers[header] == first.headers[header]
    assert counts(protocol) == before
    assert protocol.client.get(path(protocol)).json() == second.json()
    stored = protocol.database.observe(
        "SELECT revision,previous_revision,record_bytes,record_sha256,author_principal_id,"
        "tenant_authorization_revision,project_authorization_revision,principal_authorization_revision "
        "FROM aep.project_agent_default_revisions WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    assert [row[:2] for row in stored] == [(1, None), (2, 1)]
    assert bytes(stored[0][2]) == canonical_json(first.json())
    assert bytes(stored[1][2]) == canonical_json(second.json())
    assert all(type(row[index]) is int for row in stored for index in (5, 6, 7))


@pytest.mark.parametrize("existing", [False, True])
def test_concurrent_first_or_update_cas_has_one_winner_and_no_orphans(protocol, existing):
    if existing:
        assert save(protocol).status_code == 200
    value = update(int(existing))
    headers = [protocol.headers(protocol.session), protocol.headers(protocol.session)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(lambda h: save(protocol, value, h), headers))
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    revisions = 2 if existing else 1
    assert counts(protocol) == {
        TABLES[0]: revisions,
        TABLES[1]: 8 * revisions,
        TABLES[2]: 1,
        "receipts": revisions,
    }


def test_changed_body_expiry_and_revoked_replay_keep_original_effects(protocol):
    headers = protocol.headers(protocol.session)
    first = save(protocol, headers=headers)
    assert first.status_code == 200
    before = counts(protocol)
    assert save(protocol, update(1), headers).status_code == 409
    with protocol.database.connect() as db:
        models.scoped(db, protocol)
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' "
            "WHERE tenant_id=%s AND operation='set_project_agent_defaults'",
            (protocol.tenant,),
        )
    expired = save(protocol, headers=headers)
    assert expired.status_code == 410 and expired.headers["location"] == first.headers["location"]
    models.grant(protocol, "user")
    models.revoke(protocol, "model-administrator")
    assert save(protocol, headers=headers).status_code == 403
    assert counts(protocol) == before


@pytest.mark.parametrize("revision", [True, False, 0.0, 1.0, 1.5, -1, 9007199254740992])
def test_invalid_wire_revision_is_refused_even_with_a_matching_retry_key(protocol, revision):
    headers = protocol.headers(protocol.session)
    assert save(protocol, headers=headers).status_code == 200
    before = counts(protocol)
    # The shared strict JSON parser refuses integers outside canonical safe
    # precision before schema validation; exact-type failures reach the schema.
    expected = 400 if revision == 9007199254740992 else 422
    assert save(protocol, update(revision), headers).status_code == expected
    assert counts(protocol) == before


def test_duplicate_fields_closed_shape_transport_and_body_boundaries(protocol):
    headers = {**protocol.headers(protocol.session), "Content-Type": "application/json"}
    raw = json.dumps(update()).encode()
    duplicate = raw.replace(
        b'"expected_revision": 0', b'"expected_revision": 0,"expected_revision": 0'
    )
    assert (
        protocol.client.post(path(protocol), content=duplicate, headers=headers).status_code == 400
    )
    extra = {**update(), "client_request_id": "not-a-retry-key"}
    assert save(protocol, extra).status_code == 422
    assert (
        protocol.client.post(
            path(protocol), content=raw + b" " * (65537 - len(raw)), headers=headers
        ).status_code
        == 413
    )
    assert (
        save(protocol, headers={**headers, "Origin": "https://foreign.invalid"}).status_code == 403
    )
    assert save(protocol, headers={**headers, "X-CSRF-Token": "wrong"}).status_code == 403
    assert (
        save(protocol, headers={**headers, "X-AEP-Contract-Identity": "0" * 64}).status_code == 409
    )
    assert counts(protocol) == dict.fromkeys((*TABLES, "receipts"), 0)


@pytest.mark.parametrize("case", ["missing", "wrong-purpose", "disabled"])
def test_reference_denials_have_no_defaults_effects(protocol, case):
    identity = "missing-draft"
    if case != "missing":
        original = draft(protocol, "code" if case == "wrong-purpose" else "general")
        identity = original["configuration_id"]
        if case == "disabled":
            response = operations.post(protocol, original, "disable")
            assert response.status_code == 202
    value = update()
    value["purpose_defaults"]["general"] = selection(identity)
    assert save(protocol, value).status_code == (409 if case == "disabled" else 404)
    assert counts(protocol) == dict.fromkeys((*TABLES, "receipts"), 0)


def test_actual_foreign_draft_is_concealed(protocol, database):
    with pytest.MonkeyPatch.context() as setup:
        setup.setattr(models.fixture, "protected_file", PROTECTED_FILE)
        generator = models.protocol.__wrapped__(database, setup, SimpleNamespace(param=True))
        foreign = next(generator)
        directory = str(foreign.directory)
        evidence({"kind": "protocol", "directory": directory})
        try:
            original = draft(foreign)
        finally:
            with pytest.raises(StopIteration):
                next(generator)
            evidence(
                {
                    "kind": "protocol_closed",
                    "directory": directory,
                    "absent": not Path(directory).exists(),
                }
            )
    value = update()
    value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    assert save(protocol, value).status_code == 404
    assert counts(protocol) == dict.fromkeys((*TABLES, "receipts"), 0)


@pytest.mark.parametrize("fault", ["raise", "omit-member"])
def test_declared_insert_fault_rolls_back_header_members_head_and_receipt(protocol, fault):
    action = (
        "RAISE EXCEPTION 'declared defaults fixture fault';" if fault == "raise" else "RETURN NULL;"
    )
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.defaults_fixture_fault() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN IF NEW.purpose='review' THEN " + action + " END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER defaults_fixture_fault BEFORE INSERT ON aep.project_agent_default_members "
            "FOR EACH ROW EXECUTE FUNCTION aep.defaults_fixture_fault()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert save(protocol, headers=headers).status_code == 500
        assert counts(protocol) == dict.fromkeys((*TABLES, "receipts"), 0)
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER defaults_fixture_fault ON aep.project_agent_default_members")
            db.execute("DROP FUNCTION aep.defaults_fixture_fault()")
    assert save(protocol, headers=headers).status_code == 200


@pytest.mark.parametrize("lock", ["defaults", "model"])
def test_current_role_revocation_during_actual_lock_wait_refuses_commit(protocol, lock):
    value = update()
    original = draft(protocol) if lock == "model" else None
    if original is not None:
        value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    models.grant(protocol, "user")  # Preserve project visibility after manage revocation.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            models.scoped(blocker, protocol)
            if original is None:
                blocker.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (
                        json.dumps(
                            ("aep.project-agent-defaults.v1", protocol.tenant, protocol.project)
                        ),
                    ),
                )
            else:
                blocker.execute(
                    "SELECT revision FROM aep.project_model_configurations WHERE "
                    "tenant_id=%s AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
                    (protocol.tenant, protocol.project, original["configuration_id"]),
                ).fetchone()
            pending = pool.submit(save, protocol, value)
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                # Declared fixture-authority mutation during the observed wait.
                models.revoke(protocol, "model-administrator")
                assert not pending.done()
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 403
    assert counts(protocol) == dict.fromkeys((*TABLES, "receipts"), 0)


def test_strict_nested_integer_and_stale_cas_leave_original_unchanged(protocol):
    original = draft(protocol)
    value = update()
    value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    value["purpose_defaults"]["general"]["settings"]["max_output_tokens"] = 100
    headers = protocol.headers(protocol.session)
    first = save(protocol, value, headers)
    assert first.status_code == 200
    value["purpose_defaults"]["general"]["settings"]["max_output_tokens"] = 100.0
    assert save(protocol, value, headers).status_code == 422
    assert save(protocol, update()).status_code == 409
    assert save(protocol, update(9007199254740991)).status_code == 409
    assert protocol.client.get(path(protocol)).json() == first.json()
    assert counts(protocol) == {TABLES[0]: 1, TABLES[1]: 8, TABLES[2]: 1, "receipts": 1}


@pytest.mark.parametrize(
    "tamper",
    [
        "policy",
        "column-grant",
        "trigger",
        "conditional-trigger",
        "foreign-key",
        "function-grant",
        "canonical-precision",
        "canonical-public",
    ],
)
def test_installation_postconditions_refuse_weakened_storage_owners(protocol, tamper):
    runtime = protocol.database.bindings["application"]["runtime_role"]
    with protocol.database.connect() as db:
        if tamper == "policy":
            db.execute(
                "ALTER POLICY scoped ON aep.project_agent_default_heads USING (true) WITH CHECK (true)"
            )
        elif tamper == "column-grant":
            db.execute(
                sql.SQL("GRANT UPDATE(tenant_id) ON aep.project_agent_default_heads TO {}").format(
                    sql.Identifier(runtime)
                )
            )
        elif tamper == "trigger":
            db.execute(
                "ALTER TABLE aep.project_agent_default_heads DISABLE TRIGGER project_default_guard"
            )
        elif tamper == "conditional-trigger":
            db.execute("DROP TRIGGER project_default_guard ON aep.project_agent_default_heads")
            db.execute(
                "CREATE TRIGGER project_default_guard BEFORE INSERT OR UPDATE ON aep.project_agent_default_heads FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.project_default_head_guard()"
            )
        elif tamper == "foreign-key":
            name = db.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid='aep.project_agent_default_members'::regclass AND confrelid='aep.project_model_revisions'::regclass"
            ).fetchone()[0]
            db.execute(
                sql.SQL("ALTER TABLE aep.project_agent_default_members DROP CONSTRAINT {}").format(
                    sql.Identifier(name)
                )
            )
        elif tamper == "canonical-precision":
            db.execute(
                "ALTER FUNCTION aep.project_default_canonical_record(jsonb) SET extra_float_digits=0"
            )
        elif tamper == "canonical-public":
            db.execute(
                "GRANT EXECUTE ON FUNCTION aep.project_default_canonical_record(jsonb) TO PUBLIC"
            )
        else:
            db.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION aep.project_default_immutable() TO {}").format(
                    sql.Identifier(runtime)
                )
            )
        with pytest.raises(ValueError, match="model_defaults_schema"):
            verify_schema(db, runtime)
        db.rollback()
    # Rollback also undoes this fixture connection's SET ROLE; reconnect through
    # its supported owner path before checking the restored catalog.
    with protocol.database.connect() as db:
        verify_schema(db, runtime)


def test_scoped_foreign_keys_immutable_history_and_runtime_privileges(protocol):
    original = draft(protocol)
    value = update()
    value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    assert save(protocol, value).status_code == 200
    with protocol.database.connect(runtime=True) as db:
        models.scoped(db, protocol, "unselected-project")
        for table in TABLES:
            assert db.execute("SELECT count(*) FROM aep." + table).fetchone() == (0,)
    for query in (
        "UPDATE aep.project_agent_default_revisions SET request_digest=repeat('0',64)",
        "DELETE FROM aep.project_agent_default_members",
        "DELETE FROM aep.project_agent_default_heads",
        "TRUNCATE aep.project_agent_default_members",
        "UPDATE aep.project_agent_default_heads SET revision=revision+2",
    ):
        with pytest.raises(CheckViolation), protocol.database.connect() as db:
            models.scoped(db, protocol)
            db.execute(query)
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        models.scoped(db, protocol)
        db.execute("UPDATE aep.project_agent_default_revisions SET request_digest=repeat('0',64)")
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        models.scoped(db, protocol)
        db.execute(
            "UPDATE aep.project_model_revisions SET candidate_digest=repeat('0',64) "
            "WHERE tenant_id=%s AND configuration_id=%s",
            (protocol.tenant, original["configuration_id"]),
        )
    with protocol.database.connect() as db:
        verify_schema(db, protocol.database.bindings["application"]["runtime_role"])


def test_fresh_current_history_includes_m63_once_and_replay_preserves_ledger(database):
    before = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert [row[0] for row in before] == list(range(1, 67))
    migrate(database.migration_urls, database.bindings)
    assert (
        database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )


@pytest.mark.parametrize("database", [62], indirect=True)
def test_populated_m62_upgrade_preserves_originals_and_exposes_actual_defaults_route(
    protocol, database, monkeypatch
):
    original = draft(protocol)
    before = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert [row[0] for row in before] == list(range(1, 63))
    source = database.observe(
        "SELECT row_to_json(r) FROM aep.project_model_revisions r ORDER BY tenant_id,configuration_id,revision"
    )
    migration = importlib.import_module("ai_support.model_defaults_migration")
    with monkeypatch.context() as fault:

        def reject_postconditions(*_):
            raise ValueError("declared M63 postcondition fault")

        fault.setattr(migration, "verify_schema", reject_postconditions)
        with pytest.raises(ValueError, match="declared M63 postcondition fault"):
            migrate(database.migration_urls, database.bindings)
    assert (
        database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )
    assert database.observe("SELECT to_regclass('aep.project_agent_default_revisions')") == [
        (None,)
    ]
    assert database.observe(
        "SELECT count(*) FROM pg_constraint WHERE conname='project_model_revision_default_pin'"
    ) == [(0,)]
    migrate(database.migration_urls, database.bindings)
    after = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert after[:62] == before and [row[0] for row in after[62:]] == [63, 64, 65, 66]
    assert (
        database.observe(
            "SELECT row_to_json(r) FROM aep.project_model_revisions r ORDER BY tenant_id,configuration_id,revision"
        )
        == source
    )
    assert protocol.client.get(path(protocol)).status_code == 404
    value = update()
    value["purpose_defaults"]["general"] = selection(original["configuration_id"])
    assert save(protocol, value).status_code == 200


def test_fresh_installation_owner_verifies_postconditions_16_without_release_credit():
    from tests.fixtures.installation_schema_m71 import (
        create_schema,
        lock_schema,
        synthetic_projection,
    )
    from tests.fixtures.installation_schema_m71 import verify_schema as verify_installation

    resource = models.fixture.DatabaseFixture(migrate_schemas=False)
    evidence({"kind": "database_planned", "owner": resource.owner})
    try:
        resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
                "fixture_predecessor": "absent",
            }
        )
        projection = synthetic_projection({})
        binding = resource.bindings["application"]
        with resource.connect() as db:
            lock_schema(db)
            create_schema(db, binding, projection)
        with resource.connect() as db:
            verify_installation(db, binding, projection)
        assert resource.observe("SELECT count(*) FROM aep.application_migration_checksums") == [
            (66,)
        ]
        assert resource.observe(
            "SELECT (origin->>'postconditions_version')::int FROM aep.application_schema_origin"
        ) == [(16,)]
    finally:
        resource.close()
        evidence({"kind": "database_closed", "owner": resource.owner})


@pytest.fixture(scope="module")
def installed_defaults_schema():
    from tests.fixtures.installation_schema_m71 import (
        create_schema,
        lock_schema,
        synthetic_projection,
    )

    resource = models.fixture.DatabaseFixture(migrate_schemas=False)
    evidence({"kind": "database_planned", "owner": resource.owner})
    try:
        resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
                "fixture_predecessor": "absent",
            }
        )
        projection = synthetic_projection({})
        binding = resource.bindings["application"]
        with resource.connect() as db:
            lock_schema(db)
            create_schema(db, binding, projection)
            for table in TABLES:
                columns = db.execute(
                    "SELECT attname,format_type(atttypid,atttypmod),attnotnull,attidentity,attgenerated FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 AND NOT attisdropped ORDER BY attnum",
                    ("aep." + table,),
                ).fetchall()
                constraints = db.execute(
                    "SELECT conname,contype,pg_get_constraintdef(oid),convalidated,conenforced,connoinherit,condeferrable,condeferred FROM pg_constraint WHERE conrelid=to_regclass(%s) ORDER BY conname",
                    ("aep." + table,),
                ).fetchall()
                evidence(
                    {
                        "kind": "catalog",
                        "table": table,
                        "columns": columns,
                        "constraints": constraints,
                    }
                )
        yield resource, binding, projection
    finally:
        resource.close()
        evidence({"kind": "database_closed", "owner": resource.owner})


@pytest.mark.parametrize(
    "fault",
    [
        "missing-hash-check",
        "weakened-hash-check",
        "unvalidated-check",
        "nullable-digest",
        "missing-head-bound",
        "column-type",
        "extra-column",
    ],
)
def test_schema_and_installation_reject_check_or_column_drift(installed_defaults_schema, fault):
    from tests.fixtures.installation_schema_m71 import verify_schema as verify_installation

    database, binding, projection = installed_defaults_schema
    with database.connect() as db:
        table = "aep.project_agent_default_revisions"
        check = db.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid=%s::regclass AND contype='c' AND pg_get_constraintdef(oid) LIKE '%%sha256(record_bytes)%%'",
            (table,),
        ).fetchone()[0]
        if fault in {"missing-hash-check", "weakened-hash-check", "unvalidated-check"}:
            db.execute(
                sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(
                    sql.Identifier("aep", TABLES[0]), sql.Identifier(check)
                )
            )
            if fault != "missing-hash-check":
                condition = (
                    "record_sha256 ~ '^[a-f0-9]{64}$'"
                    if fault == "weakened-hash-check"
                    else "record_sha256 ~ '^[a-f0-9]{64}$' AND record_sha256=encode(sha256(record_bytes),'hex')"
                )
                db.execute(
                    sql.SQL("ALTER TABLE {} ADD CONSTRAINT {} CHECK ({}) {}").format(
                        sql.Identifier("aep", TABLES[0]),
                        sql.Identifier(check),
                        sql.SQL(condition),
                        sql.SQL("NOT VALID" if fault == "unvalidated-check" else ""),
                    )
                )
        elif fault == "nullable-digest":
            db.execute(
                "ALTER TABLE aep.project_agent_default_revisions ALTER COLUMN record_sha256 DROP NOT NULL"
            )
        elif fault == "missing-head-bound":
            check = db.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid='aep.project_agent_default_heads'::regclass AND contype='c'"
            ).fetchone()[0]
            db.execute(
                sql.SQL("ALTER TABLE aep.project_agent_default_heads DROP CONSTRAINT {}").format(
                    sql.Identifier(check)
                )
            )
        elif fault == "column-type":
            db.execute(
                "ALTER TABLE aep.project_agent_default_revisions ALTER COLUMN created_at TYPE timestamp"
            )
        else:
            db.execute("ALTER TABLE aep.project_agent_default_members ADD COLUMN unowned text")
        accepted = []
        for name, verify in [
            ("defaults", lambda: verify_schema(db, binding["runtime_role"])),
            ("installation15", lambda: verify_installation(db, binding, projection)),
        ]:
            try:
                verify()
            except ValueError:
                pass
            else:
                accepted.append(name)
        assert accepted == [], f"weakened catalog accepted by {accepted}"
        db.rollback()


def direct_second_revision(protocol, record, raw):
    """Declared adversarial SQL writer; retain genuine current author originals."""
    with protocol.database.connect(runtime=True) as db:
        models.scoped(db, protocol)
        db.execute("SELECT set_config('aep.principal_id',%s,true)", (protocol.person,))
        db.execute(
            "INSERT INTO aep.project_agent_default_revisions (tenant_id,application_project_id,revision,previous_revision,record_bytes,record_sha256,request_digest,author_principal_id,author_session_hash,tenant_authorization_revision,project_authorization_revision,principal_authorization_revision,identity_provider_id,provider_revision,recovery_generation) SELECT tenant_id,application_project_id,2,1,%s,%s,%s,author_principal_id,author_session_hash,tenant_authorization_revision,project_authorization_revision,principal_authorization_revision,identity_provider_id,provider_revision,recovery_generation FROM aep.project_agent_default_revisions WHERE tenant_id=%s AND application_project_id=%s AND revision=1",
            (raw, hashlib.sha256(raw).hexdigest(), "c" * 64, protocol.tenant, protocol.project),
        )
        db.execute(
            "INSERT INTO aep.project_agent_default_members SELECT tenant_id,application_project_id,2,purpose,selection,configuration_id,configuration_revision,candidate_digest FROM aep.project_agent_default_members WHERE tenant_id=%s AND application_project_id=%s AND revision=1",
            (protocol.tenant, protocol.project),
        )
        db.execute(
            "UPDATE aep.project_agent_default_heads SET revision=2 WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
        db.execute(
            "INSERT INTO aep.idempotency_requests SELECT tenant_id,principal_id,operation,target,'declared-direct-sql',%s,status,%s,location,expires_at FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='set_project_agent_defaults'",
            ("c" * 64, Jsonb(record), protocol.tenant),
        )


@pytest.mark.parametrize(
    "encoding", ["canonical", "pretty", "reordered", "escaped-key", "numeric-alias"]
)
def test_direct_sql_public_bytes_must_already_be_canonical(protocol, encoding):
    first = save(protocol)
    assert first.status_code == 200
    record = {**first.json(), "revision": 2}
    raw = canonical_json(record)
    if encoding == "pretty":
        raw = json.dumps(record, indent=2).encode()
    elif encoding == "reordered":
        raw = json.dumps(dict(reversed(list(record.items()))), separators=(",", ":")).encode()
    elif encoding == "escaped-key":
        raw = raw.replace(b'"revision":', b'"revisio\\u006e":')
    elif encoding == "numeric-alias":
        raw = raw.replace(b'"revision":2', b'"revision":2.0')
    if encoding == "canonical":
        direct_second_revision(protocol, record, raw)
        assert protocol.client.get(path(protocol)).json() == record
    else:
        assert raw != canonical_json(record)
        before = counts(protocol)
        rejected = False
        try:
            direct_second_revision(protocol, record, raw)
        except CheckViolation:
            rejected = True
        if not rejected:
            response = protocol.client.get(path(protocol))
            evidence(
                {
                    "kind": "canonicality_failure",
                    "encoding": encoding,
                    "committed": True,
                    "get_status": response.status_code,
                }
            )
        assert rejected, "noncanonical bytes committed through the storage insertion boundary"
        assert counts(protocol) == before


def test_closed_record_sql_renderer_matches_existing_rfc8785_owner(database):
    from tests.unit.test_model_defaults import REGISTRY

    from ai_support.model_defaults_records import validate_update

    # Deterministic accepted-domain probes, not arbitrary JSON or new wire types.
    values = [
        None,
        -0.0,
        0,
        2,
        math.nextafter(2.0, 0.0),
        5e-324,
        1e-320,
        2.2250738585072014e-308,
        1e-7,
        math.nextafter(1e-6, 0.0),
        1e-6,
        math.nextafter(1e-6, 2.0),
        0.1,
        0.30000000000000004,
    ]
    values.extend(math.ldexp(1.0, exponent) for exponent in range(-1074, 2))
    rng = random.Random(209)
    values.extend(
        struct.unpack(">d", rng.randrange(1, 0x4000000000000000).to_bytes(8, "big"))[0]
        for _ in range(1024)
    )
    texts = [
        "plain",
        'quote" slash/ backslash\\',
        "\b\f\n\r\t\x01\x1f",
        "é𐀀\ue000\u2028\u2029",
        "e\u0301",
    ]
    records = []
    for index, temperature in enumerate(values):
        command = update()
        item = selection("model-" + texts[index % len(texts)])
        item["settings"] = {
            "max_output_tokens": 1 if index % 2 else 1000000,
            "reasoning_effort": texts[index % len(texts)],
            "temperature": temperature,
        }
        item["caching"] = {
            "option_id": texts[index % len(texts)],
            "capability_digest": "a" * 64,
            "policy_digest": "b" * 64,
        }
        item["settings_capability_digest"] = "c" * 64
        command["purpose_defaults"]["general"] = item
        validate_update(REGISTRY, command)
        records.append(
            {
                "tenant_id": "tenant-" + texts[index % len(texts)],
                "application_project_id": "project",
                "revision": 9007199254740991 if index % 2 else 1,
                "purpose_defaults": command["purpose_defaults"],
            }
        )
    with database.connect(runtime=True) as db:
        # The helper owns its precision even if the calling connection differs.
        db.execute("SET LOCAL extra_float_digits=0")
        for start in range(0, len(records), 128):
            batch = records[start : start + 128]
            rendered = db.execute(
                "SELECT aep.project_default_canonical_record(v) FROM jsonb_array_elements(%s) WITH ORDINALITY e(v,n) ORDER BY n",
                (Jsonb(batch),),
            ).fetchall()
            for record, (actual,) in zip(batch, rendered, strict=True):
                assert actual.encode() == canonical_json(record), record["purpose_defaults"][
                    "general"
                ]["settings"]["temperature"]
    evidence(
        {
            "kind": "canonical_parity",
            "accepted_domain_records": len(records),
            "python_owner": "ai_support.contracts.canonical_json",
        }
    )


def test_actual_defaults_route_preserves_temperature_edges_and_unicode(protocol):
    original = draft(protocol)
    temperatures = [
        -0.0,
        5e-324,
        2.2250738585072014e-308,
        math.nextafter(1e-6, 0.0),
        1e-6,
        math.nextafter(1e-6, 2.0),
        math.nextafter(2.0, 0.0),
        2,
    ]
    for previous, temperature in enumerate(temperatures):
        value = update(previous)
        item = selection(original["configuration_id"])
        item["settings"] = {
            "reasoning_effort": 'é𐀀\ue000\u2028\u2029\n"\\/',
            "temperature": temperature,
            "max_output_tokens": 1000000,
        }
        item["caching"] = {
            "option_id": "authored-cache",
            "capability_digest": "a" * 64,
            "policy_digest": "b" * 64,
        }
        value["purpose_defaults"]["general"] = item
        saved = save(protocol, value)
        assert saved.status_code == 200
        assert protocol.client.get(path(protocol)).json() == saved.json()
        raw = protocol.database.observe(
            "SELECT record_bytes FROM aep.project_agent_default_revisions WHERE tenant_id=%s AND application_project_id=%s AND revision=%s",
            (protocol.tenant, protocol.project, previous + 1),
        )[0][0]
        assert bytes(raw) == canonical_json(saved.json())


def test_each_declared_check_is_required_by_both_postcondition_owners(installed_defaults_schema):
    from tests.fixtures.installation_schema_m71 import verify_schema as verify_installation

    database, binding, projection = installed_defaults_schema
    checked = 0
    for table in TABLES:
        with database.connect() as db:
            names = [
                row[0]
                for row in db.execute(
                    "SELECT conname FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='c'",
                    ("aep." + table,),
                ).fetchall()
            ]
        for name in names:
            with database.connect() as db:
                db.execute(
                    sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(
                        sql.Identifier("aep", table), sql.Identifier(name)
                    )
                )
                for verify in [
                    lambda: verify_schema(db, binding["runtime_role"]),
                    lambda: verify_installation(db, binding, projection),
                ]:
                    with pytest.raises(ValueError, match="model_defaults_schema"):
                        verify()
                db.rollback()
            checked += 1
    assert checked == 17
