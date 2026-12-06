"""W-01-C1 independent database and protocol oracles.

These checks use a disposable loopback-only server, never a configured external
target. PostgreSQL setup and observer identity belong to the fixture; runtime
roles and migrations are product outputs. No API response is trusted as its own
durability or isolation proof.
"""

import importlib.util
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier

import pytest

pytestmark = pytest.mark.local_network
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "foundation.py"
spec = importlib.util.spec_from_file_location("aep_foundation_oracle_fixture", FIXTURE_PATH)
assert spec is not None and spec.loader is not None
fixture_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_module)

APPLICATION_TABLES = {
    "tenants",
    "principals",
    "identity_providers",
    "sessions",
    "oidc_transactions",
    "access_projects",
    "project_provisioning_receipts",
    "groups",
    "group_memberships",
    "role_assignments",
    "idempotency_requests",
    "model_connections",
    "tenant_budget_policies",
}


@pytest.fixture(scope="module")
def database():
    with fixture_module.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture_module.ProtocolFixture(database) as result:
        yield result


def test_database_runtime_identity(database, record_property):
    assert database.identity["image"] == fixture_module.POSTGRES_IMAGE
    assert database.identity["server_version"].startswith("18.6")
    record_property(
        "foundation_database",
        {
            key: database.identity[key]
            for key in ("image", "image_id", "server_version", "qualification")
        },
    )


def source_validate(name, value):
    from jsonschema import Draft202012Validator, FormatChecker, ValidationError

    source = json.loads(
        (FIXTURE_PATH.parents[2] / "docs/contracts/schemas/domain.schema.json").read_text()
    )
    try:
        Draft202012Validator(
            {**source, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
        ).validate(value)
    except ValidationError:
        raise AssertionError("Response violates canonical " + name + " schema") from None


def authenticate(protocol):
    response, _ = protocol.login()
    assert response.status_code == 303
    cookies = response.headers.get_list("set-cookie")
    assert any(
        "__Host-" in value
        and "httponly" in value.lower()
        and "secure" in value.lower()
        and "samesite=lax" in value.lower()
        and "path=/" in value.lower()
        and "domain=" not in value.lower()
        for value in cookies
    )
    bootstrap = protocol.client.get("/v1/session")
    assert bootstrap.status_code == 200
    assert bootstrap.headers["cache-control"] == "no-store"
    session = bootstrap.json()
    source_validate("SessionView", session)
    assert session["principal_id"] == protocol.person
    assert session["tenant_slug"] == protocol.slug != session["tenant_id"]
    assert session["project_permissions"] is None
    assert "tenant.projects.create" in session["governance_permissions"]
    assert (
        datetime.fromisoformat(session["expires_at"].replace("Z", "+00:00")).timestamp()
        <= time.time() + 601
    )
    return session


def mutation_snapshot(protocol):
    return {
        table: protocol.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
        for table in (
            "access_projects",
            "project_provisioning_receipts",
            "groups",
            "group_memberships",
            "role_assignments",
            "idempotency_requests",
            "model_connections",
        )
    }


def create_project(protocol, session, *, name="Pending foundation", key=None):
    response = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": name},
        headers=protocol.headers(session, key),
    )
    assert response.status_code == 202
    receipt = response.json()
    source_validate("ProjectProvisioningReceipt", receipt)
    assert receipt["state"] in ("accepted", "provisioning")
    assert receipt["operation"] == "create"
    assert "Idempotency-Key-Expires-At" in response.headers
    return response, receipt


