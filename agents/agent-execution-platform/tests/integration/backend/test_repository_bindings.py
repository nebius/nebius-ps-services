"""Inert repository drafts through actual HTTPS and PostgreSQL ownership.

Identity/permission fixtures precede product calls. Fault injection is separate
from the create/revise/read workflow; no provider or credential custody is used.
"""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.integration.backend import test_credential_connections as connections

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
database = connections.database
connection_protocol = connections.protocol
scoped = connections.scoped


@pytest.fixture
def protocol(connection_protocol):
    result = connection_protocol
    result.connection_base = result.base
    result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/repositories"
    # Declared fixture grant: repository reads are an independently assignable
    # permission; integration/credential management does not imply it.
    role = {
        "tenant_id": result.tenant,
        "role_id": "repository-reader",
        "name": "Repository reader",
        "kind": "custom",
        "scope": "project",
        "permissions": ["project.view", "project.repositories.read"],
        "revision": 1,
    }
    with result.database.connect() as db:
        scoped(db, result)
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,record,page_key) VALUES (%s,%s,'project',1,%s,%s)",
            (
                result.tenant,
                role["role_id"],
                Jsonb(role),
                hashlib.sha256(role["role_id"].encode()).digest(),
            ),
        )
    connections.grant(result, role["role_id"])
    result.session = result.client.get(
        "/v1/session", params={"application_project_id": result.project}
    ).json()
    yield result


