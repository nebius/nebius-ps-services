"""Actual current admission and immutable revision reads, with no publication effects.

Fixture setup establishes identity, permissions and database fault conditions.
Profiles and their revisions/disablement are created through existing product routes.
The declared workflow under test is only the internal read-only compiler call;
independent database/custody snapshots observe its effects without refreshing sessions.
"""

import base64
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from starlette.requests import Request
from tests.integration.backend import test_artifact_destinations as destinations
from tests.integration.backend import test_native_profile_disablement as disablement
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.backend import test_repository_bindings as repositories
from tests.unit.test_configuration_native_resources import candidate, selection

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain
from ai_support.login_freshness import load_recovery_generation
from ai_support.native_profiles import review_compilation as owner

pytestmark = pytest.mark.local_network
database = profiles.database
connection_protocol = profiles.connection_protocol
protocol = profiles.protocol


def runtime_observe(protocol, query, parameters=()):
    """Independent read-only session with visibility of its own runtime role."""
    assert query.lstrip().upper().startswith("SELECT")
    with protocol.database.connect(runtime=True) as connection, connection.transaction():
        connection.execute("SET TRANSACTION READ ONLY")
        assert connection.execute("SELECT current_user").fetchone() == (
            protocol.database.bindings["application"]["runtime_role"],
        )
        return connection.execute(query, parameters).fetchall()


@contextmanager
def runtime_pool(protocol):
    """Real product checkout owner; startup precedes declared contention faults."""
    pool = DomainPool(
        protocol.database.bindings["application"],
        protocol.database.runtime_urls["application_db"],
    )
    identity = None
    try:
        pool.open()
        with pool.connection() as connection:
            pid = connection.info.backend_pid
            started = connection.execute(
                "SELECT backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()"
            ).fetchone()[0]
            identity = pid, started
        # Ordinary observers cannot see another role's backend_start. Establish
        # positive visibility before using absence as cleanup evidence.
        assert runtime_observe(
            protocol,
            "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND backend_start=%s",
            identity,
        ) == [(1,)]
        yield pool
    finally:
        pool.close()
        assert pool._pool.closed
        if identity is not None:
            assert (
                runtime_observe(
                    protocol,
                    "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND backend_start=%s",
                    identity,
                )
                == []
            )


def invocation(protocol, record=None, *, pool=None):
    settings = json.loads((protocol.directory / "server.json").read_bytes())["settings"]
    domain = Domain(
        pool
        if pool is not None
        else SimpleNamespace(
            connection=lambda: protocol.database.connect(runtime=True),
            binding=protocol.database.bindings["application"],
        ),
        ContractRegistry(),
        base64.b64decode(settings["session_secret"]),
        protocol.session["contract_identity"],
        load_recovery_generation(Path(settings["recovery_generation_file"])),
    )
    headers = protocol.headers(protocol.session)
    headers["Cookie"] = COOKIE + "=" + protocol.client.cookies.get(COOKIE)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("fixture", 443),
            "path": protocol.base,
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        }
    )
    scope = protocol.tenant, protocol.project, "test-environment"
    bindings = []
    if record is not None:
        bindings.append(
            {
                "tenant_id": protocol.tenant,
                "application_project_id": protocol.project,
                "environment_id": record["environment_id"],
                "resource_kind": "native_integration_profile",
                "resource_id": record["profile_id"],
                "revision": record["revision"],
                "configuration_digest": record["configuration_digest"],
            }
        )
    return (
        domain,
        request,
        {
            "tenant_id": scope[0],
            "application_project_id": scope[1],
            "environment_id": scope[2],
            "target_payload_bytes": candidate(scope)["raw_payload"],
            "raw_capability_selection": selection(bindings),
        },
    )


