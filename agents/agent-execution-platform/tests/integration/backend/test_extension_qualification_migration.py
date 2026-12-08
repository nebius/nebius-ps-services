"""M55 atomicity and runtime SQL guards, independent of successful API proof.

Authority callbacks are declared component fixtures. Product methods admit real
claims; hostile SQL probes never seed a successful qualification transition.
"""

import hashlib
import importlib
import secrets
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from starlette.requests import Request
from tests.fixtures.extension_installation_http import installation_rows
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.backend.test_extension_qualification import (
    evidence,
    qualification_command,
    qualify,
    validated,
)
from tests.integration.backend.test_extension_upload import native as native
from tests.integration.backend.test_extension_upload import objects as objects
from tests.integration.backend.test_extension_upload import pool
from tests.integration.migration_support import migration_module
from tests.unit.test_extension_package_validation import FILES

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import Domain
from ai_support.extensions.qualification_migration import migrate_extension_qualification
from ai_support.extensions.upload_runtime import configure
from ai_support.upload_spool import Spool

pytestmark = pytest.mark.local_network
TABLES = ("extension_qualification_claims", "extension_qualification_observations")


@pytest.fixture
def predecessor(monkeypatch):
    monkeypatch.setattr(
        migration_module("migrate_extension_qualification"),
        "migrate_extension_qualification",
        lambda *_: None,
    )
    with fixture.DatabaseFixture() as database:
        yield database


@pytest.mark.parametrize("fault", [False, True])
def test_m55_atomic_migration_and_idempotent_retry(predecessor, monkeypatch, fault):
    database = predecessor
    owner = importlib.import_module("ai_support.db.migrate")
    before = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert before[-1][0] == 54
    assert database.observe(
        "SELECT to_regclass('aep.extension_qualification_claims'),to_regclass('aep.extension_qualification_observations')"
    ) == [(None, None)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations" (version) VALUES (55)' in text:
                raise RuntimeError("Declared M55 ledger fault")
            return self.db.execute(statement, *args)

    module = migration_module("migrate_extension_qualification")
    if fault:
        monkeypatch.setattr(
            module,
            "migrate_extension_qualification",
            lambda db, ledger, runtime: migrate_extension_qualification(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared M55 ledger fault"):
            owner.migrate(database.migration_urls, database.bindings)
        assert (
            database.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            == before
        )
        assert database.observe(
            "SELECT to_regclass('aep.extension_qualification_claims'),to_regclass('aep.extension_qualification_observations'),to_regprocedure('aep.extension_qualification_guard()')"
        ) == [(None, None, None)]
    monkeypatch.setattr(module, "migrate_extension_qualification", migrate_extension_qualification)
    owner.migrate(database.migration_urls, database.bindings)
    after = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert after[:-1] == before and after[-1][0] == 55
    assert database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s) ORDER BY relname",
        (list(TABLES),),
    ) == [(name, True, True) for name in TABLES]
    runtime = database.bindings["application"]["runtime_role"]
    for name in TABLES:
        assert database.observe(
            "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),has_table_privilege(%s,%s,'UPDATE'),has_table_privilege(%s,%s,'DELETE')",
            (runtime, "aep." + name) * 4,
        ) == [(True, True, False, False)]
    owner.migrate(database.migration_urls, database.bindings)
    assert (
        database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == after
    )


def runtime(database, protocol):
    return tenant_transaction(
        database,
        tenant_id=protocol.tenant,
        principal_id=protocol.session["principal_id"],
        application_project_id=protocol.project,
    )


@pytest.mark.parametrize("state", ["testing", "ready_to_activate", None, True])
def test_runtime_cannot_publish_unowned_qualification_revision(native, state):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    forged = record | {
        "revision": 4,
        "scope_revision": 4,
        "state": state,
        "reason_code": "instruction_only_testing"
        if state == "testing"
        else "instruction_only_qualified",
    }
    if state == "ready_to_activate":
        forged.update(
            bundle_digest=record["source"]["digest"], evidence_ids=[secrets.token_hex(16)]
        )
    with (
        pytest.raises(psycopg.errors.RaiseException),
        database.connect(runtime=True) as db,
        runtime(db, protocol),
    ):
        db.execute(
            "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,4,%s)",
            (protocol.tenant, protocol.project, record["installation_id"], Jsonb(forged)),
        )
        db.execute(
            "UPDATE aep.extension_scope_heads SET revision=4 WHERE tenant_id=%s", (protocol.tenant,)
        )
        db.execute(
            "UPDATE aep.extension_installation_heads SET revision=4 WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    assert protocol.client.get(path).json() == record
    assert pool(database)[2] == 0


@contextmanager
def qualification_store(protocol, database, path, *, alter_claim=None):
    """Current real principal with explicit SQL-component authority setup."""
    from ai_support.extensions.qualification_store import QualificationStore

    domain = Domain(None, ContractRegistry(), b"fixture" * 8, {}, "fixture")
    uploads = configure(protocol.config, domain, "https://example.invalid")
    store = QualificationStore(domain, "https://example.invalid", uploads.store.configuration)
    request = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("example.invalid", 443),
            "path": path + "/test",
            "query_string": b"",
            "headers": [],
        }
    )

    class Connection:
        def __init__(self, db):
            self.db = db

        def cursor(self, *args, **kwargs):
            return self.db.cursor(*args, **kwargs)

        def execute(self, statement, parameters=()):
            if (
                alter_claim is not None
                and isinstance(statement, str)
                and statement.startswith("INSERT INTO aep.extension_qualification_claims ")
            ):
                parameters = alter_claim(list(parameters))
            return self.db.execute(statement, parameters)

    @contextmanager
    def authority(*_args):
        with database.connect(runtime=True) as db, runtime(db, protocol):
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            yield Connection(db), protocol.session, secrets.token_hex(16)

    @contextmanager
    def connection():
        with database.connect(runtime=True) as db:
            yield db

    store.authorized = authority
    domain.pool = SimpleNamespace(connection=connection)
    try:
        yield store, request
    finally:
        assert uploads.close()


