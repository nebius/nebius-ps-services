"""Native profile drafts over the existing owned HTTPS/PostgreSQL fixture."""

import hashlib
import importlib.util
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "native_connection_fixtures", Path(__file__).with_name("test_credential_connections.py")
)
connections = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connections)
# Reuse the existing resource owners, identity-creation setup and exact cleanup.
# Only these imported fixtures are collected; their test cases are not repeated.
database = connections.database
connection_protocol = connections.protocol
scoped, grant, revoke = connections.scoped, connections.grant, connections.revoke


@pytest.fixture
def protocol(connection_protocol):
    result = connection_protocol
    result.connection_base = result.base
    result.base = (
        f"/v1/tenants/{result.tenant}/projects/{result.project}/native-integration-profiles"
    )
    yield result


def configuration(**changes):
    return {
        "target": {"kind": "git", "definition_id": "unresolved-git"},
        "transport": "https",
        "authentication_profile_id": "unresolved-authentication",
        "connection_id": None,
        "endpoint_policy": {
            "destination_binding_id": "unresolved-destination",
            "approved_origin_ids": ["unresolved-origin"],
            "trust_bundle_ref": "unresolved-trust",
            "ssh_host_key_fingerprints": [],
            "authentication_origin_ids": [],
            "private_route_binding_id": None,
            "credentials_in_urls": False,
            "unapproved_redirects": False,
            "metadata_access": False,
        },
        "resource_allowlist": ["unresolved-resource"],
        "operations": ["fetch"],
        "max_concurrency": 1,
        "deadline_seconds": 60,
        "environment_id": "test-environment",
        **changes,
    }


def create(protocol, value=None, headers=None):
    return protocol.client.post(
        protocol.base,
        json=value or configuration(),
        headers=headers or protocol.headers(protocol.session),
    )


def revise(protocol, record, value=None, *, expected=None, headers=None):
    return protocol.client.post(
        protocol.base + "/" + record["profile_id"] + "/revisions",
        json={
            "expected_revision": record["revision"] if expected is None else expected,
            "configuration": value or configuration(),
        },
        headers=headers or protocol.headers(protocol.session),
    )


def reserve(protocol, profile, **changes):
    return protocol.client.post(
        protocol.connection_base,
        json=connections.configuration(
            protocol,
            target=profile["target"],
            integration_profile_id=profile["profile_id"],
            **changes,
        ),
        headers=protocol.headers(protocol.session),
    )


def effects(protocol):
    result = connections.effects(protocol)
    for table in ("native_profile_heads", "native_profile_revisions"):
        result[table] = protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
    return result


def history(protocol, identity):
    return protocol.database.observe(
        "SELECT revision,configuration_bytes,configuration_digest,record FROM aep.native_profile_revisions "
        "WHERE tenant_id=%s AND application_project_id=%s AND profile_id=%s ORDER BY revision",
        (protocol.tenant, protocol.project, identity),
    )


def assert_profile_delta(before, after, *, revision=False):
    changed = {"native_profile_revisions", "access_audit", "access_outbox", "idempotency_requests"}
    if not revision:
        changed.add("native_profile_heads")
    assert all(after[table] == value + (table in changed) for table, value in before.items())


def test_create_reserve_revise_and_independent_persistence(protocol):
    value, headers = configuration(), protocol.headers(protocol.session)
    before, epochs = effects(protocol), connections.authority(protocol)
    created = create(protocol, value, headers)
    assert created.status_code == 201
    record = created.json()
    ContractRegistry().validate("NativeIntegrationProfile", record)
    assert record["state"] == "draft" and record["revision"] == 1
    assert (
        record["connection_id"]
        is record["qualification_evidence_ref"]
        is record["configuration_review_evidence_ref"]
        is None
    )
    assert record["configuration_digest"] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert protocol.client.get(created.headers["location"]).json() == record
    assert protocol.client.get(protocol.base).json()["items"] == [record]
    assert_profile_delta(before, effects(protocol))
    reservation = reserve(protocol, record)
    assert reservation.status_code == 201
    connection = reservation.json()
    value["connection_id"] = connection["connection_id"]
    before = effects(protocol)
    updated = revise(protocol, record, value)
    assert updated.status_code == 200 and updated.json()["revision"] == 2
    assert_profile_delta(before, effects(protocol), revision=True)
    rows = history(protocol, record["profile_id"])
    assert [r[0] for r in rows] == [1, 2]
    assert bytes(rows[1][1]) == canonical_json(value)
    assert rows[1][2] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert [r[3] for r in rows] == [record, updated.json()]
    assert protocol.database.observe(
        "SELECT revision FROM aep.native_profile_heads WHERE profile_id=%s", (record["profile_id"],)
    ) == [(2,)]
    assert protocol.client.get(reservation.headers["location"]).json() == connection
    assert connections.authority(protocol) == epochs


