"""Tenant federation draft HTTPS trials; fixture grants are setup only."""

import copy
import hashlib
import importlib
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from psycopg.errors import InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.integration.migration_support import migration_function, migration_module

from ai_support.contracts import DATA, ContractRegistry
from ai_support.federation_drafts.policy import approved_profiles

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "federation_fixture", ROOT / "tests/fixtures/foundation.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database, monkeypatch, request):
    selection = getattr(request, "param", "configured")
    protected_file = fixture.protected_file

    def configure(path, content):
        # Declared platform input, injected before this independent fixture server starts.
        if path.name == "server.json" and selection != "absent":
            config = json.loads(content)
            config["settings"]["human_access"] = policy(
                [config["profile"]] if selection == "configured" else []
            )
            content = json.dumps(config).encode()
        return protected_file(path, content)

    monkeypatch.setattr(fixture, "protected_file", configure)
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (result.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments VALUES "
                "(%s,'federation-admin',%s,'tenant-administrator',NULL,1)",
                (result.tenant, result.group),
            )
        result.session = result.client.get("/v1/session").json()
        result.base = f"/v1/tenants/{result.tenant}/access/identity-providers"
        yield result


def policy(profiles):
    return {
        "identity_max_age_seconds": 3600,
        "bootstrap_secret_ref": None,
        "local_binding_key_ref": {
            "namespace_ref": "control",
            "secret_name": "local-binding-key",
            "key": "key",
            "consumer_id": "local-authentication",
        },
        "permission_catalog_digest": hashlib.sha256(
            (DATA / "current-human-access.json").read_bytes()
        ).hexdigest(),
        "approved_provider_profiles": profiles,
    }


def post(protocol, value, *, identity=None, headers=None):
    return protocol.client.post(
        protocol.base + ("/" + identity + "/draft" if identity is not None else ""),
        json=value,
        headers=headers or protocol.headers(protocol.session),
    )


def reservation(protocol):
    return {
        "display_name": "Reserved callback",
        "entra_directory_id": None,
        "client_id": None,
        "provider_kind": "oidc",
        "provider_profile_id": protocol.profile["profile_id"],
        "issuer": protocol.issuer,
    }


def counts(protocol, tables):
    return {
        table: protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )
        for table in tables
    }


def test_null_client_reservation_is_inert_and_has_exact_callback(protocol):
    tables = (
        "sessions",
        "principals",
        "groups",
        "group_memberships",
        "role_assignments",
        "oidc_transactions",
    )
    before = counts(protocol, tables)
    custody = protocol.custody.observations()
    authorization = protocol.database.observe(
        "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (protocol.tenant,)
    )
    exchange = (protocol.directory / "token-request-observed").stat().st_mtime_ns
    response = protocol.client.post(
        protocol.base, json=reservation(protocol), headers=protocol.headers(protocol.session)
    )
    assert counts(protocol, tables) == before
    assert protocol.custody.observations() == custody
    if response.status_code != 200:
        assert counts(protocol, ("identity_providers", "idempotency_requests")) == {
            "identity_providers": [(1,)],
            "idempotency_requests": [(0,)],
        }
    assert response.status_code == 200
    record = response.json()
    assert record["client_id"] is None and record["state"] == "draft"
    assert record["active_revision"] is None and record["first_activated_at"] is None
    assert record["credential"]["status"] == "absent"
    assert record["credential"]["credential_generation"] == 0
    assert (
        record["redirect_uri"]
        == protocol.origin + "/auth/callback/" + record["identity_provider_id"]
    )
    assert (
        protocol.client.get(protocol.base + "/" + record["identity_provider_id"]).json() == record
    )
    assert protocol.client.get(
        "/auth/login",
        params={"tenant": protocol.slug, "connection_id": record["identity_provider_id"]},
    ).status_code in (400, 401, 403, 404)
    assert (
        protocol.database.observe(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (protocol.tenant,)
        )
        == authorization
    )
    options = protocol.client.get("/auth/tenant-connections", params={"tenant": protocol.slug})
    assert options.status_code == 200
    assert [item["connection_id"] for item in options.json()["connections"]] == [protocol.provider]
    assert (
        protocol.client.get(
            "/auth/callback/" + record["identity_provider_id"],
            params={"code": "invalid", "state": "invalid", "iss": protocol.issuer},
        ).status_code
        == 400
    )
    assert (protocol.directory / "token-request-observed").stat().st_mtime_ns == exchange
    assert counts(protocol, tables) == before
    assert protocol.custody.observations() == custody


@pytest.mark.parametrize(
    "protocol,status", [("absent", 503), ("empty", 422)], indirect=["protocol"]
)
def test_missing_or_unapproved_policy_never_uses_stored_profile(protocol, status):
    assert post(protocol, reservation(protocol)).status_code == status
    assert counts(protocol, ("identity_providers", "idempotency_requests")) == {
        "identity_providers": [(1,)],
        "idempotency_requests": [(0,)],
    }