@pytest.mark.parametrize(
    "fault",
    [
        "foreign_worker",
        "wrong_revision",
        "wrong_artifact",
        "wrong_version",
        "wrong_policy",
        "wrong_principal",
        "deadline",
    ],
)
def test_runtime_rejects_substituted_qualification_claim_atomically(native, fault):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)

    def corrupt(values):
        indexes = {
            "foreign_worker": 2,
            "wrong_revision": 4,
            "wrong_artifact": 7,
            "wrong_version": 8,
            "wrong_policy": 13,
            "wrong_principal": 12,
        }
        if fault == "deadline":
            values[16] = values[15] + timedelta(seconds=301)
        elif fault in {"wrong_revision", "wrong_policy"}:
            values[indexes[fault]] += 1
        else:
            values[indexes[fault]] = secrets.token_hex(16)
        return tuple(values)

    with (
        qualification_store(protocol, database, path, alter_claim=corrupt) as (store, request),
        pytest.raises(psycopg.Error),
    ):
        store.admit_test(
            request,
            (protocol.tenant, protocol.project),
            record["installation_id"],
            qualification_command(record),
            secrets.token_hex(16),
        )
    assert protocol.client.get(path).json() == record
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
    ) == [(0,)]
    assert installation_rows(
        database,
        protocol,
        "SELECT count(*) FROM aep.extension_upload_attempts WHERE purpose='test'",
    ) == [(0,)]
    assert pool(database)[2] == 0


@contextmanager
def admitted_claim(protocol, database, path, record):
    """Product admission and manifest custody, with no artifact read or success."""
    scope = (protocol.tenant, protocol.project)
    with qualification_store(protocol, database, path) as (store, request):
        result, work = store.admit_test(
            request,
            scope,
            record["installation_id"],
            qualification_command(record),
            secrets.token_hex(16),
        )
        assert result[0] == 202 and result[1]["state"] == "testing"
        spool = Spool(1024 * 1024)
        try:
            store.spooled(request, scope, work, spool.binding())
            spool.write(work["manifest_bytes"])
            spool.seal(work["manifest_digest"], len(work["manifest_bytes"]))
            yield work
        finally:
            # No SDK work was dispatched. This original owner settles failure,
            # then closes its real spool before releasing the shared transfer.
            store.settle_failure(scope, work, denied=False)
            assert spool.cleanup()
            assert store.release(scope, work, cleaned=True, quiescent=True)


