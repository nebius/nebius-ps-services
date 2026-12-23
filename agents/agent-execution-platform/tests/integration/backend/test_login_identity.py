"""Real PostgreSQL oracle for the SLICE-006 identity leaf, not full OIDC.

The coordinator must hold the exact identity runtime lease before execution.
Setup creates tenant/provider prerequisites only. The subject under test owns
every graded JIT principal. Owner-side state changes are explicit fixture setup;
the independent observer is read-only and never runs product identity calls.
"""

from __future__ import annotations

import importlib
import importlib.util
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier

import pytest

pytestmark = pytest.mark.local_network
ISSUER = "https://issuer.example.invalid/organization"
AUTHORITY_TABLES = (
    "group_memberships",
    "role_assignments",
    "sessions",
    "oidc_transactions",
    "access_membership_revisions",
    "access_audit",
    "access_outbox",
    "access_denials",
)


@pytest.fixture(scope="module")
def identity_api():
    # A missing implementation is a test error before resource allocation, not a
    # skip, collection error, fake resolver or synthesized successful identity.
    return importlib.import_module("ai_support.login_identity")


@pytest.fixture(scope="module")
def database(identity_api):
    # Root-owned proposal dependency: identity-only allocation, exact owner label
    # and cleanup, pinned PostgreSQL18.6, existing schema/migration facilities,
    # separate non-owner runtime and read-only observer. Never delegate to the
    # foundation allocator under the narrower identity resource lease.
    path = Path(__file__).resolve().parents[2] / "fixtures" / "oidc_login" / "identity.py"
    spec = importlib.util.spec_from_file_location("login_identity_database_fixture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with module.IdentityDatabaseFixture() as value:
        yield value


@pytest.fixture
def scope(database):
    from psycopg.types.json import Jsonb

    nonce = uuid.uuid4().hex
    tenants = ("identity-a-" + nonce, "identity-b-" + nonce)
    providers = ("connection-a", "connection-b")
    for tenant in tenants:
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id', %s, true)", (tenant,))
            db.execute(
                "INSERT INTO aep.tenants VALUES (%s,%s,%s,17)",
                (tenant, tenant, "Identity oracle tenant"),
            )
            for provider in providers:
                # Declared canonical snapshots are relational prerequisites only.
                # No provider is contacted or credential provisioned; the fixture
                # state and synthetic digests are not activation/login evidence.
                connection, profile = database.provider_snapshot(
                    tenant, provider, ISSUER, revision=5, state="active"
                )
                db.execute(
                    "INSERT INTO aep.identity_providers "
                    "(tenant_id,identity_provider_id,state,revision,connection,profile,"
                    "credential_location) VALUES (%s,%s,'active',5,%s,%s,NULL)",
                    (tenant, provider, Jsonb(connection), Jsonb(profile)),
                )
    return {"tenants": tenants, "providers": providers, "subject": "subject-" + nonce}


def identity(api, scope, *, tenant=0, provider=0, issuer=ISSUER, subject=None):
    return api.ExternalIdentity(
        tenant_id=scope["tenants"][tenant],
        identity_provider_id=scope["providers"][provider],
        issuer=issuer,
        subject=scope["subject"] if subject is None else subject,
    )


@contextmanager
def caller_transaction(database, tenant, *, read_only=False):
    from ai_support.db.transaction import tenant_transaction

    with database.connect(runtime=True) as db:
        db.read_only = read_only
        # Before tenant_transaction starts, no implicit psycopg transaction may
        # be opened: the caller must own the actual outer commit/rollback.
        with tenant_transaction(db, tenant_id=tenant, principal_id="verified-login-caller"):
            db.execute("SET LOCAL statement_timeout='5s'")
            db.execute("SET LOCAL lock_timeout='4s'")
            yield db


def authority_snapshot(database, scope):
    result = {}
    for table in AUTHORITY_TABLES:
        result[table] = database.observe(
            "SELECT row_to_json(t) FROM aep."
            + table
            + " t WHERE tenant_id=ANY(%s) ORDER BY row_to_json(t)::text",
            (list(scope["tenants"]),),
        )
    result["tenant_revisions"] = database.observe(
        "SELECT tenant_id,authorization_revision FROM aep.tenants "
        "WHERE tenant_id=ANY(%s) ORDER BY tenant_id",
        (list(scope["tenants"]),),
    )
    return result


def people(database, scope):
    return database.observe(
        "SELECT row_to_json(p) FROM aep.principals p "
        "WHERE tenant_id=ANY(%s) ORDER BY tenant_id,principal_id",
        (list(scope["tenants"]),),
    )


def resolve(api, db, external, *, email=None, display="Synthetic display"):
    return api.resolve_login_identity(db, identity=external, display_name=display, email=email)


def assert_result_matches_row(result, row):
    assert isinstance(result.principal_id, str) and result.principal_id
    assert type(result.authorization_revision) is int
    assert result.authorization_revision >= 0
    assert (result.principal_id, result.access_state, result.authorization_revision) == (
        row["principal_id"],
        row["access_state"],
        row["authorization_revision"],
    )


def test_product_connection_is_non_owner_without_bypassrls(database):
    with database.connect(runtime=True) as db:
        role = db.execute(
            "SELECT current_user,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole "
            "FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        assert role is not None and role[1:] == (False, False, False, False)
        owner = db.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone()
        assert owner is not None and owner[0] != role[0]
        rows = db.execute(
            "SELECT c.relname,pg_get_userbyid(c.relowner),c.relrowsecurity,c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='aep' AND c.relname IN ('principals','identity_providers')"
        ).fetchall()
        assert {row[0] for row in rows} == {"principals", "identity_providers"}
        assert all(row[1] != role[0] and row[2:] == (True, True) for row in rows)


@pytest.mark.parametrize("email", [None, "same-address@example.invalid"])
def test_first_login_creates_pending_principal_without_authority(
    identity_api, database, scope, email
):
    external = identity(identity_api, scope)
    before = authority_snapshot(database, scope)
    assert people(database, scope) == []
    with caller_transaction(database, external.tenant_id) as db:
        result = resolve(identity_api, db, external, email=email)
        assert result.access_state == "awaiting_assignment"
        # The resolver must not have committed before the caller exits.
        assert people(database, scope) == []
    rows = people(database, scope)
    assert len(rows) == 1
    row = rows[0][0]
    assert_result_matches_row(result, row)
    with pytest.raises((AttributeError, TypeError)):
        result.principal_id = "changed"
    assert tuple(
        row[name] for name in ("tenant_id", "identity_provider_id", "issuer", "subject")
    ) == (external.tenant_id, external.identity_provider_id, external.issuer, external.subject)
    assert row["email"] == ("" if email is None else email)
    assert authority_snapshot(database, scope) == before


def test_resolver_does_not_commit_or_replace_callers_transaction(identity_api, database, scope):
    external = identity(identity_api, scope)
    before = authority_snapshot(database, scope)

    class RollbackTrial(Exception):
        pass

    with pytest.raises(RollbackTrial), caller_transaction(database, external.tenant_id) as db:
        before_scope = db.execute(
            "SELECT current_setting('aep.tenant_id'),current_setting('aep.principal_id'),"
            "current_setting('aep.project_id'),pg_current_xact_id()::text,current_user"
        ).fetchone()
        resolve(identity_api, db, external)
        assert (
            db.execute(
                "SELECT current_setting('aep.tenant_id'),current_setting('aep.principal_id'),"
                "current_setting('aep.project_id'),pg_current_xact_id()::text,current_user"
            ).fetchone()
            == before_scope
        )
        assert people(database, scope) == []
        raise RollbackTrial
    assert people(database, scope) == []
    assert authority_snapshot(database, scope) == before


@pytest.mark.parametrize("dimension", ["tenant", "provider", "issuer", "subject"])
def test_each_identity_component_is_exact_and_equal_email_never_links(
    identity_api, database, scope, dimension
):
    first = identity(identity_api, scope)
    arguments = {
        "tenant": {"tenant": 1},
        "provider": {"provider": 1},
        "issuer": {"issuer": ISSUER + "/"},
        "subject": {"subject": scope["subject"].upper()},
    }
    second = identity(identity_api, scope, **arguments[dimension])
    before = authority_snapshot(database, scope)
    with caller_transaction(database, first.tenant_id) as db:
        original = resolve(identity_api, db, first, email="equal@example.invalid")
    with caller_transaction(database, second.tenant_id) as db:
        separate = resolve(identity_api, db, second, email="equal@example.invalid")
    assert separate.principal_id != original.principal_id
    assert len(people(database, scope)) == 2
    assert separate.access_state == original.access_state == "awaiting_assignment"
    assert authority_snapshot(database, scope) == before


def test_concurrent_exact_key_upserts_one_principal(identity_api, database, scope):
    external = identity(identity_api, scope)
    before = authority_snapshot(database, scope)
    barrier = Barrier(6, timeout=10)

    def callback(number):
        with caller_transaction(database, external.tenant_id) as db:
            barrier.wait()
            return resolve(identity_api, db, external, display=f"Callback {number}")

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(callback, number) for number in range(6)]
        results = [future.result(timeout=15) for future in futures]
    assert len({result.principal_id for result in results}) == 1
    assert all(result.access_state == "awaiting_assignment" for result in results)
    rows = people(database, scope)
    assert len(rows) == 1
    for result in results:
        assert_result_matches_row(result, rows[0][0])
    assert authority_snapshot(database, scope) == before


@pytest.mark.parametrize("state", ["active", "awaiting_assignment", "suspended"])
def test_repeat_login_preserves_principal_suspension_and_revision(
    identity_api, database, scope, state
):
    external = identity(identity_api, scope)
    with caller_transaction(database, external.tenant_id) as db:
        original = resolve(identity_api, db, external)
    # Explicit fixture establishes an existing lifecycle state; this is not a
    # claim that an API performed suspension or granted active access.
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (external.tenant_id,))
        db.execute(
            "UPDATE aep.principals SET access_state=%s,authorization_revision=23 "
            "WHERE tenant_id=%s AND principal_id=%s",
            (state, external.tenant_id, original.principal_id),
        )
    before = authority_snapshot(database, scope)
    with caller_transaction(database, external.tenant_id) as db:
        repeated = resolve(identity_api, db, external, email="changed@example.invalid")
    assert repeated.principal_id == original.principal_id
    assert repeated.access_state == state
    assert repeated.authorization_revision == 23
    rows = people(database, scope)
    assert len(rows) == 1
    assert_result_matches_row(repeated, rows[0][0])
    assert authority_snapshot(database, scope) == before


