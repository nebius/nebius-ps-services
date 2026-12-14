"""Bounded target identity observations; mock transport is not live TLS proof."""

import asyncio
import dataclasses
import hashlib
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_ownership import protected

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_target as owner
from ai_support.deployment_control import kubernetes_ownership as ownership
from ai_support.login_credentials import KubernetesRuntime

NOW = datetime(2026, 12, 6, tzinfo=UTC)
SYSTEM_UID = "82eea968-0cec-4c6c-9cd7-bd5977cd1164"
CONTROL_UID = "e8bbd316-81e6-41b9-8ba0-434568ec6e17"


@pytest.fixture(scope="module")
def ca():
    return certificate_material()[0]


class Harness:
    def __init__(self, tmp_path, monkeypatch, ca):
        self.expected = {
            "schema_version": 1,
            "api_origin": "https://kubernetes.invalid",
            "ca_sha256": hashlib.sha256(ca).hexdigest(),
            "deployment_id": "deployment-one",
            "environment_id": "test",
            "expires_at": (NOW + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cluster_namespace": {"name": "kube-system", "uid": SYSTEM_UID},
            "control_namespace": {"name": "control", "uid": CONTROL_UID},
        }
        self.path = protected(tmp_path / "expectations.json", canonical_json(self.expected))
        self.runtime = KubernetesRuntime(
            self.expected["api_origin"],
            "control",
            protected(tmp_path / "ca.pem", ca),
            protected(tmp_path / "token", b"unit-credential"),
        )
        self.elapsed = 0.0
        self.calls, self.options, self.clients = [], [], []
        self.reply = None
        self.mutate = lambda request, value: value
        for module in (owner, ownership):
            monkeypatch.setattr(module, "monotonic", lambda: self.elapsed)
            monkeypatch.setattr(module, "_now", lambda: NOW + timedelta(seconds=self.elapsed))

        def client(**kwargs):
            self.options.append(kwargs)
            result = httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(self.handle))
            self.clients.append(result)
            return result

        monkeypatch.setattr(owner, "AsyncClient", client)

    def handle(self, request):
        assert request.method == "GET" and not request.url.query
        assert request.headers["Authorization"] == "Bearer " + self.runtime.token_file.read_text()
        assert request.headers["Accept-Encoding"] == "identity"
        self.calls.append(request.url.path)
        field = (
            "cluster_namespace"
            if request.url.path.endswith("/kube-system")
            else "control_namespace"
        )
        value = {
            "kind": "Namespace",
            "apiVersion": "v1",
            "metadata": {**self.expected[field], "resourceVersion": "opaque.rv:1"},
        }
        value = self.mutate(request, value)
        return self.reply(request, value) if self.reply else httpx.Response(200, json=value)

    def run(self):
        self.path.write_bytes(canonical_json(self.expected))
        return asyncio.run(owner.observe_installation_target(self.runtime, self.path))


@pytest.fixture
def harness(tmp_path, monkeypatch, ca):
    return Harness(tmp_path, monkeypatch, ca)


