"""Pinned Kubernetes facts; mock transport is not TLS or grant proof."""

import asyncio
import copy
import dataclasses
import hmac
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.contracts import canonical_json
from ai_support.deployment_control import kubernetes_ownership as observer
from ai_support.deployment_control.ownership_inputs import (
    OwnershipObservationError,
    parse_ownership_inputs,
    read_ownership_inputs,
)
from ai_support.login_credentials import KubernetesRuntime

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def expectations(now=NOW):
    return {
        "schema_version": 1,
        "deployment_id": "deployment-one",
        "environment_id": "test",
        "owner_id": "installer-one",
        "cluster_binding": "cluster-one",
        "operation_id": "operation-one",
        "deployment_lock_id": "lock-one",
        "release_manifest_digest": "sha256:" + "1" * 64,
        "registration_instance_id": "pod-uid",
        "expires_at": (now + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "coordination_namespace": {"name": "coordination", "uid": "coordination-uid"},
        "workload_namespace": {"name": "control", "uid": "control-uid"},
        "lease": {"name": "installer", "uid": "lease-uid", "holder_identity": "installer-holder"},
        "job": {"name": "lifecycle", "uid": "job-uid"},
        "pod": {
            "name": "lifecycle-pod",
            "uid": "pod-uid",
            "container_name": "lifecycle",
            "service_account_name": "lifecycle-reader",
            "image": "registry.example/aep/backend@sha256:" + "2" * 64,
        },
    }


def api_objects(expected=None):
    value = expectations() if expected is None else expected
    annotations = {
        "aep.nebius.com/" + field.replace("_", "-"): value[field]
        for field in (
            "deployment_id",
            "environment_id",
            "owner_id",
            "cluster_binding",
            "deployment_lock_id",
            "operation_id",
            "release_manifest_digest",
        )
    }
    annotations["aep.nebius.com/instance-id"] = "lifecycle-component"

    def obj(field, kind, api, namespace=None):
        return {
            "kind": kind,
            "apiVersion": api,
            "metadata": {
                "name": value[field]["name"],
                "uid": value[field]["uid"],
                "resourceVersion": "opaque-rv-1",
                **(
                    {"namespace": namespace, "annotations": copy.deepcopy(annotations)}
                    if namespace
                    else {}
                ),
            },
        }

    coordination = obj("coordination_namespace", "Namespace", "v1")
    workload = obj("workload_namespace", "Namespace", "v1")
    lease = obj("lease", "Lease", "coordination.k8s.io/v1", value["coordination_namespace"]["name"])
    lease["spec"] = {
        "holderIdentity": value["lease"]["holder_identity"],
        "leaseDurationSeconds": 10,
        "leaseTransitions": 1,
        "acquireTime": "2026-12-03T00:00:00Z",
        "renewTime": "2026-12-04T00:00:00.000001Z",
    }
    spec = {
        "serviceAccountName": value["pod"]["service_account_name"],
        "containers": [{"name": value["pod"]["container_name"], "image": value["pod"]["image"]}],
    }
    job = obj("job", "Job", "batch/v1", value["workload_namespace"]["name"])
    job.update(
        spec={
            "template": {
                "metadata": {"annotations": copy.deepcopy(annotations)},
                "spec": copy.deepcopy(spec),
            }
        },
        status={},
    )
    pod = obj("pod", "Pod", "v1", value["workload_namespace"]["name"])
    pod["metadata"]["ownerReferences"] = [
        {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "name": value["job"]["name"],
            "uid": value["job"]["uid"],
            "controller": True,
        }
    ]
    pod.update(
        spec=spec,
        status={
            "phase": "Running",
            "containerStatuses": [
                {
                    "name": value["pod"]["container_name"],
                    "imageID": "containerd://sha256:" + "3" * 64,
                    "state": {"running": {"startedAt": "2026-12-04T00:00:00Z"}},
                }
            ],
        },
    )
    return {
        "coordination": coordination,
        "workload": workload,
        "lease": lease,
        "job": job,
        "pod": pod,
    }


def response_object(path, data, lease_reads):
    if "/leases/" in path:
        value = copy.deepcopy(data["lease"])
        if lease_reads > 1:
            value["spec"]["renewTime"] = "2026-12-04T00:00:00.000002Z"
            value["metadata"]["resourceVersion"] = "opaque-rv-2"
        return value
    if "/jobs/" in path:
        return copy.deepcopy(data["job"])
    if "/pods/" in path:
        return copy.deepcopy(data["pod"])
    return copy.deepcopy(data["coordination" if path.endswith("/coordination") else "workload"])


def protected(path, raw):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
    return path


@pytest.fixture(scope="module")
def ca():
    return certificate_material()[0]


class Harness:
    def __init__(self, tmp_path, monkeypatch, ca):
        self.expected = expectations()
        self.data = api_objects(self.expected)
        self.path = protected(tmp_path / "expectations.json", canonical_json(self.expected))
        self.runtime = KubernetesRuntime(
            "https://kubernetes.invalid",
            "coordination",
            protected(tmp_path / "ca.pem", ca),
            protected(tmp_path / "token", b"unit-credential"),
        )
        self.elapsed, self.lease_reads = 0.0, 0
        self.calls, self.client_options = [], []
        self.mutate = lambda request, value: value
        self.reply = None
        self.sleep = lambda: None
        monkeypatch.setattr(observer, "monotonic", lambda: self.elapsed)
        monkeypatch.setattr(observer, "_now", lambda: NOW + timedelta(seconds=self.elapsed))
        monkeypatch.setattr(observer, "sleep", self.advance)

        def client(**kwargs):
            self.client_options.append(kwargs)
            return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(self.handle))

        monkeypatch.setattr(observer, "AsyncClient", client)

    async def advance(self, seconds):
        assert seconds >= 0.5 or self.elapsed + seconds >= 60
        self.elapsed += seconds
        self.sleep()

    def handle(self, request):
        assert not request.url.query
        assert hmac.compare_digest(
            request.headers["Authorization"], "Bearer " + self.runtime.token_file.read_text()
        )
        assert request.headers["Accept-Encoding"] == "identity"
        self.calls.append(request.url.path)
        self.lease_reads += int("/leases/" in request.url.path)
        value = self.mutate(request, response_object(request.url.path, self.data, self.lease_reads))
        return (
            self.reply(request, value)
            if self.reply is not None
            else httpx.Response(200, json=value)
        )

    def run(self):
        self.path.write_bytes(canonical_json(self.expected))
        return asyncio.run(observer.observe_kubernetes_ownership(self.runtime, self.path))


