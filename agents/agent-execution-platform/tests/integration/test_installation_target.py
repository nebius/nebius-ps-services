"""Native target observations of synthetic original namespace identities.

Actual TLS, bearer authentication, response decoding and client cleanup run in
the product. This does not prove live-cluster identity, bootstrap authority or
the public installation path. Source and installed origins are recorded apart.
"""

import asyncio
import hashlib
from dataclasses import FrozenInstanceError, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

import pytest
from tests.fixtures.installation_target import (
    PATHS,
    protected,
    target_peer,
    utc_seconds,
    wait_event,
)
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.deployment_control import installation_target
from ai_support.deployment_control.installation_target import (
    InstallationTargetObservationError,
    observe_installation_target,
)

pytestmark = pytest.mark.local_network

STATIC_CODES = {
    "invalid_expectations",
    "invalid_runtime",
    "invalid_tls_input",
    "binding_changed",
    "observation_expired",
    "observation_limit",
    "incomplete_read",
    "invalid_observation",
    "observation_failed",
}


@pytest.fixture(autouse=True)
def product_origin(record_property):
    record_property(
        "installation_target_product_origin", str(Path(installation_target.__file__).resolve())
    )


def assert_calls(peer, count, *, authenticated=True):
    assert peer.calls == [
        {"method": "GET", "path": path, "authenticated": authenticated, "current": True}
        for path in PATHS[:count]
    ]
    assert peer.redirect_calls == []


def rejected(peer, *, code=None):
    with pytest.raises(InstallationTargetObservationError) as caught:
        asyncio.run(observe_installation_target(peer.runtime, peer.expected_file))
    assert str(caught.value) in STATIC_CODES
    if code is not None:
        assert str(caught.value) == code
    return caught.value


def test_actual_authenticated_tls_fixed_reads_and_immutable_observation(
    tmp_path, record_property, monkeypatch
):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent-ca"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with target_peer(tmp_path, record_property) as peer:
        before = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in peer.directory.iterdir()
        }
        started = datetime.now(UTC)
        result = asyncio.run(observe_installation_target(peer.runtime, peer.expected_file))
        completed = datetime.now(UTC)
        assert_calls(peer, 4)
        assert result.deployment_id == peer.expected["deployment_id"]
        assert result.environment_id == peer.expected["environment_id"]
        assert result.api_origin == peer.api_origin
        assert result.ca_sha256 == peer.ca_sha256
        assert (
            result.expectation_sha256 == hashlib.sha256(peer.expected_file.read_bytes()).hexdigest()
        )
        assert result.cluster_namespace.name == "kube-system"
        assert result.cluster_namespace.uid == peer.expected["cluster_namespace"]["uid"]
        assert result.cluster_namespace.resource_version == "opaque-system:rev-A"
        assert result.control_namespace.name == "aep-control"
        assert result.control_namespace.uid == peer.expected["control_namespace"]["uid"]
        assert result.control_namespace.resource_version == "opaque-control:rev-B"
        assert started <= result.started_at <= result.completed_at <= completed
        assert result.completed_at < result.expires_at
        assert result.expires_at == datetime.fromisoformat(
            peer.expected["expires_at"].replace("Z", "+00:00")
        )
        assert 0 <= result.elapsed_seconds < 10
        assert {field.name for field in fields(result)} == {
            "deployment_id",
            "environment_id",
            "api_origin",
            "ca_sha256",
            "expectation_sha256",
            "cluster_namespace",
            "control_namespace",
            "started_at",
            "completed_at",
            "elapsed_seconds",
            "expires_at",
        }
        with pytest.raises(FrozenInstanceError):
            result.deployment_id = "changed"
        with pytest.raises(FrozenInstanceError):
            result.control_namespace.uid = "changed"
        # Filesystem evidence is scoped to the protected input directory; exact
        # HTTP methods independently exclude Kubernetes writes in this fixture.
        assert before == {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in peer.directory.iterdir()
        }
    assert not (tmp_path / "forbidden-keylog").exists()


def test_rotating_token_is_reopened_for_each_actual_get(tmp_path, record_property):
    with target_peer(tmp_path, record_property) as peer:
        peer.rotation = True
        result = asyncio.run(observe_installation_target(peer.runtime, peer.expected_file))
        assert result.control_namespace.uid == peer.expected["control_namespace"]["uid"]
        assert_calls(peer, 4)


def test_captured_ca_stays_bound_when_file_changes_after_first_request(tmp_path, record_property):
    with target_peer(tmp_path, record_property) as peer:
        # This declared fixture timing tests later requests using captured trust.
        # The unit seam covers replacement between pin verification and TLS setup.
        peer.replace_ca = True
        result = asyncio.run(observe_installation_target(peer.runtime, peer.expected_file))
        assert result.ca_sha256 == peer.ca_sha256
        assert hashlib.sha256(peer.ca_file.read_bytes()).hexdigest() != result.ca_sha256
        assert_calls(peer, 4)


@pytest.mark.parametrize("pin_wrong_ca", [False, True], ids=["pin-mismatch", "untrusted-tls-ca"])
def test_wrong_ca_sends_no_authenticated_http(tmp_path, record_property, pin_wrong_ca):
    with target_peer(tmp_path, record_property) as peer:
        protected(peer.ca_file, certificate_material()[0])
        if pin_wrong_ca:
            peer.expected["ca_sha256"] = hashlib.sha256(peer.ca_file.read_bytes()).hexdigest()
            peer.write_expectations()
        rejected(peer, code="observation_failed" if pin_wrong_ca else "invalid_tls_input")
        assert_calls(peer, 0)


