"""Original-owner wiring and bounded reads; real races require integration proof."""

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException

from ai_support.artifact_destinations import current_review as owner
from ai_support.configuration_native_resources import _ArtifactDestinationRevision
from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_database import (
    ConfigurationDatabaseError,
    _ConfigurationDatabase,
)
from ai_support.deployment_control.configuration_inputs import PublicationError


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
        checks=0,
        captures=0,
        deny_at=None,
        deny_final=False,
        change_identity=False,
        custody_after=None,
        exit_failure=None,
        missing=None,
        disabled=False,
        disconnected=False,
        generation=2,
        recovery=1,
        destination_revision=3,
        native_revision=2,
        configuration_revision=1,
        isolation="read committed",
    )
    binding = {"database": "original"}
    domain = SimpleNamespace(pool=SimpleNamespace(binding=binding))
    request, schema, result, retained, loader = object(), {}, object(), object(), object()
    destination, native = object(), object()
    command = {
        "expected_desired_generation": 2,
        "configuration_review_evidence_id": "review",
    }
    raw_artifact, raw_native, raw_enrollment = b"artifact-create", b"native-create", b"enroll"
    imported = SimpleNamespace(record={"release_manifest_digest": "b" * 64}, digest="c" * 64)

    def execute(query, parameters=None):
        if query == "SHOW transaction_isolation":
            assert parameters is None
            events.append("isolation")
            return SimpleNamespace(fetchone=lambda: (controls.isolation,))
        assert query.startswith("SELECT recovery_generation FROM aep.local_platforms ")
        assert parameters == ("deployment", "environment")
        events.append("recovery")
        row = None if controls.missing == "recovery" else (controls.recovery,)
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)

    def local():
        last = next(
            (event for event in reversed(events) if event not in {"local", "authority"}), None
        )
        events.append("local")
        if last == controls.custody_after and last is not None:
            raise PublicationError("original-custody-lost")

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
            if controls.exit_failure == "original":
                raise PublicationError("outer-exit-failed")

    @contextmanager
    def tenant_transaction(actual, **kwargs):
        assert actual is connection
        assert kwargs == {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "principal_id": "session-resolution",
        }
        events.append("tenant-enter")
        yield
        events.append("tenant-exit")
        if controls.exit_failure == "tenant":
            raise PublicationError("tenant-exit-failed")

    def head(actual, deployment, environment, *, lock):
        assert actual is connection and lock is True
        assert (deployment, environment) == ("deployment", "environment")
        events.append("head-lock")
        return (
            None
            if controls.missing == "head"
            else {
                "desired_generation": controls.generation,
                "revision": 4,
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

    def destination_head(actual, actual_scope, destination_id):
        assert actual is connection and actual_scope == scope and destination_id == "destination"
        events.append("destination-head-lock")
        return None if controls.missing == "destination-head" else (controls.destination_revision,)

    def destination_revision(actual, actual_scope, destination_id, revision):
        assert actual is connection and actual_scope == scope and destination_id == "destination"
        assert revision == 3
        events.append("destination-revision")
        return None if controls.missing == "destination-revision" else destination

    def native_head(actual, actual_scope, profile_id):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        events.append("native-head-lock")
        return None if controls.missing == "native-head" else (controls.native_revision,)

    def native_revision(actual, actual_scope, profile_id, revision):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        assert revision == 2
        events.append("native-revision")
        return None if controls.missing == "native-revision" else native

    def reservation(actual, actual_scope, connection_id):
        assert (
            actual is connection and actual_scope == scope and connection_id == "derived-connection"
        )
        events.append("reservation-lock")
        return (
            None
            if controls.missing == "reservation"
            else (
                b"request",
                bytes.fromhex("d" * 64),
                {"connection_id": "derived-connection"},
                "identity",
                1,
                "e" * 64,
                controls.configuration_revision,
            )
        )

    def disabled(actual, actual_scope, profile_id):
        assert actual is connection and actual_scope == scope and profile_id == "profile"
        events.append("fresh-native-fence")
        return controls.disabled

    def disconnected(actual, actual_scope, connection_id):
        assert (
            actual is connection and actual_scope == scope and connection_id == "derived-connection"
        )
        events.append("fresh-connection-fence")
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
            "destination_id": "destination",
            "current_artifact_destination_revision": destination,
            "raw_artifact_destination_create": raw_artifact,
            "connection": {
                "raw_enrollment": raw_enrollment,
                "raw_native_profile_create": raw_native,
                "integration_profile_id": "profile",
                "current_native_revision": native,
                "connection_id": "derived-connection",
                "raw_reservation_request": b"request",
                "reservation_request_sha256": "d" * 64,
                "raw_reservation_record": canonical_json({"connection_id": "derived-connection"}),
                "identity_pins": ("identity", 1, "e" * 64),
                "raw_identity_record": b"identity",
            },
            "raw_revision": b"revision",
            "raw_payload": b"payload",
            "raw_manifest": b"manifest",
            "raw_registry": b"registry",
            "release_manifest_digest": "b" * 64,
            "retained": retained,
            "scope": scope,
            "head_revision": 4,
            "import_receipt_sha256": "c" * 64,
            "schema": schema,
        }
        events.append("compare")
        return result

    expected_schema = schema

    def parse(raw_destination, raw_profile, raw_command, *, schema):
        assert schema is expected_schema
        assert (raw_destination, raw_profile, raw_command) == (
            raw_artifact,
            raw_native,
            raw_enrollment,
        )
        events.append("parse")
        return {"connection_id": "derived-connection"}, command

    original = SimpleNamespace(
        _local=local, _refresh=refresh, _original_transaction=original_transaction
    )
    monkeypatch.setattr(
        owner,
        "_inputs",
        lambda *args: ({"binding": binding}, {"recovery_generation": 1}, scope, (), schema),
    )
    replacements = {
        "_artifact_destination_review_commands": parse,
        "_Admission": SimpleNamespace(capture=capture),
        "tenant_transaction": tenant_transaction,
        "_head": head,
        "_import": imported_inputs,
        "_retained_base": retained_base,
        "_transport": lambda value: {
            "bytes": {
                "raw_revision": "revision",
                "raw_manifest": "manifest",
                "raw_registry": "registry",
            }
        },
        "_decode": lambda value: value.encode(),
        "_destination_head": destination_head,
        "_destination_revision": destination_revision,
        "_native_head": native_head,
        "_native_revision": native_revision,
        "_reservation": reservation,
        "_disabled": disabled,
        "_disconnected": disconnected,
        "_identity_record": identity_record,
        "_evidence_artifact": artifact,
        "_read_project_evidence": evidence,
        "_compare_current_artifact_destination_review": compare,
    }
    for name, replacement in replacements.items():
        monkeypatch.setattr(owner, name, replacement)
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
            destination_id="destination",
            raw_artifact_destination_create=raw_artifact,
            integration_profile_id="profile",
            raw_native_profile_create=raw_native,
            raw_connection_enrollment=raw_enrollment,
        ),
    )