def reserve(protocol, *, kind="git", **changes):
    response = protocol.client.post(
        protocol.connection_base,
        json=connections.configuration(
            protocol, target={"kind": kind, "definition_id": "declared-" + kind}, **changes
        ),
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 201
    return response.json()


def configuration(connection, **changes):
    return {
        "connection_id": connection["connection_id"],
        "provider_api_connection_id": None,
        "repository_resource_id": "unresolved-repository",
        "allowed_refs": ["refs/heads/main"],
        **changes,
    }


def create(protocol, value, headers=None):
    return protocol.client.post(
        protocol.base, json=value, headers=headers or protocol.headers(protocol.session)
    )


def revise(protocol, record, value, headers=None, expected=None):
    return protocol.client.post(
        protocol.base + "/" + record["repository_id"] + "/revisions",
        json={
            "expected_revision": record["revision"] if expected is None else expected,
            "configuration": value,
        },
        headers=headers or protocol.headers(protocol.session),
    )


def disconnect(protocol, connection):
    return protocol.client.post(
        protocol.connection_base + "/" + connection["connection_id"] + "/disconnect",
        json={
            "expected_generation": connection["generation"],
            "expected_authorization_generation": connection["authorization_generation"],
        },
        headers=protocol.headers(protocol.session),
    )


def effects(protocol):
    result = connections.effects(protocol)
    for table in ("repository_heads", "repository_revisions"):
        result[table] = protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
    return result


def assert_delta(before, after, *, revision=False):
    changed = {"repository_revisions", "access_audit", "access_outbox", "idempotency_requests"}
    if not revision:
        changed.add("repository_heads")
    assert all(after[table] == count + (table in changed) for table, count in before.items())


def test_create_revise_reads_exact_bytes_and_preserves_authorization(protocol):
    connection = reserve(protocol)
    provider = reserve(protocol, kind="provider_api")
    value = configuration(connection, provider_api_connection_id=provider["connection_id"])
    before, authority = effects(protocol), connections.authority(protocol)
    response = create(protocol, value)
    assert response.status_code == 201
    record = response.json()
    ContractRegistry().validate("RepositoryBinding", record)
    assert record["state"] == "draft" and record["configuration_review_evidence_ref"] is None
    assert record["environment_id"] == connection["environment_id"]
    assert record["configuration_digest"] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert protocol.client.get(response.headers["location"]).json() == record
    assert protocol.client.get(protocol.base).json()["items"] == [record]
    assert_delta(before, effects(protocol))
    before = effects(protocol)
    changed = {**value, "allowed_refs": ["refs/heads/review"]}
    successor = revise(protocol, record, changed)
    assert successor.status_code == 200 and successor.json()["revision"] == 2
    assert_delta(before, effects(protocol), revision=True)
    rows = protocol.database.observe(
        "SELECT revision,configuration_bytes,record FROM aep.repository_revisions WHERE repository_id=%s ORDER BY revision",
        (record["repository_id"],),
    )
    assert [(r[0], bytes(r[1]), r[2]) for r in rows] == [
        (1, canonical_json(value), record),
        (2, canonical_json(changed), successor.json()),
    ]
    assert connections.authority(protocol) == authority


def test_concurrent_exact_retry_cas_and_historical_replay_after_disconnect(protocol):
    connection = reserve(protocol)
    value, headers = configuration(connection), protocol.headers(protocol.session)
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create(protocol, value, headers), range(2)))
    assert [r.status_code for r in results] == [201, 201]
    record = results[0].json()
    assert results[1].json() == record
    assert_delta(before, effects(protocol))
    revision_headers = protocol.headers(protocol.session)
    changed = {**value, "allowed_refs": ["refs/heads/review"]}
    successor = revise(protocol, record, changed, revision_headers)
    assert successor.status_code == 200
    with ThreadPoolExecutor(max_workers=2) as executor:
        raced = list(executor.map(lambda _: revise(protocol, successor.json(), value), range(2)))
    assert sorted(r.status_code for r in raced) == [200, 409]
    assert disconnect(protocol, connection).status_code == 202
    before = effects(protocol)
    assert create(protocol, value, headers).json() == record
    assert revise(protocol, record, changed, revision_headers).json() == successor.json()
    assert create(protocol, value).status_code == 409
    assert create(protocol, changed, headers).status_code == 409
    assert revise(protocol, record, value).status_code == 409
    assert effects(protocol) == before


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_current_grants_precede_history(protocol, role):
    value, headers = configuration(reserve(protocol)), protocol.headers(protocol.session)
    response = create(protocol, value, headers)
    assert response.status_code == 201
    connections.revoke(protocol, role)
    before = effects(protocol)
    assert create(protocol, value, headers).status_code == 403
    assert create(protocol, value).status_code == 403
    assert revise(protocol, response.json(), value).status_code == 403
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "transport_kind",
        "provider_kind",
        "provider_environment",
        "same_connection",
        "disconnected",
    ],
)
def test_connection_target_scope_and_disconnection_prevent_new_attachment(protocol, fault):
    connection = reserve(protocol, kind="mcp" if fault == "transport_kind" else "git")
    value = configuration(connection)
    if fault == "missing":
        value["connection_id"] = "absent"
    elif fault == "same_connection":
        value["provider_api_connection_id"] = connection["connection_id"]
    elif fault.startswith("provider"):
        if fault == "provider_environment":
            # Anonymous reservation permits independent declared environment;
            # this fixture does not mutate an existing identity pin.
            provider = reserve(
                protocol,
                kind="provider_api",
                environment_id="other",
                identity_id=None,
                auth_profile="none",
            )
        else:
            provider = reserve(protocol, kind="git")
        value["provider_api_connection_id"] = provider["connection_id"]
    elif fault == "disconnected":
        assert disconnect(protocol, connection).status_code == 202
    before = effects(protocol)
    assert create(protocol, value).status_code == (404 if fault == "missing" else 409)
    assert effects(protocol) == before