def test_current_namespace_observations_have_no_installation_authority(harness):
    result = harness.run()
    assert result.cluster_namespace == ownership.ObservedObject(
        "kube-system", SYSTEM_UID, "opaque.rv:1"
    )
    assert result.control_namespace == ownership.ObservedObject(
        "control", CONTROL_UID, "opaque.rv:1"
    )
    assert harness.calls == ["/api/v1/namespaces/kube-system", "/api/v1/namespaces/control"] * 2
    assert result.expectation_sha256 == hashlib.sha256(harness.path.read_bytes()).hexdigest()
    assert result.ca_sha256 == harness.expected["ca_sha256"]
    assert result.started_at == result.completed_at == NOW and result.elapsed_seconds == 0
    assert result.expires_at == NOW + timedelta(minutes=2)
    assert harness.clients[0].is_closed
    assert harness.options[0]["follow_redirects"] is False
    assert harness.options[0]["trust_env"] is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.deployment_id = "different"
    assert set(field.name for field in dataclasses.fields(result)) == {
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
    assert "unit-credential" not in repr(result)


@pytest.mark.parametrize(
    "case",
    [
        "extra",
        "missing",
        "version_bool",
        "version_unknown",
        "scope",
        "origin",
        "trailing_slash",
        "ca_pin",
        "system_name",
        "same_name",
        "control_name",
        "namespace_extra",
        "uuid_upper",
        "uuid_short",
        "fractional_expiry",
        "non_utc_expiry",
        "expired",
    ],
)
def test_closed_expectations_reject_before_client_io(harness, case):
    value = harness.expected
    if case == "extra":
        value["approved"] = True
    elif case == "missing":
        del value["deployment_id"]
    elif case == "version_bool":
        value["schema_version"] = True
    elif case == "version_unknown":
        value["schema_version"] = 2
    elif case == "scope":
        value["environment_id"] = "invalid scope"
    elif case == "origin":
        value["api_origin"] = "https://other.invalid"
    elif case == "trailing_slash":
        value["api_origin"] += "/"
    elif case == "ca_pin":
        value["ca_sha256"] = "0" * 64
    elif case == "system_name":
        value["cluster_namespace"]["name"] = "other"
    elif case == "same_name":
        value["control_namespace"]["name"] = "kube-system"
    elif case == "control_name":
        value["control_namespace"]["name"] = "other"
    elif case == "namespace_extra":
        value["control_namespace"]["approval"] = True
    elif case == "uuid_upper":
        value["cluster_namespace"]["uid"] = SYSTEM_UID.upper()
    elif case == "uuid_short":
        value["cluster_namespace"]["uid"] = "original"
    elif case == "fractional_expiry":
        value["expires_at"] = "2026-12-06T00:02:00.0Z"
    elif case == "non_utc_expiry":
        value["expires_at"] = "2026-12-06T00:02:00+00:00"
    elif case == "expired":
        value["expires_at"] = "2026-12-06T00:00:00Z"
    with pytest.raises(owner.InstallationTargetObservationError):
        harness.run()
    assert harness.calls == [] and harness.clients == []


def test_distinct_original_namespaces_cannot_share_one_uid(harness):
    # The API fixture would otherwise echo both contradictory pins successfully.
    harness.expected["control_namespace"]["uid"] = SYSTEM_UID
    with pytest.raises(owner.InstallationTargetObservationError, match="invalid_expectations"):
        harness.run()
    assert harness.calls == [] and harness.clients == []


@pytest.mark.parametrize(
    "case", ["kind", "api", "name", "uid", "deleting", "missing_rv", "changed_rv"]
)
def test_namespace_identity_discontinuity_never_returns_observation(harness, case):
    def mutate(request, value):
        if case == "kind":
            value["kind"] = "Secret"
        elif case == "api":
            value["apiVersion"] = "v2"
        elif case == "name":
            value["metadata"]["name"] = "other"
        elif case == "uid":
            value["metadata"]["uid"] = "1d830759-60c9-4c81-a489-e81e1d4e3219"
        elif case == "deleting":
            value["metadata"]["deletionTimestamp"] = "2026-12-06T00:00:01Z"
        elif case == "missing_rv":
            del value["metadata"]["resourceVersion"]
        elif case == "changed_rv" and len(harness.calls) == 3:
            value["metadata"]["resourceVersion"] = "opaque.rv:2"
        return value

    harness.mutate = mutate
    with pytest.raises(owner.InstallationTargetObservationError):
        harness.run()
    assert harness.clients[0].is_closed


@pytest.mark.parametrize("expiry", [True, False])
def test_final_expiry_and_deadline_are_rechecked_after_client_cleanup(harness, monkeypatch, expiry):
    original_close = httpx.AsyncClient.__aexit__

    async def close(client, *args):
        await original_close(client, *args)
        harness.elapsed = 120 if expiry else 60

    monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
    with pytest.raises(owner.InstallationTargetObservationError, match="observation_expired"):
        harness.run()
    assert len(harness.calls) == 4 and harness.clients[0].is_closed


@pytest.mark.parametrize("case", ["duplicate", "oversized", "malformed", "permissions", "symlink"])
def test_expectation_file_custody_and_closed_json_before_io(harness, case):
    if case == "duplicate":
        raw = canonical_json(harness.expected)
        harness.path.write_bytes(b'{"schema_version":1,' + raw[1:])
    elif case == "oversized":
        harness.path.write_bytes(b" " * 8193)
    elif case == "malformed":
        harness.path.write_bytes(b"private-invalid-input")
    elif case == "permissions":
        harness.path.chmod(0o644)
    else:
        destination = harness.path.with_suffix(".original")
        harness.path.rename(destination)
        harness.path.symlink_to(destination)
    with pytest.raises(owner.InstallationTargetObservationError, match="invalid_expectations"):
        asyncio.run(owner.observe_installation_target(harness.runtime, harness.path))
    assert harness.calls == [] and harness.clients == []


def test_ca_digest_and_tls_share_exactly_one_captured_read(harness, ca, monkeypatch):
    read, tls = owner.protected_read, owner._tls_bytes
    captures, tls_bytes = [], []

    def capture(path, limit):
        raw = read(path, limit)
        captures.append((path, raw))
        harness.runtime.ca_file.write_bytes(b"changed-after-capture")
        return raw

    def context(raw):
        tls_bytes.append(raw)
        return tls(raw)

    monkeypatch.setattr(owner, "protected_read", capture)
    monkeypatch.setattr(owner, "_tls_bytes", context)
    result = harness.run()
    assert captures == [(harness.runtime.ca_file, ca)] and tls_bytes == [ca]
    assert tls_bytes[0] is captures[0][1]
    assert result.ca_sha256 == hashlib.sha256(ca).hexdigest() and len(harness.calls) == 4


def test_each_current_get_reopens_rotating_token(harness):
    seen = []

    def reply(request, value):
        seen.append(request.headers["Authorization"])
        harness.runtime.token_file.write_text("rotated-" + str(len(seen)))
        return httpx.Response(200, json=value)

    harness.reply = reply
    harness.run()
    assert seen == [
        "Bearer unit-credential",
        "Bearer rotated-1",
        "Bearer rotated-2",
        "Bearer rotated-3",
    ]


def test_only_exact_validated_runtime_is_accepted(harness):
    with pytest.raises(owner.InstallationTargetObservationError, match="invalid_runtime"):
        asyncio.run(owner.observe_installation_target(None, harness.path))
    assert harness.clients == []


def test_pinned_invalid_ca_refuses_before_any_client_io(harness):
    invalid = b"private-invalid-ca-input"
    harness.runtime.ca_file.write_bytes(invalid)
    harness.expected["ca_sha256"] = hashlib.sha256(invalid).hexdigest()
    with pytest.raises(owner.InstallationTargetObservationError, match="invalid_tls_input"):
        harness.run()
    assert harness.calls == [] and harness.clients == []


@pytest.mark.parametrize(
    "case",
    [
        "redirect",
        "unauthorized",
        "forbidden",
        "absent",
        "compressed",
        "wrong_content_type",
        "oversized",
        "truncated",
        "malformed",
        "duplicate",
        "timeout",
        "expired_during_read",
    ],
)
def test_failed_or_unbounded_reads_are_sanitized_and_closed(harness, case):
    def reply(request, value):
        if case in {"redirect", "unauthorized", "forbidden", "absent"}:
            code = {"redirect": 302, "unauthorized": 401, "forbidden": 403, "absent": 404}[case]
            return httpx.Response(
                code,
                content=b"private-body-unit-credential",
                headers={"Location": "https://other.invalid"},
            )
        if case == "compressed":
            return httpx.Response(200, content=b"x", headers={"Content-Encoding": "unknown"})
        if case == "wrong_content_type":
            return httpx.Response(
                200, content=canonical_json(value), headers={"Content-Type": "text/plain"}
            )
        if case == "timeout":
            raise httpx.ReadTimeout("private-body-unit-credential")
        if case == "expired_during_read":
            harness.elapsed = 120
        raw = (
            b"x" * (1024 * 1024 + 1)
            if case == "oversized"
            else b"private-body-unit-credential"
            if case == "malformed"
            else b'{"kind":"Namespace","kind":"Namespace"}'
            if case == "duplicate"
            else canonical_json(value)
        )
        headers = {"Content-Type": "application/json"}
        if case == "truncated":
            headers["Content-Length"] = str(len(raw) + 1)
        return httpx.Response(200, content=raw, headers=headers)

    harness.reply = reply
    with pytest.raises(owner.InstallationTargetObservationError) as caught:
        harness.run()
    assert "private" not in str(caught.value) and "credential" not in str(caught.value)
    assert len(harness.calls) == 1 and harness.clients[0].is_closed


@pytest.mark.parametrize("read_error", [False, True])
def test_target_cleanup_failure_retains_actual_owner_after_success_or_read_error(
    harness, monkeypatch, read_error
):
    original_close = httpx.AsyncClient.__aexit__

    async def fail(client, *args):
        raise RuntimeError("private-body-unit-credential")

    monkeypatch.setattr(httpx.AsyncClient, "__aexit__", fail)
    if read_error:
        harness.reply = lambda *_: httpx.Response(403)

    async def exercise():
        with pytest.raises(owner.InstallationTargetCleanupPending) as caught:
            await owner.observe_installation_target(harness.runtime, harness.path)
        retained = caught.value.owner
        assert str(caught.value) == "installation_target_cleanup_unconfirmed"
        assert retained.client is harness.clients[0] and not retained.quiet
        original_task = retained.task
        try:
            assert await retained.close() is False and retained.task is original_task
        finally:
            # Explicit fixture cleanup is not product recovery proof.
            await original_close(retained.client)

    asyncio.run(exercise())


@pytest.mark.parametrize("failed", [False, True])
def test_target_repeated_cancellation_joins_original_close_or_preserves_uncertainty(
    harness, monkeypatch, failed
):
    original_close = httpx.AsyncClient.__aexit__

    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        closes = []

        async def close(client, *args):
            closes.append(client)
            entered.set()
            await release.wait()
            if failed:
                raise RuntimeError("private-close-detail")
            await original_close(client, *args)

        monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
        task = asyncio.create_task(owner.observe_installation_target(harness.runtime, harness.path))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        if failed:
            with pytest.raises(owner.InstallationTargetCleanupPending) as caught:
                await asyncio.wait_for(task, 2)
            assert caught.value.owner.client is harness.clients[0]
            assert await caught.value.owner.close() is False
            await original_close(harness.clients[0])  # Separate fixture cleanup.
        else:
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        assert closes == harness.clients and harness.clients[0].is_closed

    asyncio.run(exercise())


def test_target_cleanup_budget_retains_pending_original_task(harness, monkeypatch):
    original_close = httpx.AsyncClient.__aexit__
    monkeypatch.setattr(owner, "_CLEANUP_SECONDS", 0.01)

    async def exercise():
        release = asyncio.Event()
        closes = []

        async def close(client, *args):
            closes.append(client)
            await release.wait()
            await original_close(client, *args)

        monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
        try:
            with pytest.raises(owner.InstallationTargetCleanupPending) as caught:
                await owner.observe_installation_target(harness.runtime, harness.path)
            retained = caught.value.owner
            assert retained.client is harness.clients[0] and not retained.quiet
            original_task = retained.task
            assert not original_task.done()
        finally:
            release.set()
        await asyncio.wait_for(original_task, 2)
        assert await retained.close() is True
        assert retained.task is original_task and closes == harness.clients
        assert retained.client.is_closed

    asyncio.run(exercise())
