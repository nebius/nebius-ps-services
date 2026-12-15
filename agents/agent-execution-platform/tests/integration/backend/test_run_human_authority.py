"""M71 SQL and product-issued BrowserOIDC leases; private probes are not intake.

Identity fixture setup and declared negative SQL faults are outside the product
workflow. No session or original is seeded. This is source fixture qualification,
not an installed issuer, Run route, ingress cancellation or execution proof.
"""

import base64
import hashlib
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb
from starlette.routing import Match
from tests.fixtures.browser_foundation import BrowserFoundation
from tests.fixtures.duty_policy import DutyDatabase

from ai_support.access.service import ProjectAccess
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain
from ai_support.human_lease_records import HumanLeaseError
from ai_support.login_freshness import load_recovery_generation
from ai_support.runs.human_authority import RunHumanAuthorityError, run_human_context
from ai_support.runs.owner_records import _decode_run_owner_record

pytestmark = pytest.mark.local_network
TEMPLATE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/runs"
REJECTED = (RunHumanAuthorityError, HumanLeaseError, HTTPException)


@pytest.fixture(scope="module")
def database():
    with DutyDatabase() as value:
        ledger = value.bindings["application"]["migration_ledger"].split(".")[-1]
        assert value.observe(f'SELECT max(version) FROM aep."{ledger}"') == [(71,)]
        yield value
    assert value.container_id is None and not value.volume_ids and value.temporary is None


def headers(session, origin):
    return {
        "Origin": origin,
        "X-CSRF-Token": session["csrf_token"],
        "X-AEP-Contract-Identity": hashlib.sha256(
            canonical_json(session["contract_identity"])
        ).hexdigest(),
        "Idempotency-Key": uuid.uuid4().hex,
    }