def test_signed_login_durable_admission_and_current_project_projection(protocol):
    session = authenticate(protocol)
    assert (protocol.directory / "token-request-observed").is_file()
    response, receipt = create_project(protocol, session)
    project = receipt["application_project_id"]
    assert protocol.database.observe(
        "SELECT application_project_id, receipt_id FROM aep.project_provisioning_receipts WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(project, receipt["receipt_id"])]
    assert protocol.database.observe(
        "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(project,)]
    roles = protocol.database.observe(
        "SELECT role_id FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s ORDER BY role_id",
        (protocol.tenant, project),
    )
    assert roles == [("project-administrator",), ("user",)]
    assert len(receipt["bootstrap_assignment_ids"]) == 2
    location = response.headers["location"]
    assert location.startswith("/") or location.startswith(protocol.origin + "/")
    observed = protocol.client.get(location)
    assert observed.status_code == 200 and observed.json() == receipt
    scoped = protocol.client.get("/v1/session", params={"application_project_id": project})
    assert scoped.status_code == 200
    source_validate("SessionView", scoped.json())
    assert scoped.json()["project_permissions"]["application_project_id"] == project
    assert "project.models.manage" not in scoped.json()["project_permissions"]["permissions"]
    # The cookie is opaque and storage must not contain the bearer value.
    stored = protocol.database.observe(
        "SELECT row_to_json(s)::text FROM aep.sessions s WHERE tenant_id=%s", (protocol.tenant,)
    )
    for cookie in protocol.client.cookies.jar:
        if cookie.name.startswith("__Host-") and any(cookie.value in row[0] for row in stored):
            raise AssertionError("Session bearer material appeared in database records")


@pytest.mark.parametrize(
    "case",
    [
        "issuer",
        "audience",
        "nonce",
        "expired",
        "future",
        "azp",
        "unsigned",
        "signature",
        "state",
        "callback_issuer",
    ],
)
def test_invalid_oidc_messages_never_create_authenticated_sessions(protocol, case):
    claims = {
        "issuer": {"iss": "https://foreign.example.invalid"},
        "audience": {"aud": "foreign-client"},
        "nonce": {"nonce": "unrelated-nonce"},
        "expired": {"exp": int(time.time()) - 3600},
        "future": {"iat": int(time.time()) + 3600},
        "azp": {"aud": ["foundation-client", "other"], "azp": "other"},
    }.get(case)
    changes = (
        {"state": "unrelated-state"}
        if case == "state"
        else ({"iss": "https://foreign.example.invalid"} if case == "callback_issuer" else None)
    )
    response, _ = protocol.login(
        claims=claims,
        signed=case != "unsigned",
        callback_changes=changes,
        corrupt_signature=case == "signature",
    )
    assert response.status_code in (400, 401, 403)
    assert protocol.client.get("/v1/session").status_code == 401
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]


def test_callback_is_bound_to_the_initiating_browser(protocol):
    import httpx

    with httpx.Client(
        base_url=protocol.origin, verify=protocol.context, follow_redirects=False, trust_env=False
    ) as foreign_browser:
        response, _ = protocol.login(callback_browser=foreign_browser)
        assert response.status_code in (400, 401, 403)
        assert foreign_browser.get("/v1/session").status_code == 401
    assert protocol.client.get("/v1/session").status_code == 401
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(0,)]


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fc00::1"])
def test_issuer_resolution_rejects_private_addresses_before_credentials(database, address):
    # A separate declared trial supplies DNS below the actual address guard.
    with fixture_module.ProtocolFixture(database, resolved_address=address) as protocol:
        response, _ = protocol.login(allow_login_denial=True)
        assert response.status_code in (400, 401, 403, 502, 503)
        assert protocol.client.get("/v1/session").status_code == 401
        assert not (protocol.directory / "token-request-observed").exists()
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s",
            (protocol.tenant,),
        ) == [(0,)]


def test_session_activity_does_not_renew_verified_identity_expiry(protocol):
    expiry = int(time.time()) + 4
    response, _ = protocol.login(claims={"exp": expiry})
    assert response.status_code == 303
    first = protocol.client.get("/v1/session")
    assert first.status_code == 200
    session = first.json()
    source_validate("SessionView", session)
    before = mutation_snapshot(protocol)
    deadline = time.monotonic() + 8
    while time.time() <= expiry + 0.2 and time.monotonic() < deadline:
        current = protocol.client.get("/v1/session")
        if current.status_code == 200:
            assert current.json()["expires_at"] == session["expires_at"]
        time.sleep(0.1)
    assert protocol.client.get("/v1/session").status_code == 401
    denied = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": "Expired identity"},
        headers=protocol.headers(session),
    )
    assert denied.status_code == 401
    assert mutation_snapshot(protocol) == before


