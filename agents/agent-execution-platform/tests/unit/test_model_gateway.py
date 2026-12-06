"""Closed commands and modeled local transitions, not TLS/SQL/runtime qualification."""

import asyncio
import copy
import dataclasses
import json
import threading
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control.inputs import command as registrar_command
from ai_support.model_gateway import app, loader, loads
from ai_support.model_gateway.client import GatewayClient
from ai_support.model_gateway.contracts import GatewayError, command, sha
from ai_support.model_gateway.loader import GatewayLoader, _Loaded, issued_load
from ai_support.model_gateway.loads import _active_model_matches
from ai_support.model_gateway.publication import mapping_digest, publication_record
from ai_support.model_gateway.runtime import GatewayRuntimeUnavailable, require_executing_runtime


def pending(tag="a", *, expected=None):
    declaration = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "environment_id": "test",
        "configuration_id": "model",
        "configuration_revision": 1 if expected is None else 2,
        "publication_id": "pmp:" + tag * 64,
    }
    return {
        "schema_version": 1,
        "operation_id": "publication-operation-" + tag,
        "publication_id": "pending-" + tag,
        "deployment_id": "deployment",
        "environment_id": "test",
        "configuration_digest": tag * 64,
        "release_manifest_digest": "c" * 64,
        "desired_generation": 1,
        "verification_id": "verification",
        "deployment_lock_id": "lock",
        "recovery_generation": "recovery",
        "review_evidence_id": "review",
        "review_policy_digest": "d" * 64,
        "expected_active_digest": None if expected is None else "a" * 64,
        "registration_id": "registration",
        "registration_revision": 1,
        "designation_revision": 1,
        "boot_id": "boot",
        "boot_epoch": 1,
        "runtime_digest": "f" * 64,
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "mappings": [
            {
                "declaration": declaration,
                "expected_active_revision": expected,
                "expected_active_publication_id": None if expected is None else "pmp:" + "a" * 64,
                "qualification_valid_until": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
                "mapping_kind": "new_or_changed",
            }
        ],
    }


def modeled_loaded(tag="a", generation=1, *, expected=None):
    """Explicit in-memory fixture: does not invoke or replace any public verifier."""
    record = pending(tag, expected=expected)
    issued = {
        "load_id": "load-" + tag,
        "load_generation": generation,
        "issued_at": datetime.now(UTC).isoformat(),
        "publication": record,
    }
    declaration = record["mappings"][0]["declaration"]
    return _Loaded(
        canonical_json(issued),
        b"modeled authenticated profile",
        ((("tenant", "project", "model"), canonical_json(declaration)),),
        "f" * 64,
    )


@pytest.fixture
def holder():
    return GatewayLoader(
        registration_id="registration",
        designation_revision=1,
        boot_epoch=1,
        boot_id="boot",
        cosign_executable="/unused/cosign",
    )


def test_registrar_accepts_only_two_closed_roles():
    value = {
        "command_id": "register",
        "registration_id": "gateway",
        "expected_revision": 0,
        "deployment_id": "deployment",
        "environment_id": "test",
        "service_role": "model-gateway",
        "instance_id": "instance",
        "expires_at": "2030-01-01T01:00:00Z",
    }
    assert registrar_command("register", canonical_json(value)) == value
    for role in ("gateway", "api", "worker", True, "lifecycle-jobs,model-gateway"):
        with pytest.raises(ValueError):
            registrar_command("register", canonical_json({**value, "service_role": role}))


def test_boot_strict_zero_epoch_and_detached_record():
    value = {
        "operation_id": "boot-operation",
        "expected_designation_revision": 1,
        "expected_boot_epoch": 0,
        "boot_id": "fresh-boot",
    }
    result = command("boot", canonical_json(value))
    changed = result.record
    changed["expected_boot_epoch"] = 100
    assert result.record == value


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_boot_epoch", True),
        ("expected_boot_epoch", 1.0),
        ("expected_boot_epoch", -1),
        ("expected_boot_epoch", 9007199254740992),
        ("expected_designation_revision", 0),
        ("boot_id", "bad\n"),
        ("success", True),
        ("qualification", "succeeded"),
        ("expires_at", "2030-01-01T00:00:00Z"),
    ],
)
def test_boot_rejects_coercion_and_authority_fields(field, value):
    row = {
        "operation_id": "boot-operation",
        "expected_designation_revision": 1,
        "expected_boot_epoch": 0,
        "boot_id": "fresh-boot",
        field: value,
    }
    with pytest.raises(GatewayError):
        command("boot", json.dumps(row).encode())