def test_exact_concurrency_history_replay_conflict_expiry_and_cas(protocol):
    headers = protocol.headers(protocol.session)
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create(protocol, headers=headers), range(2)))
    assert [r.status_code for r in results] == [201, 201]
    record = results[0].json()
    assert results[1].json() == record
    assert_profile_delta(before, effects(protocol))
    revision_headers = protocol.headers(protocol.session)
    successor = revise(protocol, record, headers=revision_headers)
    assert successor.status_code == 200
    with ThreadPoolExecutor(max_workers=2) as executor:
        raced = list(executor.map(lambda _: revise(protocol, successor.json()), range(2)))
    assert sorted(r.status_code for r in raced) == [200, 409]
    before = effects(protocol)
    assert create(protocol, headers=headers).json() == record
    assert revise(protocol, record, headers=revision_headers).json() == successor.json()
    assert create(protocol, configuration(deadline_seconds=61), headers).status_code == 409
    assert revise(protocol, record).status_code == 409
    assert effects(protocol) == before
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' WHERE retry_key=%s",
            (headers["Idempotency-Key"],),
        )
    assert create(protocol, headers=headers).status_code == 410
    assert effects(protocol) == before


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_current_permissions_before_new_or_replayed_mutation(protocol, role):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    revoke(protocol, role)
    before = effects(protocol)
    assert create(protocol, headers=headers).status_code == 403
    assert create(protocol).status_code == 403
    assert revise(protocol, created.json()).status_code == 403
    expected = 403 if role == "integration-administrator" else 200
    assert protocol.client.get(created.headers["location"]).status_code == expected
    assert protocol.client.get(protocol.base).status_code == expected
    assert effects(protocol) == before


def test_suspended_project_and_foreign_scope(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    assert (
        protocol.client.get(
            created.headers["location"].replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    other = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Other native scope"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=other)
    assert (
        protocol.client.get(
            created.headers["location"].replace(protocol.project, other)
        ).status_code
        == 404
    )
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE application_project_id=%s",
            (protocol.project,),
        )
    before = effects(protocol)
    assert create(protocol, headers=headers).status_code == 403
    assert revise(protocol, created.json()).status_code == 403
    assert protocol.client.get(protocol.base).status_code == 403
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment_id", "different"),
        ("integration_profile_id", "other-profile"),
        ("authentication_profile_id", "other-authentication"),
        ("destination_binding_id", "other-destination"),
        ("target", {"kind": "git", "definition_id": "other-definition"}),
        ("target", {"kind": "provider_api", "definition_id": "unresolved-git"}),
    ],
)
def test_reserved_connection_mismatch_cannot_attach_or_rebind(protocol, field, value):
    created = create(protocol).json()
    # Anonymous intent avoids needing a foreign environment identity; it remains reserved.
    changes = {"auth_profile": "none", "identity_id": None, field: value}
    reservation_value = connections.configuration(
        protocol, target=created["target"], integration_profile_id=created["profile_id"]
    )
    reservation_value.update(changes)
    response = protocol.client.post(
        protocol.connection_base, json=reservation_value, headers=protocol.headers(protocol.session)
    )
    assert response.status_code == 201
    before = effects(protocol)
    assert (
        revise(
            protocol, created, configuration(connection_id=response.json()["connection_id"])
        ).status_code
        == 409
    )
    assert effects(protocol) == before
    assert protocol.client.get(response.headers["location"]).json() == response.json()


def test_missing_foreign_connection_environment_and_ssh_discrimination(protocol):
    created = create(protocol).json()
    before = effects(protocol)
    assert revise(protocol, created, configuration(connection_id="missing")).status_code == 404
    assert revise(protocol, created, configuration(environment_id="changed")).status_code == 409
    assert effects(protocol) == before
    other = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Foreign connection scope"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=other)
    foreign = reserve(
        protocol, created, application_project_id=other, auth_profile="none", identity_id=None
    )
    assert foreign.status_code == 201
    before = effects(protocol)
    assert (
        revise(
            protocol, created, configuration(connection_id=foreign.json()["connection_id"])
        ).status_code
        == 404
    )
    assert effects(protocol) == before
    reserved = reserve(protocol, created, auth_profile="ssh_key")
    assert reserved.status_code == 201
    value = configuration(connection_id=reserved.json()["connection_id"])
    assert revise(protocol, created, value).status_code == 409
    value["transport"] = "ssh"
    assert revise(protocol, created, value).status_code == 422
    value["endpoint_policy"]["ssh_host_key_fingerprints"] = ["declared-unqualified-key"]
    assert revise(protocol, created, value).status_code == 200