def test_repeat_login_preserves_existing_memberships_and_assignments(identity_api, database, scope):
    external = identity(identity_api, scope)
    with caller_transaction(database, external.tenant_id) as db:
        principal = resolve(identity_api, db, external)
    # Fixture-only prior authorization. The product resolver is not credited
    # with group creation, membership or grant assignment by this precondition.
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (external.tenant_id,))
        db.execute(
            "INSERT INTO aep.groups VALUES (%s,'prior-group','Existing group',NULL,9)",
            (external.tenant_id,),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,'prior-group',%s,9)",
            (external.tenant_id, principal.principal_id),
        )
        db.execute(
            "INSERT INTO aep.role_assignments VALUES "
            "(%s,'prior-assignment','prior-group','project-creator',NULL,9)",
            (external.tenant_id,),
        )
    before = authority_snapshot(database, scope)
    with caller_transaction(database, external.tenant_id) as db:
        result = resolve(identity_api, db, external, email="changed@example.invalid")
    assert result.principal_id == principal.principal_id
    assert authority_snapshot(database, scope) == before


@pytest.mark.parametrize("mode", ["unscoped", "foreign_tenant"])
def test_caller_scope_is_required_and_cannot_be_rebound(identity_api, database, scope, mode):
    from ai_support.db.transaction import tenant_transaction

    external = identity(identity_api, scope)
    before = authority_snapshot(database, scope)
    with database.connect(runtime=True) as db:
        if mode == "unscoped":
            with pytest.raises(identity_api.LoginContractError):
                resolve(identity_api, db, external)
        else:
            with tenant_transaction(
                db, tenant_id=scope["tenants"][1], principal_id="foreign-live-session"
            ):
                with pytest.raises(identity_api.LoginContractError):
                    resolve(identity_api, db, external)
                assert db.execute("SELECT current_setting('aep.tenant_id')").fetchone() == (
                    scope["tenants"][1],
                )
    assert people(database, scope) == []
    assert authority_snapshot(database, scope) == before