def snapshot(protocol):
    # Hash full rows in memory: even failed comparisons must not log session data.
    result = {}
    for table in (
        "artifact_destination_heads",
        "artifact_destination_revisions",
        "repository_heads",
        "repository_revisions",
        "native_profile_heads",
        "native_profile_revisions",
        "native_profile_disablements",
        "credential_connections",
        "integration_identities",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
        "model_connections",
        "model_credentials",
        "federation_credentials",
        "project_model_configurations",
        "agent_definition_heads",
        "sessions",
        "session_activity",
    ):
        rows = protocol.database.observe(
            f"SELECT row_to_json(r) FROM aep.{table} r "
            "WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        result[table] = hashlib.sha256(canonical_json([row[0] for row in rows])).hexdigest()
    result["authority"] = hashlib.sha256(
        canonical_json([list(row) for row in profiles.connections.authority(protocol)])
    ).hexdigest()
    result["custody"] = protocol.custody.observations()
    return result


def test_exact_historical_revisions_survive_head_change_and_disablement_without_effects(protocol):
    created = profiles.create(protocol)
    assert created.status_code == 201
    original = created.json()
    reservation = profiles.reserve(protocol, original)
    assert reservation.status_code == 201
    configuration = profiles.configuration(
        connection_id=reservation.json()["connection_id"], deadline_seconds=61
    )
    revised = profiles.revise(protocol, original, configuration)
    assert revised.status_code == 200
    successor = revised.json()
    assert disablement.disable(protocol, successor).status_code == 202
    assert protocol.client.get(created.headers["location"]).json()["state"] == "disabled"
    before = snapshot(protocol)
    for record, expected in ((original, profiles.configuration()), (successor, configuration)):
        domain, request, arguments = invocation(protocol, record)
        result = owner.compile_native_review_candidate(domain, request, **arguments)
        assert result.qualified_for_runtime is False
        assert len(result.selected_declarations) == 1
        selected = result.selected_declarations[0]
        assert selected.revision == record["revision"]
        assert selected.configuration_digest == record["configuration_digest"]
        assert selected.qualified_for_runtime is False
        declaration = strict_json(selected.declaration_bytes)
        assert declaration["configuration"] == expected
        assert "state" not in declaration["configuration"]
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "field,status",
    [
        ("tenant_id", 404),
        ("application_project_id", 404),
        ("environment_id", 404),
        ("resource_id", 404),
        ("revision", 404),
        ("configuration_digest", None),
    ],
)
def test_exact_scope_revision_and_digest_cannot_be_substituted(protocol, field, status):
    created = profiles.create(protocol)
    assert created.status_code == 201
    domain, request, arguments = invocation(protocol, created.json())
    selected = strict_json(arguments["raw_capability_selection"])
    binding = selected["native_resource_revisions"][0]
    binding[field] = (
        2 if field == "revision" else ("f" * 64 if field.endswith("digest") else "other")
    )
    if field in {"tenant_id", "application_project_id", "environment_id"}:
        arguments[field] = binding[field]
    arguments["raw_capability_selection"] = canonical_json(selected)
    before = snapshot(protocol)
    if status is None:
        with pytest.raises(ValueError, match="native_review_observation"):
            owner.compile_native_review_candidate(domain, request, **arguments)
    else:
        with pytest.raises(HTTPException) as denied:
            owner.compile_native_review_candidate(domain, request, **arguments)
        assert denied.value.status_code == status
    assert snapshot(protocol) == before


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
@pytest.mark.parametrize("empty", [False, True])
def test_both_current_grants_required_even_for_empty_selection(protocol, role, empty):
    created = profiles.create(protocol)
    assert created.status_code == 201
    domain, request, arguments = invocation(protocol, None if empty else created.json())
    profiles.revoke(protocol, role)
    before = snapshot(protocol)
    with pytest.raises(HTTPException) as denied:
        owner.compile_native_review_candidate(domain, request, **arguments)
    assert denied.value.status_code == 403
    assert snapshot(protocol) == before


@pytest.mark.parametrize("condition,status", [("suspended", 403), ("revoked", 401)])
def test_current_project_and_session_state_precede_disclosure(protocol, condition, status):
    created = profiles.create(protocol)
    assert created.status_code == 201
    domain, request, arguments = invocation(protocol, created.json())
    with protocol.database.connect() as db:
        profiles.scoped(db, protocol)
        if condition == "suspended":
            db.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',"
                "'\"suspended\"'::jsonb) WHERE tenant_id=%s AND application_project_id=%s",
                (protocol.tenant, protocol.project),
            )
        else:
            db.execute(
                "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (protocol.tenant,)
            )
    before = snapshot(protocol)
    with pytest.raises(HTTPException) as denied:
        owner.compile_native_review_candidate(domain, request, **arguments)
    assert denied.value.status_code == status
    assert snapshot(protocol) == before


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_authority_change_while_waiting_is_observed_before_revision_disclosure(protocol, role):
    created = profiles.create(protocol)
    assert created.status_code == 201
    domain, request, arguments = invocation(protocol, created.json())
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            profiles.scoped(blocker, protocol)
            blocker.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            future = executor.submit(
                owner.compile_native_review_candidate, domain, request, **arguments
            )
            profiles.connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            blocker.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id=%s",
                (protocol.tenant, protocol.project, role),
            )
        before = snapshot(protocol)
        with pytest.raises(HTTPException) as denied:
            future.result(timeout=5)
        assert denied.value.status_code == 403
    assert snapshot(protocol) == before