@pytest.fixture
def world(database, tmp_path, request):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    page = frontend / "index.html"
    page.write_bytes(b"<!doctype html><title>Private fixture</title>")
    manifest = tmp_path / "frontend.json"
    manifest.write_text(
        json.dumps(
            {
                "index.html": {
                    "bytes": page.stat().st_size,
                    "mode": page.stat().st_mode & 0o777,
                    "sha256": hashlib.sha256(page.read_bytes()).hexdigest(),
                }
            }
        )
    )
    with BrowserFoundation(database, frontend_root=frontend, frontend_manifest=manifest) as browser:
        start = browser.client.get(browser.public_descriptor()["browser_login_url"])
        assert start.status_code == 303
        authorization = browser.client.get(start.headers["location"])
        assert authorization.status_code == 303
        callback = browser.client.get(authorization.headers["location"])
        assert callback.status_code == 303
        assert browser.observe_login()["fixed_principal_sessions"] == 1
        session = browser.client.get("/v1/session").json()
        settings = json.loads((browser.directory / "server.json").read_bytes())["settings"]
        pool = DomainPool(settings["database_binding"], settings["database_urls"]["application_db"])
        try:
            pool.open()
            domain = Domain(
                pool,
                ContractRegistry(settings["contracts_dir"]),
                base64.b64decode(settings["session_secret"], validate=True),
                session["contract_identity"],
                load_recovery_generation(Path(settings["recovery_generation_file"])),
            )
            # Selected fixture prerequisite, deliberately outside the Run trial.
            # The public project idempotency path is separately unqualified.
            setup_request = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "scheme": "https",
                    "path": f"/v1/tenants/{browser.tenant}/projects",
                    "headers": [
                        (k.lower().encode(), v.encode())
                        for k, v in headers(session, browser.origin).items()
                    ]
                    + [(b"cookie", (COOKIE + "=" + browser.client.cookies.get(COOKIE)).encode())],
                }
            )
            with domain.session_context(
                setup_request, tenant=browser.tenant, authorization_write=True
            ) as setup:
                domain.mutation(setup_request, setup.view, "tenant.projects.create", browser.origin)
                status, receipt, _ = domain.create_project(
                    setup.db,
                    setup.view,
                    {"display_name": "Run prerequisite"},
                    hashlib.sha256(canonical_json({"fixture": "run-human-project"})).hexdigest(),
                )
                assert status == 202
            project = receipt["application_project_id"]
            assert database.observe(
                "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s",
                (browser.tenant,),
            ) == [(project,)]
            assert database.observe(
                "SELECT role_id FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s ORDER BY role_id",
                (browser.tenant, project),
            ) == [("project-administrator",), ("user",)]
            if getattr(request, "param", True):
                group = database.observe(
                    "SELECT group_id FROM aep.role_assignments WHERE tenant_id=%s "
                    "AND application_project_id=%s AND role_id='project-administrator'",
                    (browser.tenant, project),
                )[0][0]
                assignment = {
                    "group_id": group,
                    "role_id": "run-operator",
                    "scope": {"kind": "project", "application_project_id": project},
                }
                domain.registry.validate("AccessRoleAssignmentCreate", assignment)
                with domain.session_context(
                    setup_request, project, browser.tenant, authorization_write=True
                ) as setup:
                    domain.mutation(
                        setup_request, setup.view, "project.access.manage", browser.origin
                    )
                    access = ProjectAccess(setup.db, domain, setup.view, project)
                    access.require_access()
                    assert access.create_assignment(assignment)[0] == 200
                assert database.observe(
                    "SELECT role_id FROM aep.role_assignments WHERE tenant_id=%s "
                    "AND application_project_id=%s AND role_id='run-operator'",
                    (browser.tenant, project),
                ) == [("run-operator",)]
            session_response = browser.client.get(
                "/v1/session", params={"application_project_id": project}
            )
            assert session_response.status_code == 200
            session = session_response.json()
            required = {"project.runs.create", "project.models.use", "project.agents.read"}
            actual = set(session["project_permissions"]["permissions"])
            assert required <= actual if getattr(request, "param", True) else not required & actual
            value = SimpleNamespace(
                database=database,
                browser=browser,
                domain=domain,
                project=project,
                tenant=browser.tenant,
                session=session,
                token=browser.client.cookies.get(COOKIE),
                settings=settings,
                target=f"/v1/tenants/{browser.tenant}/projects/{project}/runs",
            )
            value.session_hash = hashlib.sha256(value.token.encode()).hexdigest()
            value.original = database.observe(
                "SELECT wire_bytes FROM aep.human_identity_leases WHERE tenant_id=%s "
                "AND source_session_hash=%s",
                (value.tenant, value.session_hash),
            )[0][0]
            yield value
        finally:
            pool.close()
            settings.clear()
        pid, directory = browser.server.pid, browser.directory
    assert not directory.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def incoming(world):
    """Use the actual FastAPI route matcher; this test route is never installed."""

    async def endpoint():
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "scheme": "https",
        "path": world.target,
        "raw_path": world.target.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (k.lower().encode(), v.encode())
            for k, v in headers(world.session, world.browser.origin).items()
        ]
        + [(b"cookie", (COOKIE + "=" + world.token).encode())],
    }
    route = APIRoute(TEMPLATE, endpoint, methods=["POST"], operation_id="create_project_run")
    matched, child = route.matches(scope)
    assert matched is Match.FULL
    scope.update(child)
    return Request(scope)


def context(world, request=None):
    return run_human_context(
        world.domain,
        incoming(world) if request is None else request,
        tenant_id=world.tenant,
        application_project_id=world.project,
        origin=world.browser.origin,
    )


def effects(world):
    tables = world.database.observe(
        "SELECT c.relname, EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid "
        "AND a.attname='tenant_id' AND NOT a.attisdropped) FROM pg_class c JOIN pg_namespace n "
        "ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relkind='r' "
        "AND (c.relname LIKE '%%run%%' OR c.relname LIKE '%%receipt%%' "
        "OR c.relname LIKE '%%outbox%%' OR c.relname IN ('commands','command_inputs',"
        "'idempotency_requests','human_identity_leases','human_lease_audit')) ORDER BY c.relname"
    )
    return {
        name: world.database.observe(
            sql.SQL(
                "SELECT count(*), encode(sha256(convert_to(coalesce("
                "string_agg(fingerprint,'' ORDER BY fingerprint),''),'UTF8')),'hex') "
                "FROM (SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') "
                "AS fingerprint FROM aep.{} t {}) observed"
            )
            .format(sql.Identifier(name), sql.SQL("WHERE tenant_id=%s" if tenant else ""))
            .as_string(),
            (world.tenant,) if tenant else (),
        )[0]
        for name, tenant in tables
    }