def test_sensitive_exact_identity_is_read_only(identity_api, database, scope):
    external = identity(identity_api, scope)
    with caller_transaction(database, external.tenant_id) as db:
        principal = resolve(identity_api, db, external)
    before = people(database, scope), authority_snapshot(database, scope)
    with caller_transaction(database, external.tenant_id, read_only=True) as db:
        # Real PostgreSQL read-only transaction prevents even a rolled-back
        # INSERT/UPDATE from masquerading as a read-only sensitive lookup.
        result = identity_api.require_same_identity(
            db, identity=external, expected_principal_id=principal.principal_id
        )
        assert result.principal_id == principal.principal_id
        assert result.access_state == principal.access_state
        assert result.authorization_revision == principal.authorization_revision
    assert (people(database, scope), authority_snapshot(database, scope)) == before


@pytest.mark.parametrize(
    "change", ["unknown", "tenant", "provider", "issuer", "subject", "principal", "suspended"]
)
def test_sensitive_denials_never_jit_or_mutate(identity_api, database, scope, change):
    external = identity(identity_api, scope)
    with caller_transaction(database, external.tenant_id) as db:
        principal = resolve(identity_api, db, external)
    candidate = external
    expected = principal.principal_id
    if change == "tenant":
        candidate = identity(identity_api, scope, tenant=1)
    elif change == "provider":
        candidate = identity(identity_api, scope, provider=1)
    elif change == "issuer":
        candidate = identity(identity_api, scope, issuer=ISSUER + "/")
    elif change in {"subject", "unknown"}:
        candidate = identity(identity_api, scope, subject="unseen-" + scope["subject"])
        if change == "subject":
            # Account switching also denies an already-existing second user;
            # the separate unknown case proves that no JIT insertion occurs.
            with caller_transaction(database, candidate.tenant_id) as db:
                other = resolve(identity_api, db, candidate)
            assert other.principal_id != principal.principal_id
    elif change == "principal":
        expected = "server-bound-different-principal"
    else:
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (external.tenant_id,))
            db.execute(
                "UPDATE aep.principals SET access_state='suspended',authorization_revision=31 "
                "WHERE tenant_id=%s AND principal_id=%s",
                (external.tenant_id, principal.principal_id),
            )
    before = people(database, scope), authority_snapshot(database, scope)
    with (
        caller_transaction(database, external.tenant_id, read_only=True) as db,
        pytest.raises(identity_api.LoginContractError),
    ):
        identity_api.require_same_identity(db, identity=candidate, expected_principal_id=expected)
    assert (people(database, scope), authority_snapshot(database, scope)) == before