def test_byte_bounded_page_keeps_large_valid_records_and_continuation(protocol):
    value = configuration()
    # Four bounded declaration arrays, each with distinct 512-character values.
    large = [f"{index:03d}" + "\U0001f642" * 509 for index in range(100)]
    value["resource_allowlist"] = large
    for field in ("approved_origin_ids", "authentication_origin_ids", "ssh_host_key_fingerprints"):
        value["endpoint_policy"][field] = large
    records = []
    for _ in range(2):
        response = create(protocol, value)
        assert response.status_code == 201
        records.append(response.json())
    assert len(canonical_json(records[0])) > 1024 * 1024 // 2
    first = protocol.client.get(protocol.base)
    assert first.status_code == 200 and len(first.content) <= 1024 * 1024
    page = first.json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    second = protocol.client.get(protocol.base, params={"cursor": page["next_cursor"]})
    assert second.status_code == 200 and len(second.content) <= 1024 * 1024
    assert second.json()["next_cursor"] is None
    assert {row["profile_id"] for row in page["items"] + second.json()["items"]} == {
        row["profile_id"] for row in records
    }


def test_closed_commands_transport_guards_and_excluded_effect_routes(protocol):
    before = effects(protocol)
    for changes in [
        {"state": "active"},
        {"revision": 1},
        {"configuration_digest": "0" * 64},
        {"max_concurrency": True},
        {"max_concurrency": 1.0},
        {"deadline_seconds": 3601},
        {"environment_id": "bad\0id"},
        {"resource_allowlist": ["a", "a"]},
    ]:
        assert create(protocol, configuration(**changes)).status_code == 422
    for changes, expected in [
        ({"Origin": "https://wrong.example"}, 403),
        ({"X-CSRF-Token": "wrong"}, 403),
        ({"X-AEP-Contract-Identity": "0" * 64}, 409),
        ({"Idempotency-Key": "bad.key.with.dots"}, 422),
    ]:
        assert (
            create(protocol, headers={**protocol.headers(protocol.session), **changes}).status_code
            == expected
        )
    headers = list(protocol.headers(protocol.session).items()) + [
        ("Idempotency-Key", "second-original-key")
    ]
    assert create(protocol, headers=headers).status_code == 422
    assert (
        protocol.client.get(
            protocol.base, params={"environment_id": "test-environment"}
        ).status_code
        == 400
    )
    assert effects(protocol) == before
    created = create(protocol).json()
    for revision in [True, 1.0, 0, 2**53]:
        assert revise(protocol, created, expected=revision).status_code in (400, 422)
    for action in ("verify", "activate", "disable", "revoke"):
        assert (
            protocol.client.post(
                protocol.base + "/" + created["profile_id"] + "/" + action,
                json={},
                headers=protocol.headers(protocol.session),
            ).status_code
            == 503
        )


def test_bounded_pagination_current_scope_and_no_environment_filter(protocol):
    records = [
        create(protocol, configuration(environment_id="environment-" + str(i))).json()
        for i in range(4)
    ]
    assert len(protocol.client.get(protocol.base).json()["items"]) == 4
    response = protocol.client.get(protocol.base, params={"limit": 1})
    assert response.status_code == 200
    page = response.json()
    cursor = page["next_cursor"]
    original_cursor = cursor
    seen = [page["items"][0]["profile_id"]]
    while cursor:
        page = protocol.client.get(protocol.base, params={"limit": 1, "cursor": cursor}).json()
        seen.extend(row["profile_id"] for row in page["items"])
        cursor = page["next_cursor"]
    assert set(seen) == {row["profile_id"] for row in records} and len(seen) == 4
    for params in [
        {"limit": 0},
        {"limit": 101},
        {"cursor": "bad"},
        {"environment_id": "environment-0"},
    ]:
        assert protocol.client.get(protocol.base, params=params).status_code == 400
    other = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Cursor scope"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=other)
    assert (
        protocol.client.get(
            protocol.base.replace(protocol.project, other), params={"cursor": original_cursor}
        ).status_code
        == 400
    )
    fresh_cursor = protocol.client.get(protocol.base, params={"limit": 1}).json()["next_cursor"]
    revoke(protocol, "credential-administrator")
    assert protocol.client.get(protocol.base, params={"cursor": fresh_cursor}).status_code == 400