def test_environment_cannot_change_and_foreign_resource_is_hidden(protocol):
    value = configuration(reserve(protocol))
    response = create(protocol, value)
    assert response.status_code == 201
    other = reserve(protocol, environment_id="other", identity_id=None, auth_profile="none")
    before = effects(protocol)
    assert revise(protocol, response.json(), configuration(other)).status_code == 409
    assert (
        protocol.client.get(
            response.headers["location"].replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    assert effects(protocol) == before


@pytest.mark.parametrize("revision", [False, True])
def test_outbox_failure_rolls_back_all_effects_and_same_retry_can_succeed(protocol, revision):
    value = configuration(reserve(protocol))
    record = create(protocol, value).json() if revision else None
    before, headers = effects(protocol), protocol.headers(protocol.session)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_repository_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected outbox failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_repository_audit BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_repository_audit()"
        )

    def action():
        return (
            revise(protocol, record, value, headers)
            if revision
            else create(protocol, value, headers)
        )

    try:
        assert action().status_code == 500
        assert effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_repository_audit ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_repository_audit()")
    assert action().status_code == (200 if revision else 201)


@pytest.mark.parametrize("wait", ["receipt", "head", "connection"])
def test_session_expiry_after_actual_lock_wait_prevents_effect(protocol, wait):
    connection = reserve(protocol)
    value = configuration(connection)
    record = create(protocol, value).json()
    headers = protocol.headers(protocol.session)
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scoped(blocker, protocol)
            if wait == "receipt":
                key = (
                    protocol.tenant,
                    protocol.session["principal_id"],
                    "create_repository",
                    protocol.base,
                    headers["Idempotency-Key"],
                )
                blocker.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(key),)
                )
            elif wait == "head":
                blocker.execute(
                    "SELECT revision FROM aep.repository_heads WHERE repository_id=%s FOR UPDATE",
                    (record["repository_id"],),
                )
            else:
                blocker.execute(
                    "SELECT connection_id FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
                    (connection["connection_id"],),
                )
            with protocol.database.connect() as db:
                scoped(db, protocol)
                db.execute(
                    "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
                    (protocol.tenant,),
                )
                # Keep the declared session internally valid before the wait;
                # an idle deadline beyond absolute expiry is unavailable evidence.
                db.execute(
                    "UPDATE aep.session_activity a SET idle_expires_at=s.expires_at FROM aep.sessions s WHERE a.tenant_id=s.tenant_id AND a.session_hash=s.session_hash AND a.tenant_id=%s",
                    (protocol.tenant,),
                )
            future = (
                executor.submit(revise, protocol, record, value, headers)
                if wait == "head"
                else executor.submit(create, protocol, value, headers)
            )
            connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert effects(protocol) == before


def test_closed_inputs_guards_pagination_and_excluded_actions(protocol):
    value = configuration(reserve(protocol))
    for field, entry in [
        ("environment_id", "injected"),
        ("state", "active"),
        ("repository_id", "forged"),
        ("allowed_refs", []),
        ("allowed_refs", ["a", "a"]),
        ("repository_resource_id", "a\0b"),
    ]:
        assert create(protocol, {**value, field: entry}).status_code == 422
    bad = protocol.headers(protocol.session)
    bad["Origin"] = "https://foreign.invalid"
    assert create(protocol, value, bad).status_code == 403
    bad = protocol.headers(protocol.session)
    bad.pop("X-CSRF-Token")
    assert create(protocol, value, bad).status_code == 403
    records = [
        create(protocol, {**value, "repository_resource_id": str(i)}).json() for i in range(3)
    ]
    seen, cursor = [], None
    while True:
        params = {"limit": 1, **({"cursor": cursor} if cursor else {})}
        response = protocol.client.get(protocol.base, params=params)
        assert response.status_code == 200
        page = response.json()
        seen.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert {r["repository_id"] for r in seen} == {r["repository_id"] for r in records}
    for action in ("activate", "verify", "disable", "revoke", "fetch", "resolve"):
        assert (
            protocol.client.post(
                protocol.base + "/" + records[0]["repository_id"] + "/" + action,
                json={},
                headers=protocol.headers(protocol.session),
            ).status_code
            == 503
        )