@pytest.mark.parametrize(
    "raw", [b'{"operation_id":"x","operation_id":"y"}', b"x" * 4097, b"[]", b"null"]
)
def test_command_bounding_and_duplicate_keys(raw):
    with pytest.raises(GatewayError):
        command("boot", raw)


def test_pending_shape_rejects_unbounded_and_ambiguous_mapping():
    row = pending()
    assert publication_record(canonical_json(row)) == row
    for mutate in (
        lambda value: value.update(success=True),
        lambda value: value.update(boot_epoch=True),
        lambda value: value["mappings"].append(copy.deepcopy(value["mappings"][0])),
        lambda value: value["mappings"][0].update(mapping_kind="active_carryover"),
        lambda value: value["mappings"][0]["declaration"].update(environment_id="foreign"),
    ):
        invalid = copy.deepcopy(row)
        mutate(invalid)
        with pytest.raises(ValueError):
            publication_record(canonical_json(invalid))


def test_a_survives_b_pending_and_failed_verification(holder, monkeypatch):
    a, b = modeled_loaded(), modeled_loaded("b", 2, expected=1)
    holder._install(a, cancel_event=threading.Event())
    holder._promote_current(
        load_id="load-a", configuration_digest="a" * 64, boot_epoch=1, boot_id="boot"
    )
    holder._install(b, cancel_event=threading.Event())
    assert list(holder._active.values()) == [a]
    assert list(holder._pending.values()) == [b]

    def unavailable(*_args, cancel_event):
        raise GatewayRuntimeUnavailable("Gateway executing runtime observation unavailable")

    monkeypatch.setattr(loader, "_verify_originals", unavailable)
    with pytest.raises(GatewayRuntimeUnavailable):
        holder.load_pending(
            modeled_loaded("c", 3, expected=1).issued_bytes,
            object(),
            cancel_event=threading.Event(),
        )
    assert list(holder._active.values()) == [a]
    assert list(holder._pending.values()) == [b]


def test_cancellation_after_original_verification_cannot_install_pending(holder, monkeypatch):
    prior, event = modeled_loaded(), threading.Event()
    holder._install(prior, cancel_event=threading.Event())
    replacement = modeled_loaded("b", 2, expected=1)

    def verify(*args, cancel_event):
        assert cancel_event is event
        event.set()
        return replacement

    monkeypatch.setattr(loader, "_verify_originals", verify)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        holder.load_pending(replacement.issued_bytes, object(), cancel_event=event)
    assert list(holder._pending.values()) == [prior]
    assert holder._generation == 1 and holder._last_load_id == "load-a"


def test_replay_cannot_restore_old_pending_or_active(holder):
    a, b = modeled_loaded(), modeled_loaded("b", 2, expected=1)
    holder._install(a, cancel_event=threading.Event())
    holder._promote_current(
        load_id="load-a", configuration_digest="a" * 64, boot_epoch=1, boot_id="boot"
    )
    holder._install(a, cancel_event=threading.Event())
    assert not holder._pending
    holder._install(b, cancel_event=threading.Event())
    with pytest.raises(ValueError):
        holder._install(a, cancel_event=threading.Event())
    assert list(holder._active.values()) == [a]
    assert list(holder._pending.values()) == [b]
    holder._promote_current(
        load_id="load-b", configuration_digest="b" * 64, boot_epoch=1, boot_id="boot"
    )
    with pytest.raises(ValueError):
        holder._promote_current(
            load_id="load-a", configuration_digest="a" * 64, boot_epoch=1, boot_id="boot"
        )
    assert list(holder._active.values()) == [b]


def test_new_process_empty_and_old_boot_rejected(holder):
    loaded = modeled_loaded()
    with pytest.raises(ValueError):
        holder.acknowledgement(operation_id="ack", load_id="load-a")
    changed = issued_load(loaded.issued_bytes)
    changed["publication"]["boot_epoch"] = 2
    with pytest.raises(ValueError):
        holder._install(
            dataclasses.replace(loaded, issued_bytes=canonical_json(changed)),
            cancel_event=threading.Event(),
        )
    assert not holder._active and not holder._pending


def test_ack_uses_whole_mapping_and_requires_actual_pending_install(holder):
    loaded = modeled_loaded()
    holder._install(loaded, cancel_event=threading.Event())
    ack = command(
        "acknowledge", holder.acknowledgement(operation_id="ack", load_id="load-a")
    ).record
    assert ack["loaded_mapping_digest"] == mapping_digest(loaded.issued["publication"])
    assert ack["loaded_configuration_digest"] == "a" * 64
    assert ack["load_generation"] == 1
    assert not holder._active


