"""CAS/uncertainty protocol controls; no target approval or cluster proof."""

import asyncio
import copy
import dataclasses
from datetime import timedelta

import httpx
import pytest
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_ownership import NOW, protected

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import coordination as component
from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.login_credentials import KubernetesRuntime


def intent(runtime, now=NOW):
    value = {name: name.replace("_", "-") for name in component._IDENTITIES}
    value.update({name: "1" * 64 for name in component._DIGESTS})
    value.update(
        schema_version=1,
        control_namespace=runtime.namespace,
        api_origin=runtime.api_origin,
        ca_sha256=component._digest(runtime.ca_file.read_bytes()),
        expires_at=(now + timedelta(seconds=55)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    return value


class Server:
    """Declared API model: versions/UIDs and conflict responses, no product outcome oracle."""

    def __init__(self):
        self.objects = {}
        self.requests = []
        self.version = 0
        self.before = lambda request: None
        self.after = lambda request, response: response

    def handle(self, request):
        self.requests.append((request.method, request.url.path, bytes(request.content)))
        override = self.before(request)
        if override is not None:
            return override
        path = request.url.path
        if request.method == "GET":
            response = (
                httpx.Response(200, json=copy.deepcopy(self.objects[path]))
                if path in self.objects
                else httpx.Response(404, json={"kind": "Status"})
            )
        else:
            value = strict_json(request.content)
            if request.method == "POST":
                path += "/" + value["metadata"]["name"]
                if path in self.objects:
                    return httpx.Response(409, json={"kind": "Status"})
                self.version += 1
                value["metadata"].update(
                    uid=f"uid-{self.version}", resourceVersion=str(self.version)
                )
                status = 201
            else:
                assert request.method == "PUT"
                old = self.objects[path]["metadata"]
                if any(value["metadata"][k] != old[k] for k in ("uid", "resourceVersion")):
                    return httpx.Response(409, json={"kind": "Status"})
                self.version += 1
                value["metadata"]["resourceVersion"] = str(self.version)
                status = 200
            self.objects[path] = value
            response = httpx.Response(status, json=copy.deepcopy(value))
        return self.after(request, response)


@pytest.fixture
def harness(tmp_path, monkeypatch):
    ca, _ = certificate_material()
    runtime = KubernetesRuntime(
        "https://kubernetes.invalid",
        "control",
        protected(tmp_path / "ca", ca),
        protected(tmp_path / "token", b"synthetic-token"),
    )
    path = protected(tmp_path / "intent.json", canonical_json(intent(runtime)))
    server = Server()
    real_client = httpx.AsyncClient
    options = []

    def client(**kwargs):
        options.append(kwargs)
        return real_client(**kwargs, transport=httpx.MockTransport(server.handle))

    monkeypatch.setattr(component.httpx, "AsyncClient", client)
    clock = {"elapsed": 0.0, "wall": 0.0}
    monkeypatch.setattr(kube, "monotonic", lambda: clock["elapsed"])
    monkeypatch.setattr(kube, "_now", lambda: NOW + timedelta(seconds=clock["wall"]))
    return runtime, path, server, clock, options


def test_fresh_prepare_pin_submit_and_unknown_cannot_release(harness):
    runtime, path, server, clock, options = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            prepared = await owner.acquire()
            assert prepared.state == "prepared" and prepared.qualified_for_runtime is False
            assert not hasattr(prepared, "authorized")
            with pytest.raises(dataclasses.FrozenInstanceError):
                prepared.state = "observed"
            clock.update(elapsed=1, wall=1)
            renewed = await owner.renew()
            assert renewed.lease.uid == prepared.lease.uid
            assert renewed.lease.resource_version != prepared.lease.resource_version
            submitted = await owner.submit()
            assert submitted.state == "submitted"
            unknown = await owner.mark_unknown()
            assert unknown.state == "unknown"
            count = len(server.requests)
            with pytest.raises(component.CoordinationError, match="reconciliation_required"):
                await owner.release()
            assert all(method == "GET" for method, _, _ in server.requests[count:])

    asyncio.run(run())
    lease = next(v for v in server.objects.values() if v["kind"] == "Lease")
    receipt = next(v for v in server.objects.values() if v["kind"] == "ConfigMap")
    ann = lease["metadata"]["annotations"]
    assert ann[component._PREFIX + "attempt-receipt-uid"] == receipt["metadata"]["uid"]
    assert ann[component._PREFIX + "attempt-intent-sha256"] == receipt["data"]["intent_sha256"]
    writes = [(method, strict_json(body)) for method, _, body in server.requests if method != "GET"]
    pinned = next(
        i
        for i, (_, v) in enumerate(writes)
        if v["kind"] == "Lease"
        and component._PREFIX + "attempt-receipt-uid" in v["metadata"]["annotations"]
    )
    submitted = next(
        i
        for i, (_, v) in enumerate(writes)
        if v["kind"] == "ConfigMap" and v["data"]["state"] == "submitted"
    )
    assert pinned < submitted and lease["spec"]["holderIdentity"]
    assert options[0]["follow_redirects"] is False and options[0]["trust_env"] is False
    assert options[0]["verify"].check_hostname and options[0]["verify"].keylog_filename is None


def test_orderly_prepared_release_and_new_attempt_keep_stable_lease(harness):
    runtime, path, server, _, _ = harness

    async def run():
        async with component.coordination(runtime, path) as first:
            old = await first.acquire()
            server.objects["/api/v1/namespaces/control"]["metadata"]["resourceVersion"] = "fresh-rv"
            released = await first.release()
            assert released.receipt.uid == old.receipt.uid
            assert released.holder_identity == ""
            assert released.namespace.resource_version == "fresh-rv"
        value = strict_json(path.read_bytes())
        value["attempt_id"] = "attempt-two"
        value["release_manifest_sha256"] = "2" * 64
        path.write_bytes(canonical_json(value))
        async with component.coordination(runtime, path) as second:
            new = await second.acquire()
            assert new.lease.name == old.lease.name and new.lease.uid == old.lease.uid
            assert new.receipt.name != old.receipt.name
            assert new.receipt.uid != old.receipt.uid
            await second.release()

    asyncio.run(run())
    assert len([v for v in server.objects.values() if v["kind"] == "Lease"]) == 1
    assert len([v for v in server.objects.values() if v["kind"] == "ConfigMap"]) == 2


@pytest.mark.parametrize(
    "mode", ["held", "expired", "submitted-cleared-holder", "unknown-cleared-holder"]
)
def test_no_takeover_or_bypass_of_pinned_attempt(harness, mode):
    runtime, path, server, clock, _ = harness

    async def run():
        async with component.coordination(runtime, path) as first:
            await first.acquire()
            if mode.startswith(("submitted", "unknown")):
                await first.submit()
                if mode.startswith("unknown"):
                    await first.mark_unknown()
        lease = next(v for v in server.objects.values() if v["kind"] == "Lease")
        if mode == "expired":
            lease["spec"]["acquireTime"] = lease["spec"]["renewTime"] = "2000-01-01T00:00:00Z"
        if mode.endswith("cleared-holder"):
            lease["spec"]["holderIdentity"] = ""
        count = len(server.requests)
        async with component.coordination(runtime, path) as second:
            with pytest.raises(
                component.CoordinationError, match="holder_unresolved|reconciliation_required"
            ):
                await second.acquire()
        assert all(m == "GET" for m, _, _ in server.requests[count:])

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["Namespace", "Lease", "ConfigMap"])
def test_replaced_uid_stops_before_mutation(harness, kind):
    runtime, path, server, _, _ = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            await owner.acquire()
            next(v for v in server.objects.values() if v["kind"] == kind)["metadata"]["uid"] = (
                "replaced-uid"
            )
            count = len(server.requests)
            with pytest.raises(component.CoordinationError):
                await owner.submit()
            assert all(m == "GET" for m, _, _ in server.requests[count:])
            with pytest.raises(component.CoordinationError):
                await owner.renew()
            assert all(m == "GET" for m, _, _ in server.requests[count:])

    asyncio.run(run())


@pytest.mark.parametrize(
    "mode", ["conflict", "lost-ack", "bad-uid", "bad-rv", "bad-body", "expired-wait", "cancel"]
)
def test_uncertain_or_conflicting_write_stops_all_later_mutations(harness, mode):
    runtime, path, server, clock, _ = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            await owner.acquire()

            def before(request):
                if (
                    request.method == "PUT"
                    and "/configmaps/" in request.url.path
                    and mode == "conflict"
                ):
                    return httpx.Response(409, json={"kind": "Status"})

            def after(request, response):
                if request.method == "PUT" and "/configmaps/" in request.url.path:
                    if mode == "lost-ack":
                        raise httpx.ReadError("must not escape")
                    if mode == "cancel":
                        raise asyncio.CancelledError
                    if mode == "expired-wait":
                        clock.update(elapsed=31, wall=31)
                    value = response.json()
                    if mode == "bad-uid":
                        value["metadata"]["uid"] = "replacement"
                    if mode == "bad-rv":
                        value["metadata"]["resourceVersion"] = strict_json(request.content)[
                            "metadata"
                        ]["resourceVersion"]
                    if mode == "bad-body":
                        value["data"]["state"] = "observed"
                    return httpx.Response(response.status_code, json=value)
                return response

            server.before, server.after = before, after
            with pytest.raises(
                (component.CoordinationError, component.CoordinationCancelled)
            ) as caught:
                await owner.submit()
            assert caught.value.outcome_unknown is True
            count = len(server.requests)
            with pytest.raises(component.CoordinationError):
                await owner.release()
            assert len(server.requests) == count

    asyncio.run(run())


@pytest.mark.parametrize(
    "mode", ["namespace-conflict", "lease-conflict", "foreign", "target-ca", "deadline"]
)
def test_competing_creation_and_target_bounds(harness, mode):
    runtime, path, server, clock, _ = harness
    first = [True]

    def before(request):
        if (
            request.method == "POST"
            and first[0]
            and (
                (mode == "namespace-conflict" and request.url.path == "/api/v1/namespaces")
                or (mode == "lease-conflict" and request.url.path.endswith("/leases"))
            )
        ):
            first[0] = False
            value = strict_json(request.content)
            value["metadata"].update(uid="competing-uid", resourceVersion="99")
            if value["kind"] == "Lease":
                value["spec"]["holderIdentity"] = "competitor"
            server.objects[request.url.path + "/" + value["metadata"]["name"]] = value
            return httpx.Response(409, json={"kind": "Status"})
        if (
            mode == "foreign"
            and request.method == "GET"
            and request.url.path == "/api/v1/namespaces/control"
        ):
            return httpx.Response(
                200,
                json={
                    "kind": "Namespace",
                    "apiVersion": "v1",
                    "metadata": {
                        "name": "control",
                        "uid": "foreign",
                        "resourceVersion": "1",
                        "annotations": {},
                    },
                },
            )

    server.before = before

    async def run():
        async with component.coordination(runtime, path) as owner:
            if mode == "target-ca":
                runtime.ca_file.write_bytes(b"changed")
            if mode == "deadline":
                clock.update(elapsed=61, wall=-60)
            if mode == "namespace-conflict":
                result = await owner.acquire()
                assert result.namespace.uid == "competing-uid"
            else:
                with pytest.raises(component.CoordinationError):
                    await owner.acquire()

    asyncio.run(run())
    if mode in {"foreign", "target-ca", "deadline"}:
        assert all(m == "GET" for m, _, _ in server.requests)


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(extra=True),
        lambda v: v.update(schema_version=True),
        lambda v: v.update(control_namespace="../wrong"),
        lambda v: v.update(ca_sha256="bad"),
        lambda v: v.update(api_origin="https://x.invalid/path"),
        lambda v: v.update(attempt_id="bad space"),
        lambda v: v.update(expires_at="bad"),
    ],
)
def test_closed_intent_rejects_before_http(harness, change):
    runtime, path, server, _, _ = harness
    value = strict_json(path.read_bytes())
    change(value)
    path.write_bytes(canonical_json(value))

    async def run():
        with pytest.raises(component.CoordinationError):
            async with component.coordination(runtime, path):
                pass

    asyncio.run(run())
    assert not server.requests


