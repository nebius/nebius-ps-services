"""Prepared component tests. Requires the existing native PostgreSQL and signed OIDC fixtures.

Only signed-login Human originals and private producer admissions are used.
Owner-inserted negative decisions and pages exercise storage constraints only.
There is no authenticated issuer, access delivery or runtime qualification here.
"""

import base64
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from psycopg import Error, sql
from starlette.requests import Request
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration import test_knowledge_grant_human_original as human
from tests.integration.backend.test_resource_control_migration import original_database

from ai_support.access.knowledge_grant_tail import (
    _project_current_delivery,
    _verify_current_delivery,
)
from ai_support.access.knowledge_role_permissions import _apply_knowledge_role_permissions
from ai_support.access.role_commands import CustomRoles
from ai_support.access.tenant import TenantAccess, validate_assignment_command
from ai_support.cloud_workspaces.archive_lifecycle_migration import migrate_archive
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain
from ai_support.knowledge import grant_admission as capture
from ai_support.knowledge.grant_admission_records import (
    parse_admission,
    parse_decision,
    parse_tail_page,
)
from ai_support.knowledge.grant_admission_sql import (
    migrate_knowledge_grant_admission,
    verify_knowledge_grant_admission_schema,
)
from ai_support.login_freshness import load_recovery_generation

pytestmark = pytest.mark.local_network
FAMILIES = ("admissions", "decisions", "authorization_delivery", "tail_pages")


@pytest.fixture
def database():
    # Fresh isolated ordinary predecessor per trial, installed before this contribution.
    with human.membership.fixture.foundation.DatabaseFixture() as db:
        yield db


@pytest.fixture
def world():
    # Use the actual signed login and project APIs before M71 takes ownership
    # of idempotency writes. No session or Human lease is manufactured.
    database = original_database(maximum=70)
    try:
        with human.membership.fixture.World(database) as value:
            value.tenant_admin_group = human.membership.seed_group(
                value, users=[value.protocol.person], roles=[("tenant-administrator", None)]
            )
            advance_to_current(database, 70)
            with database.connect() as db:
                binding = database.bindings["application"]
                migrate_archive(
                    db, sql.Identifier("aep", "application_migrations"), binding["runtime_role"]
                )
                _apply_knowledge_role_permissions(db, binding)
            value.manager = _manager(value)
            yield value
    finally:
        database.close()
        assert (
            database.container_id is None and not database.volume_ids and database.temporary is None
        )


def _runtime(db):
    return db.bindings["application"]["runtime_role"]


def _install(database):
    with database.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))")
        migrate_knowledge_grant_admission(db, _runtime(database))
        verify_knowledge_grant_admission_schema(db, _runtime(database))


def _versions(database):
    ledger = database.bindings["application"]["migration_ledger"].split(".")[-1]
    return database.observe(
        sql.SQL("SELECT version,applied_at FROM aep.{} ORDER BY version")
        .format(sql.Identifier(ledger))
        .as_string()
    )


def _request(client):
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "path": "/",
            "headers": [(b"cookie", (COOKIE + "=" + client.cookies.get(COOKIE)).encode())],
        }
    )


@contextmanager
def _owner(world):
    config = json.loads((world.protocol.directory / "server.json").read_bytes())["settings"]
    pool = DomainPool(config["database_binding"], config["database_urls"]["application_db"])
    try:
        pool.open()
        yield capture.GrantAdmissionOwner(
            Domain(
                pool,
                ContractRegistry(config["contracts_dir"]),
                base64.b64decode(config["session_secret"], validate=True),
                world.session["contract_identity"],
                load_recovery_generation(Path(config["recovery_generation_file"])),
            )
        )
    finally:
        pool.close()