def test_policy_index_is_detached_and_rejects_duplicate_or_wrong_catalog(protocol):
    value = policy([copy.deepcopy(protocol.profile)])
    index = approved_profiles(value, ContractRegistry())
    identity = protocol.profile["profile_id"]
    value["approved_provider_profiles"][0]["issuer"] = "https://changed.invalid"
    assert index[identity].data["issuer"] == protocol.issuer
    with pytest.raises(TypeError):
        index[identity] = None
    with pytest.raises(ValueError, match="Duplicate"):
        approved_profiles(policy([protocol.profile, protocol.profile]), ContractRegistry())
    value = policy([protocol.profile])
    value["permission_catalog_digest"] = "0" * 64
    with pytest.raises(ValueError, match="catalog"):
        approved_profiles(value, ContractRegistry())


def test_revision_cas_receipt_history_and_null_client(protocol):
    headers = protocol.headers(protocol.session)
    command = reservation(protocol)
    response = post(protocol, command, headers=headers)
    assert response.status_code == 200
    first = response.json()
    identity = first["identity_provider_id"]
    assert post(protocol, command, headers=headers).json() == first
    assert (
        post(protocol, {**command, "display_name": "Changed"}, headers=headers).status_code == 409
    )
    for client in ("registered-client", None):
        value = {
            "display_name": "Revised",
            "client_id": client,
            "expected_revision": first["revision"],
            "provider_profile_id": command["provider_profile_id"],
        }
        retry = protocol.headers(protocol.session)
        changed = post(protocol, value, identity=identity, headers=retry)
        assert changed.status_code == 200
        assert changed.json()["revision"] == first["revision"] + 1
        assert changed.json()["redirect_uri"] == first["redirect_uri"]
        assert changed.json()["client_id"] == client
        assert post(protocol, value, identity=identity, headers=retry).json() == changed.json()
        assert post(protocol, value, identity=identity).status_code == 409
        first = changed.json()
    assert protocol.database.observe(
        "SELECT revision,record->>'client_id' FROM aep.federation_revisions "
        "WHERE tenant_id=%s AND identity_provider_id=%s ORDER BY revision",
        (protocol.tenant, identity),
    ) == [(1, None), (2, "registered-client"), (3, None)]
    for table in ("federation_audit", "federation_outbox"):
        assert counts(protocol, (table,))[table] == [(3,)]
    value = {
        "display_name": "Concurrent",
        "client_id": None,
        "expected_revision": 3,
        "provider_profile_id": command["provider_profile_id"],
    }
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: post(protocol, value, identity=identity), range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert post(protocol, command, headers=headers).json() == response.json()