@pytest.mark.parametrize("mode", ["conflict", "lost-ack"])
def test_failed_lease_receipt_pin_never_allows_submission(harness, mode):
    runtime, path, server, _, _ = harness

    def before(request):
        if mode == "conflict" and request.method == "PUT" and "/leases/" in request.url.path:
            return httpx.Response(409, json={"kind": "Status"})

    def after(request, response):
        if mode == "lost-ack" and request.method == "PUT" and "/leases/" in request.url.path:
            raise httpx.ReadError("private diagnostic must not escape")
        return response

    server.before, server.after = before, after

    async def run():
        async with component.coordination(runtime, path) as owner:
            with pytest.raises(component.CoordinationError, match="write_unconfirmed") as error:
                await owner.acquire()
            assert error.value.outcome_unknown
            count = len(server.requests)
            with pytest.raises(component.CoordinationError):
                await owner.submit()
            assert len(server.requests) == count

    asyncio.run(run())
    assert (
        next(v for v in server.objects.values() if v["kind"] == "ConfigMap")["data"]["state"]
        == "prepared"
    )


def test_wall_clock_rollback_does_not_renew_or_mutate(harness):
    runtime, path, server, clock, _ = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            await owner.acquire()
            clock.update(wall=-1, elapsed=2)
            count = len(server.requests)
            with pytest.raises(component.CoordinationError, match="lease_lost"):
                await owner.renew()
            assert all(method == "GET" for method, _, _ in server.requests[count:])

    asyncio.run(run())