@pytest.fixture
def harness(tmp_path, monkeypatch, ca):
    return Harness(tmp_path, monkeypatch, ca)


def test_observes_independent_installer_and_running_instance_without_grant(harness):
    observed = harness.run()
    assert observed.registration_instance_id == observed.pod.uid == "pod-uid"
    assert observed.holder_identity == "installer-holder"
    assert observed.job.uid == "job-uid" and observed.lease.uid == "lease-uid"
    assert observed.latest_renew_time > observed.initial_renew_time
    assert observed.elapsed_seconds == 0.5 and observed.lease_remaining_seconds == 10
    assert observed.declared_image != observed.observed_image_id
    assert observed.service_account_name == "lifecycle-reader" and len(harness.calls) == 11
    assert not hasattr(observed, "verified") and not hasattr(observed, "authorized")
    assert "credential" not in repr(observed)
    assert not any("token" in field.name for field in dataclasses.fields(observed))
    with pytest.raises(dataclasses.FrozenInstanceError):
        observed.pod = None
    options = harness.client_options[0]
    assert options["follow_redirects"] is False and options["trust_env"] is False
    assert options["verify"].check_hostname and options["verify"].keylog_filename is None


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v.update(extra=True),
        lambda v: v.update(schema_version=True),
        lambda v: v.update(registration_instance_id="different-pod"),
        lambda v: v.update(expires_at="2026-12-04T00:00:00+00:00"),
        lambda v: v.update(release_manifest_digest="sha256:" + "G" * 64),
        lambda v: v["pod"].update(image="registry.example/aep/backend:latest"),
        lambda v: v["pod"].update(service_account_name="../default"),
        lambda v: v["pod"].update(extra="proof"),
        lambda v: v["lease"].update(name="../../secrets"),
        lambda v: v["lease"].update(holder_identity="header\r\ninjection"),
        lambda v: v["workload_namespace"].update(name="coordination"),
    ],
)
def test_closed_protected_expectations_reject_before_http(harness, edit):
    edit(harness.expected)
    with pytest.raises(OwnershipObservationError, match="^invalid_expectations$"):
        harness.run()
    assert not harness.calls