def test_active_runtime_predecessor_and_client_identity_survive_edit(protocol):
    original = protocol.database.observe(
        "SELECT state,revision,connection,profile,credential_location FROM aep.identity_providers WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    value = {
        "display_name": "Candidate label",
        "client_id": original[0][2]["client_id"],
        "expected_revision": original[0][1],
        "provider_profile_id": protocol.profile["profile_id"],
    }
    response = post(protocol, value, identity=protocol.provider)
    assert response.status_code == 200
    record = response.json()
    assert record["state"] == "draft" and record["active_revision"] == original[0][1]
    assert record["first_activated_at"] == original[0][2]["first_activated_at"]
    assert (
        protocol.database.observe(
            "SELECT state,revision,connection,profile,credential_location FROM aep.identity_providers WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        == original
    )
    for client in (None, "different"):
        assert (
            post(
                protocol,
                {**value, "expected_revision": record["revision"], "client_id": client},
                identity=protocol.provider,
            ).status_code
            == 422
        )
    assert protocol.client.get("/v1/session").status_code == 200


def test_current_authority_scope_and_immutable_history(protocol):
    headers = protocol.headers(protocol.session)
    command = reservation(protocol)
    response = post(protocol, command, headers=headers)
    assert response.status_code == 200
    identity = response.json()["identity_provider_id"]
    assert (
        protocol.client.get(
            protocol.base.replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    with protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.other_tenant,))
        assert db.execute("SELECT count(*) FROM aep.federation_revisions").fetchone() == (0,)
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        for table in ("federation_revisions", "federation_audit", "federation_outbox"):
            for statement in (f"UPDATE aep.{table} SET record=record", f"DELETE FROM aep.{table}"):
                with pytest.raises(InsufficientPrivilege), db.transaction():
                    db.execute(statement)
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("DELETE FROM aep.role_assignments WHERE assignment_id='federation-admin'")
    assert post(protocol, command, headers=headers).status_code == 403
    assert protocol.client.get(protocol.base + "/" + identity).status_code == 403


@pytest.mark.parametrize("table", ["federation_audit", "federation_outbox"])
@pytest.mark.parametrize("revise", [False, True])
def test_journal_failure_rolls_back_candidate_head_and_receipt(protocol, table, revise):
    identity = None
    command = reservation(protocol)
    if revise:
        initial = post(protocol, command)
        assert initial.status_code == 200
        identity = initial.json()["identity_provider_id"]
        command = {
            "display_name": "Replacement",
            "client_id": "registered-client",
            "expected_revision": 1,
            "provider_profile_id": protocol.profile["profile_id"],
        }
    tables = (
        "identity_providers",
        "federation_revisions",
        "federation_audit",
        "federation_outbox",
        "idempotency_requests",
    )
    before = counts(protocol, tables)
    heads = protocol.database.observe(
        "SELECT identity_provider_id,candidate_revision FROM aep.identity_providers "
        "WHERE tenant_id=%s ORDER BY identity_provider_id",
        (protocol.tenant,),
    )
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_federation_event() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture event failure'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER reject_federation_event BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_federation_event()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert post(protocol, command, identity=identity, headers=headers).status_code == 500
        assert counts(protocol, tables) == before
        assert (
            protocol.database.observe(
                "SELECT identity_provider_id,candidate_revision FROM aep.identity_providers "
                "WHERE tenant_id=%s ORDER BY identity_provider_id",
                (protocol.tenant,),
            )
            == heads
        )
    finally:
        with protocol.database.connect() as db:
            db.execute(f"DROP TRIGGER reject_federation_event ON aep.{table}")
            db.execute("DROP FUNCTION aep.reject_federation_event()")
    assert post(protocol, command, identity=identity, headers=headers).status_code == 200


def test_bounded_listing_and_invalid_input(protocol):
    for index in range(3):
        assert (
            post(protocol, {**reservation(protocol), "display_name": str(index)}).status_code == 200
        )
    seen = []
    cursor = None
    for _ in range(4):
        response = protocol.client.get(
            protocol.base, params={"limit": 1, **({"cursor": cursor} if cursor else {})}
        )
        assert response.status_code == 200 and len(response.content) < 1024 * 1024
        page = response.json()
        seen.extend(item["identity_provider_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 4
    before = counts(protocol, ("idempotency_requests", "federation_revisions"))
    for change in (
        {"provider_profile_id": "unknown"},
        {"issuer": "https://wrong.invalid"},
        {"display_name": "\x00"},
        {"display_name": "  "},
        {"credential_value": "rejected"},
    ):
        assert post(protocol, {**reservation(protocol), **change}).status_code == 422
    assert protocol.client.get(protocol.base + "/%00").status_code == 422
    assert counts(protocol, ("idempotency_requests", "federation_revisions")) == before


def test_migration_preserves_active_snapshot_and_fails_atomically(monkeypatch):
    migration = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_federation")
    original_credentials = migration_function("migrate_federation_credentials")
    original_tests = migration_function("migrate_federation_tests")
    original_activation = migration_function("migrate_federation_activation")
    original_disablement = migration_function("migrate_federation_disablement")
    monkeypatch.setattr(
        migration_module("migrate_federation"), "migrate_federation", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_federation_credentials"),
        "migrate_federation_credentials",
        lambda *_: None,
    )
    # These later owners reference the omitted revision/audit/test tables.
    monkeypatch.setattr(
        migration_module("migrate_federation_tests"), "migrate_federation_tests", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_federation_activation"),
        "migrate_federation_activation",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_federation_disablement"),
        "migrate_federation_disablement",
        lambda *_: None,
    )
    with fixture.DatabaseFixture() as database, fixture.ProtocolFixture(database) as protocol:
        monkeypatch.setattr(migration_module("migrate_federation"), "migrate_federation", original)
        monkeypatch.setattr(
            migration_module("migrate_federation_credentials"),
            "migrate_federation_credentials",
            original_credentials,
        )
        monkeypatch.setattr(
            migration_module("migrate_federation_tests"), "migrate_federation_tests", original_tests
        )
        monkeypatch.setattr(
            migration_module("migrate_federation_activation"),
            "migrate_federation_activation",
            original_activation,
        )
        monkeypatch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            original_disablement,
        )
        before = database.observe(
            "SELECT tenant_id,identity_provider_id,state,revision,connection,profile,credential_location FROM aep.identity_providers"
        )
        bad = copy.deepcopy(before[0][4])
        bad["revision"] = 1.0
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("UPDATE aep.identity_providers SET connection=%s", (Jsonb(bad),))
        with pytest.raises(ValueError, match="Inconsistent"):
            migration.migrate(database.migration_urls, database.bindings)
        assert database.observe("SELECT to_regclass('aep.federation_revisions')") == [(None,)]
        assert database.observe(
            "SELECT count(*) FROM aep.application_migrations WHERE version=8"
        ) == [(0,)]
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("UPDATE aep.identity_providers SET connection=%s", (Jsonb(before[0][4]),))
        migration.migrate(database.migration_urls, database.bindings)
        migration.migrate(database.migration_urls, database.bindings)
        assert (
            database.observe(
                "SELECT tenant_id,identity_provider_id,state,revision,connection,profile,credential_location FROM aep.identity_providers"
            )
            == before
        )
        assert database.observe("SELECT candidate_revision FROM aep.identity_providers") == [(1,)]
        assert database.observe("SELECT record,profile FROM aep.federation_revisions") == [
            (before[0][4], before[0][5])
        ]
        assert protocol.login()[0].status_code == 303