@contextmanager
def no_effects(world):
    before = effects(world)
    try:
        yield
    finally:
        assert effects(world) == before


def test_actual_asgi_match_exact_original_reference_and_no_effects(world):
    app, retained = FastAPI(), []

    @app.post(TEMPLATE, operation_id="create_project_run")
    def probe(request: Request, tenant_id: str, application_project_id: str):
        with run_human_context(
            world.domain,
            request,
            tenant_id=tenant_id,
            application_project_id=application_project_id,
            origin=world.browser.origin,
        ) as evidence:
            assert type(evidence.connection) is psycopg.Connection
            assert evidence.lease_bytes == bytes(world.original)
            decoded = _decode_run_owner_record(
                "RunOriginalHumanReference",
                evidence.reference_bytes,
                registry=world.domain.registry,
            )
            assert decoded == evidence.reference
            assert decoded.session_hash == world.session_hash
            assert decoded.canonical_target == world.target
            assert decoded.source_operation == "create_project_run"
            original = json.loads(world.original)
            assert decoded.identity_validated_at == original["validated_at"]
            assert decoded.original_session_expires_at == original["expires_at"]
            assert evidence.recheck() is None
            retained.append(evidence)
        return {"checked": True}

    with no_effects(world), TestClient(app, base_url=world.browser.origin) as client:
        request_headers = headers(world.session, world.browser.origin)
        request_headers["Cookie"] = COOKIE + "=" + world.token
        response = client.post(world.target, headers=request_headers)
        assert response.status_code == 200 and response.json() == {"checked": True}
    with pytest.raises(RunHumanAuthorityError):
        retained[0].recheck()
    for name in ("connection", "reference", "reference_bytes", "lease_bytes"):
        with pytest.raises(RunHumanAuthorityError):
            getattr(retained[0], name)


@pytest.mark.parametrize("world", [False], indirect=True)
def test_principal_without_operator_role_is_refused(world):
    with no_effects(world), pytest.raises(HTTPException) as refusal, context(world):
        pytest.fail("principal without the Run role accepted")
    assert refusal.value.status_code == 403


@pytest.mark.parametrize(
    "header", ["origin", "x-csrf-token", "x-aep-contract-identity", "idempotency-key"]
)
@pytest.mark.parametrize("fault", ["missing", "wrong", "duplicate"])
def test_mutation_header_refusals(world, header, fault):
    request = incoming(world)
    encoded = header.encode()
    originals = [value for key, value in request.scope["headers"] if key == encoded]
    request.scope["headers"] = [(k, v) for k, v in request.scope["headers"] if k != encoded]
    if fault != "missing":
        request.scope["headers"] += [(encoded, b"wrong" if fault == "wrong" else originals[0])]
    if fault == "duplicate":
        request.scope["headers"] += [(encoded, originals[0])]
    with no_effects(world), pytest.raises(REJECTED), context(world, request):
        pytest.fail("invalid mutation boundary accepted")


@pytest.mark.parametrize("fault", ["revoked", "provider", "recovery", "suspended", "permissions"])
def test_current_custody_refusals(world, fault):
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
        if fault == "revoked":
            db.execute("UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (world.tenant,))
        elif fault == "provider":
            db.execute(
                "UPDATE aep.identity_providers SET state='disabled' WHERE tenant_id=%s",
                (world.tenant,),
            )
        elif fault == "recovery":
            db.execute(
                "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{recovery_generation}','\"foreign\"'::jsonb) WHERE tenant_id=%s",
                (world.tenant,),
            )
        elif fault == "suspended":
            db.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE tenant_id=%s",
                (world.tenant,),
            )
        else:
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                (world.tenant, world.project),
            )
    with no_effects(world), pytest.raises(REJECTED), context(world):
        pytest.fail("noncurrent custody accepted")