@pytest.mark.parametrize(
    "raw",
    [b'{"schema_version":1,"schema_version":1}', b'{"x":NaN}', b"[" * 40 + b"]" * 40, b" " * 8193],
)
def test_strict_json_bounds(raw):
    with pytest.raises(OwnershipObservationError, match="^invalid_expectations$"):
        parse_ownership_inputs(raw)


@pytest.mark.parametrize("kind", ["mode", "symlink", "directory"])
def test_protected_input_file_refusal(tmp_path, kind):
    source = protected(tmp_path / "source", canonical_json(expectations()))
    path = source
    if kind == "mode":
        path.chmod(0o644)
    elif kind == "symlink":
        path = tmp_path / "link"
        path.symlink_to(source)
    else:
        path = tmp_path
    with pytest.raises(OwnershipObservationError, match="^invalid_expectations$"):
        read_ownership_inputs(path)


@pytest.mark.parametrize(
    ("object_name", "edit"),
    [
        ("coordination", lambda v: v["metadata"].update(uid="recreated")),
        ("workload", lambda v: v["metadata"].update(deletionTimestamp="2026-12-04T00:00:00Z")),
        ("lease", lambda v: v["metadata"]["annotations"].pop("aep.nebius.com/deployment-lock-id")),
        ("lease", lambda v: v["spec"].update(holderIdentity="other")),
        ("lease", lambda v: v["spec"].update(leaseDurationSeconds=True)),
        ("lease", lambda v: v["spec"].update(leaseDurationSeconds=0)),
        ("lease", lambda v: v["spec"].update(leaseTransitions=False)),
        ("lease", lambda v: v["spec"].update(strategy="OldestEmulationVersion")),
        ("job", lambda v: v["spec"].update(suspend=True)),
        ("job", lambda v: v["status"].update(conditions=[{"type": "Failed", "status": "True"}])),
        (
            "job",
            lambda v: v["spec"]["template"]["metadata"]["annotations"].pop(
                "aep.nebius.com/operation-id"
            ),
        ),
        ("job", lambda v: v["spec"]["template"]["spec"].update(serviceAccountName="default")),
        ("job", lambda v: v["spec"]["template"]["spec"]["containers"][0].update(image="different")),
        ("pod", lambda v: v["metadata"]["ownerReferences"][0].update(uid="other-job")),
        ("pod", lambda v: v["metadata"]["ownerReferences"][0].update(controller=1)),
        (
            "pod",
            lambda v: v["metadata"]["annotations"].update(
                {"aep.nebius.com/release-manifest-digest": "other"}
            ),
        ),
        ("pod", lambda v: v["spec"].update(serviceAccountName="default")),
        ("pod", lambda v: v["status"].update(phase="Succeeded")),
        (
            "pod",
            lambda v: v["status"]["containerStatuses"][0].update(
                state={"terminated": {"exitCode": 0}}
            ),
        ),
        ("pod", lambda v: v["status"]["containerStatuses"][0].update(imageID="x" * 1025)),
        (
            "pod",
            lambda v: v["spec"]["containers"].append(copy.deepcopy(v["spec"]["containers"][0])),
        ),
    ],
)
def test_object_binding_and_running_state_refusals(harness, object_name, edit):
    edit(harness.data[object_name])
    with pytest.raises(OwnershipObservationError):
        harness.run()


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v["metadata"].update(uid="recreated"),
        lambda v: v["metadata"].update(resourceVersion="opaque-rv-1"),
        lambda v: v["spec"].update(holderIdentity="new-holder"),
        lambda v: v["spec"].update(leaseTransitions=2),
        lambda v: v["spec"].update(leaseDurationSeconds=11),
        lambda v: v["spec"].update(acquireTime="2026-12-03T00:00:01Z"),
        lambda v: v["spec"].update(renewTime="2026-12-03T23:59:59Z"),
    ],
)
def test_any_lease_change_aborts_without_restarting(harness, edit):
    def mutate(request, value):
        if "/leases/" in request.url.path and harness.lease_reads == 2:
            edit(value)
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^binding_changed$"):
        harness.run()
    assert harness.lease_reads == 2


def test_stale_renewal_expires_monotonically(harness):
    harness.data["lease"]["spec"]["leaseDurationSeconds"] = 1
    harness.mutate = lambda request, value: (
        harness.data["lease"] if "/leases/" in request.url.path else value
    )
    with pytest.raises(OwnershipObservationError, match="^lease_expired$"):
        harness.run()
    assert harness.elapsed == 1 and harness.lease_reads == 2