def test_signed_runtime_declarations_never_prove_executing_runtime():
    with pytest.raises(GatewayRuntimeUnavailable):
        require_executing_runtime(
            expected_load_bytes=modeled_loaded().issued_bytes,
            selected_runner_artifact_id="signed-runner",
            selected_runner_digest="a" * 64,
            runtime_lock_sha256="b" * 64,
        )
    with pytest.raises(TypeError):
        require_executing_runtime(
            expected_load_bytes=modeled_loaded().issued_bytes,
            selected_runner_artifact_id="signed-runner",
            selected_runner_digest="a" * 64,
            runtime_lock_sha256="b" * 64,
            observed=True,
        )


def test_forged_transport_denied_before_body_or_database():
    control = object.__new__(app.GatewayControl)
    application = app.GatewayApplication(control)
    output = []

    async def receive():
        raise AssertionError("Unverified peer reached request body")

    async def send(event):
        output.append(event)

    asyncio.run(
        application(
            {
                "type": "http",
                "scheme": "https",
                "method": "POST",
                "path": "/internal/v1/model-gateway/boot",
                "headers": [(b"x-client-certificate", b"forged")],
            },
            receive,
            send,
        )
    )
    assert output[0]["status"] == 403 and output[1]["body"] == b""


def test_cancelled_request_joins_its_bounded_sql_owner():
    started, released, completed = threading.Event(), threading.Event(), threading.Event()

    def work():
        started.set()
        assert released.wait(2)
        completed.set()
        return "done"

    async def scenario():
        task = asyncio.create_task(app._owned_call(work))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        released.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert completed.is_set()

    asyncio.run(scenario())


def status_command():
    return canonical_json(
        {
            "operation_id": "status",
            "load_id": "load-a",
            "expected_designation_revision": 1,
            "boot_epoch": 1,
            "boot_id": "boot",
        }
    )


@pytest.mark.parametrize(
    "status,headers,body",
    [
        (302, {"location": "https://unselected.invalid/"}, b"{}"),
        (200, {"content-type": "text/html"}, b"{}"),
        (200, {"content-type": "application/json", "content-encoding": "br"}, b"{}"),
        (200, {"content-type": "application/json"}, b'{"state":"active","state":"pending"}'),
    ],
)
def test_client_refuses_redirect_encoding_or_ambiguous_result(status, headers, body):
    """Modeled HTTP response parsing only; no TLS identity claim."""
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))

    channel = object.__new__(GatewayClient)
    channel._origin = "https://control.invalid"
    channel._client = httpx.Client(transport=httpx.MockTransport(reply), follow_redirects=False)
    with channel, pytest.raises(GatewayError):
        channel.request("status", status_command())
    assert len(calls) == 1
    assert calls[0].url.path == "/internal/v1/model-gateway/loads/load-a/status"


def test_current_reader_never_falls_back_to_cached_active_on_control_failure(holder, monkeypatch):
    loaded = modeled_loaded()
    holder._install(loaded, cancel_event=threading.Event())
    holder._promote_current(
        load_id="load-a", configuration_digest="a" * 64, boot_epoch=1, boot_id="boot"
    )

    def unavailable(*_args, **_kwargs):
        raise GatewayError("Model gateway control response unavailable")

    monkeypatch.setattr(GatewayClient, "status", unavailable)
    with pytest.raises(GatewayError):
        holder.current_model_snapshot(
            object.__new__(GatewayClient),
            operation_id="current",
            tenant_id="tenant",
            application_project_id="project",
            configuration_id="model",
        )
    assert list(holder._active.values()) == [loaded]


def test_pending_b_does_not_mask_authoritative_active_a(holder, monkeypatch):
    a, b = modeled_loaded(), modeled_loaded("b", 2, expected=1)
    holder._install(a, cancel_event=threading.Event())
    holder._promote_current(
        load_id="load-a", configuration_digest="a" * 64, boot_epoch=1, boot_id="boot"
    )
    holder._install(b, cancel_event=threading.Event())
    queried = []

    def modeled_status(_channel, **kwargs):
        queried.append(kwargs["load_id"])
        return {
            "state": "pending" if kwargs["load_id"] == "load-b" else "active",
            "configuration_digest": "a" * 64,
            "boot_epoch": 1,
            "boot_id": "boot",
        }

    monkeypatch.setattr(GatewayClient, "status", modeled_status)
    actual = holder.current_model_snapshot(
        object.__new__(GatewayClient),
        operation_id="current",
        tenant_id="tenant",
        application_project_id="project",
        configuration_id="model",
    )
    assert queried == ["load-b", "load-a"]
    assert actual == a.mappings[0][1]
    assert list(holder._pending.values()) == [b]