@pytest.mark.parametrize("revision", [False, True])
def test_outbox_failure_rolls_back_head_history_and_receipt(protocol, revision):
    created = create(protocol).json() if revision else None
    before = effects(protocol)
    headers = protocol.headers(protocol.session)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_native_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.record->>'operation' IN ('create_native_integration_profile','revise_nativeintegrationprofile') THEN RAISE EXCEPTION 'fixture failure'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_native_outbox BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_native_outbox()"
        )
    try:
        response = (
            revise(protocol, created, headers=headers)
            if revision
            else create(protocol, headers=headers)
        )
        assert response.status_code == 500 and effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_native_outbox ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_native_outbox()")
    response = (
        revise(protocol, created, headers=headers)
        if revision
        else create(protocol, headers=headers)
    )
    assert response.status_code == (200 if revision else 201)


@pytest.mark.parametrize("replay", [False, True])
def test_expiry_after_receipt_wait_prevents_effect_or_replay(protocol, replay):
    headers = protocol.headers(protocol.session)
    if replay:
        assert create(protocol, headers=headers).status_code == 201
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scope = (
                protocol.tenant,
                protocol.session["principal_id"],
                "create_native_integration_profile",
                protocol.base,
                headers["Idempotency-Key"],
            )
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            future = executor.submit(create, protocol, headers=headers)
            connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert effects(protocol) == before


def test_expiry_after_head_wait_rolls_back_revision(protocol):
    created = create(protocol).json()
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scoped(blocker, protocol)
            blocker.execute(
                "SELECT revision FROM aep.native_profile_heads WHERE profile_id=%s FOR UPDATE",
                (created["profile_id"],),
            )
            future = executor.submit(revise, protocol, created)
            connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert effects(protocol) == before


def test_sql_constraints_rls_runtime_permissions_and_repeat_migration(protocol):
    created = create(protocol).json()
    for table in ("native_profile_heads", "native_profile_revisions"):
        assert protocol.database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ) == [(True, True)]
        for tenant, project in [
            (protocol.tenant, "foreign"),
            (protocol.other_tenant, protocol.project),
        ]:
            with protocol.database.connect(runtime=True) as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
                db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
                assert (
                    db.execute(
                        sql.SQL("SELECT * FROM aep.{}").format(sql.Identifier(table))
                    ).fetchall()
                    == []
                )
    for statement in [
        "UPDATE aep.native_profile_revisions SET record=record",
        "DELETE FROM aep.native_profile_revisions",
        "DELETE FROM aep.native_profile_heads",
        "UPDATE aep.native_profile_heads SET environment_id=environment_id",
    ]:
        with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            db.execute(statement)
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.native_profile_heads SET revision=revision WHERE profile_id=%s",
            (created["profile_id"],),
        )
    reserved = reserve(protocol, created)
    assert reserved.status_code == 201
    for mutation in (
        "digest",
        "projection",
        "environment",
        "unheaded",
        "connection_target",
        "connection_authentication",
        "connection_destination",
    ):
        with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            value = configuration(
                environment_id="different" if mutation == "environment" else "test-environment"
            )
            if mutation.startswith("connection_"):
                value["connection_id"] = reserved.json()["connection_id"]
                if mutation == "connection_target":
                    value["target"]["definition_id"] = "other-definition"
                elif mutation == "connection_authentication":
                    value["authentication_profile_id"] = "other-authentication"
                else:
                    value["endpoint_policy"]["destination_binding_id"] = "other-destination"
            raw = canonical_json(value)
            digest = hashlib.sha256(raw).hexdigest()
            row = {**created, **value, "revision": 2, "configuration_digest": digest}
            if mutation == "projection":
                row["state"] = "active"
            db.execute(
                "INSERT INTO aep.native_profile_revisions (tenant_id,application_project_id,profile_id,environment_id,revision,configuration_bytes,configuration_digest,connection_id,record) VALUES (%s,%s,%s,%s,2,%s,%s,%s,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    created["profile_id"],
                    value["environment_id"],
                    raw,
                    "0" * 64 if mutation == "digest" else digest,
                    value["connection_id"],
                    Jsonb(row),
                ),
            )
            if mutation != "unheaded":
                # Settle the head so the deferred orphan guard cannot mask a
                # missing digest, projection or connection constraint.
                db.execute(
                    "UPDATE aep.native_profile_heads SET revision=2 WHERE profile_id=%s",
                    (created["profile_id"],),
                )
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    with protocol.database.connect() as db:
        ledger = sql.Identifier(
            "aep", protocol.database.bindings["application"]["migration_ledger"].split(".")[-1]
        )
        assert db.execute(
            sql.SQL("SELECT count(*) FROM {} WHERE version=24").format(ledger)
        ).fetchone() == (1,)
    assert protocol.client.get(protocol.base + "/" + created["profile_id"]).json() == created
