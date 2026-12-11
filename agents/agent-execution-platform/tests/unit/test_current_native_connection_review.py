"""Private transaction boundaries; real lock ordering is qualified separately."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException

from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.native_profiles import current_connection_review as owner


@pytest.fixture
def observation(monkeypatch):
    events = []
    scope = dict(
        tenant_id="tenant",
        application_project_id="project",
        deployment_id="deployment",
        environment_id="environment",
    )
    controls = SimpleNamespace(
        deny_at=None,
        checks=0,
        captures=0,
        deny_final=False,
        change_identity=False,
        missing=None,
        disconnected=False,
        disabled=False,
        generation=2,
        recovery=1,
        isolation="read committed",
    )
    binding = {"database": "original"}
    domain = SimpleNamespace(pool=SimpleNamespace(binding=binding))
    request, schema, result, retained, loader = object(), {}, object(), object(), object()
    command = {
        "expected_generation": 1,
        "expected_authorization_generation": 1,
        "configuration_review_evidence_id": "review",
        "expected_reviewed_configuration_digest": "a" * 64,
        "expected_desired_generation": 2,
    }
    raw_command = canonical_json(command)
    raw_configuration = b"native-create"
    native = object()
    imported = SimpleNamespace(record={"release_manifest_digest": "b" * 64}, digest="c" * 64)
    row = (
        b"request",
        bytes.fromhex("d" * 64),
        {"connection_id": "connection"},
        "identity",
        1,
        "e" * 64,
        1,
    )

    def execute(query, parameters=None):
        if query == "SHOW transaction_isolation":
            assert parameters is None
            events.append("isolation")
            return SimpleNamespace(fetchone=lambda: (controls.isolation,))
        assert query.startswith("SELECT recovery_generation FROM aep.local_platforms ")
        assert parameters == ("deployment", "environment")
        events.append("recovery")
        return SimpleNamespace(fetchone=lambda: (controls.recovery,))

    connection = SimpleNamespace(execute=execute)

    def check(actual):
        assert actual is connection
        controls.checks += 1
        events.append("authority")
        if controls.checks == controls.deny_at:
            raise HTTPException(403)

    def capture(actual_domain, actual_request, tenant, project, *, _bounded):
        assert actual_domain is domain and actual_request is request
        assert (tenant, project) == ("tenant", "project") and _bounded is True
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
    def original_transaction():
        events.append("original-enter")
        try:
            yield connection
        finally:
            events.append("original-exit")

    @contextmanager
    def tenant_transaction(actual, **kwargs):
        assert actual is connection
        assert kwargs == {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "principal_id": "session-resolution",
        }
        yield
        events.append("tenant-exit")

    def head(actual, deployment, environment, *, lock):
        assert actual is connection and lock is True
        assert (deployment, environment) == ("deployment", "environment")
        events.append("head-lock")
        return (
            None
            if controls.missing == "head"
            else {
                "desired_generation": controls.generation,
                "revision": 3,
                "recovery_generation": 1,
            }
        )

    def imported_inputs(actual, deployment, environment, generation):
        assert actual is connection
        assert (deployment, environment, generation) == ("deployment", "environment", 2)
        events.append("import")
        return imported, loader

    def retained_base(actual_imported, actual_loader, **kwargs):
        assert actual_imported is imported and actual_loader is loader
        assert kwargs == dict(
            deployment="deployment", environment="environment", generation=2, recovery=1
        )
        events.append("retained-base")
        return b"payload", {}

    def native_head(actual, actual_scope, profile_id):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        events.append("native-head-lock")
        return None if controls.missing == "native-head" else (2,)

    def native_revision(actual, actual_scope, profile_id, revision):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        assert revision == 2
        events.append("native-revision")
        return None if controls.missing == "native-revision" else native

    def disabled(actual, actual_scope, profile_id):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        events.append("fresh-native-fence")
        return controls.disabled

    def reservation(actual, actual_scope, connection_id):
        assert actual is connection and actual_scope == scope and connection_id == "connection"
        events.append("reservation-lock")
        return None if controls.missing == "reservation" else row

    def disconnected(actual, actual_scope, connection_id):
        assert actual is connection and actual_scope == scope and connection_id == "connection"
        events.append("fresh-fence")
        return controls.disconnected

    def identity_record(actual, actual_scope, identity_id):
        assert actual is connection and actual_scope == scope and identity_id == "identity"
        events.append("identity")
        return b"identity"

    def artifact(actual, actual_scope, review_id):
        assert actual is connection and actual_scope == scope and review_id == "review"
        events.append("resolve-review-id")
        return "artifact"

    def evidence(actual, **kwargs):
        assert actual is connection and kwargs == {**scope, "evidence_artifact_id": "artifact"}
        events.append("evidence")
        return None if controls.missing == "evidence" else retained

    def compare(**kwargs):
        assert kwargs == {
            "raw_enrollment": raw_command,
            "raw_native_profile_create": raw_configuration,
            "integration_profile_id": "profile",
            "current_native_revision": native,
            "connection_id": "connection",
            "raw_reservation_request": b"request",
            "reservation_request_sha256": "d" * 64,
            "raw_reservation_record": canonical_json(row[2]),
            "identity_pins": ("identity", 1, "e" * 64),
            "raw_identity_record": b"identity",
            "raw_revision": b"revision",
            "raw_payload": b"payload",
            "raw_manifest": b"manifest",
            "raw_registry": b"registry",
            "release_manifest_digest": "b" * 64,
            "retained": retained,
            "scope": scope,
            "head_revision": 3,
            "import_receipt_sha256": "c" * 64,
            "schema": schema,
        }
        events.append("compare")
        return result

    original = SimpleNamespace(
        _local=lambda: events.append("local"),
        _refresh=refresh,
        _original_transaction=original_transaction,
    )
    monkeypatch.setattr(
        owner,
        "_inputs",
        lambda *args: (
            {"binding": binding},
            {"recovery_generation": 1},
            scope,
            (),
            schema,
        ),
    )

    def parse_command(raw_enrollment, raw_native, *, schema):
        assert raw_enrollment == raw_command and raw_native == raw_configuration
        return command, {}

    monkeypatch.setattr(owner, "_native_profile_review_command", parse_command)
    monkeypatch.setattr(owner, "_Admission", SimpleNamespace(capture=capture))
    monkeypatch.setattr(owner, "tenant_transaction", tenant_transaction)
    monkeypatch.setattr(owner, "_head", head)
    monkeypatch.setattr(owner, "_import", imported_inputs)
    monkeypatch.setattr(owner, "_retained_base", retained_base)
    monkeypatch.setattr(
        owner,
        "_transport",
        lambda value: {
            "bytes": {
                "raw_revision": "revision",
                "raw_manifest": "manifest",
                "raw_registry": "registry",
            }
        },
    )
    monkeypatch.setattr(owner, "_decode", lambda value: value.encode())
    monkeypatch.setattr(owner, "_native_head", native_head)
    monkeypatch.setattr(owner, "_native_revision", native_revision)
    monkeypatch.setattr(owner, "_disabled", disabled)
    monkeypatch.setattr(owner, "_reservation", reservation)
    monkeypatch.setattr(owner, "_disconnected", disconnected)
    monkeypatch.setattr(owner, "_identity_record", identity_record)
    monkeypatch.setattr(owner, "_evidence_artifact", artifact)
    monkeypatch.setattr(owner, "_read_project_evidence", evidence)
    monkeypatch.setattr(owner, "_compare_current_native_profile_review", compare)
    return SimpleNamespace(
        original=original,
        controls=controls,
        events=events,
        result=result,
        arguments=dict(
            domain=domain,
            request=request,
            tenant_id="tenant",
            application_project_id="project",
            integration_profile_id="profile",
            connection_id="connection",
            raw_native_profile_create=raw_configuration,
            raw_connection_enrollment=raw_command,
        ),
    )


def test_lock_order_and_exact_original_inputs(observation):
    actual = asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert actual is observation.result
    assert observation.controls.checks == 15
    assert observation.controls.captures == 2
    assert [
        event for event in observation.events if event not in {"authority", "local", "admission"}
    ] == [
        "refresh",
        "original-enter",
        "isolation",
        "head-lock",
        "recovery",
        "import",
        "retained-base",
        "native-head-lock",
        "native-revision",
        "reservation-lock",
        "fresh-native-fence",
        "fresh-fence",
        "identity",
        "resolve-review-id",
        "evidence",
        "compare",
        "tenant-exit",
        "original-exit",
    ]
    assert observation.events[-4:] == ["local", "admission", "local", "local"]


@pytest.mark.parametrize("boundary", range(1, 16))
def test_authority_loss_at_each_read_and_exit_refuses(observation, boundary):
    observation.controls.deny_at = boundary
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize("missing", ["native-head", "native-revision", "reservation", "evidence"])
def test_missing_scoped_input_refuses_before_comparison(observation, missing):
    observation.controls.missing = missing
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 404
    assert "compare" not in observation.events


@pytest.mark.parametrize("control,value", [("missing", "head"), ("generation", 3), ("recovery", 2)])
def test_stale_or_foreign_current_head_refuses_before_reservation(observation, control, value):
    setattr(observation.controls, control, value)
    with pytest.raises(ValueError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "reservation-lock" not in observation.events


@pytest.mark.parametrize("isolation", ["repeatable read", "serializable", "read uncommitted"])
def test_other_isolation_refuses_before_current_data_reads(observation, isolation):
    observation.controls.isolation = isolation
    with pytest.raises(PublicationError, match="^configuration_publication_rejected$"):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "isolation" in observation.events
    assert "head-lock" not in observation.events
    assert "compare" not in observation.events


@pytest.mark.parametrize("control", ["disabled", "disconnected"])
def test_lifecycle_fence_refuses_before_identity_and_review(observation, control):
    setattr(observation.controls, control, True)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 409
    assert "reservation-lock" in observation.events
    assert "fresh-native-fence" in observation.events
    assert ("fresh-fence" in observation.events) is (control == "disconnected")
    assert "identity" not in observation.events
    assert "compare" not in observation.events


@pytest.mark.parametrize("control", ["deny_final", "change_identity"])
def test_final_authority_loss_after_commit_withholds_result(observation, control):
    setattr(observation.controls, control, True)
    with pytest.raises((HTTPException, ValueError)):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "compare" in observation.events
    assert "original-exit" in observation.events
    assert observation.events[-1] == "admission"


def test_fixed_owner_accepts_no_detached_evidence(monkeypatch):
    calls = []

    async def invoke(operation):
        return await operation()

    async def observe(actual_owner, **kwargs):
        calls.append((actual_owner, kwargs))
        return "observed"

    monkeypatch.setattr(owner, "_observe", observe)
    original = SimpleNamespace(_invoke=invoke)
    arguments = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        integration_profile_id="profile",
        connection_id="connection",
        raw_native_profile_create=b"configuration",
        raw_connection_enrollment=b"command",
    )
    assert (
        asyncio.run(
            _ConfigurationDatabase.observe_current_native_profile_review(original, **arguments)
        )
        == "observed"
    )
    assert calls == [(original, arguments)]
    with pytest.raises(TypeError):
        asyncio.run(
            _ConfigurationDatabase.observe_current_native_profile_review(
                original, **arguments, retained=object()
            )
        )


def test_native_reads_are_scoped_and_bounded_before_transfer():
    calls = []
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    raw = b'{"configuration":"original"}'
    record = {"record": "original"}

    def execute(query, params):
        calls.append((query, params))
        if "FROM aep.native_profile_heads" in query:
            row = (2,)
        elif "FROM aep.native_profile_revisions" in query:
            row = ("tenant", "project", "environment", "profile", 2, raw, "a" * 64, None, record)
        else:
            row = None
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)
    assert owner._native_head(connection, scope, "profile") == (2,)
    result = owner._native_revision(connection, scope, "profile", 2)
    assert result.configuration_bytes == raw
    assert result.record_bytes == canonical_json(record)
    assert (result.profile_id, result.revision, result.connection_id) == ("profile", 2, None)
    assert owner._disabled(connection, scope, "profile") is False
    assert calls[0][0].endswith("AND profile_id=%s FOR SHARE")
    assert calls[0][1] == ("tenant", "project", "environment", "profile")
    assert "octet_length(configuration_bytes) BETWEEN 1 AND %s" in calls[1][0]
    assert "octet_length(record::text) BETWEEN 1 AND %s" in calls[1][0]
    assert calls[1][1] == (
        1024 * 1024,
        1024 * 1024,
        "tenant",
        "project",
        "environment",
        "profile",
        2,
    )
    assert "FROM aep.native_profile_disablements" in calls[2][0]
    assert calls[2][1] == ("tenant", "project", "profile")


@pytest.mark.parametrize("raw,record", [(None, {}), (b"configuration", None)])
def test_oversized_original_refuses_before_serialization(monkeypatch, raw, record):
    row = ("tenant", "project", "environment", "profile", 2, raw, "a" * 64, None, record)
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: row))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")

    def forbidden_serialization(value):
        raise AssertionError("Rejected original must not reach serialization")

    monkeypatch.setattr(owner, "canonical_json", forbidden_serialization)
    with pytest.raises(PublicationError, match="^configuration_publication_rejected$"):
        owner._native_revision(connection, scope, "profile", 2)


def test_absent_immutable_revision_remains_absent():
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: None))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    assert owner._native_revision(connection, scope, "profile", 2) is None


class _PairedConnections(list):
    trial = None

    def __init__(self):
        super().__init__()
        self.identities = {}


async def _check_paired_original_fixture(case, monkeypatch):
    from tests.fixtures import current_native_connection_review as pair_fixture

    sequential = case == "sequential-negative-control"
    if sequential:
        case = "ok"
    connections = _PairedConnections()
    events = []
    values = []
    started = asyncio.Event()
    release = asyncio.Event()
    body = asyncio.Event()
    finish = asyncio.Event()
    admitted = []
    custody_busy = False
    custody_waiting = asyncio.Event()
    custody_release = asyncio.Event()

    def arguments(root):
        index = len(values)
        witness = SimpleNamespace(active=False, fallback=0)

        def close():
            witness.active = False
            witness.fallback += 1
            events.append(("fallback-witness", index))
            return True

        witness.close = close
        result = dict(
            index=index, witness=witness, private_directory=Path("/synthetic") / str(index)
        )
        values.append(result)
        return result

    @asynccontextmanager
    async def custody(**value):
        nonlocal custody_busy
        index = value["index"]
        if custody_busy:
            raise RuntimeError("synthetic-exclusive-state-lock")
        custody_busy = True
        try:
            await asyncio.sleep(0.01)
            if case == "cancel-custody" and index == 1:
                custody_waiting.set()
                await custody_release.wait()
            if case == "custody-error" and index == 1:
                raise RuntimeError("synthetic-custody-entry")
            admitted.append(index)
        finally:
            custody_busy = False
        value["witness"].active = True
        events.append(("custody-entered", index))
        try:
            yield index
        finally:
            value["witness"].active = False
            events.append(("custody-exit", index))

    @asynccontextmanager
    async def original(**value):
        async with pair_fixture.product._borrow_original_custody(**value):
            if not sequential:
                assert admitted == [0, 1]
            index = value["index"]
            owner = SimpleNamespace(index=index, active=True, fallback=0)

            async def close():
                owner.active = False
                owner.fallback += 1
                events.append(("fallback-owner", index))
                return True

            owner.close = close
            connections.append(owner)
            connections.identities[id(owner)] = index
            events.append(("enter", index))
            if len(connections) == 2:
                started.set()
            try:
                await release.wait()
                if case == "entry-error" and index == 1:
                    raise RuntimeError("synthetic-entry")
                yield owner
            finally:
                events.append(("product-exit", index))
                if case != "unclean-return" or index != 1:
                    owner.active = False
                    value["witness"].active = False
                if case == "exit-error" and index == 1:
                    raise RuntimeError("synthetic-exit")

    def quiet(trial, owners, identities, value):
        events.append(("strict-check", value["index"]))
        assert all(not owner.active and owner.fallback == 0 for owner in owners)
        assert not value["witness"].active
        assert value["witness"].fallback == 0
        assert identities == [owner.index for owner in owners]

    monkeypatch.setattr(
        pair_fixture,
        "product",
        SimpleNamespace(original_configuration_database=original, _borrow_original_custody=custody),
    )
    monkeypatch.setattr(pair_fixture, "quiet", quiet)
    trial = SimpleNamespace(arguments=arguments)

    @asynccontextmanager
    async def old_sequential():
        async with AsyncExitStack() as stack:
            entries = []
            for _ in range(2):
                value = arguments(None)
                entries.append((await stack.enter_async_context(original(**value)), value))
            yield tuple(entries)

    async def consume():
        context = (
            old_sequential() if sequential else pair_fixture.opened_pair(trial, None, connections)
        )
        async with context as entries:
            assert [owner.index for owner, _ in entries] == [0, 1]
            assert [value["index"] for _, value in entries] == [0, 1]
            assert all(owner.active for owner, _ in entries)
            body.set()
            if case == "body-error":
                raise ValueError("synthetic-body")
            await finish.wait()

    task = asyncio.create_task(consume())
    try:
        if sequential:
            try:
                await asyncio.wait_for(started.wait(), 0.1)
            except TimeoutError:
                assert len(connections) == 1 and not body.is_set()
            else:
                raise AssertionError("Sequential negative control unexpectedly overlapped")
            task.cancel()
        elif case == "custody-error":
            await asyncio.wait_for(asyncio.shield(asyncio.gather(task, return_exceptions=True)), 1)
        elif case == "cancel-custody":
            await asyncio.wait_for(custody_waiting.wait(), 1)
            task.cancel()
        else:
            await asyncio.wait_for(started.wait(), 1)
            assert not body.is_set()
            if case == "cancel-entry":
                task.cancel()
            else:
                release.set()
                if case not in {"entry-error", "body-error"}:
                    await asyncio.wait_for(body.wait(), 1)
                    if case == "cancel-body":
                        task.cancel()
                    else:
                        finish.set()
        outcome = (await asyncio.gather(task, return_exceptions=True))[0]
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    expected = {
        "ok": type(None),
        "entry-error": ExceptionGroup,
        "custody-error": ExceptionGroup,
        "cancel-custody": asyncio.CancelledError,
        "body-error": ValueError,
        "cancel-entry": asyncio.CancelledError,
        "cancel-body": asyncio.CancelledError,
        "exit-error": RuntimeError,
        "unclean-return": AssertionError,
    }
    assert type(outcome) is (asyncio.CancelledError if sequential else expected[case])
    assert all(not owner.active for owner in connections)
    if not sequential:
        assert len(connections) == (0 if case in {"custody-error", "cancel-custody"} else 2)
        assert all(owner.fallback == 1 for owner in connections)
        assert all(
            not value["witness"].active and value["witness"].fallback == 1 for value in values
        )
        exits = [i for i, event in enumerate(events) if event[0] == "product-exit"]
        checks = [i for i, event in enumerate(events) if event[0] == "strict-check"]
        fallbacks = [i for i, event in enumerate(events) if event[0].startswith("fallback-")]
        if case in {"custody-error", "cancel-custody"}:
            assert exits == []
            custody_exits = [i for i, event in enumerate(events) if event[0] == "custody-exit"]
            assert len(custody_exits) == 1 and max(custody_exits) < min(checks) < min(fallbacks)
        else:
            assert len(exits) == 2 and max(exits) < min(checks) < min(fallbacks)
        assert pair_fixture.product._borrow_original_custody is custody
        assert not custody_busy
    assert not [pending for pending in asyncio.all_tasks() if pending is not asyncio.current_task()]


@pytest.mark.parametrize(
    "case",
    [
        "sequential-negative-control",
        "ok",
        "custody-error",
        "cancel-custody",
        "entry-error",
        "body-error",
        "cancel-entry",
        "cancel-body",
        "exit-error",
        "unclean-return",
    ],
)
def test_paired_original_fixture_admission_and_cleanup(case, monkeypatch):
    asyncio.run(_check_paired_original_fixture(case, monkeypatch))