@pytest.mark.parametrize("change", ["name", "missing-uid", "digest"])
def test_invalid_attempt_pointer_cannot_select_an_arbitrary_configmap(harness, change):
    runtime, path, server, _, _ = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            await owner.acquire()
        lease = next(v for v in server.objects.values() if v["kind"] == "Lease")
        annotations = lease["metadata"]["annotations"]
        if change == "name":
            annotations[component._PREFIX + "attempt-receipt-name"] = "unrelated-configmap"
        elif change == "missing-uid":
            del annotations[component._PREFIX + "attempt-receipt-uid"]
        else:
            annotations[component._PREFIX + "attempt-intent-sha256"] = "bad"
        count = len(server.requests)
        async with component.coordination(runtime, path) as other:
            with pytest.raises(component.CoordinationError):
                await other.acquire()
        assert all(
            method == "GET" and "/configmaps/" not in url
            for method, url, _ in server.requests[count:]
        )

    asyncio.run(run())


@pytest.mark.parametrize(
    "prior,regressed",
    [("submitted", "prepared"), ("unknown", "prepared"), ("unknown", "submitted")],
)
def test_observed_receipt_state_cannot_regress_to_release(harness, prior, regressed):
    runtime, path, server, _, _ = harness

    async def run():
        async with component.coordination(runtime, path) as owner:
            await owner.acquire()
            await owner.submit()
            if prior == "unknown":
                await owner.mark_unknown()
            receipt = next(v for v in server.objects.values() if v["kind"] == "ConfigMap")
            receipt["data"]["state"] = regressed
            count = len(server.requests)
            with pytest.raises(component.CoordinationError, match="binding_changed"):
                await owner.release()
            assert all(method == "GET" for method, _, _ in server.requests[count:])
            count = len(server.requests)
            with pytest.raises(component.CoordinationError):
                await owner.renew()
            assert len(server.requests) == count

    asyncio.run(run())