@pytest.mark.parametrize(
    "missing", ["project.runs.create", "project.models.use", "project.agents.read"]
)
def test_every_required_permission_is_currently_required(world, missing):
    # Declared negative SQL fault: replace the existing role with a strictly
    # smaller real custom role, never fabricate a current-authority object.
    permissions = sorted(
        {"project.view", "project.runs.create", "project.models.use", "project.agents.read"}
        - {missing}
    )
    role = {
        "tenant_id": world.tenant,
        "role_id": "restricted-run",
        "name": "Negative fixture",
        "kind": "custom",
        "scope": "project",
        "permissions": permissions,
        "revision": 1,
    }
    world.domain.registry.validate("AccessRole", role)
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,record,page_key) VALUES (%s,'restricted-run','project',1,%s,%s)",
            (world.tenant, Jsonb(role), hashlib.sha256(b"restricted-run").digest()),
        )
        db.execute(
            "UPDATE aep.role_assignments SET role_id='restricted-run' WHERE tenant_id=%s AND application_project_id=%s AND role_id='run-operator'",
            (world.tenant, world.project),
        )
    view = world.browser.client.get(
        "/v1/session", params={"application_project_id": world.project}
    ).json()
    assert missing not in view["project_permissions"]["permissions"]
    with no_effects(world), pytest.raises(REJECTED), context(world):
        pytest.fail("partial Run permissions accepted")


def test_request_binding_cannot_change_during_context(world):
    request = incoming(world)
    with no_effects(world), pytest.raises(RunHumanAuthorityError), context(world, request):
        request.scope["headers"].append((b"origin", b"https://foreign.invalid"))


def test_renewed_current_session_cannot_replace_original_deadline(world):
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=expires_at+interval '1 hour' WHERE tenant_id=%s",
            (world.tenant,),
        )
    # The immutable source join itself refuses even before the original expires.
    with no_effects(world), pytest.raises(HumanLeaseError), context(world):
        pytest.fail("renewal substituted for immutable original")


def test_context_unwind_and_aborted_connection_invalidate(world):
    with no_effects(world):
        with pytest.raises(ZeroDivisionError), context(world) as evidence:
            raise ZeroDivisionError("declared fixture unwind")
        with pytest.raises(RunHumanAuthorityError):
            evidence.recheck()
        with pytest.raises(RunHumanAuthorityError), context(world) as failed:
            with pytest.raises(psycopg.errors.DivisionByZero):
                failed.connection.execute("SELECT 1/0")
            failed.recheck()
        with pytest.raises(RunHumanAuthorityError):
            failed.recheck()


def test_scope_replacement_and_cross_thread_use_refused(world):
    with no_effects(world), pytest.raises(RunHumanAuthorityError), context(world) as evidence:
        with ThreadPoolExecutor(max_workers=1) as workers, pytest.raises(RunHumanAuthorityError):
            workers.submit(lambda: evidence.connection).result(timeout=2)
        # A cross-thread attempt invalidates rather than leaving a reusable handle.
        evidence.recheck()


@pytest.mark.parametrize("fault", ["tenant", "project", "cookie", "scope"])
def test_foreign_scope_or_session_refused(world, fault):
    request = incoming(world)
    if fault == "cookie":
        request.scope["headers"] = [
            (k, v) for k, v in request.scope["headers"] if k != b"cookie"
        ] + [(b"cookie", (COOKIE + "=forged").encode())]
    elif fault == "tenant":
        world.tenant = world.browser.other_tenant
        world.target = f"/v1/tenants/{world.tenant}/projects/{world.project}/runs"
        request = incoming(world)
    elif fault == "project":
        world.project = "foreign"
        world.target = f"/v1/tenants/{world.tenant}/projects/{world.project}/runs"
        request = incoming(world)
    else:
        with no_effects(world), pytest.raises(RunHumanAuthorityError), context(world) as evidence:
            evidence.connection.execute("SELECT set_config('aep.project_id','foreign',true)")
            evidence.recheck()
        return
    with no_effects(world), pytest.raises(REJECTED), context(world, request):
        pytest.fail("foreign identity accepted")


