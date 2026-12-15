"""Repository observation wiring; real database contention is qualified separately."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import count
from threading import Event
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from tests.unit import test_configuration_database as database_tests

from ai_support.configuration_native_resources import MAX_BYTES, _RepositoryRevision
from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.repositories import current_review as owner

original_session = database_tests.session


def repository_fixture_allocations():
    """Exercise actual product allocators, with only their database boundary captured."""
    from tests.unit import test_credential_connections as connections
    from tests.unit import test_native_profiles as profiles

    resources, events = [], []
    for kind in ("git", "provider_api"):
        target = {"kind": kind, "definition_id": "declared-" + kind}
        native = profiles.service()
        status, profile, _ = native.save(profiles.validated(profiles.configuration(target=target)))
        assert status == 201
        (status, connection, _), calls = connections.reserve(
            connections.configuration(target=target, integration_profile_id=profile["profile_id"])
        )
        assert status == 201
        resources.append((profile["profile_id"], connection["connection_id"]))
        events.extend(
            values[2]
            for statement, values in (*native.db.calls, *calls)
            if statement.startswith("INSERT INTO aep.access_audit ")
        )
    return resources, events


def test_reverse_repository_fixture_orders_real_allocators_and_restores(monkeypatch):
    from tests.fixtures import foundation

    from ai_support.credential_connections import service as connections
    from ai_support.native_profiles import service as profiles

    sequence = count()

    def control():
        return f"{next(sequence):032x}"

    monkeypatch.setattr(profiles, "identifier", control)
    monkeypatch.setattr(connections, "identifier", control)
    ascending, _ = repository_fixture_allocations()
    assert all(first < second for first, second in zip(*ascending, strict=True))
    with foundation.repository_identifier_fixture(True):
        descending, events = repository_fixture_allocations()
        assert all(first > second for first, second in zip(*descending, strict=True))
        identifiers = [value for pair in descending for value in pair] + events
        assert len(identifiers) == len(set(identifiers)) == 8
        assert all(len(value) == 32 and int(value, 16) >= 0 for value in identifiers)
    assert profiles.identifier is connections.identifier is control
    with (
        pytest.raises(RuntimeError, match="declared failure"),
        foundation.repository_identifier_fixture(True),
    ):
        raise RuntimeError("declared failure")
    assert profiles.identifier is connections.identifier is control


def test_reverse_repository_fixture_concurrent_allocations_are_unique():
    from tests.fixtures import foundation

    from ai_support.credential_connections import service as connections
    from ai_support.native_profiles import service as profiles

    with foundation.repository_identifier_fixture(True), ThreadPoolExecutor(max_workers=4) as pool:
        identifiers = list(
            pool.map(lambda i: (profiles if i % 2 else connections).identifier(), range(100))
        )
    assert len(set(identifiers)) == 100


@pytest.mark.parametrize("mode", [None, 0, 1, "true"])
def test_reverse_repository_fixture_rejects_non_boolean_mode(tmp_path, mode):
    from tests.fixtures import foundation

    with pytest.raises(ValueError, match="repository identifier fixture"):
        foundation.ProtocolFixture(SimpleNamespace(directory=tmp_path), reverse_repository_ids=mode)
    assert list(tmp_path.iterdir()) == []
    with (
        pytest.raises(ValueError, match="repository identifier fixture"),
        foundation.repository_identifier_fixture(mode),
    ):
        pytest.fail("invalid fixture mode admitted")


@pytest.mark.parametrize("mode", [False, True])
def test_reverse_repository_fixture_server_uses_serialized_mode(monkeypatch, tmp_path, mode):
    import httpx
    import uvicorn
    from tests.fixtures import foundation

    from ai_support import api
    from ai_support.credential_connections import service as connections
    from ai_support.native_profiles import service as profiles

    sequence, events = count(), []

    def control():
        return f"{next(sequence):032x}"

    monkeypatch.setattr(profiles, "identifier", control)
    monkeypatch.setattr(connections, "identifier", control)

    def guard(**_kwargs):
        assert profiles.identifier is connections.identifier is control
        events.append("binding")

    def create(*_args, **_kwargs):
        assert events == ["binding"]
        assert profiles.identifier is connections.identifier is control
        events.append("application")
        return object()

    def run(**_kwargs):
        assert events == ["binding", "application"]
        pairs, _ = repository_fixture_allocations()
        assert all((first > second) is mode for first, second in zip(*pairs, strict=True))
        events.append("server")

    monkeypatch.setattr(foundation, "configure_product_imports", guard)
    monkeypatch.setattr(api, "create_app", create)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: object())
    monkeypatch.setattr(foundation.socket, "socket", lambda **_kwargs: object())
    monkeypatch.setattr(uvicorn, "Config", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(uvicorn, "Server", lambda _config: SimpleNamespace(run=run))
    config = tmp_path / "server.json"
    config.write_text(
        json.dumps(
            {
                "directory": str(tmp_path),
                "profile": {},
                "settings": {"session_secret": ""},
                "listener_fd": 7,
                "reverse_repository_ids": mode,
            }
        )
    )
    foundation.serve_protocol(config)
    assert events == ["binding", "application", "server"]
    assert profiles.identifier is connections.identifier is control
    origins = json.loads((tmp_path / "product-module-origins.json").read_text())
    assert origins["mode"] == "source"
    assert "ai_support.native_profiles.service" in origins["modules"]
    assert "ai_support.credential_connections.service" in origins["modules"]

    primary = tmp_path / "product-module-origins.json"
    original = primary.read_bytes()
    replica = tmp_path / "replica.json"
    replica.write_bytes(config.read_bytes())
    events.clear()
    foundation.serve_protocol(replica)
    assert events == ["binding", "application", "server"]
    observations = tmp_path / "replica.json.observations"
    assert observations.stat().st_mode & 0o777 == 0o700
    secondary = observations / primary.name
    assert secondary.stat().st_mode & 0o777 == 0o600
    recorded = secondary.read_bytes()
    modules = json.loads(recorded)["modules"]
    assert modules["ai_support.api"] == origins["modules"]["ai_support.api"]
    events.clear()
    with pytest.raises(FileExistsError):
        foundation.serve_protocol(replica)
    assert primary.read_bytes() == original
    assert secondary.read_bytes() == recorded


@pytest.mark.parametrize(
    "collection", ["repositories", "native-integration-profiles", "connections"]
)
def test_fixture_route_view_retains_authenticated_protocol(collection):
    from tests.fixtures.current_repository_review import protocol_view
    from tests.integration.backend import test_credential_connections as credentials
    from tests.integration.backend import test_repository_bindings as repositories

    calls, response = [], object()

    class Client:
        def post(self, url, *, json, headers):
            calls.append((url, json, headers))
            return response

    # Exercise the actual inherited header method without starting any resource.
    protocol = object.__new__(credentials.ObservedProtocol)
    protocol.tenant, protocol.project = "tenant", "project"
    protocol.base = "/original-route"
    protocol.connection_base = "/v1/tenants/tenant/agent-administration/connections"
    protocol.origin = "https://example.invalid"
    protocol.client = Client()
    protocol.session = {
        "csrf_token": "declared-test-csrf",
        "contract_identity": {"contract": "declared-test-contract"},
    }
    view = protocol_view(protocol, collection)
    value = {"declared": "repository-configuration"}

    assert repositories.create(view, value) is response
    assert len(calls) == 1
    url, sent, headers = calls[0]
    assert url == (
        protocol.connection_base
        if collection == "connections"
        else f"/v1/tenants/tenant/projects/project/{collection}"
    )
    assert sent is value
    assert headers["X-CSRF-Token"] == protocol.session["csrf_token"]
    assert headers["Origin"] == protocol.origin
    assert len(headers["X-AEP-Contract-Identity"]) == 64
    assert len(headers["Idempotency-Key"]) == 32
    assert protocol.base == "/original-route"
    assert view.client is protocol.client
    assert view.session is protocol.session


@pytest.fixture
def observation(monkeypatch):
    def make(*, provider=True, duplicate=False):
        events, comparisons = [], []
        controls = SimpleNamespace(
            checks=0,
            captures=0,
            deny_at=None,
            custody_at=None,
            locals=0,
            deny_final=False,
            change_identity=False,
            exit_failure=False,
            missing=None,
            disabled=None,
            disconnected=None,
            isolation="read committed",
            generation=2,
            recovery=1,
        )
        scope = dict(
            tenant_id="tenant",
            application_project_id="project",
            deployment_id="deployment",
            environment_id="environment",
        )
        binding = {"database": "original"}
        domain = SimpleNamespace(pool=SimpleNamespace(binding=binding))
        request, schema, result, loader, retained = object(), {}, object(), object(), object()
        command = {"expected_desired_generation": 2, "configuration_review_evidence_id": "review"}
        profiles = {"transport": "z-profile"}
        connections = {"transport": "a-connection"}
        if provider:
            profiles["provider"] = "z-profile" if duplicate else "a-profile"
            connections["provider"] = "a-connection" if duplicate else "z-connection"
        configuration = {
            "connection_id": connections["transport"],
            "provider_api_connection_id": connections.get("provider"),
            "repository_resource_id": "resource",
            "allowed_refs": ["main"],
        }
        arguments = dict(
            domain=domain,
            request=request,
            tenant_id="tenant",
            application_project_id="project",
            repository_id="repository",
            raw_repository_binding_create=b"repository-create",
            transport_integration_profile_id=profiles["transport"],
            raw_transport_native_profile_create=b"transport-create",
            raw_transport_connection_enrollment=b"transport-enrollment",
        )
        if provider:
            arguments.update(
                provider_integration_profile_id=profiles["provider"],
                raw_provider_native_profile_create=b"provider-create",
                raw_provider_connection_enrollment=b"provider-enrollment",
            )
        revisions = {key: object() for key in set(profiles.values())}
        repository_revision = object()
        rows = {
            key: (
                key.encode(),
                bytes.fromhex("d" * 64),
                {"connection_id": key},
                "identity-" + key,
                1,
                "e" * 64,
                1,
            )
            for key in set(connections.values())
        }

        def event(name, value=None):
            events.append(name)
            return None if controls.missing == name else value

        def execute(query, parameters=None):
            if query == "SHOW transaction_isolation":
                assert parameters is None
                return SimpleNamespace(fetchone=lambda: event("isolation", (controls.isolation,)))
            assert query.startswith("SELECT recovery_generation FROM aep.local_platforms ")
            assert parameters == ("deployment", "environment")
            return SimpleNamespace(fetchone=lambda: event("recovery", (controls.recovery,)))

        connection = SimpleNamespace(execute=execute)

        def check(actual):
            assert actual is connection
            controls.checks += 1
            events.append("authority")
            if controls.checks == controls.deny_at:
                raise HTTPException(403)

        def local():
            controls.locals += 1
            events.append("custody")
            if controls.locals == controls.custody_at:
                raise PublicationError("declared-custody-refusal")

        def admission(actual_domain, actual_request, tenant, project, *, _bounded):
            assert actual_domain is domain and actual_request is request and _bounded is True
            assert (tenant, project) == ("tenant", "project")
            controls.captures += 1
            events.append("admission")
            if controls.captures == 2 and controls.deny_final:
                raise HTTPException(403)
            return SimpleNamespace(
                check=check, identity=controls.captures if controls.change_identity else 1
            )

        async def refresh():
            events.append("refresh")

        @contextmanager
        def transaction():
            events.append("original-enter")
            try:
                yield connection
                if controls.exit_failure:
                    raise PublicationError("declared-exit-refusal")
            finally:
                events.append("original-exit")

        @contextmanager
        def tenant(actual, **kwargs):
            assert actual is connection and kwargs == dict(
                tenant_id="tenant",
                application_project_id="project",
                principal_id="session-resolution",
            )
            yield
            events.append("tenant-exit")

        def desired(actual, deployment, environment, *, lock):
            assert actual is connection and lock is True
            assert (deployment, environment) == ("deployment", "environment")
            return event(
                "desired-lock",
                dict(desired_generation=controls.generation, revision=3, recovery_generation=1),
            )

        def selected(actual, selected_scope, identity, *, kind, values):
            assert actual is connection and selected_scope == scope
            return event(kind + ":" + identity, values[identity])

        def native_revision(actual, selected_scope, identity, revision):
            assert revision == 7
            return selected(
                actual, selected_scope, identity, kind="native-revision", values=revisions
            )

        def repository_head(actual, selected_scope, identity):
            assert actual is connection and selected_scope == scope and identity == "repository"
            return event("repository-lock", (5,))

        def repository_row(actual, selected_scope, identity, revision):
            assert actual is connection and selected_scope == scope
            assert (identity, revision) == ("repository", 5)
            return event("repository-revision", repository_revision)

        def fence(actual, selected_scope, identity, *, kind):
            assert actual is connection and selected_scope == scope
            event(kind + ":" + identity)
            return getattr(controls, kind) == identity

        def compare(**kwargs):
            comparisons.append(kwargs)
            event("compare")
            return result

        imported = SimpleNamespace(record={"release_manifest_digest": "b" * 64}, digest="c" * 64)
        original = SimpleNamespace(
            _local=local, _refresh=refresh, _original_transaction=transaction
        )
        monkeypatch.setattr(
            owner,
            "_inputs",
            lambda *args: ({"binding": binding}, {"recovery_generation": 1}, scope, None, schema),
        )
        monkeypatch.setattr(
            owner,
            "_repository_review_commands",
            lambda **kwargs: (configuration, command, command if provider else None),
        )
        monkeypatch.setattr(owner, "_Admission", SimpleNamespace(capture=admission))
        monkeypatch.setattr(owner, "tenant_transaction", tenant)
        monkeypatch.setattr(owner, "_head", desired)
        monkeypatch.setattr(owner, "_import", lambda *args: event("import", (imported, loader)))
        monkeypatch.setattr(
            owner, "_retained_base", lambda *args, **kwargs: event("base", (b"payload", {}))
        )
        monkeypatch.setattr(
            owner,
            "_transport",
            lambda *args: event(
                "originals",
                {
                    "bytes": {
                        "raw_revision": b"revision",
                        "raw_manifest": b"manifest",
                        "raw_registry": b"registry",
                    }
                },
            ),
        )
        monkeypatch.setattr(owner, "_decode", lambda value: value)
        monkeypatch.setattr(owner, "_repository_head", repository_head)
        monkeypatch.setattr(owner, "_repository_revision", repository_row)
        monkeypatch.setattr(
            owner,
            "_native_head",
            lambda *args: selected(
                *args, kind="native-lock", values={key: (7,) for key in revisions}
            ),
        )
        monkeypatch.setattr(owner, "_native_revision", native_revision)
        monkeypatch.setattr(
            owner,
            "_reservation",
            lambda *args: selected(*args, kind="reservation-lock", values=rows),
        )
        monkeypatch.setattr(owner, "_disabled", lambda *args: fence(*args, kind="disabled"))
        monkeypatch.setattr(owner, "_disconnected", lambda *args: fence(*args, kind="disconnected"))
        monkeypatch.setattr(
            owner, "_identity_record", lambda *args: event("identity:" + args[2], b"identity")
        )
        monkeypatch.setattr(
            owner, "_evidence_artifact", lambda *args: event("artifact", "artifact")
        )
        monkeypatch.setattr(
            owner, "_read_project_evidence", lambda *args, **kwargs: event("evidence", retained)
        )
        monkeypatch.setattr(owner, "_compare_current_repository_review", compare)
        return SimpleNamespace(
            original=original,
            arguments=arguments,
            controls=controls,
            events=events,
            comparisons=comparisons,
            result=result,
            rows=rows,
            revisions=revisions,
            repository_revision=repository_revision,
            profiles=profiles,
            connections=connections,
            scope=scope,
            retained=retained,
        )

    return make


def run(case):
    return asyncio.run(owner._observe(case.original, **case.arguments))


@pytest.mark.parametrize("provider", [False, True])
@pytest.mark.parametrize("duplicate", [False, True])
def test_single_transaction_sorted_locks_and_exact_role_inputs(observation, provider, duplicate):
    case = observation(provider=provider, duplicate=duplicate)
    assert run(case) is case.result
    locks = [value for value in case.events if value.endswith("-lock") or "-lock:" in value]
    assert locks == [
        "desired-lock",
        "repository-lock",
        *["native-lock:" + key for key in sorted(set(case.profiles.values()))],
        *["reservation-lock:" + key for key in sorted(set(case.connections.values()))],
    ]
    assert all(
        case.events.count(name) == 1
        for name in ("original-enter", "original-exit", "import", "artifact", "evidence", "compare")
    )
    assert len(case.comparisons) == 1
    compared = case.comparisons[0]
    assert compared["current_repository_revision"] is case.repository_revision
    assert compared["repository_id"] == "repository" and compared["scope"] == case.scope
    assert compared["retained"] is case.retained and compared["raw_payload"] == b"payload"
    assert compared["raw_revision"] == b"revision" and compared["raw_manifest"] == b"manifest"
    assert compared["raw_registry"] == b"registry" and compared["head_revision"] == 3
    for role, profile in case.profiles.items():
        value = compared[role]
        connection = case.connections[role]
        assert value["integration_profile_id"] == profile
        assert value["current_native_revision"] is case.revisions[profile]
        assert value["connection_id"] == connection
        assert value["raw_reservation_request"] == connection.encode()
        assert value["raw_reservation_record"] == canonical_json({"connection_id": connection})
        assert value["identity_pins"] == tuple(case.rows[connection][3:6])
        assert value["raw_native_profile_create"] == (role + "-create").encode()
        assert value["raw_enrollment"] == (role + "-enrollment").encode()
    if not provider:
        assert compared["provider"] is None
        assert not any("a-profile" in value or "z-connection" in value for value in case.events)
    first_fence = next(i for i, value in enumerate(case.events) if value.startswith("disabled:"))
    assert first_fence > max(case.events.index(value) for value in locks)
    checked_events = {
        "desired-lock",
        "recovery",
        "import",
        "base",
        "originals",
        "repository-lock",
        "repository-revision",
        "artifact",
        "evidence",
        "compare",
        "tenant-exit",
    }
    for index, value in enumerate(case.events):
        if value in checked_events or value.startswith(
            ("native-", "reservation-", "disabled:", "disconnected:", "identity:")
        ):
            assert case.events[index + 1 : index + 3] == ["authority", "custody"]
    assert case.events[-4:] == ["custody", "admission", "custody", "custody"]


@pytest.mark.parametrize("provider", [False, True])
def test_authority_and_custody_loss_at_each_boundary_withholds_result(observation, provider):
    baseline = observation(provider=provider)
    run(baseline)
    for counter, failure in (("checks", "deny_at"), ("locals", "custody_at")):
        for point in range(1, getattr(baseline.controls, counter) + 1):
            case = observation(provider=provider)
            setattr(case.controls, failure, point)
            with pytest.raises((HTTPException, PublicationError)):
                run(case)


@pytest.mark.parametrize(
    "missing",
    [
        "repository-lock",
        "repository-revision",
        "native-lock:a-profile",
        "native-revision:z-profile",
        "reservation-lock:z-connection",
        "evidence",
    ],
)
def test_missing_scoped_rows_refuse(observation, missing):
    case = observation()
    case.controls.missing = missing
    with pytest.raises(HTTPException) as error:
        run(case)
    assert error.value.status_code == 404 and not case.comparisons


@pytest.mark.parametrize(
    "field,value",
    [
        ("disabled", "a-profile"),
        ("disabled", "z-profile"),
        ("disconnected", "a-connection"),
        ("disconnected", "z-connection"),
    ],
)
def test_each_lifecycle_fence_is_fresh_and_prevents_comparison(observation, field, value):
    case = observation()
    setattr(case.controls, field, value)
    with pytest.raises(HTTPException) as error:
        run(case)
    assert error.value.status_code == 409 and not case.comparisons
    assert field + ":" + value in case.events
    assert all("reservation-lock:" + key in case.events for key in case.connections.values())


@pytest.mark.parametrize(
    "field,value",
    [
        ("generation", 3),
        ("recovery", 2),
        ("isolation", "repeatable read"),
        ("isolation", "serializable"),
    ],
)
def test_original_state_and_isolation_cannot_be_substituted(observation, field, value):
    case = observation()
    setattr(case.controls, field, value)
    with pytest.raises(PublicationError):
        run(case)
    assert not case.comparisons and "repository-lock" not in case.events


@pytest.mark.parametrize("control", ["deny_final", "change_identity", "exit_failure"])
def test_failed_exit_or_changed_final_admission_withholds_computed_result(observation, control):
    case = observation()
    setattr(case.controls, control, True)
    with pytest.raises((PublicationError, HTTPException)):
        run(case)
    assert len(case.comparisons) == 1 and "original-exit" in case.events
    if control == "exit_failure":
        assert case.controls.captures == 1


def test_fixed_owner_forwards_only_the_declared_interface(observation, monkeypatch):
    case, calls = observation(), []

    async def invoke(operation):
        return await operation()

    async def observe(actual, **kwargs):
        calls.append((actual, kwargs))
        return case.result

    monkeypatch.setattr(owner, "_observe", observe)
    actual = SimpleNamespace(_invoke=invoke)
    assert (
        asyncio.run(
            _ConfigurationDatabase.observe_current_repository_review(actual, **case.arguments)
        )
        is case.result
    )
    assert calls == [(actual, case.arguments)]
    for keyword in ("connection", "retained", "callback"):
        with pytest.raises(TypeError):
            asyncio.run(
                _ConfigurationDatabase.observe_current_repository_review(
                    actual, **case.arguments, **{keyword: object()}
                )
            )


def test_repository_reader_scope_bounds_and_constructor_order():
    calls = []
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    raw, record = b'{"original":true}', {"state": "draft"}

    def execute(query, parameters):
        calls.append((query, parameters))
        row = (
            (5,)
            if "FROM aep.repository_heads" in query
            else (
                "tenant",
                "project",
                "environment",
                "repository",
                5,
                memoryview(raw),
                "a" * 64,
                "transport",
                "provider",
                record,
            )
        )
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)
    assert owner._repository_head(connection, scope, "repository") == (5,)
    result = owner._repository_revision(connection, scope, "repository", 5)
    assert result == _RepositoryRevision(
        "tenant",
        "project",
        "environment",
        "repository",
        5,
        raw,
        "a" * 64,
        "transport",
        "provider",
        canonical_json(record),
    )
    assert calls[0][0].endswith("AND repository_id=%s FOR SHARE")
    assert calls[0][1] == ("tenant", "project", "environment", "repository")
    assert calls[1][0].count("BETWEEN 1 AND %s") == 2
    assert "octet_length(configuration_bytes)" in calls[1][0]
    assert "octet_length(record::text)" in calls[1][0]
    assert calls[1][1] == (
        MAX_BYTES,
        MAX_BYTES,
        "tenant",
        "project",
        "environment",
        "repository",
        5,
    )


@pytest.mark.parametrize("index", [5, 9])
def test_sql_bounded_null_refuses_before_json_serialization(monkeypatch, index):
    row = [
        "tenant",
        "project",
        "environment",
        "repository",
        5,
        b"{}",
        "a" * 64,
        "transport",
        None,
        {},
    ]
    row[index] = None
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: row))
    monkeypatch.setattr(
        owner, "canonical_json", lambda *_: pytest.fail("serialized refused original")
    )
    with pytest.raises(PublicationError):
        owner._repository_revision(
            connection,
            dict(
                tenant_id="tenant", application_project_id="project", environment_id="environment"
            ),
            "repository",
            5,
        )


def test_absent_repository_revision_remains_absent():
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: None))
    assert (
        owner._repository_revision(
            connection,
            dict(
                tenant_id="tenant", application_project_id="project", environment_id="environment"
            ),
            "repository",
            5,
        )
        is None
    )


def test_owner_cancellation_retains_worker_and_rolls_back(original_session, monkeypatch):
    actual, _, borrowed, connection = original_session
    entered, release = Event(), Event()

    async def observe(actual_owner, **kwargs):
        def capture():
            with actual_owner._original_transaction():
                entered.set()
                assert release.wait(5)

        await asyncio.to_thread(capture)

    monkeypatch.setattr(owner, "_observe", observe)
    arguments = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        repository_id="repository",
        raw_repository_binding_create=b"{}",
        transport_integration_profile_id="profile",
        raw_transport_native_profile_create=b"{}",
        raw_transport_connection_enrollment=b"{}",
    )

    async def exercise():
        action = asyncio.create_task(actual.observe_current_repository_review(**arguments))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            action.cancel()
            await asyncio.sleep(0.05)
            assert not action.done() and actual._workers
            assert not connection.closed and not borrowed.exits
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert connection.events[-1] == "rollback" and not actual._workers
            assert await actual.close()
        finally:
            release.set()
            await asyncio.gather(action, return_exceptions=True)

    asyncio.run(exercise())
    assert connection.closed and len(borrowed.exits) == 1