def test_tenant_rls_hides_other_principals(identity_api, database, scope):
    for number in (0, 1):
        external = identity(identity_api, scope, tenant=number)
        with caller_transaction(database, external.tenant_id) as db:
            resolve(identity_api, db, external)
    with caller_transaction(database, scope["tenants"][0]) as db:
        assert db.execute("SELECT DISTINCT tenant_id FROM aep.principals").fetchall() == [
            (scope["tenants"][0],)
        ]
        assert (
            db.execute(
                "SELECT principal_id FROM aep.principals WHERE tenant_id=%s",
                (scope["tenants"][1],),
            ).fetchall()
            == []
        )
    assert len(people(database, scope)) == 2


def test_external_identity_is_immutable_and_forbids_extra_fields(identity_api, scope):
    external = identity(identity_api, scope)
    with pytest.raises((AttributeError, TypeError)):
        external.subject = "changed"
    with pytest.raises((identity_api.LoginContractError, TypeError)):
        identity_api.ExternalIdentity(
            tenant_id=scope["tenants"][0],
            identity_provider_id=scope["providers"][0],
            issuer=ISSUER,
            subject=scope["subject"],
            email="not-an-identity-component@example.invalid",
        )


@pytest.mark.parametrize("field", ["tenant_id", "identity_provider_id", "issuer", "subject"])
@pytest.mark.parametrize(
    "value", [None, "", True, 0, []], ids=["null", "empty", "bool", "integer", "array"]
)
def test_identity_components_are_nonempty_strings_without_coercion(
    identity_api, database, scope, field, value
):
    values = {
        "tenant_id": scope["tenants"][0],
        "identity_provider_id": scope["providers"][0],
        "issuer": ISSUER,
        "subject": scope["subject"],
    }
    values[field] = value
    before = authority_snapshot(database, scope)
    with (
        caller_transaction(database, scope["tenants"][0]) as db,
        pytest.raises(identity_api.LoginContractError),
    ):
        external = identity_api.ExternalIdentity(**values)
        resolve(identity_api, db, external)
    assert people(database, scope) == []
    assert authority_snapshot(database, scope) == before