def test_waiting_http_cannot_revive_expired_lease(harness):
    def mutate(request, value):
        if "/leases/" in request.url.path and harness.lease_reads == 2:
            harness.elapsed += 10
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^lease_expired$"):
        harness.run()


def test_final_identity_sweep_detects_pod_replacement(harness):
    def mutate(request, value):
        if "/pods/" in request.url.path and harness.lease_reads >= 2:
            value["metadata"]["uid"] = "replacement"
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^binding_changed$"):
        harness.run()


@pytest.mark.parametrize("status", [301, 302, 401, 403, 404, 429, 500])
def test_http_failure_does_not_follow_or_retry(harness, status):
    harness.reply = lambda request, value: httpx.Response(
        status, headers={"Location": "https://other.invalid/leak"}
    )
    with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
        harness.run()
    assert len(harness.calls) == 1


@pytest.mark.parametrize("kind", ["duplicate", "content_type", "encoding", "size", "length"])
def test_bounded_unambiguous_body(harness, kind):
    def reply(request, value):
        raw, headers = canonical_json(value), {"Content-Type": "application/json"}
        if kind == "duplicate":
            raw = b'{"kind":"Namespace","kind":"Pod"}'
        elif kind == "content_type":
            headers["Content-Type"] = "text/html"
        elif kind == "encoding":
            headers["Content-Encoding"] = "identity, gzip"
        elif kind == "size":
            raw = b" " * (observer.RESPONSE_BYTES + 1)
        else:
            headers["Content-Length"] = str(len(raw) + 1)
        return httpx.Response(200, content=raw, headers=headers)

    harness.reply = reply
    with pytest.raises(OwnershipObservationError):
        harness.run()
    assert len(harness.calls) == 1


@pytest.mark.parametrize("limit", ["MAX_GETS", "AGGREGATE_BYTES"])
def test_aggregate_limits(harness, monkeypatch, limit):
    monkeypatch.setattr(observer, limit, 1)
    with pytest.raises(OwnershipObservationError, match="^observation_limit$"):
        harness.run()
    assert len(harness.calls) == 1


def test_original_expiry_before_and_after_wait(harness):
    harness.expected["expires_at"] = "2026-12-04T00:00:00Z"
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert not harness.calls
    harness.expected["expires_at"] = "2026-12-04T00:00:01Z"
    harness.sleep = lambda: setattr(harness, "elapsed", 1)
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert harness.lease_reads == 1


def test_total_bound_and_token_rotation(harness):
    harness.data["lease"]["spec"]["leaseDurationSeconds"] = 100
    harness.mutate = lambda request, value: (
        harness.data["lease"] if "/leases/" in request.url.path else value
    )
    harness.sleep = lambda: harness.runtime.token_file.write_bytes(b"rotated-unit-credential")
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert harness.elapsed == 60 and len(harness.calls) < 128


def test_unavailable_credential_and_cancellation_are_not_observations(harness):
    harness.runtime.token_file.chmod(0o644)
    with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
        harness.run()
    assert not harness.calls
    harness.runtime.token_file.chmod(0o600)
    harness.reply = lambda request, value: (_ for _ in ()).throw(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        harness.run()


def test_shared_namespace_does_not_require_deployment_annotations(harness):
    harness.expected["workload_namespace"] = copy.deepcopy(
        harness.expected["coordination_namespace"]
    )
    harness.data = api_objects(harness.expected)
    result = harness.run()
    assert result.coordination_namespace == result.workload_namespace
    assert len(harness.calls) == 9


def test_per_get_timeout_closes_transport_without_retries(harness, monkeypatch):
    closed = []

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(1)
            yield b"{}"

        async def aclose(self):
            closed.append(True)

    monkeypatch.setattr(observer, "GET_SECONDS", 0.01)
    harness.reply = lambda request, value: httpx.Response(
        200, stream=SlowStream(), headers={"Content-Type": "application/json"}
    )
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert closed == [True] and len(harness.calls) == 1


def test_expiry_during_final_binding_sweep_cannot_refresh_lease(harness):
    def mutate(request, value):
        if "/pods/" in request.url.path and harness.lease_reads >= 2:
            harness.elapsed += 10
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^lease_expired$"):
        harness.run()
    assert harness.lease_reads == 2