@pytest.mark.parametrize("raw", [b"", b"{}", b"{", b"[]", b"x" * 32769])
def test_malformed_reader_result_is_not_authority(world, monkeypatch, raw):
    # Negative-only reader fault injection, after actual issuance. This never
    # supplies positive authority and never bypasses immutable SQL guards.
    from ai_support import human_leases

    monkeypatch.setattr(human_leases, "read_browser_original", lambda *args, **kwargs: raw)
    with no_effects(world), pytest.raises(HumanLeaseError), context(world):
        pytest.fail("malformed original accepted")


def test_missing_reader_original_propagates_refusal(world, monkeypatch):
    from ai_support import human_leases

    def missing(*args, **kwargs):
        raise HumanLeaseError("unavailable")

    monkeypatch.setattr(human_leases, "read_browser_original", missing)
    with no_effects(world), pytest.raises(HumanLeaseError), context(world):
        pytest.fail("missing original accepted")


@contextmanager
def short_original(world):
    """Existing synthetic issuer clock issues a signed token with four seconds left.

    The actual product callback still validates the JWT and publishes the session,
    idle record, original and journals. Neither product clocks nor SQL originals
    are replaced. The in-process product API and issuer transport are fixture-only.
    """
    import asyncio
    from urllib.parse import urlsplit

    import httpx
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from tests.fixtures.browser_oidc import BrowserOIDC

    from ai_support.api import create_app

    browser = world.browser
    key = load_pem_private_key((browser.directory / "tls-key.pem").read_bytes(), password=None)
    issuer = BrowserOIDC(
        browser.origin,
        browser.provider,
        browser.subject,
        key,
        (browser.directory / "issuer-client-secret").read_text(),
        clock=lambda: time.time() - 296,
    )
    transport = httpx.AsyncClient(transport=httpx.MockTransport(issuer.transport), trust_env=False)
    settings = {**world.settings, "session_secret": world.domain.secret}
    try:
        app = create_app(
            settings,
            cancel_event=threading.Event(),
            oidc_http=transport,
            resolve_host=issuer.resolve_host,
        )
        with TestClient(app, base_url=browser.origin, follow_redirects=False) as client:
            start = client.get(
                "/auth/login", params={"tenant": browser.slug, "connection_id": browser.provider}
            )
            assert start.status_code == 303
            callback = issuer.authorize(urlsplit(start.headers["location"]).query.encode())
            assert client.get(callback).status_code == 303
            response = client.get("/v1/session", params={"application_project_id": world.project})
            assert response.status_code == 200
            token = client.cookies.get(COOKIE)
            session_hash = hashlib.sha256(token.encode()).hexdigest()
            original = world.database.observe(
                "SELECT wire_bytes FROM aep.human_identity_leases WHERE tenant_id=%s AND source_session_hash=%s",
                (world.tenant, session_hash),
            )[0][0]
            yield SimpleNamespace(
                **{
                    **vars(world),
                    "session": response.json(),
                    "token": token,
                    "session_hash": session_hash,
                    "original": original,
                }
            )
    finally:
        asyncio.run(transport.aclose())
        issuer.close()
        settings.clear()


def test_original_expiry_during_real_database_wait_refuses_final_exit(world):
    with (
        short_original(world) as short,
        no_effects(short),
        pytest.raises(REJECTED),
        context(short) as evidence,
    ):
        assert evidence.lease_bytes == bytes(short.original)
        evidence.connection.execute(
            "SELECT pg_sleep(GREATEST(0,extract(epoch FROM %s::timestamptz-clock_timestamp()))+0.05)",
            (json.loads(short.original)["expires_at"],),
        )
    with pytest.raises(RunHumanAuthorityError):
        evidence.recheck()