@contextmanager
def _role_fixture(world):
    """Declared fixture commands under a signed admin, never HTTP receipt proof."""
    headers = world.headers(project=False)
    request = _request(world.client)
    request.scope["headers"].extend((k.lower().encode(), v.encode()) for k, v in headers.items())
    with _owner(world) as owner:
        domain = owner.domain
        with domain.session(request, tenant=world.protocol.tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            domain.mutation(request, session, "tenant.access.manage", world.protocol.origin)
            yield CustomRoles(db, domain, session), TenantAccess(db, domain, session)


def _manager(world):
    client, user = world.login_pending()
    group = human.membership.seed_group(world, users=[user])
    with _role_fixture(world) as (roles, access):
        value = dict(
            name="Grant manager",
            scope="project",
            permissions=["project.view", "project.knowledge.manage"],
        )
        roles.validate(value, None, "create_accessrole")
        status, role, _ = roles.change(value, None, "create_accessrole")
        assert status == 200
        assignment = dict(
            group_id=group,
            role_id=role["role_id"],
            scope=dict(kind="project", application_project_id=world.project),
        )
        validate_assignment_command(assignment, revoke=False)
        status, record, _ = access.create_assignment(assignment)
        assert status == 200
        access.domain.registry.validate("AccessRoleAssignment", record)
    current = world.current(client)
    assert current["access_state"] == "active"
    permissions = current["project_permissions"]["permissions"]
    assert "project.knowledge.manage" in permissions
    assert {"project.knowledge.read", "project.knowledge.import"}.isdisjoint(permissions)
    return client, user, role, human.leases.originals(world, user)[-1]


def _command(world):
    scope = dict(
        tenant_id=world.protocol.tenant,
        application_project_id=world.project,
        source_profile_id="source",
        corpus_id="corpus",
    )
    value = dict(
        schema_version=1,
        **scope,
        operation_id=uuid4().hex,
        action="replace",
        expected_revision=0,
        expected_revision_sha256=None,
        importer_principal_ids=[],
        reader_principal_ids=[],
    )
    return tuple(scope.values()), value


def _accounting(world):
    tenant = world.protocol.tenant
    query = world.database.observe
    counts = []
    total = 0
    for family in FAMILIES:
        number, charge = query(
            "SELECT count(*),coalesce(sum(octet_length(convert_to(to_jsonb(r)::text,'UTF8'))),0) "
            "FROM aep.knowledge_grant_" + family + " r WHERE tenant_id=%s",
            (tenant,),
        )[0]
        counts.append(number)
        total += charge
    actual = query(
        "SELECT admissions,decisions,deliveries,pages,charged_bytes "
        "FROM aep.knowledge_grant_accounting WHERE tenant_id=%s",
        (tenant,),
    )
    assert actual == ([(*counts, total)] if total else [])
    return tuple(counts), total


def test_explicit_fresh_replay_without_ledger_or_runtime_mutation_grants(database):
    baseline = _versions(database)
    _install(database)
    first = database.observe(
        "SELECT oid,relname FROM pg_class WHERE relnamespace='aep'::regnamespace "
        "AND starts_with(relname,'knowledge_grant_') ORDER BY relname"
    )
    _install(database)
    assert len(first) == 5 and first == database.observe(
        "SELECT oid,relname FROM pg_class WHERE relnamespace='aep'::regnamespace "
        "AND starts_with(relname,'knowledge_grant_') ORDER BY relname"
    )
    assert _versions(database) == baseline
    with database.connect(runtime=True) as db:
        assert db.execute(
            "SELECT relname,has_table_privilege(oid,'INSERT'),has_table_privilege(oid,'UPDATE,DELETE,TRUNCATE') "
            "FROM pg_class WHERE relnamespace='aep'::regnamespace AND starts_with(relname,'knowledge_grant_') ORDER BY 1"
        ).fetchall() == [(name, name == "knowledge_grant_admissions", False) for _, name in first]
        with pytest.raises(ValueError, match="knowledge_grant_schema"):
            migrate_knowledge_grant_admission(db, _runtime(database))


@pytest.mark.parametrize(
    "damage",
    [
        "DROP TABLE aep.knowledge_grant_tail_pages",
        "ALTER TABLE aep.knowledge_grant_decisions ADD COLUMN extra text",
        "ALTER TABLE aep.knowledge_grant_admissions DISABLE TRIGGER immutable",
        "ALTER TABLE aep.knowledge_grant_accounting NO FORCE ROW LEVEL SECURITY",
        "ALTER POLICY tenant_scope ON aep.knowledge_grant_decisions USING (true)",
        "GRANT UPDATE ON aep.knowledge_grant_admissions TO PUBLIC",
        "GRANT SELECT (wire_bytes) ON aep.knowledge_grant_decisions TO PUBLIC",
        "DROP INDEX aep.kg_apply_operation",
        "ALTER FUNCTION aep.knowledge_grant_retain() SECURITY INVOKER",
        "ALTER TABLE aep.knowledge_grant_decisions DROP CONSTRAINT kg_decision_parent",
    ],
)
def test_damaged_catalog_refuses_replay_without_repair(database, damage):
    _install(database)
    with database.connect() as db:
        db.execute(damage)
        for method in (verify_knowledge_grant_admission_schema, migrate_knowledge_grant_admission):
            with pytest.raises(ValueError, match="knowledge_grant_schema"):
                method(db, _runtime(database))


def test_private_signed_original_capture_replay_and_observe(world):
    client, user, role, original = world.manager
    scope, command = _command(world)
    request = _request(client)
    before = human.observe(world, user, original)
    with _owner(world) as owner:
        with pytest.raises(HTTPException) as absent:
            owner.capture_apply(request, *scope, canonical_json(command))
        assert absent.value.status_code == 503
        _install(world.database)
        assert _accounting(world) == ((0, 0, 0, 0), 0)
        wire = owner.capture_apply(request, *scope, canonical_json(command))
        admission = parse_admission(wire)
        assert admission["human_lease_sha256"] == sha256(original[5]).hexdigest()
        assert admission["source_session_sha256"] == original[1]
        assert admission["actor_user_id"] == user
        assert world.database.observe(
            "SELECT wire_bytes FROM aep.knowledge_grant_admissions WHERE admission_id=%s",
            (admission["admission_id"],),
        ) == [(wire,)]
        counts = _accounting(world)
        assert counts[0] == (1, 0, 0, 0)
        assert owner.capture_apply(request, *scope, canonical_json(command)) == wire
        with pytest.raises(HTTPException) as changed:
            owner.capture_apply(request, *scope, canonical_json(dict(command, action="deny")))
        assert changed.value.status_code == 409 and _accounting(world) == counts
        second, _ = world.login_pending()
        second_user = world.current(second, project=False)["principal_id"]
        human.membership.seed_group(
            world, users=[second_user], roles=[(role["role_id"], world.project)]
        )
        for method, arg in [
            (owner.capture_apply, canonical_json(command)),
            (owner.capture_observe, command["operation_id"]),
        ]:
            with pytest.raises(HTTPException) as concealed:
                method(_request(second), *scope, arg)
            assert concealed.value.status_code == 404
        assert _accounting(world) == counts
        first = owner.capture_observe(request, *scope, command["operation_id"])
        second_read = owner.capture_observe(request, *scope, command["operation_id"])
        assert first != second_read
        for raw in (first, second_read):
            assert parse_admission(raw, target_apply_bytes=wire)["purpose"] == "observe"
        assert _accounting(world)[0] == (3, 0, 0, 0)
        assert human.observe(world, user, original)["activity"] == before["activity"]
        # Change only the external authorization input between capture attempts.
        with _role_fixture(world) as (roles, _):
            update = dict(
                name=role["name"],
                scope="project",
                permissions=["project.view"],
                expected_revision=role["revision"],
            )
            roles.validate(update, role["role_id"], "update_accessrole")
            status, updated, _ = roles.change(update, role["role_id"], "update_accessrole")
            assert status == 200 and updated["permissions"] == ["project.view"]
        with pytest.raises(HTTPException) as denied:
            owner.capture_apply(request, *scope, canonical_json(command))
        assert denied.value.status_code == 403
        assert _accounting(world)[0] == (3, 0, 0, 0)


def test_capture_rollback_after_actual_insert(world, monkeypatch):
    client, _, _, _ = world.manager
    _install(world.database)
    scope, command = _command(world)
    real = capture._insert
    writes = []

    def interrupt(db, wire):
        writes.append(real(db, wire))
        assert db.execute(
            "SELECT count(*),aep.knowledge_grant_totals() FROM aep.knowledge_grant_admissions"
        ).fetchone() == (1, True)
        raise RuntimeError("fixture interruption")

    monkeypatch.setattr(capture, "_insert", interrupt)
    with _owner(world) as owner, pytest.raises(RuntimeError, match="fixture interruption"):
        owner.capture_apply(_request(client), *scope, canonical_json(command))
    assert len(writes) == 1 and _accounting(world) == ((0, 0, 0, 0), 0)


def _storage_fixture(admission, wire):
    # Deliberately inert negative fixtures. They convey no authority.
    base = {
        key: admission[key]
        for key in ("schema_version", "admission_id", "application_recovery_generation")
    }
    base.update(
        admission_sha256=sha256(wire).hexdigest(),
        receiver_registration_id="receiver",
        receiver_registration_revision=1,
        receiver_certificate_sha256="1" * 64,
        receiver_boot_id=uuid4().hex,
    )
    now = admission["admitted_at"]
    decision = dict(
        **base,
        decision_id=uuid4().hex,
        decision_nonce=uuid4().hex,
        purpose="apply",
        command_sha256=admission["command_sha256"],
        created_at=now,
        expires_at=now,
        outcome="unavailable",
        reason="authority_unavailable",
        required_tail_cursor=None,
        source_binding=None,
        author_reference=None,
    )
    cursor = dict(
        admission_id=admission["admission_id"],
        application_recovery_generation=admission["application_recovery_generation"],
        tenant_revision=admission["tenant_authorization_revision"],
        event_sha256=None,
    )
    observation = dict(
        observation_id=uuid4().hex,
        observed_at=now,
        outcome="unavailable",
        reason="authority_unavailable",
        original_human_sha256=admission["human_lease_sha256"],
        session_projection_sha256=None,
        principal_projection_sha256=None,
        provider_projection_sha256=None,
        activity_projection_sha256=None,
        tenant_authorization_revision=None,
        project_authorization_revision=None,
        application_recovery_generation=None,
    )
    page = dict(
        **base,
        request_nonce=uuid4().hex,
        start_cursor=cursor,
        end_cursor=cursor,
        observed_tenant_revision=cursor["tenant_revision"],
        observed_at=now,
        entries=[],
        complete=True,
        admission_observation=observation,
    )
    return decision, page


def test_negative_decision_and_page_accounting_and_immutable_cap(world):
    client, _, _, _ = world.manager
    _install(world.database)
    scope, command = _command(world)
    with _owner(world) as owner:
        wire = owner.capture_apply(_request(client), *scope, canonical_json(command))
    admission = parse_admission(wire)
    decision, page = _storage_fixture(admission, wire)
    raw = canonical_json(decision)
    assert parse_decision(raw, wire) == decision
    parent = (scope[0], admission["admission_id"], sha256(wire).hexdigest())
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (scope[0],))
        db.execute(
            "INSERT INTO aep.knowledge_grant_decisions VALUES (%s,%s,%s,%s,%s,%s)",
            (*parent, decision["decision_id"], raw, sha256(raw).hexdigest()),
        )
        for index in range(21):
            page["request_nonce"] = uuid4().hex
            raw = canonical_json(page)
            assert parse_tail_page(raw, wire, delivery_bytes=()) == page
            statement = "INSERT INTO aep.knowledge_grant_tail_pages VALUES (%s,%s,%s,%s,%s,%s,%s)"
            args = (
                *parent,
                page["receiver_boot_id"],
                page["request_nonce"],
                raw,
                sha256(raw).hexdigest(),
            )
            if index == 20:
                with pytest.raises(Error) as full, db.transaction():
                    db.execute(statement, args)
                assert full.value.sqlstate == "23514"
            else:
                db.execute(statement, args)
                with pytest.raises(Error) as duplicate, db.transaction():
                    db.execute(statement, args)
                assert duplicate.value.sqlstate == "23505"
        for statement in (
            "DELETE FROM aep.knowledge_grant_admissions",
            "UPDATE aep.knowledge_grant_decisions SET decision_id=decision_id",
            "UPDATE aep.knowledge_grant_accounting SET charged_bytes=charged_bytes+1",
        ):
            with pytest.raises(Error), db.transaction():
                db.execute(statement)
        verify_knowledge_grant_admission_schema(db, _runtime(world.database))
    assert _accounting(world)[0] == (1, 1, 0, 20)