# V3 controls appended to the original test proposal after static review.
# Historical prerequisite rows are not JIT success evidence.


def metadata_schema(database):
    rows = database.observe(
        "SELECT column_name,data_type,is_nullable FROM information_schema.columns "
        "WHERE table_schema='aep' AND table_name='identity_providers' ORDER BY column_name"
    )
    columns = {name: (kind, nullable) for name, kind, nullable in rows}
    assert "credential_ciphertext" not in columns
    assert columns["credential_location"] == ("jsonb", "YES")
    return columns


def identity_keys(database):
    return database.observe(
        "SELECT c.contype,c.confrelid::regclass::text,"
        "ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(n,i) "
        "JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.n ORDER BY k.i),"
        "ARRAY(SELECT a.attname::text FROM unnest(c.confkey) WITH ORDINALITY k(n,i) "
        "JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.n ORDER BY k.i) "
        "FROM pg_constraint c WHERE c.conrelid='aep.principals'::regclass "
        "AND c.contype IN ('p','u','f') ORDER BY c.contype,c.conname"
    )


def identity_memberships(database):
    roles = [
        row[field]
        for row in database.bindings.values()
        for field in ("owner_role", "runtime_role", "migration_role")
    ]
    rows = database.observe(
        "SELECT granted.rolname,member.rolname,a.admin_option,a.inherit_option,a.set_option "
        "FROM pg_auth_members a JOIN pg_roles granted ON granted.oid=a.roleid "
        "JOIN pg_roles member ON member.oid=a.member "
        "WHERE granted.rolname=ANY(%s) OR member.rolname=ANY(%s) "
        "ORDER BY granted.rolname,member.rolname,a.admin_option,a.inherit_option,a.set_option",
        (roles, roles),
    )
    expected = sorted(
        (row["owner_role"], row["migration_role"], False, False, True)
        for row in database.bindings.values()
    )
    # Compare the full list, not a set: extra grants or duplicate grantors fail.
    assert rows == expected
    runtime_roles = {row["runtime_role"] for row in database.bindings.values()}
    assert all(
        granted not in runtime_roles and member not in runtime_roles
        for granted, member, _admin, _inherit, _set in rows
    )
    return rows


def identity_authority_schema(database):
    roles = [
        row[field]
        for row in database.bindings.values()
        for field in ("owner_role", "runtime_role", "migration_role")
    ]
    return (
        database.observe(
            "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,"
            "rolinherit,rolreplication FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            (roles,),
        ),
        database.observe(
            "SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity,"
            "coalesce(relacl::text,'') FROM pg_class "
            "WHERE oid IN ('aep.principals'::regclass,'aep.identity_providers'::regclass) "
            "ORDER BY relname"
        ),
        database.observe(
            "SELECT schemaname,tablename,policyname,permissive,roles,cmd,qual,with_check "
            "FROM pg_policies WHERE schemaname='aep' "
            "AND tablename IN ('principals','identity_providers') ORDER BY tablename,policyname"
        ),
        identity_memberships(database),
    )