def test_expired_original_remains_refused_with_renewed_current_expiry(world):
    with short_original(world) as short:
        expiry = json.loads(short.original)["expires_at"]
        with short.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (short.tenant,))
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 hour' WHERE tenant_id=%s AND session_hash=%s",
                (short.tenant, short.session_hash),
            )
            db.execute(
                "UPDATE aep.session_activity a SET idle_expires_at=s.expires_at FROM aep.sessions s "
                "WHERE a.tenant_id=s.tenant_id AND a.session_hash=s.session_hash "
                "AND s.tenant_id=%s AND s.session_hash=%s",
                (short.tenant, short.session_hash),
            )
        with short.database.connect() as db:
            db.execute(
                "SELECT pg_sleep(GREATEST(0,extract(epoch FROM %s::timestamptz-clock_timestamp()))+0.05)",
                (expiry,),
            )
        assert short.database.observe(
            "SELECT s.expires_at>clock_timestamp(), l.expires_at<clock_timestamp() FROM aep.sessions s JOIN aep.human_identity_leases l ON l.tenant_id=s.tenant_id AND l.source_session_hash=s.session_hash WHERE s.tenant_id=%s AND s.session_hash=%s",
            (short.tenant, short.session_hash),
        ) == [(True, True)]
        # Independently demonstrate that current session and idle custody remain
        # usable; it is the retained original join that rejects this renewal.
        with short.domain.session_context(
            incoming(short), short.project, short.tenant, content=True, activity=False
        ) as current:
            assert (
                current.authority.current_session.expires_at
                > current.db.execute("SELECT clock_timestamp()").fetchone()[0]
            )
        with no_effects(short), pytest.raises(HumanLeaseError), context(short):
            pytest.fail("expired original renewed by session expiry")


def test_actual_database_cancellation_unwinds_and_invalidates(world):
    retained, entered = [], threading.Event()

    def blocked():
        with context(world) as evidence:
            retained.append(evidence)
            connection = evidence.connection
            retained.append(connection.info.backend_pid)
            entered.set()
            connection.execute("SELECT pg_sleep(4)")

    with no_effects(world), ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(blocked)
        assert entered.wait(5)
        deadline = time.monotonic() + 2
        while True:
            rows = world.database.observe(
                "SELECT wait_event FROM pg_stat_activity WHERE pid=%s", (retained[1],)
            )
            if rows == [("PgSleep",)]:
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        # The fixture administrator cancels only the observed owned backend;
        # no new privilege is granted to a product or migration login.
        with psycopg.connect(world.database.admin_url, autocommit=True) as db:
            assert db.execute("SELECT pg_cancel_backend(%s)", (retained[1],)).fetchone() == (True,)
        with pytest.raises(psycopg.errors.QueryCanceled):
            pending.result(timeout=5)
    with pytest.raises(RunHumanAuthorityError):
        retained[0].recheck()


def test_permission_revoked_during_real_sql_wait_rechecked_before_exit(world):
    retained, entered = [], threading.Event()
    key = 392393

    def blocked():
        with context(world) as evidence:
            retained.append(evidence)
            connection = evidence.connection
            retained.append(connection.info.backend_pid)
            entered.set()
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            # No explicit recheck: the owner must refuse its successful exit.

    with no_effects(world), ThreadPoolExecutor(max_workers=1) as workers:
        with world.database.connect() as lock:
            lock.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            pending = workers.submit(blocked)
            assert entered.wait(5)
            deadline = time.monotonic() + 1
            while not world.database.observe(
                "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event='advisory'",
                (retained[1],),
            ):
                assert time.monotonic() < deadline
                time.sleep(0.01)
            with world.database.connect() as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                    (world.tenant, world.project),
                )
        with pytest.raises(REJECTED):
            pending.result(timeout=5)
    with pytest.raises(RunHumanAuthorityError):
        retained[0].recheck()