def test_delivery_accounting_verifies_existing_originals_only(world):
    """An owner storage fixture. It cannot establish actual journal producer coverage."""
    _, _, role, _ = world.manager
    _install(world.database)
    tenant = world.protocol.tenant
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        assert db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (tenant,)
        ).fetchone() == (tenant,)
        rows = db.execute(
            """SELECT a.event_id,a.record,a.metadata,o.record
               FROM aep.tenant_access_audit a JOIN aep.tenant_access_outbox o USING(tenant_id,event_id)
               LEFT JOIN aep.tenant_access_denials d USING(tenant_id,event_id)
               WHERE a.tenant_id=%s AND a.record->>'operation'='create_tenant_role_assignment'
                 AND a.metadata->>'role_id'=%s AND d.event_id IS NULL""",
            (tenant, role["role_id"]),
        ).fetchall()
        assert len(rows) == 1
        event, audit, meta, outbox = rows[0]
        revision = meta["tenant_authorization_revision"]
        selectors = dict(tenant_id=tenant, event_id=event)
        with pytest.raises(ValueError, match="knowledge_grant_journal"):
            _verify_current_delivery(db, **selectors)
        wire = _project_current_delivery(db, **selectors)
        assert wire == canonical_json(
            dict(
                schema_version=1,
                tenant_id=tenant,
                event_id=event,
                family="tenant",
                application_project_id=world.project,
                previous_tenant_authorization_revision=revision - 1,
                tenant_authorization_revision=revision,
                audit_sha256=sha256(canonical_json(audit)).hexdigest(),
                metadata_sha256=sha256(canonical_json(meta)).hexdigest(),
                outbox_sha256=sha256(canonical_json(outbox)).hexdigest(),
                denial_sha256=None,
                effect="retain",
                affected_user_id=None,
                suspension_receipt_id=None,
                suspension_receipt_sha256=None,
                recorded_at=datetime.fromisoformat(audit["occurred_at"])
                .astimezone(UTC)
                .isoformat(timespec="microseconds")
                .replace("+00:00", "Z"),
            )
        )
        insert = "INSERT INTO aep.knowledge_grant_authorization_delivery VALUES (%s,%s,%s,%s,%s)"
        # A valid wire checksum does not establish correspondence to the audit.
        altered = canonical_json(json.loads(wire) | {"audit_sha256": "0" * 64})
        with pytest.raises(ValueError, match="knowledge_grant_journal"), db.transaction():
            db.execute(insert, (tenant, event, revision, altered, sha256(altered).hexdigest()))
            assert db.execute(
                "SELECT deliveries FROM aep.knowledge_grant_accounting WHERE tenant_id=%s",
                (tenant,),
            ).fetchall() == [(1,)]
            _verify_current_delivery(db, **selectors)
        assert db.execute(
            "SELECT count(*) FROM aep.knowledge_grant_authorization_delivery WHERE tenant_id=%s",
            (tenant,),
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT count(*) FROM aep.knowledge_grant_accounting WHERE tenant_id=%s",
            (tenant,),
        ).fetchone() == (0,)
        db.execute(insert, (tenant, event, revision, wire, sha256(wire).hexdigest()))
        _verify_current_delivery(db, **selectors)
        verify_knowledge_grant_admission_schema(db, _runtime(world.database))
    assert _accounting(world)[0] == (0, 0, 1, 0)