def test_new_subject_with_same_email_remains_unassigned(protocol):
    response, _ = protocol.login(claims={"sub": "new-" + uuid.uuid4().hex})
    assert response.status_code == 303
    session = protocol.client.get("/v1/session").json()
    source_validate("SessionView", session)
    assert session["principal_id"] != protocol.person
    assert session["access_state"] == "awaiting_assignment"
    assert session["governance_permissions"] == [] and session["project_permissions"] is None
    before = mutation_snapshot(protocol)
    denied = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": "Denied"},
        headers=protocol.headers(session),
    )
    assert denied.status_code == 403
    assert mutation_snapshot(protocol) == before


def test_callback_replay_and_logout_reject_old_session(protocol):
    response, callback = protocol.login()
    assert response.status_code == 303
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
    )
    assert protocol.client.get(
        "/auth/callback/" + protocol.provider, params=callback
    ).status_code in (400, 401, 403)
    assert (
        protocol.database.observe(
            "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
        )
        == before
    )
    session = protocol.client.get("/v1/session").json()
    response = protocol.client.post("/auth/logout", headers=protocol.headers(session))
    assert response.status_code == 303
    assert protocol.client.get("/v1/session").status_code == 401


def test_concurrent_same_key_creates_one_receipt_and_conflict_has_no_effect(protocol):
    session = authenticate(protocol)
    key = uuid.uuid4().hex
    gate = Barrier(2)

    def send():
        gate.wait(timeout=5)
        return protocol.client.post(
            "/v1/tenants/" + protocol.tenant + "/projects",
            json={"display_name": "Concurrent"},
            headers=protocol.headers(session, key),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(send) for _ in range(2)]
        responses = [future.result(timeout=20) for future in requests]
    assert [r.status_code for r in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.project_provisioning_receipts WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(1,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.access_projects WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(1,)]
    before = mutation_snapshot(protocol)
    changed = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": "Changed"},
        headers=protocol.headers(session, key),
    )
    assert changed.status_code == 409
    assert mutation_snapshot(protocol) == before


@pytest.mark.parametrize(
    "case",
    [
        "csrf",
        "origin",
        "contract",
        "tenant",
        "extra_field",
        "wrong_type",
        "duplicate_json",
        "nonfinite_json",
        "media_type",
        "retry_key",
    ],
)
def test_rejected_requests_leave_all_mutation_tables_unchanged(protocol, case):
    session = authenticate(protocol)
    headers = protocol.headers(session)
    path = "/v1/tenants/" + protocol.tenant + "/projects"
    content = '{"display_name":"Rejected"}'
    headers["Content-Type"] = "application/json"
    if case == "csrf":
        headers.pop("X-CSRF-Token")
    elif case == "origin":
        headers["Origin"] = "https://foreign.example.invalid"
    elif case == "contract":
        headers["X-AEP-Contract-Identity"] = "0" * 64
    elif case == "tenant":
        path = "/v1/tenants/" + protocol.other_tenant + "/projects"
    elif case == "extra_field":
        content = '{"display_name":"Rejected","active":true}'
    elif case == "wrong_type":
        content = '{"display_name":123}'
    elif case == "duplicate_json":
        content = '{"display_name":"First","display_name":"Second"}'
    elif case == "nonfinite_json":
        content = '{"display_name":NaN}'
    elif case == "media_type":
        headers["Content-Type"] = "text/plain"
    else:
        headers["Idempotency-Key"] = "short"
    before = mutation_snapshot(protocol)
    response = protocol.client.post(path, content=content, headers=headers)
    assert response.status_code in (400, 403, 404, 409, 415, 422)
    assert mutation_snapshot(protocol) == before
    # A rejected request must not poison the reusable connection context.
    create_project(protocol, session, name="Valid after rejection")