def assert_current_ledgers(rows):
    # Independent ordinary migration targets. A missing suffix, gap or
    # unreviewed successor must fail even if the product inventory also moved.
    targets = {"application": 71, "knowledge": 3, "memory": 3}
    assert set(rows) == set(targets)
    for name, target in targets.items():
        assert [version for version, _ in rows[name]] == list(range(1, target + 1))
        assert all(type(version) is int and applied is not None for version, applied in rows[name])


def test_v3_current_provider_schema_has_metadata_without_ciphertext(database):
    metadata_schema(database)
    assert_current_ledgers(database.ledger_rows())


def test_v3_provider_fk_and_four_part_unique_key_remain_exact(database):
    keys = identity_keys(database)
    assert (
        "f",
        "aep.identity_providers",
        ["tenant_id", "identity_provider_id"],
        ["tenant_id", "identity_provider_id"],
    ) in keys
    assert any(
        kind == "u" and columns == ["tenant_id", "identity_provider_id", "issuer", "subject"]
        for kind, _target, columns, _references in keys
    )
    assert any(
        kind == "p" and columns == ["tenant_id", "principal_id"]
        for kind, _target, columns, _references in keys
    )


def test_v3_missing_provider_still_denies_principal_insert(database, scope):
    import psycopg

    before = people(database, scope)
    with (
        pytest.raises(psycopg.errors.ForeignKeyViolation),
        caller_transaction(database, scope["tenants"][0]) as db,
    ):
        db.execute(
            "INSERT INTO aep.principals "
            "(tenant_id,principal_id,identity_provider_id,issuer,subject,email,"
            "display_name,access_state,authorization_revision) "
            "VALUES (%s,'forbidden-fixture-principal','missing-provider',%s,%s,'',"
            "'Expected FK denial','awaiting_assignment',0)",
            (scope["tenants"][0], ISSUER, scope["subject"]),
        )
    assert people(database, scope) == before