def test_ordered_locks_exact_originals_and_derived_connection(observation):
    assert (
        asyncio.run(owner._observe(observation.original, **observation.arguments))
        is observation.result
    )
    assert observation.controls.checks == 17
    assert observation.controls.captures == 2
    assert [
        event for event in observation.events if event not in {"authority", "local", "admission"}
    ] == [
        "parse",
        "refresh",
        "original-enter",
        "isolation",
        "tenant-enter",
        "head-lock",
        "recovery",
        "import",
        "retained-base",
        "destination-head-lock",
        "destination-revision",
        "native-head-lock",
        "native-revision",
        "reservation-lock",
        "fresh-native-fence",
        "fresh-connection-fence",
        "identity",
        "resolve-review-id",
        "evidence",
        "compare",
        "tenant-exit",
        "original-exit",
    ]
    assert observation.events[-4:] == ["local", "admission", "local", "local"]


@pytest.mark.parametrize("boundary", range(1, 18))
def test_current_authority_loss_after_each_read_or_exit_withholds_result(observation, boundary):
    observation.controls.deny_at = boundary
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize(
    "missing",
    [
        "destination-head",
        "destination-revision",
        "native-head",
        "native-revision",
        "reservation",
        "evidence",
    ],
)
def test_missing_scoped_original_refuses_before_comparison(observation, missing):
    observation.controls.missing = missing
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 404
    assert "compare" not in observation.events


@pytest.mark.parametrize(
    "missing,boundary", [("destination-head", 6), ("reservation", 10), ("evidence", 15)]
)
def test_revoked_authority_takes_precedence_over_record_absence(observation, missing, boundary):
    observation.controls.missing = missing
    observation.controls.deny_at = boundary
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert "compare" not in observation.events


@pytest.mark.parametrize(
    "control,value",
    [("missing", "head"), ("missing", "recovery"), ("generation", 3), ("recovery", 2)],
)
def test_stale_desired_or_recovery_state_refuses_before_destination(observation, control, value):
    setattr(observation.controls, control, value)
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "destination-head-lock" not in observation.events


@pytest.mark.parametrize(
    "control", ["destination_revision", "native_revision", "configuration_revision"]
)
@pytest.mark.parametrize("value", [False, True, 0, 1.0, 2**53])
def test_invalid_integer_head_or_reservation_revision_refuses(observation, control, value):
    setattr(observation.controls, control, value)
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "compare" not in observation.events


