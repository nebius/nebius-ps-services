"""Private transaction boundaries; real lock ordering is qualified separately."""

import asyncio
import copy
import hashlib
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.product_preview_originals import _mcp_review_declarations
from tests.fixtures.retained_release_catalogs import catalog_bytes
from tests.unit.test_configuration_references import documents

from ai_support._protected_key import _CleanupPending, check_cancelled
from ai_support.contracts import canonical_json
from ai_support.credential_connections import current_review as owner
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.release_inventory import _catalog_inventory


def test_signed_fixture_schema_references_preserve_unique_release_coordinates():
    profile, registry, manifest = documents()
    profile["spec"]["integration_profiles"] = []
    catalogs = catalog_bytes()
    packaging = json.loads(catalogs["packaging_catalog_bytes"])
    deployment = json.loads(catalogs["deployment_catalog_bytes"])
    _catalog_inventory(manifest, packaging, deployment)
    original_count = len(manifest["artifacts"])

    blobs = _mcp_review_declarations(profile, registry, manifest)
    _catalog_inventory(manifest, packaging, deployment)
    assert len(blobs) == 1
    assert len(manifest["artifacts"]) == original_count + 1
    identity, raw = next(iter(blobs.items()))
    schema_digest = hashlib.sha256(raw).hexdigest()
    for consumer, fields in (
        (registry["mcp_servers"][0], ("configuration_schema",)),
        (registry["tools"][0], ("input_schema", "output_schema")),
    ):
        for field in fields:
            assert consumer[field + "_artifact_id"] == identity
            assert consumer[field + "_digest"] == schema_digest

    duplicate = copy.deepcopy(manifest)
    artifact = copy.deepcopy(
        next(row for row in duplicate["artifacts"] if row["artifact_id"] == identity)
    )
    artifact["artifact_id"] += "-duplicate-coordinate"
    duplicate["artifacts"].append(artifact)
    with pytest.raises(ValueError) as failure:
        _catalog_inventory(duplicate, packaging, deployment)
    assert failure.value.args == ("inventory_artifact_version",)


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
        generation=2,
        recovery=1,
        isolation="read committed",
        comparison_error=None,
    )
    binding = {"database": "original"}
    domain = SimpleNamespace(pool=SimpleNamespace(binding=binding))
    request, schema, result, retained, loader = object(), {}, object(), object(), object()
    cancel_event = threading.Event()
    command = {
        "expected_generation": 1,
        "expected_authorization_generation": 1,
        "configuration_review_evidence_id": "review",
        "expected_reviewed_configuration_digest": "a" * 64,
        "expected_desired_generation": 2,
    }
    raw_command = canonical_json(command)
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
            "cancel_event": cancel_event,
        }
        events.append("compare")
        check_cancelled(kwargs["cancel_event"])
        if controls.comparison_error is not None:
            raise controls.comparison_error
        return result

    original = SimpleNamespace(
        _local=lambda: events.append("local"),
        _refresh=refresh,
        _original_transaction=original_transaction,
        _cancel=cancel_event,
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
    monkeypatch.setattr(owner, "_connection_review_command", lambda raw, **kwargs: command)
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
    monkeypatch.setattr(owner, "_reservation", reservation)
    monkeypatch.setattr(owner, "_disconnected", disconnected)
    monkeypatch.setattr(owner, "_identity_record", identity_record)
    monkeypatch.setattr(owner, "_evidence_artifact", artifact)
    monkeypatch.setattr(owner, "_read_project_evidence", evidence)
    monkeypatch.setattr(owner, "_compare_current_connection_review", compare)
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
            connection_id="connection",
            raw_connection_enrollment=raw_command,
        ),
    )


def test_lock_order_and_exact_original_inputs(observation):
    actual = asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert actual is observation.result
    assert observation.controls.checks == 12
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
        "reservation-lock",
        "fresh-fence",
        "identity",
        "resolve-review-id",
        "evidence",
        "compare",
        "tenant-exit",
        "original-exit",
    ]
    assert observation.events[-4:] == ["local", "admission", "local", "local"]


