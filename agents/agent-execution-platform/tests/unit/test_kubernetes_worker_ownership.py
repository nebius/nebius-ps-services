"""Continuing-worker observations with mock HTTP; no TLS or worker authority proof."""

import asyncio
import copy
import dataclasses
import hmac
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_ownership import protected

from ai_support.contracts import canonical_json
from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.deployment_control import kubernetes_worker_ownership as observer
from ai_support.deployment_control.ownership_inputs import OwnershipObservationError
from ai_support.deployment_control.worker_inputs import parse_worker_inputs, read_worker_inputs
from ai_support.login_credentials import KubernetesRuntime

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def expectations(now=NOW):
    return {
        "schema_version": 1,
        "command_id": "enrollment-one",
        "registration_id": "worker-one",
        "expected_revision": 0,
        "deployment_id": "installation-one",
        "environment_id": "test",
        "tenant_id": "tenant-one",
        "application_project_id": "project-one",
        "service_role": "asa-case-worker",
        "audience": "asa-case-application",
        "operation": "commit_initial_create",
        "cluster_binding": "cluster-one",
        "temporal_namespace": "support-test",
        "worker_deployment_name": "support-workers",
        "worker_build_id": "build-one",
        "release_manifest_digest": "1" * 64,
        "configuration_digest": "2" * 64,
        "recovery_generation": "recovery-one",
        "expires_at": (now + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "namespace": {"name": "control", "uid": "namespace-uid"},
        "deployment": {"name": "workers-build-one", "uid": "deployment-uid"},
        "replica_set": {"name": "workers-build-one-abcd", "uid": "replica-set-uid"},
        "pod": {
            "name": "workers-build-one-abcd-1234",
            "uid": "pod-uid",
            "container_name": "worker",
            "service_account_name": "case-worker",
            "image": "registry.example/aep/backend@sha256:" + "3" * 64,
        },
    }


def api_objects(expected):
    annotations = {
        "aep.nebius.com/" + name.replace("_", "-"): expected[name]
        for name in ("deployment_id", "environment_id", "cluster_binding")
    }
    annotations["aep.nebius.com/release-manifest-digest"] = (
        "sha256:" + expected["release_manifest_digest"]
    )
    annotations["aep.nebius.com/instance-id"] = "worker-component-not-pod-uid"
    spec = {
        "serviceAccountName": expected["pod"]["service_account_name"],
        "containers": [{"name": "worker", "image": expected["pod"]["image"]}],
    }

    def obj(name, kind, api):
        return {
            "kind": kind,
            "apiVersion": api,
            "metadata": {
                "name": expected[name]["name"],
                "uid": expected[name]["uid"],
                "resourceVersion": "opaque-first",
                **(
                    {
                        "namespace": expected["namespace"]["name"],
                        "annotations": copy.deepcopy(annotations),
                    }
                    if name != "namespace"
                    else {}
                ),
            },
        }

    namespace = obj("namespace", "Namespace", "v1")
    deployment = obj("deployment", "Deployment", "apps/v1")
    replica_set = obj("replica_set", "ReplicaSet", "apps/v1")
    for item in (deployment, replica_set):
        item["metadata"]["generation"] = 3
        item["spec"] = {
            "template": {
                "metadata": {"annotations": copy.deepcopy(annotations)},
                "spec": copy.deepcopy(spec),
            }
        }
        item["status"] = {"observedGeneration": 3}
    pod = obj("pod", "Pod", "v1")
    for child, parent, kind in (
        (replica_set, "deployment", "Deployment"),
        (pod, "replica_set", "ReplicaSet"),
    ):
        child["metadata"]["ownerReferences"] = [
            {
                "apiVersion": "apps/v1",
                "kind": kind,
                "name": expected[parent]["name"],
                "uid": expected[parent]["uid"],
                "controller": True,
            }
        ]
    pod["spec"] = spec
    pod["status"] = {
        "phase": "Running",
        "containerStatuses": [
            {
                "name": "worker",
                "imageID": "containerd://sha256:" + "4" * 64,
                "state": {"running": {"startedAt": "2026-12-04T00:00:00Z"}},
            }
        ],
    }
    return {
        "namespace": namespace,
        "deployment": deployment,
        "replica_set": replica_set,
        "pod": pod,
    }


def response_object(path, data):
    key = (
        "deployment"
        if "/deployments/" in path
        else "replica_set"
        if "/replicasets/" in path
        else "pod"
        if "/pods/" in path
        else "namespace"
    )
    return copy.deepcopy(data[key])


@pytest.fixture(scope="module")
def ca():
    return certificate_material()[0]


class Harness:
    def __init__(self, tmp_path, monkeypatch, ca):
        self.expected = expectations()
        self.data = api_objects(self.expected)
        self.path = protected(tmp_path / "expected.json", canonical_json(self.expected))
        self.runtime = KubernetesRuntime(
            "https://kubernetes.invalid",
            "control",
            protected(tmp_path / "ca.pem", ca),
            protected(tmp_path / "token", b"unit-credential"),
        )
        self.elapsed = 0.0
        self.calls, self.options = [], []
        self.mutate = lambda request, value: value
        self.reply = lambda request, value: httpx.Response(200, json=value)
        monkeypatch.setattr(kube, "monotonic", lambda: self.elapsed)
        monkeypatch.setattr(kube, "_now", lambda: NOW + timedelta(seconds=self.elapsed))

        def client(**kwargs):
            self.options.append(kwargs)
            return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(self.handle))

        monkeypatch.setattr(kube, "AsyncClient", client)

    def handle(self, request):
        assert not request.url.query
        assert request.method == "GET"
        assert hmac.compare_digest(
            request.headers["Authorization"], "Bearer " + self.runtime.token_file.read_text()
        )
        assert request.headers["Accept-Encoding"] == "identity"
        self.calls.append(request.url.path)
        return self.reply(
            request, self.mutate(request, response_object(request.url.path, self.data))
        )

    def run(self):
        self.path.write_bytes(canonical_json(self.expected))
        return asyncio.run(observer.observe_kubernetes_worker_ownership(self.runtime, self.path))