def test_noninitial_reservation_configuration_refuses(observation):
    observation.controls.configuration_revision = 2
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "fresh-native-fence" not in observation.events


@pytest.mark.parametrize("isolation", ["repeatable read", "serializable", "read uncommitted"])
def test_other_isolation_refuses_without_changing_connection_settings(observation, isolation):
    observation.controls.isolation = isolation
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "isolation" in observation.events and "head-lock" not in observation.events


@pytest.mark.parametrize("control", ["disabled", "disconnected"])
def test_fresh_lifecycle_fence_precedes_identity_and_review(observation, control):
    setattr(observation.controls, control, True)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 409
    assert observation.events.index("reservation-lock") < observation.events.index(
        "fresh-native-fence"
    )
    assert ("fresh-connection-fence" in observation.events) is (control == "disconnected")
    assert "identity" not in observation.events


@pytest.mark.parametrize("control", ["deny_final", "change_identity"])
def test_final_current_admission_after_outer_exit_withholds_result(observation, control):
    setattr(observation.controls, control, True)
    with pytest.raises((HTTPException, PublicationError)):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "compare" in observation.events and "original-exit" in observation.events
    assert observation.events[-1] == "admission"


@pytest.mark.parametrize(
    "stage",
    [
        "head-lock",
        "destination-head-lock",
        "native-head-lock",
        "reservation-lock",
        "evidence",
        "compare",
        "tenant-exit",
        "original-exit",
    ],
)
def test_custody_loss_after_reads_and_outer_exit_withholds_result(observation, stage):
    observation.controls.custody_after = stage
    with pytest.raises(PublicationError, match="^original-custody-lost$"):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "original-exit" in observation.events
    assert observation.controls.captures == 1


@pytest.mark.parametrize("boundary", ["tenant", "original"])
def test_unsuccessful_context_exit_never_releases_computed_result(observation, boundary):
    observation.controls.exit_failure = boundary
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "compare" in observation.events and "original-exit" in observation.events
    assert observation.controls.captures == 1


def test_malformed_command_refuses_before_refresh_or_database_work(observation, monkeypatch):
    def invalid(*args, **kwargs):
        raise ValueError("artifact_destination_review_binding")

    monkeypatch.setattr(owner, "_artifact_destination_review_commands", invalid)
    with pytest.raises(ValueError, match="^artifact_destination_review_binding$"):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert observation.events == []


def test_original_binding_drift_refuses_before_transaction(observation):
    observation.arguments["domain"].pool.binding = {"database": "substituted"}
    with pytest.raises(PublicationError):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert observation.controls.captures == 1
    assert "original-enter" not in observation.events


def test_pure_comparison_failure_withholds_result_and_final_admission(observation, monkeypatch):
    def reject(**kwargs):
        raise ValueError("artifact_destination_review_binding")

    monkeypatch.setattr(owner, "_compare_current_artifact_destination_review", reject)
    with pytest.raises(ValueError, match="^artifact_destination_review_binding$"):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "evidence" in observation.events and observation.events[-1] == "original-exit"
    assert observation.controls.captures == 1


@pytest.mark.parametrize(
    "failure",
    [
        ValueError("artifact_destination_review_binding"),
        PublicationError("configuration_publication_rejected"),
        HTTPException(403),
        asyncio.CancelledError(),
    ],
)
def test_fixed_method_retains_existing_exception_owner(monkeypatch, failure):
    async def reject(actual_owner, **kwargs):
        raise failure

    async def run(operation):
        return await operation()

    async def invoke(operation):
        return await _ConfigurationDatabase._invoke(original, operation)

    monkeypatch.setattr(owner, "_observe", reject)
    original = SimpleNamespace(_run=run, _invoke=invoke)
    arguments = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        destination_id="destination",
        raw_artifact_destination_create=b"artifact",
        integration_profile_id="profile",
        raw_native_profile_create=b"native",
        raw_connection_enrollment=b"enrollment",
    )
    expected = ConfigurationDatabaseError if type(failure) is ValueError else type(failure)
    with pytest.raises(expected) as caught:
        asyncio.run(
            _ConfigurationDatabase.observe_current_artifact_destination_review(
                original, **arguments
            )
        )
    if type(failure) is ValueError:
        assert str(caught.value) == "configuration_database_unresolved"
        assert caught.value.__cause__ is None and caught.value.__suppress_context__
    elif not isinstance(failure, asyncio.CancelledError):
        assert caught.value is failure