def hostile_summary(record):
    files = [
        {
            "path": path,
            "skill_id": "all",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
        }
        for path, raw in sorted(FILES.items())
    ]
    return {
        "manifest_digest": record["package_digest"],
        "carrier_digest": record["source"]["digest"],
        "inventory_digest": hashlib.sha256(canonical_json(files)).hexdigest(),
        "order_digest": hashlib.sha256(canonical_json(["all"])).hexdigest(),
        "file_count": len(files),
        "skill_count": 1,
        "scope": "instruction-only-content-qualification",
        "qualified_for_runtime": False,
        "profile": "instruction-only-v1",
        "files": files,
        "skill_order": ["all"],
    }


@pytest.mark.parametrize(
    "fault",
    [
        "missing_digest",
        "null_digest",
        "wrong_manifest",
        "wrong_carrier",
        "wrong_inventory",
        "wrong_order",
        "boolean_count",
        "boolean_size",
        "extra",
        "runtime",
        "foreign_worker",
        "evidence_513",
        "evidence_empty",
        "evidence_alphabet",
        "path_513",
        "path_empty",
        "path_alphabet",
    ],
)
def test_runtime_rejects_forged_or_malformed_qualification_observation(native, fault):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    summary = hostile_summary(record)
    evidence_id = secrets.token_hex(16)
    if fault == "missing_digest":
        del summary["inventory_digest"]
    elif fault == "null_digest":
        summary["inventory_digest"] = None
    elif fault.startswith("wrong_"):
        summary[fault.removeprefix("wrong_") + "_digest"] = "f" * 64
    elif fault == "boolean_count":
        summary["file_count"] = True
    elif fault == "boolean_size":
        summary["files"][0]["size"] = True
    elif fault == "extra":
        summary["storage_location"] = "forbidden"
    elif fault == "runtime":
        summary["qualified_for_runtime"] = True
    elif fault.startswith("evidence_"):
        evidence_id = {"evidence_513": "A" * 513, "evidence_empty": "", "evidence_alphabet": "A./"}[
            fault
        ]
    elif fault.startswith("path_"):
        summary["files"][0]["path"] = {
            "path_513": "A" * 504 + "/SKILL.md",
            "path_empty": "",
            "path_alphabet": "A:/SKILL.md",
        }[fault]
    with admitted_claim(protocol, database, path, record) as work:
        worker = secrets.token_hex(16) if fault == "foreign_worker" else work["worker"]
        diagnostic = (
            "Invalid qualification inventory item"
            if fault.startswith("path_")
            else "Invalid qualification summary"
            if fault.startswith("evidence_")
            else {
                "missing_digest": "Invalid qualification digest",
                "null_digest": "Invalid qualification digest",
                "wrong_manifest": "Invalid qualification summary",
                "wrong_carrier": "Invalid qualification summary",
                "wrong_inventory": "Qualification inventory digest mismatch",
                "wrong_order": "Qualification predecessor mismatch",
                "boolean_count": "Invalid qualification summary",
                "boolean_size": "Invalid qualification inventory item",
                "extra": "Invalid qualification summary",
                "runtime": "Invalid qualification summary",
                "foreign_worker": "Invalid qualification observation owner",
            }[fault]
        )
        # The expectation is inside the outer transaction. A savepoint isolates
        # the INSERT; accepting it fails before the deferred outer COMMIT check.
        with (
            database.connect(runtime=True) as db,
            runtime(db, protocol),
            pytest.raises(psycopg.errors.RaiseException, match=diagnostic),
            db.transaction(),
        ):
            db.execute(
                "INSERT INTO aep.extension_qualification_observations (tenant_id,application_project_id,worker,observed_at,state,code,summary,evidence_id) VALUES (%s,%s,%s,clock_timestamp(),'ready_to_activate','instruction_only_qualified',%s,%s)",
                (protocol.tenant, protocol.project, worker, Jsonb(summary), evidence_id),
            )
        assert installation_rows(
            database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
        ) == [(0,)]
        assert protocol.client.get(path).json()["state"] == "testing"
    assert protocol.client.get(path).json()["state"] == "deployment_failed"
    assert pool(database)[2] == 0