@pytest.fixture
def harness(tmp_path, monkeypatch, ca):
    return Harness(tmp_path, monkeypatch, ca)


def test_exact_continuing_chain_returns_facts_without_registration_or_grant(harness):
    result = harness.run()
    assert result.namespace.uid == "namespace-uid"
    assert result.deployment.uid == "deployment-uid"
    assert result.replica_set.uid == "replica-set-uid"
    assert result.registration_instance_id == result.pod.uid == "pod-uid"
    assert result.worker_build_id == "build-one"
    assert result.deployment_generation == result.replica_set_generation == 3
    assert result.service_account_name == "case-worker"
    assert result.declared_image != result.observed_image_id
    assert len(harness.calls) == 8 and harness.calls[:4] == harness.calls[4:]
    assert not any("jobs/" in path or "leases/" in path for path in harness.calls)
    assert not hasattr(result, "verified") and not hasattr(result, "authorized")
    assert not any(
        "token" in field.name or "certificate" in field.name for field in dataclasses.fields(result)
    )
    assert "unit-credential" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.pod = None
    assert harness.options[0]["trust_env"] is False
    assert harness.options[0]["follow_redirects"] is False
    assert harness.options[0]["verify"].check_hostname
    assert harness.options[0]["verify"].keylog_filename is None


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v.update(extra=True),
        lambda v: v.update(schema_version=True),
        lambda v: v.update(expected_revision=False),
        lambda v: v.update(expected_revision=1),
        lambda v: v.update(service_role="lifecycle-jobs"),
        lambda v: v.update(service_role="asa-service"),
        lambda v: v.update(audience="other"),
        lambda v: v.update(operation="publish"),
        lambda v: v.update(release_manifest_digest="sha256:" + "1" * 64),
        lambda v: v.update(configuration_digest="G" * 64),
        lambda v: v.update(expires_at="2026-12-04T00:02:00+00:00"),
        lambda v: v.update(tenant_id=""),
        lambda v: v["pod"].update(image="registry.example/aep/backend:latest"),
        lambda v: v["pod"].update(service_account_name="../default"),
        lambda v: v["pod"].update(instance_id="asserted"),
        lambda v: v["namespace"].update(name="control.example"),
        lambda v: v["replica_set"].update(name="../jobs"),
    ],
)
def test_closed_worker_expectations_refuse_before_http(harness, edit):
    edit(harness.expected)
    with pytest.raises(OwnershipObservationError, match="^invalid_worker_expectations$"):
        harness.run()
    assert not harness.calls