def test_revoked_current_grant_denies_receipt_replay_without_new_effect(protocol):
    session = authenticate(protocol)
    key = uuid.uuid4().hex
    create_project(protocol, session, key=key)
    # A new declared revocation trial starts here. SQL fixture mutation is a
    # precondition; this test proves current read enforcement, not a revocation API.
    with protocol.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        connection.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s",
            (protocol.tenant, protocol.group),
        )
        connection.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = mutation_snapshot(protocol)
    replay = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": "Pending foundation"},
        headers=protocol.headers(session, key),
    )
    assert replay.status_code in (401, 403, 409)
    assert mutation_snapshot(protocol) == before


def test_disabled_provider_invalidates_existing_session(protocol):
    session = authenticate(protocol)
    # New trial: fixture disables the known provider, then only product reads
    # enforce that state. This does not qualify a provider administration API.
    with protocol.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        connection.execute(
            "UPDATE aep.identity_providers SET state='disabled' "
            "WHERE tenant_id=%s AND identity_provider_id=%s",
            (protocol.tenant, protocol.provider),
        )
    before = mutation_snapshot(protocol)
    assert protocol.client.get("/v1/session").status_code == 401
    denied = protocol.client.post(
        "/v1/tenants/" + protocol.tenant + "/projects",
        json={"display_name": "Disabled provider"},
        headers=protocol.headers(session),
    )
    assert denied.status_code == 401
    assert mutation_snapshot(protocol) == before


def test_transaction_scope_survives_savepoints_and_resets_after_failure(protocol):
    import psycopg

    transaction = importlib.import_module("ai_support.db.transaction").tenant_transaction
    with protocol.database.connect(runtime=True) as connection:
        connection.autocommit = True
        for failure in (ValueError, KeyboardInterrupt):
            with (
                pytest.raises(failure),
                transaction(connection, tenant_id=protocol.tenant, principal_id=protocol.person),
            ):
                assert connection.execute("SELECT current_setting('aep.tenant_id')").fetchone() == (
                    protocol.tenant,
                )
                try:
                    with connection.transaction():
                        connection.execute("SELECT 1/0")
                except psycopg.errors.DivisionByZero:
                    pass
                with (
                    pytest.raises(ValueError),
                    transaction(
                        connection,
                        tenant_id=protocol.other_tenant,
                        principal_id=protocol.person,
                    ),
                ):
                    raise AssertionError("Nested transaction changed tenant")
                assert connection.execute("SELECT current_setting('aep.tenant_id')").fetchone() == (
                    protocol.tenant,
                )
                raise failure("Synthetic cancellation boundary")
            assert connection.execute("SELECT current_setting('aep.tenant_id', true)").fetchone()[
                0
            ] in (None, "")
            assert connection.execute("SELECT count(*) FROM aep.principals").fetchone() == (0,)