def test_runtime_observation_without_terminal_revision_cannot_commit(native):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    with admitted_claim(protocol, database, path, record) as work:
        with (
            pytest.raises(psycopg.errors.RaiseException),
            database.connect(runtime=True) as db,
            runtime(db, protocol),
        ):
            db.execute(
                "INSERT INTO aep.extension_qualification_observations (tenant_id,application_project_id,worker,observed_at,state,code,summary,evidence_id) VALUES (%s,%s,%s,clock_timestamp(),'deployment_failed','extension_custody_unavailable',NULL,NULL)",
                (protocol.tenant, protocol.project, work["worker"]),
            )
        assert installation_rows(
            database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
        ) == [(0,)]
        assert pool(database)[2] == 1
    assert pool(database)[2] == 0


@pytest.mark.parametrize("scope", ["foreign_tenant", "foreign_project", "foundation"])
def test_qualification_claims_and_evidence_force_exact_scope_rls(native, scope):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    _, ready = qualify(protocol, path, record)
    assert evidence(protocol, path, ready)["application_project_id"] == protocol.project
    tenant = "foreign" if scope == "foreign_tenant" else protocol.tenant
    project = (
        "foreign"
        if scope == "foreign_project"
        else None
        if scope == "foundation"
        else protocol.project
    )
    with (
        database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=tenant,
            principal_id=protocol.session["principal_id"],
            application_project_id=project,
        ),
    ):
        for table in TABLES:
            assert db.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
            ).fetchone() == (0,)


def test_qualification_claim_observation_and_historical_receipt_are_immutable(native):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    key = secrets.token_hex(16)
    receipt, ready = qualify(protocol, path, record, key=key)
    observed = evidence(protocol, path, ready)
    with (
        pytest.raises(psycopg.errors.RaiseException),
        database.connect(runtime=True) as db,
        runtime(db, protocol),
    ):
        db.execute(
            "UPDATE aep.extension_qualification_claims SET worker=%s", (secrets.token_hex(16),)
        )
    for table in TABLES:
        statements = [sql.SQL("DELETE FROM aep.{}")]
        if table == TABLES[1]:
            statements.append(sql.SQL("UPDATE aep.{} SET worker=worker"))
        for statement in statements:
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                database.connect(runtime=True) as db,
                runtime(db, protocol),
            ):
                db.execute(statement.format(sql.Identifier(table)))
    assert evidence(protocol, path, ready) == observed
    from tests.integration.backend.test_extension_installation import mutate

    assert (
        mutate(protocol, path + "/test", qualification_command(record), key=key).json()
        == receipt.json()
    )


@pytest.mark.parametrize("state", ["disabled", "removed"])
@pytest.mark.parametrize("field", ["package_digest", "component_ids"])
def test_runtime_lifecycle_cannot_substitute_qualified_identity(native, state, field):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    _, ready = qualify(protocol, path, record)
    observed = evidence(protocol, path, ready)
    forged = ready | {"revision": 6, "scope_revision": 6, "state": state, "reason_code": None}
    forged[field] = "f" * 64 if field == "package_digest" else ["foreign-component"]
    # Declared runtime-role attack retains genuine bundle/evidence pointers while
    # attempting to substitute their manifest/component identity in a new row.
    with (
        pytest.raises(psycopg.errors.RaiseException),
        database.connect(runtime=True) as db,
        runtime(db, protocol),
    ):
        db.execute(
            "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,6,%s)",
            (protocol.tenant, protocol.project, ready["installation_id"], Jsonb(forged)),
        )
        db.execute(
            "UPDATE aep.extension_scope_heads SET revision=6 WHERE tenant_id=%s", (protocol.tenant,)
        )
        db.execute(
            "UPDATE aep.extension_installation_heads SET revision=6 WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        if state == "removed":
            db.execute(
                "UPDATE aep.extension_installation_references SET released=true WHERE tenant_id=%s AND installation_id=%s",
                (protocol.tenant, ready["installation_id"]),
            )
    assert protocol.client.get(path).json() == ready
    assert evidence(protocol, path, ready) == observed
    assert pool(database)[2] == 0