@pytest.mark.parametrize(
    "candidate_state", ["draft", "validated", "review_pending", "reviewed", "failed"]
)
def test_latest_candidate_state_does_not_disable_exact_previous_active(candidate_state):
    """Predicate regression only; genuine SQL/current authority needs integration."""
    assert _active_model_matches(
        (1, candidate_state, "test"), configuration_revision=1, environment_id="test"
    )
    assert not _active_model_matches(
        (1, candidate_state, "test"), configuration_revision=2, environment_id="test"
    )
    for state in ("revoked", "disabled"):
        assert not _active_model_matches(
            (1, state, "test"), configuration_revision=1, environment_id="test"
        )


@pytest.mark.parametrize(
    "changed",
    [
        {"designation_revision": 2},
        {"boot_epoch": 2},
        {"boot_id": "replacement"},
    ],
)
def test_current_gateway_boot_fences_reject_old_status_command(changed):
    """Tuple predicate only; actual mTLS/designation/SQL checks remain separate."""
    gateway = {"designation_revision": 1, "boot_epoch": 1, "boot_id": "boot", **changed}
    with pytest.raises(GatewayError):
        loads._matching_boot(command("status", status_command()), gateway)


@pytest.mark.parametrize("action", ["status", "prepare", "acknowledge", "inputs"])
def test_status_dispatch_does_not_restore_expired_historical_publisher(action, monkeypatch):
    """Owner-selection unit only: SQL and peer boundaries are explicit fixtures.

    This is not proof that an immutable pending record, peer or active head is
    genuine. Native protocol tests must supply those actual owners independently.
    """
    from ai_support import deployment_control

    pending_row = pending()
    captured = SimpleNamespace(canonical_bytes=canonical_json(pending_row))
    captured.digest = sha(captured.canonical_bytes)
    selected = []

    def expired(*_args, **_kwargs):
        selected.append("publisher")
        raise ValueError("Expired modeled publisher session")

    owner = SimpleNamespace(
        lock_pending_publication_status_scopes=lambda *_: selected.append("status"),
        lock_pending_publication_authority=expired,
        lock_pending_publication_models=lambda *_: None,
    )
    monkeypatch.setattr(deployment_control, "configuration_publication", owner, raising=False)
    connection = SimpleNamespace(transaction=lambda: nullcontext())
    monkeypatch.setattr(loads.psycopg, "connect", lambda *_args, **_kwargs: nullcontext(connection))
    monkeypatch.setattr(loads, "peer_from_scope", lambda _: object())
    for name in ("_bounds", "_owner", "_guard", "_deadline"):
        monkeypatch.setattr(loads, name, lambda *_: None)
    monkeypatch.setattr(loads, "_designated", lambda *_: ((1, "registration"), ("registration",)))
    monkeypatch.setattr(loads, "_prior", lambda *_: None)
    monkeypatch.setattr(loads, "_lookup", lambda *_: captured)
    monkeypatch.setattr(loads, "_status", lambda *_: {"state": "active"})
    monkeypatch.setattr(
        loads,
        "lock_gateway",
        lambda *_args, **_kwargs: {
            "registration_id": "registration",
            "registration_revision": 1,
            "designation_revision": 1,
            "boot_epoch": 1,
            "boot_id": "boot",
        },
    )
    control = SimpleNamespace(
        _url="fixture-unused",
        binding={},
        deployment="deployment",
        environment="test",
        _domain=object(),
    )
    value = command("status", status_command()).record
    if action == "prepare":
        value.pop("load_id")
        value["pending_publication_id"] = "pending-a"
    elif action == "acknowledge":
        value.update(
            load_generation=1,
            loaded_configuration_digest="a" * 64,
            loaded_release_manifest_digest="c" * 64,
            loaded_mapping_digest=mapping_digest(pending_row),
            loaded_runtime_digest="f" * 64,
        )
    if action == "status":
        assert loads.handle_load(control, action, {}, canonical_json(value)) == {"state": "active"}
        assert selected == ["status"]
    else:
        with pytest.raises(GatewayError):
            loads.handle_load(control, action, {}, canonical_json(value))
        assert selected == ["publisher"]