def test_draft_model_boundary_requires_separate_explicit_role_and_stays_inactive(protocol):
    session = authenticate(protocol)
    _, receipt = create_project(protocol, session)
    project = receipt["application_project_id"]
    path = "/v1/tenants/" + protocol.tenant + "/projects/" + project + "/model-connections"
    settings = {
        "name": "Unavailable model draft",
        "environment_id": "foundation-fixture",
        "provider_profile_id": "fixture-unqualified-provider",
        "provider_metadata": {
            "kind": "self_hosted",
            "locality": "fixture",
            "budget_owner_ref": "fixture-budget",
        },
    }
    before = mutation_snapshot(protocol)
    denied = protocol.client.post(
        path, json={"settings": settings}, headers=protocol.headers(session)
    )
    assert denied.status_code == 403
    assert mutation_snapshot(protocol) == before
    # Separate model-administrator trial. This fixture grant does not qualify
    # the product role-assignment API or the project bootstrap as model admin.
    group = "model-group-" + uuid.uuid4().hex
    scope = {"kind": "project", "application_project_id": project}
    records = {
        "schema_version": 1,
        "tenants": [],
        "principals": [],
        "identity_providers": [],
        "groups": [
            {
                "tenant_id": protocol.tenant,
                "group_id": group,
                "name": "Explicit model administrators",
                "revision": 1,
                "owner_scope": scope,
            }
        ],
        "group_memberships": [
            {
                "tenant_id": protocol.tenant,
                "group_id": group,
                "user_id": protocol.person,
                "revision": 1,
            }
        ],
        "role_assignments": [
            {
                "tenant_id": protocol.tenant,
                "group_id": group,
                "assignment_id": "assignment-" + uuid.uuid4().hex,
                "role_id": "model-administrator",
                "scope": scope,
                "revision": 1,
            }
        ],
    }
    importlib.import_module("aep_deployment.foundation").seed_identity_fixture(
        protocol.database.migration_urls,
        records,
        bindings=protocol.database.bindings,
    )
    with protocol.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        connection.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    session_response = protocol.client.get(
        "/v1/session", params={"application_project_id": project}
    )
    assert session_response.status_code == 200
    session = session_response.json()
    assert "project.models.manage" in session["project_permissions"]["permissions"]
    created = protocol.client.post(
        path, json={"settings": settings}, headers=protocol.headers(session)
    )
    assert created.status_code == 201
    record = created.json()
    source_validate("ModelConnection", record)
    assert record["active_revision"] is None
    assert record["state"] == "draft"
    assert protocol.database.observe(
        "SELECT connection_id FROM aep.model_connections WHERE tenant_id=%s AND application_project_id=%s",
        (protocol.tenant, project),
    ) == [(record["connection_id"],)]
    target = path + "/" + record["connection_id"]
    fetched = protocol.client.get(target)
    assert fetched.status_code == 200 and fetched.json() == record
    before_revision = mutation_snapshot(protocol)
    model_only = protocol.client.post(
        target + "/revisions",
        json={
            "expected_revision": record["revision"],
            "settings": {**settings, "name": "Revised draft"},
        },
        headers=protocol.headers(session),
    )
    assert model_only.status_code == 403
    assert mutation_snapshot(protocol) == before_revision
    # Revision requires both canonical permissions; this additional fixture
    # grant does not qualify the product credential-administration workflow.
    importlib.import_module("aep_deployment.foundation").seed_identity_fixture(
        protocol.database.migration_urls,
        {
            **records,
            "groups": [],
            "group_memberships": [],
            "role_assignments": [
                {
                    "tenant_id": protocol.tenant,
                    "group_id": group,
                    "assignment_id": "assignment-" + uuid.uuid4().hex,
                    "role_id": "credential-administrator",
                    "scope": scope,
                    "revision": 1,
                }
            ],
        },
        bindings=protocol.database.bindings,
    )
    session = protocol.client.get("/v1/session", params={"application_project_id": project}).json()
    assert "project.credentials.manage" in session["project_permissions"]["permissions"]
    revised = protocol.client.post(
        target + "/revisions",
        json={
            "expected_revision": record["revision"],
            "settings": {**settings, "name": "Revised draft"},
        },
        headers=protocol.headers(session),
    )
    assert revised.status_code in (200, 201)
    source_validate("ModelConnection", revised.json())
    assert revised.json()["revision"] == record["revision"] + 1
    assert revised.json()["active_revision"] is None
    frozen = protocol.database.observe(
        "SELECT row_to_json(m)::text FROM aep.model_connections m WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    for operation in ("validate", "probe", "activate", "credentials"):
        closed = protocol.client.post(
            target + "/" + operation, json={}, headers=protocol.headers(session)
        )
        assert closed.status_code in (400, 403, 409, 422, 503)
        assert (
            protocol.database.observe(
                "SELECT row_to_json(m)::text FROM aep.model_connections m WHERE tenant_id=%s",
                (protocol.tenant,),
            )
            == frozen
        )
    foreign_path = target.replace(protocol.tenant, protocol.other_tenant)
    assert protocol.client.get(foreign_path).status_code in (403, 404)
    transaction = importlib.import_module("ai_support.db.transaction").tenant_transaction
    with protocol.database.connect(runtime=True) as connection:
        connection.autocommit = True
        with transaction(
            connection,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id="foreign-project",
        ):
            assert (
                connection.execute("SELECT connection_id FROM aep.model_connections").fetchall()
                == []
            )
        with transaction(
            connection,
            tenant_id=protocol.other_tenant,
            principal_id=protocol.person,
            application_project_id=project,
        ):
            assert (
                connection.execute("SELECT connection_id FROM aep.model_connections").fetchall()
                == []
            )


def test_migrations_create_all_foundation_tables_with_forced_row_security(database):
    rows = database.observe(
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND c.relkind='r'"
    )
    tables = {name: (rls, forced) for name, rls, forced in rows}
    assert tables.keys() >= APPLICATION_TABLES
    assert all(tables[name] == (True, True) for name in APPLICATION_TABLES)


def test_runtime_identities_are_distinct_nonowners_without_bypass(database):
    identities = set()
    for domain in fixture_module.DOMAINS:
        with database.connect(domain, runtime=True) as connection:
            identity, actual_database = connection.execute(
                "SELECT current_user, current_database()"
            ).fetchone()
            assert actual_database == domain
            identities.add(identity)
            assert connection.execute(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
            ).fetchone() == (False, False)
            assert connection.execute(
                "SELECT pg_get_userbyid(datdba) <> current_user "
                "FROM pg_database WHERE datname=current_database()"
            ).fetchone() == (True,)
    assert len(identities) == 3


def test_domain_runtime_cannot_connect_to_another_domain(database):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    for source in fixture_module.DOMAINS:
        for target in fixture_module.DOMAINS:
            if source == target:
                continue
            values = conninfo_to_dict(database.runtime_urls[source])
            values["dbname"] = target
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(make_conninfo(**values))


def test_empty_runtime_context_is_not_an_implicit_tenant(database):
    import psycopg

    with database.connect(runtime=True) as connection:
        for setting in ("aep.tenant_id", "aep.principal_id", "aep.project_id"):
            assert connection.execute("SELECT current_setting(%s, true)", (setting,)).fetchone()[
                0
            ] in (None, "")
        for table in ("access_projects", "model_connections", "sessions"):
            # The trusted API must establish context. Empty context may either
            # deny SELECT or produce no rows, but can never expose tenant data.
            try:
                with connection.transaction():
                    rows = connection.execute(
                        psycopg.sql.SQL("SELECT * FROM aep.{}").format(
                            psycopg.sql.Identifier(table)
                        )
                    ).fetchall()
            except psycopg.errors.InsufficientPrivilege:
                pass
            else:
                assert rows == []


def test_tenant_and_project_keys_are_enforced_by_postgresql(database):
    rows = database.observe(
        "SELECT c.relname, a.attnotnull FROM pg_class c "
        "JOIN pg_namespace n ON n.oid=c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid=c.oid "
        "WHERE n.nspname='aep' AND c.relkind='r' AND a.attname='tenant_id'"
    )
    keys = dict(rows)
    assert all(keys.get(table) is True for table in APPLICATION_TABLES)
    foreign_keys = database.observe(
        "SELECT c.relname, pg_get_constraintdef(k.oid) FROM pg_constraint k "
        "JOIN pg_class c ON c.oid=k.conrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND k.contype='f'"
    )
    for table in ("model_connections", "project_provisioning_receipts"):
        assert any(
            name == table and "FOREIGN KEY (tenant_id, application_project_id)" in definition
            for name, definition in foreign_keys
        )