def test_idle_expiry_during_lock_wait_rolls_back_signed_capture(world):
    """Hold a real table lock through the fixture deadline. Join before observing."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    client, _, _, original = world.manager
    _install(world.database)
    scope, command = _command(world)
    with _owner(world) as owner, ThreadPoolExecutor(max_workers=1) as jobs:
        with world.database.connect() as setup:
            setup.execute("SELECT set_config('aep.tenant_id',%s,true)", (scope[0],))
            expiry = setup.execute(
                "UPDATE aep.session_activity SET idle_expires_at=clock_timestamp()+interval '1 second' "
                "WHERE tenant_id=%s AND session_hash=%s RETURNING idle_expires_at",
                (scope[0], original[1]),
            ).fetchone()[0]
        with world.database.connect() as holder:
            holder.execute("LOCK TABLE aep.knowledge_grant_admissions IN ACCESS EXCLUSIVE MODE")
            pending = jobs.submit(
                owner.capture_apply, _request(client), *scope, canonical_json(command)
            )
            deadline = monotonic() + 1.5
            waited = False
            while monotonic() < deadline:
                blocked, expired = holder.execute(
                    "SELECT EXISTS(SELECT FROM pg_locks WHERE relation='aep.knowledge_grant_admissions'::regclass "
                    "AND NOT granted),clock_timestamp()>=%s",
                    (expiry,),
                ).fetchone()
                waited |= blocked
                if expired:
                    break
                sleep(0.01)
            assert waited and expired
        with pytest.raises(HTTPException) as refused:
            pending.result(timeout=15)
        assert refused.value.status_code in (401, 503)
    assert _accounting(world) == ((0, 0, 0, 0), 0)