@pytest.mark.parametrize(
    "raw",
    [b'{"schema_version":1,"schema_version":1}', b'{"x":NaN}', b"[" * 40 + b"]" * 40, b" " * 8193],
)
def test_strict_input_bounds(raw):
    with pytest.raises(OwnershipObservationError, match="^invalid_worker_expectations$"):
        parse_worker_inputs(raw)


@pytest.mark.parametrize("kind", ["mode", "symlink", "directory"])
def test_protected_input_boundary(tmp_path, kind):
    source = protected(tmp_path / "source", canonical_json(expectations()))
    path = source
    if kind == "mode":
        source.chmod(0o644)
    elif kind == "symlink":
        path = tmp_path / "link"
        path.symlink_to(source)
    else:
        path = tmp_path
    with pytest.raises(OwnershipObservationError, match="^invalid_worker_expectations$"):
        read_worker_inputs(path)


@pytest.mark.parametrize("object_name", ["namespace", "deployment", "replica_set", "pod"])
@pytest.mark.parametrize(
    "field,value",
    [("uid", "replacement"), ("name", "wrong"), ("deletionTimestamp", "2026-12-04T00:00:00Z")],
)
def test_actual_object_identity_and_deletion(harness, object_name, field, value):
    harness.data[object_name]["metadata"][field] = value
    with pytest.raises(OwnershipObservationError, match="^binding_changed$"):
        harness.run()


@pytest.mark.parametrize("object_name", ["deployment", "replica_set", "pod"])
@pytest.mark.parametrize("field,value", [("image", "other"), ("serviceAccountName", "other")])
def test_selected_template_and_pod_fields(harness, object_name, field, value):
    row = harness.data[object_name]["spec"]
    row = row if object_name == "pod" else row["template"]["spec"]
    if field == "image":
        row["containers"][0][field] = value
    else:
        row[field] = value
    with pytest.raises(OwnershipObservationError, match="^binding_changed$"):
        harness.run()


@pytest.mark.parametrize("object_name", ["deployment", "replica_set"])
@pytest.mark.parametrize("value", [None, True, 0, 2, 4, 3.0])
def test_controller_must_observe_exact_generation(harness, object_name, value):
    harness.data[object_name]["status"]["observedGeneration"] = value
    with pytest.raises(OwnershipObservationError, match="^generation_unobserved$"):
        harness.run()


@pytest.mark.parametrize(
    "object_name,edit",
    [
        ("deployment", lambda v: v.update(apiVersion="extensions/v1beta1")),
        ("replica_set", lambda v: v["metadata"]["ownerReferences"][0].update(uid="other")),
        ("replica_set", lambda v: v["metadata"]["ownerReferences"][0].update(name="other")),
        ("replica_set", lambda v: v["metadata"]["ownerReferences"][0].update(controller=1)),
        (
            "pod",
            lambda v: v["metadata"]["ownerReferences"][0].update(kind="Job", apiVersion="batch/v1"),
        ),
        (
            "pod",
            lambda v: v["metadata"]["ownerReferences"].append(
                copy.deepcopy(v["metadata"]["ownerReferences"][0])
            ),
        ),
        ("pod", lambda v: v["metadata"].update(namespace="other")),
        (
            "pod",
            lambda v: v["metadata"]["annotations"].update(
                {"aep.nebius.com/cluster-binding": "other"}
            ),
        ),
        (
            "deployment",
            lambda v: v["spec"]["template"]["metadata"]["annotations"].pop(
                "aep.nebius.com/release-manifest-digest"
            ),
        ),
        (
            "replica_set",
            lambda v: v["spec"]["template"]["metadata"]["annotations"].update(
                {"aep.nebius.com/environment-id": "other"}
            ),
        ),
        ("pod", lambda v: v["status"].update(phase="Succeeded")),
        (
            "pod",
            lambda v: v["status"]["containerStatuses"][0].update(
                state={"terminated": {"exitCode": 0}}
            ),
        ),
        (
            "pod",
            lambda v: v["status"]["containerStatuses"][0].update(
                state={"running": {"startedAt": "invalid"}}
            ),
        ),
        ("pod", lambda v: v["status"]["containerStatuses"][0].update(imageID="x" * 1025)),
        (
            "pod",
            lambda v: v["spec"]["containers"].append(copy.deepcopy(v["spec"]["containers"][0])),
        ),
    ],
)
def test_malformed_or_foreign_controller_and_running_observations(harness, object_name, edit):
    edit(harness.data[object_name])
    with pytest.raises(OwnershipObservationError):
        harness.run()