@pytest.mark.parametrize("boundary", ["after_compilation", "context_exit"])
def test_actual_expiry_after_wait_prevents_candidate_return(protocol, monkeypatch, boundary):
    created = profiles.create(protocol)
    assert created.status_code == 201
    domain, request, arguments = invocation(protocol, created.json())
    with protocol.database.connect() as db:
        profiles.scoped(db, protocol)
        expires = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '2 seconds' "
            "WHERE tenant_id=%s RETURNING expires_at",
            (protocol.tenant,),
        ).fetchone()[0]
        # Preserve a valid initial activity record: an idle deadline later than
        # absolute expiry is malformed and would reject before the intended wait.
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s",
            (expires, protocol.tenant),
        )
    before = snapshot(protocol)
    waits = []

    def wait_for_expiry():
        remaining = protocol.database.observe(
            "SELECT greatest(0,extract(epoch FROM (%s::timestamptz-clock_timestamp())))",
            (expires,),
        )[0][0]
        time.sleep(float(remaining) + 0.1)
        waits.append(boundary)

    if boundary == "after_compilation":
        compile_candidate = owner._compile_native_resource_reviews

        def delayed_compile(**kwargs):
            result = compile_candidate(**kwargs)
            wait_for_expiry()
            return result

        monkeypatch.setattr(owner, "_compile_native_resource_reviews", delayed_compile)
    else:
        current = owner.current_authority
        calls = []

        def delayed_final_authority(*args):
            result = current(*args)
            calls.append(result)
            if len(calls) == 3:
                wait_for_expiry()
            return result

        monkeypatch.setattr(owner, "current_authority", delayed_final_authority)
    with pytest.raises(HTTPException) as denied:
        owner.compile_native_review_candidate(domain, request, **arguments)
    assert denied.value.status_code == 401 and waits == [boundary]
    assert snapshot(protocol) == before


def test_empty_selection_returns_only_after_actual_admission_without_activity_write(protocol):
    domain, request, arguments = invocation(protocol)
    before = snapshot(protocol)
    result = owner.compile_native_review_candidate(domain, request, **arguments)
    assert result.payload_bytes == arguments["target_payload_bytes"]
    assert result.selected_declarations == () and result.qualified_for_runtime is False
    assert snapshot(protocol) == before


def test_mixed_native_history_after_revision_and_connection_disconnect(protocol):
    native = profiles.create(protocol).json()
    native_domain, request, args = invocation(protocol, native)
    native_binding = strict_json(args["raw_capability_selection"])["native_resource_revisions"][0]
    protocol.base = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/repositories"
    connection = repositories.reserve(protocol)
    value = repositories.configuration(connection)
    created = repositories.create(protocol, value)
    assert created.status_code == 201
    record = created.json()
    successor = repositories.revise(
        protocol, record, {**value, "allowed_refs": ["refs/heads/review"]}
    )
    assert successor.status_code == 200
    assert repositories.disconnect(protocol, connection).status_code == 202
    binding = {
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "environment_id": record["environment_id"],
        "resource_kind": "repository_binding",
        "resource_id": record["repository_id"],
        "revision": 1,
        "configuration_digest": record["configuration_digest"],
    }
    protocol.base = (
        f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/artifact-destinations"
    )
    destination_connection = destinations.reserve(protocol)
    destination_value = destinations.configuration(
        destination_connection, visibility="public", conflict_control="conditional_create"
    )
    destination_created = destinations.create(protocol, destination_value)
    assert destination_created.status_code == 201
    destination = destination_created.json()
    assert all(
        destination[field] is None
        for field in (
            "conflict_evidence_ref",
            "publisher_ownership_evidence_ref",
            "configuration_review_evidence_ref",
        )
    )
    assert (
        destinations.revise(
            protocol, destination, {**destination_value, "visibility": "private"}
        ).status_code
        == 200
    )
    assert destinations.disconnect(protocol, destination_connection).status_code == 202
    destination_binding = {
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "environment_id": destination["environment_id"],
        "resource_kind": "artifact_destination",
        "resource_id": destination["destination_id"],
        "revision": 1,
        "configuration_digest": destination["configuration_digest"],
    }
    args["raw_capability_selection"] = selection([binding, native_binding, destination_binding])
    before = snapshot(protocol)
    result = owner.compile_native_review_candidate(native_domain, request, **args)
    assert [row.resource_kind for row in result.selected_declarations] == [
        "artifact_destination",
        "native_integration_profile",
        "repository_binding",
    ]
    assert strict_json(result.selected_declarations[2].declaration_bytes)["configuration"] == value
    assert (
        strict_json(result.selected_declarations[0].declaration_bytes)["configuration"]
        == destination_value
    )
    assert snapshot(protocol) == before
    for field, wrong in [("revision", 3), ("resource_id", "missing")]:
        args["raw_capability_selection"] = selection([{**destination_binding, field: wrong}])
        with pytest.raises(HTTPException) as error:
            owner.compile_native_review_candidate(native_domain, request, **args)
        assert error.value.status_code == 404
    args["raw_capability_selection"] = selection(
        [{**destination_binding, "configuration_digest": "f" * 64}]
    )
    with pytest.raises(ValueError):
        owner.compile_native_review_candidate(native_domain, request, **args)
    assert snapshot(protocol) == before