def test_v3_migration_replay_preserves_complete_ledgers_and_current_identity(
    identity_api, database, scope
):
    external = identity(identity_api, scope)
    with caller_transaction(database, external.tenant_id) as db:
        resolve(identity_api, db, external)
    before = (
        database.ledger_rows(),
        people(database, scope),
        authority_snapshot(database, scope),
        metadata_schema(database),
        identity_keys(database),
        identity_authority_schema(database),
    )
    database.migrate_current()
    database.migrate_current()
    assert (
        database.ledger_rows(),
        people(database, scope),
        authority_snapshot(database, scope),
        metadata_schema(database),
        identity_keys(database),
        identity_authority_schema(database),
    ) == before


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
def test_v3_three_domain_roles_and_database_owners_remain_separate(database, domain):
    import psycopg
    from psycopg import sql

    before_memberships = identity_memberships(database)
    binding = database.bindings[domain]
    name = binding["database_name"]
    with database.connect(name, runtime=True) as db:
        row = db.execute(
            "SELECT current_user,current_database(),rolsuper,rolbypassrls,rolcreatedb,"
            "rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        assert row == (binding["runtime_role"], name, False, False, False, False, False, False)
        assert db.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone() == (binding["owner_role"],)
        assert db.execute(
            "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=%s",
            (binding["owner_role"],),
        ).fetchone() == (False, False, False, False, False)
        # The savepoint contains the expected error without changing the caller role.
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"])))
        assert db.execute("SELECT current_user,session_user").fetchone() == (
            binding["runtime_role"],
            binding["runtime_role"],
        )
    assert identity_memberships(database) == before_memberships


@pytest.mark.parametrize(
    "mutation", ["missing_domain", "runtime_login", "wrong_role", "cross_domain_url"]
)
def test_v3_canonical_migration_denies_wrong_domain_authority_before_effects(database, mutation):
    from copy import deepcopy

    from ai_support.db.migrate import migrate

    database.assert_owned_targets()
    urls, bindings = dict(database.migration_urls), deepcopy(database.bindings)
    # All supplied URLs remain in this one already-proved owned allocation.
    if mutation == "missing_domain":
        del urls["memory_db"]
    elif mutation == "runtime_login":
        urls["application_db"] = database.runtime_urls["application_db"]
    elif mutation == "wrong_role":
        bindings["application"]["migration_role"] = bindings["knowledge"]["migration_role"]
    else:
        urls["application_db"] = database.migration_urls["knowledge_db"]
    before = (
        database.ledger_rows(),
        metadata_schema(database),
        identity_keys(database),
        identity_authority_schema(database),
    )
    with pytest.raises(ValueError):
        migrate(urls, bindings)
    assert (
        database.ledger_rows(),
        metadata_schema(database),
        identity_keys(database),
        identity_authority_schema(database),
    ) == before


@pytest.fixture
def historical_database(identity_api):
    path = Path(__file__).resolve().parents[2] / "fixtures" / "oidc_login" / "identity.py"
    spec = importlib.util.spec_from_file_location("historical_login_identity_fixture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with module.HistoricalIdentityDatabaseFixture() as value:
        yield value


def test_v3_real_historical_upgrade_preserves_declared_rows_and_removes_ciphertext(
    historical_database,
):
    database = historical_database
    declared = database.prerequisite
    tenant = declared["tenant_id"]
    before_ledger = database.ledger_rows()
    assert [row[0] for row in before_ledger["application"]] == [1, 2, 3]
    for name in ("knowledge", "memory"):
        assert [row[0] for row in before_ledger[name]] == [1]
    assert database.observe(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema='aep' "
        "AND table_name='identity_providers' AND column_name='credential_ciphertext'"
    ) == [(1,)]
    assert database.observe(
        "SELECT length(credential_ciphertext)>0 FROM aep.identity_providers WHERE tenant_id=%s",
        (tenant,),
    ) == [(True,)]
    provider_query = (
        "SELECT tenant_id,identity_provider_id,state,revision,connection,profile "
        "FROM aep.identity_providers WHERE tenant_id=%s"
    )
    principal_query = "SELECT row_to_json(p) FROM aep.principals p WHERE tenant_id=%s"
    before_rows = (
        database.observe(provider_query, (tenant,)),
        database.observe(principal_query, (tenant,)),
    )
    assert len(before_rows[0]) == len(before_rows[1]) == 1
    assert before_rows[1][0][0]["principal_id"] == declared["principal_id"]
    assert before_rows[1][0][0]["access_state"] == "suspended"
    before_keys = identity_keys(database)
    before_authority = identity_authority_schema(database)
    database.migrate_current()
    metadata_schema(database)
    after_ledger = database.ledger_rows()
    assert_current_ledgers(after_ledger)
    for name, original in before_ledger.items():
        assert after_ledger[name][: len(original)] == original
    assert (
        database.observe(provider_query, (tenant,)),
        database.observe(principal_query, (tenant,)),
    ) == before_rows
    assert database.observe(
        "SELECT credential_location FROM aep.identity_providers WHERE tenant_id=%s", (tenant,)
    ) == [(None,)]
    assert identity_keys(database) == before_keys
    assert identity_authority_schema(database) == before_authority
    assert database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE oid IN ('aep.principals'::regclass,'aep.identity_providers'::regclass) ORDER BY relname"
    ) == [("identity_providers", True, True), ("principals", True, True)]
    database.migrate_current()
    assert database.ledger_rows() == after_ledger
    assert (
        database.observe(provider_query, (tenant,)),
        database.observe(principal_query, (tenant,)),
    ) == before_rows
    assert identity_keys(database) == before_keys
    assert identity_authority_schema(database) == before_authority