def test_sql_immutability_scope_projection_canonical_and_orphan_guards(protocol):
    value = configuration(reserve(protocol))
    record = create(protocol, value).json()
    for table in ("repository_heads", "repository_revisions"):
        with protocol.database.connect(runtime=True) as db:
            scoped(db, protocol, "foreign")
            assert (
                db.execute(sql.SQL("SELECT * FROM aep.{}").format(sql.Identifier(table))).fetchall()
                == []
            )
    for statement in (
        "DELETE FROM aep.repository_heads",
        "UPDATE aep.repository_revisions SET record=record",
        "UPDATE aep.repository_heads SET environment_id=environment_id",
    ):
        with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            db.execute(statement)
    for fault in ("digest", "record", "canonical", "unheaded", "environment", "duplicate_refs"):
        with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            proposal = {**value, "allowed_refs": ["a", "a"]} if fault == "duplicate_refs" else value
            raw = canonical_json(proposal) + (b"\n" if fault == "canonical" else b"")
            digest = hashlib.sha256(raw).hexdigest()
            environment = "other" if fault == "environment" else record["environment_id"]
            projection = {
                **record,
                **proposal,
                "revision": 2,
                "environment_id": environment,
                "configuration_digest": digest,
            }
            if fault == "record":
                projection["state"] = "active"
            db.execute(
                "INSERT INTO aep.repository_revisions (tenant_id,application_project_id,repository_id,environment_id,revision,configuration_bytes,configuration_digest,connection_id,provider_api_connection_id,record) VALUES (%s,%s,%s,%s,2,%s,%s,%s,%s,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    record["repository_id"],
                    environment,
                    raw,
                    "a" * 64 if fault == "digest" else digest,
                    value["connection_id"],
                    value["provider_api_connection_id"],
                    Jsonb(projection),
                ),
            )
            if fault != "unheaded":
                db.execute(
                    "UPDATE aep.repository_heads SET revision=2 WHERE repository_id=%s",
                    (record["repository_id"],),
                )
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert protocol.client.get(protocol.base + "/" + record["repository_id"]).json() == record


@pytest.mark.parametrize("disconnect_first", [False, True])
def test_attachment_and_disconnect_lock_winner(protocol, disconnect_first):
    connection = reserve(protocol)
    value = configuration(connection)
    with ThreadPoolExecutor(max_workers=2) as executor, protocol.database.connect() as blocker:
        scoped(blocker, protocol)
        blocker.execute(
            "SELECT connection_id FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
            (connection["connection_id"],),
        )

        def attach():
            return create(protocol, value).status_code

        def close():
            return disconnect(protocol, connection).status_code

        first = executor.submit(close if disconnect_first else attach)
        connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
        second = executor.submit(attach if disconnect_first else close)
        deadline = time.monotonic() + 5
        while (
            protocol.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0"
            )[0][0]
            < 2
        ):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        blocker.commit()
        results = first.result(timeout=5), second.result(timeout=5)
    assert results == ((202, 409) if disconnect_first else (201, 202))
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.repository_revisions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0 if disconnect_first else 1,)]


def test_repository_reads_require_independent_current_permission(protocol):
    value = configuration(reserve(protocol))
    response = create(protocol, value)
    assert response.status_code == 201
    connections.revoke(protocol, "repository-reader")
    assert protocol.client.get(response.headers["location"]).status_code == 403
    assert protocol.client.get(protocol.base).status_code == 403
    assert create(protocol, value).status_code == 201


def test_unicode_and_control_metadata_are_canonical_without_provider_interpretation(protocol):
    value = configuration(
        reserve(protocol),
        repository_resource_id='é/🚀\n"',
        allowed_refs=["refs/heads/ñ", "declared\tref"],
    )
    response = create(protocol, value)
    assert response.status_code == 201
    record = response.json()
    raw = protocol.database.observe(
        "SELECT configuration_bytes FROM aep.repository_revisions WHERE repository_id=%s",
        (record["repository_id"],),
    )[0][0]
    assert bytes(raw) == canonical_json(value)
    assert record["configuration_digest"] == hashlib.sha256(bytes(raw)).hexdigest()