@pytest.mark.parametrize("kind", ["uid", "generation", "image_id"])
def test_final_sweep_cannot_hide_replacement_or_changed_execution(harness, kind):
    def mutate(request, value):
        if len(harness.calls) > 4:
            if kind == "uid" and "/pods/" in request.url.path:
                value["metadata"]["uid"] = "replaced"
            if kind == "generation" and "/deployments/" in request.url.path:
                value["metadata"]["generation"] = value["status"]["observedGeneration"] = 4
            if kind == "image_id" and "/pods/" in request.url.path:
                value["status"]["containerStatuses"][0]["imageID"] = (
                    "containerd://sha256:" + "5" * 64
                )
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^binding_changed$"):
        harness.run()


def test_opaque_resource_versions_and_shared_namespace_are_not_authority(harness):
    def mutate(request, value):
        if len(harness.calls) > 4:
            value["metadata"]["resourceVersion"] = "opaque-latest"
        return value

    harness.mutate = mutate
    result = harness.run()
    assert result.namespace.resource_version == result.pod.resource_version == "opaque-latest"
    assert "annotations" not in harness.data["namespace"]["metadata"]


@pytest.mark.parametrize("status", [301, 302, 401, 403, 404, 429, 500])
def test_http_failure_never_retries_or_follows(harness, status):
    harness.reply = lambda request, value: httpx.Response(
        status, headers={"Location": "https://other.invalid/"}
    )
    with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
        harness.run()
    assert len(harness.calls) == 1


@pytest.mark.parametrize("kind", ["duplicate", "content_type", "encoding", "size", "length"])
def test_bounded_response_body(harness, kind):
    def reply(request, value):
        raw, headers = canonical_json(value), {"Content-Type": "application/json"}
        if kind == "duplicate":
            raw = b'{"kind":"Namespace","kind":"Pod"}'
        elif kind == "content_type":
            headers["Content-Type"] = "text/html"
        elif kind == "encoding":
            headers["Content-Encoding"] = "gzip"
        elif kind == "size":
            headers["Content-Length"] = str(kube.RESPONSE_BYTES + 1)
        else:
            headers["Content-Length"] = str(len(raw) + 1)
        return httpx.Response(200, content=raw, headers=headers)

    harness.reply = reply
    with pytest.raises(OwnershipObservationError):
        harness.run()
    assert len(harness.calls) == 1


@pytest.mark.parametrize("name", ["MAX_GETS", "AGGREGATE_BYTES"])
def test_shared_reader_preserves_aggregate_bounds(harness, monkeypatch, name):
    monkeypatch.setattr(kube, name, 1)
    with pytest.raises(OwnershipObservationError, match="^observation_limit$"):
        harness.run()
    assert len(harness.calls) == 1


@pytest.mark.parametrize("when", [0, 1, 8])
def test_expiry_is_not_reset_by_http_waits(harness, when):
    if when == 0:
        harness.expected["expires_at"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")

    def mutate(request, value):
        if len(harness.calls) == when:
            harness.elapsed = 60
        return value

    harness.mutate = mutate
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert len(harness.calls) == when


def test_private_credential_rotation_and_cancellation(harness):
    def mutate(request, value):
        harness.runtime.token_file.write_bytes(b"rotated-unit-credential")
        return value

    harness.mutate = mutate
    assert harness.run().pod.uid == "pod-uid"
    harness.calls.clear()
    harness.runtime.token_file.chmod(0o644)
    with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
        harness.run()
    assert not harness.calls
    harness.runtime.token_file.chmod(0o600)
    harness.reply = lambda request, value: (_ for _ in ()).throw(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        harness.run()


def test_slow_response_is_closed_at_per_get_deadline(harness, monkeypatch):
    closed = []

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(1)
            yield b"{}"

        async def aclose(self):
            closed.append(True)

    monkeypatch.setattr(kube, "GET_SECONDS", 0.01)
    harness.reply = lambda request, value: httpx.Response(
        200, stream=SlowStream(), headers={"Content-Type": "application/json"}
    )
    with pytest.raises(OwnershipObservationError, match="^observation_expired$"):
        harness.run()
    assert closed == [True] and len(harness.calls) == 1