def test_wrong_token_is_actually_denied_by_server(tmp_path, record_property):
    with target_peer(tmp_path, record_property) as peer:
        protected(peer.token_file, b"deliberately-invalid-fixture-token")
        rejected(peer, code="incomplete_read")
        assert_calls(peer, 1, authenticated=False)


@pytest.mark.parametrize("status", [302, 307, 403, 404])
def test_refusal_and_redirect_never_forward_authorization(tmp_path, record_property, status):
    with target_peer(tmp_path, record_property) as peer:
        if status in {302, 307}:
            peer.redirect_to_other_origin(status)
        else:
            peer.status = status
        rejected(peer, code="incomplete_read")
        assert_calls(peer, 1)


@pytest.mark.parametrize(
    ("fault", "call", "code"),
    [
        ("foreign-name", 2, "binding_changed"),
        ("foreign-uid", 1, "binding_changed"),
        ("deleting", 2, "binding_changed"),
        ("wrong-kind", 1, "binding_changed"),
        ("wrong-api", 2, "binding_changed"),
        ("invalid-version", 1, "invalid_observation"),
        ("foreign-uid", 3, "binding_changed"),
        ("foreign-uid", 4, "binding_changed"),
        ("changed-version", 3, "binding_changed"),
        ("changed-version", 4, "binding_changed"),
    ],
)
def test_foreign_deleting_or_changed_namespaces_refuse(
    tmp_path, record_property, fault, call, code
):
    with target_peer(tmp_path, record_property) as peer:
        peer.fault, peer.fault_call = fault, call
        rejected(peer, code=code)
        assert_calls(peer, 4 if fault == "changed-version" else call)


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("malformed", None),
        ("duplicate", None),
        ("oversized-declared", "observation_limit"),
        ("oversized-stream", "observation_limit"),
        ("truncated", "observation_failed"),
        ("wrong-content-type", "incomplete_read"),
    ],
)
def test_actual_malformed_and_bounded_response_bodies(tmp_path, record_property, fault, code):
    with target_peer(tmp_path, record_property) as peer:
        peer.fault = fault
        rejected(peer, code=code)
        assert_calls(peer, 1)


@pytest.mark.parametrize(
    "fault", ["expired", "origin", "runtime-namespace", "extra-field", "unprotected"]
)
def test_preflight_refuses_without_repository_or_kubernetes_request(
    tmp_path, record_property, fault
):
    with target_peer(tmp_path, record_property) as peer:
        if fault == "expired":
            peer.expected["expires_at"] = utc_seconds(datetime.now(UTC) - timedelta(seconds=1))
        elif fault == "origin":
            peer.expected["api_origin"] = "https://127.0.0.1:1"
        elif fault == "runtime-namespace":
            peer.runtime = replace(peer.runtime, namespace="foreign-control")
        elif fault == "extra-field":
            peer.expected["approved"] = True
        peer.write_expectations()
        if fault == "unprotected":
            peer.expected_file.chmod(0o644)
        rejected(peer)
        assert_calls(peer, 0)


def test_request_deadline_closes_actual_blocked_connection(tmp_path, record_property):
    with target_peer(tmp_path, record_property) as peer:
        peer.fault = "blocked-body"

        async def trial():
            started = monotonic()
            with pytest.raises(InstallationTargetObservationError) as caught:
                async with asyncio.timeout(8):
                    await observe_installation_target(peer.runtime, peer.expected_file)
            assert str(caught.value) in STATIC_CODES
            assert 4 <= monotonic() - started < 8
            await wait_event(peer.peer_closed)

        asyncio.run(trial())
        assert peer.entered.is_set()
        assert_calls(peer, 1)


def test_expectation_expiry_during_final_read_cannot_return_success(tmp_path, record_property):
    with target_peer(tmp_path, record_property) as peer:
        peer.expected["expires_at"] = utc_seconds(datetime.now(UTC) + timedelta(seconds=3))
        peer.write_expectations()
        peer.fault, peer.fault_call = "blocked-body", 4

        async def trial():
            with pytest.raises(InstallationTargetObservationError) as caught:
                async with asyncio.timeout(6):
                    await observe_installation_target(peer.runtime, peer.expected_file)
            assert str(caught.value) in STATIC_CODES
            await wait_event(peer.peer_closed)

        asyncio.run(trial())
        assert peer.entered.is_set()
        assert_calls(peer, 4)


@pytest.mark.parametrize("cancel_count", [1, 3], ids=["cancel", "repeated-cancel"])
def test_async_cancellation_closes_peer_before_fixture_cleanup(
    tmp_path, record_property, cancel_count
):
    with target_peer(tmp_path, record_property) as peer:
        peer.fault = "blocked-body"

        async def trial():
            task = asyncio.create_task(
                observe_installation_target(peer.runtime, peer.expected_file)
            )
            try:
                await wait_event(peer.entered)
                for _ in range(cancel_count):
                    assert task.cancel()
                assert task.cancelling() == cancel_count
                with pytest.raises(asyncio.CancelledError):
                    async with asyncio.timeout(3):
                        await task
                assert task.done() and task.cancelled()
                await wait_event(peer.peer_closed)
                assert not peer.release.is_set()
            finally:
                if not task.done():
                    task.cancel()
                    peer.release.set()
                    await asyncio.gather(task, return_exceptions=True)

        asyncio.run(trial())
        assert_calls(peer, 1)