def test_fixed_owner_uses_existing_invocation_and_accepts_no_detached_inputs(monkeypatch):
    calls, result = [], object()

    async def invoke(operation):
        calls.append("invoke")
        return await operation()

    async def observe(actual_owner, **kwargs):
        calls.append((actual_owner, kwargs))
        return result

    monkeypatch.setattr(owner, "_observe", observe)
    original = SimpleNamespace(_invoke=invoke)
    arguments = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        destination_id="destination",
        raw_artifact_destination_create=b"artifact",
        integration_profile_id="profile",
        raw_native_profile_create=b"native",
        raw_connection_enrollment=b"enrollment",
    )
    assert (
        asyncio.run(
            _ConfigurationDatabase.observe_current_artifact_destination_review(
                original, **arguments
            )
        )
        is result
    )
    assert calls == ["invoke", (original, arguments)]
    for name in ("connection_id", "connection", "admission", "retained", "environment_id"):
        with pytest.raises(TypeError):
            asyncio.run(
                _ConfigurationDatabase.observe_current_artifact_destination_review(
                    original, **arguments, **{name: object()}
                )
            )
    assert calls == ["invoke", (original, arguments)]


def test_destination_and_reservation_reads_are_scoped_and_bounded_before_transfer():
    calls = []
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    raw = b'{"configuration":"original"}'
    record = {"record": "original"}
    reservation = (
        memoryview(b"request"),
        memoryview(bytes.fromhex("d" * 64)),
        record,
        None,
        None,
        None,
        1,
    )

    def execute(query, parameters):
        calls.append((query, parameters))
        if "FROM aep.artifact_destination_heads" in query:
            row = (3,)
        elif "FROM aep.artifact_destination_revisions" in query:
            row = (
                "tenant",
                "project",
                "environment",
                "destination",
                3,
                memoryview(raw),
                "a" * 64,
                "connection",
                record,
            )
        else:
            assert "FROM aep.credential_connections" in query
            row = reservation
        return SimpleNamespace(fetchone=lambda: row)

    connection = SimpleNamespace(execute=execute)
    assert owner._destination_head(connection, scope, "destination") == (3,)
    result = owner._destination_revision(connection, scope, "destination", 3)
    assert type(result) is _ArtifactDestinationRevision
    assert result.configuration_bytes == raw and result.record_bytes == canonical_json(record)
    assert (result.destination_id, result.revision, result.connection_id) == (
        "destination",
        3,
        "connection",
    )
    assert owner._reservation(connection, scope, "connection") is reservation
    assert calls[0][0].endswith("AND destination_id=%s FOR SHARE")
    assert calls[0][1] == ("tenant", "project", "environment", "destination")
    assert "octet_length(configuration_bytes) BETWEEN 1 AND %s" in calls[1][0]
    assert "octet_length(record::text) BETWEEN 1 AND %s" in calls[1][0]
    assert calls[1][1] == (
        1024 * 1024,
        1024 * 1024,
        "tenant",
        "project",
        "environment",
        "destination",
        3,
    )
    assert "octet_length(request_bytes) BETWEEN 1 AND %s" in calls[2][0]
    assert "octet_length(record::text) BETWEEN 1 AND %s" in calls[2][0]
    assert calls[2][0].endswith("AND connection_id=%s FOR SHARE")
    assert calls[2][1] == (
        1024 * 1024,
        1024 * 1024,
        "tenant",
        "project",
        "environment",
        "connection",
    )
    assert all(query.startswith("SELECT ") for query, _ in calls)


@pytest.mark.parametrize(
    "raw,record",
    [(None, {}), (b"configuration", None), ("text", {}), (b"", {}), (b"x" * (1024 * 1024 + 1), {})],
)
def test_destination_bound_failure_precedes_serialization(monkeypatch, raw, record):
    row = (
        "tenant",
        "project",
        "environment",
        "destination",
        3,
        raw,
        "a" * 64,
        "connection",
        record,
    )
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: row))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")

    def forbidden(value):
        raise AssertionError("Rejected payload must not reach serialization")

    monkeypatch.setattr(owner, "canonical_json", forbidden)
    with pytest.raises(PublicationError):
        owner._destination_revision(connection, scope, "destination", 3)


@pytest.mark.parametrize(
    "index,value",
    [
        (0, None),
        (0, "text"),
        (0, b""),
        (0, b"x" * (1024 * 1024 + 1)),
        (1, None),
        (1, b"short"),
        (2, None),
        (2, []),
    ],
)
def test_reservation_bound_or_type_failure_refuses(index, value):
    row = [b"request", bytes.fromhex("a" * 64), {}, None, None, None, 1]
    row[index] = value
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: tuple(row)))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    with pytest.raises(PublicationError):
        owner._reservation(connection, scope, "connection")


def test_missing_bounded_rows_remain_absent():
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: None))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    assert owner._destination_head(connection, scope, "destination") is None
    assert owner._destination_revision(connection, scope, "destination", 3) is None
    assert owner._reservation(connection, scope, "connection") is None