@pytest.mark.parametrize("boundary", range(1, 13))
def test_authority_loss_at_each_read_and_exit_refuses(observation, boundary):
    observation.controls.deny_at = boundary
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 403
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize("missing", ["reservation", "evidence"])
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


def test_disconnect_fence_refuses_before_identity_and_review(observation):
    observation.controls.disconnected = True
    with pytest.raises(HTTPException) as failure:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert failure.value.status_code == 409
    assert "fresh-fence" in observation.events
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


def test_same_owner_cancellation_reaches_comparator_and_propagates(observation):
    observation.original._cancel.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert "compare" in observation.events
    assert observation.events[-1] == "original-exit"


@pytest.mark.parametrize("failure", ["semantic", "custody"])
def test_comparator_failures_cannot_become_a_current_observation(observation, failure):
    process, directory = object(), Path("uncreated-inert-custody")
    fault = (
        ValueError("connection_review_binding")
        if failure == "semantic"
        else _CleanupPending(process, directory)
    )
    observation.controls.comparison_error = fault
    with pytest.raises(type(fault)) as denied:
        asyncio.run(owner._observe(observation.original, **observation.arguments))
    assert denied.value is fault
    if failure == "custody":
        assert denied.value.process is process and denied.value.directory is directory
    assert observation.events[-1] == "original-exit"
    assert observation.controls.captures == 1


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
        connection_id="connection",
        raw_connection_enrollment=b"command",
    )
    assert (
        asyncio.run(_ConfigurationDatabase.observe_current_connection_review(original, **arguments))
        == "observed"
    )
    assert calls == [(original, arguments)]
    with pytest.raises(TypeError):
        asyncio.run(
            _ConfigurationDatabase.observe_current_connection_review(
                original, **arguments, retained=object()
            )
        )


def test_sql_reads_keep_scope_and_review_identity_separate():
    calls = []
    scope = dict(
        tenant_id="tenant",
        application_project_id="project",
        deployment_id="deployment",
        environment_id="environment",
    )

    def execute(query, params):
        calls.append((query, params))
        return SimpleNamespace(fetchone=lambda: ("artifact",))

    connection = SimpleNamespace(execute=execute)
    owner._reservation(connection, scope, "connection")
    owner._disconnected(connection, scope, "connection")
    assert owner._evidence_artifact(connection, scope, "review") == "artifact"
    assert calls[0][0].endswith("AND connection_id=%s FOR SHARE")
    assert calls[0][1] == ("tenant", "project", "environment", "connection")
    assert calls[1][1] == ("tenant", "project", "connection")
    assert "connection_disconnections" in calls[1][0]
    assert calls[2][1] == ("tenant", "project", "deployment", "environment", "review")
    assert "SELECT evidence_artifact_id" in calls[2][0]
    assert "review_evidence_id=%s" in calls[2][0]


def test_oversized_identity_guard_refuses_before_python_serialization(monkeypatch):
    calls = []
    scope = dict(
        tenant_id="tenant",
        application_project_id="project",
        deployment_id="deployment",
        environment_id="environment",
    )

    def execute(query, params):
        calls.append((query, params))
        return SimpleNamespace(fetchone=lambda: (None,))

    def forbidden_serialization(value):
        raise AssertionError("Rejected identity must not reach serialization")

    monkeypatch.setattr(owner, "canonical_json", forbidden_serialization)
    with pytest.raises(ValueError):
        owner._identity_record(SimpleNamespace(execute=execute), scope, "identity")
    assert (
        "CASE WHEN octet_length(record::text) BETWEEN 1 AND %s THEN record ELSE NULL END"
        in calls[0][0]
    )
    assert calls[0][1] == (1024 * 1024, "tenant", "project", "environment", "identity")


def test_anonymous_identity_never_queries_storage():
    assert owner._identity_record(object(), {}, None) is None


def test_missing_identity_remains_not_found():
    connection = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: None))
    scope = dict(tenant_id="tenant", application_project_id="project", environment_id="environment")
    with pytest.raises(HTTPException) as failure:
        owner._identity_record(connection, scope, "missing")
    assert failure.value.status_code == 404
