"""Opt-in real Kubernetes protocol trial; synthetic intents grant no installation authority."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import ssl
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx
import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import coordination as component
from ai_support.deployment_control.inputs import protected_read
from ai_support.login_credentials import KubernetesRuntime

pytestmark = pytest.mark.external
_PREFIX = "aep.nebius.com/"


def require(condition: bool, code: str) -> None:
    # Never include API responses, credential objects or local paths in assertions.
    if not condition:
        raise AssertionError(code)


def target() -> dict:
    path = os.environ.get("AEP_TEST_COORDINATION_TARGET")
    require(bool(path), "explicit_protected_target_required")
    value = strict_json(protected_read(path, 8192))
    require(
        type(value) is dict
        and set(value)
        == {
            "schema_version",
            "environment",
            "test_id",
            "api_origin",
            "ca_file",
            "token_file",
            "cluster_uid",
        },
        "invalid_target_shape",
    )
    require(value["schema_version"] == 1 and value["environment"] == "development", "not_dev")
    require(str(UUID(value["test_id"])) == value["test_id"], "invalid_test_identity")
    require(str(UUID(value["cluster_uid"])) == value["cluster_uid"], "invalid_cluster_identity")
    runtime = KubernetesRuntime(
        value["api_origin"], "unused", value["ca_file"], value["token_file"]
    )
    protected_read(runtime.ca_file, 65536)
    protected_read(runtime.token_file, 16384)
    return value


@pytest.fixture
def external_target() -> str:
    """Side-effect-free explicit-target preflight, before network enablement."""
    value = target()
    return hashlib.sha256(canonical_json(value)).hexdigest()


class Observer:
    """Independent HTTP reads and exact fixture cleanup; never product writes."""

    def __init__(self, runtime: KubernetesRuntime):
        self.runtime = runtime
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=protected_read(runtime.ca_file, 65536).decode())
        self.client = httpx.AsyncClient(
            verify=context,
            trust_env=False,
            follow_redirects=False,
            timeout=5,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
        )

    async def request(self, method: str, path: str, body: dict | None = None):
        token = protected_read(self.runtime.token_file, 16384).decode().strip()
        require(bool(token) and not any(c.isspace() for c in token), "invalid_bearer_material")
        try:
            async with (
                asyncio.timeout(6),
                self.client.stream(
                    method,
                    self.runtime.api_origin + path,
                    headers={
                        "Authorization": "Bearer " + token,
                        "Content-Type": "application/json",
                    },
                    content=None if body is None else canonical_json(body),
                ) as response,
            ):
                del token
                raw = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    raw.extend(chunk)
                    require(len(raw) <= 1024 * 1024, "response_limit")
                require(response.status_code in (200, 202, 404), "unexpected_api_status")
                return response.status_code, strict_json(bytes(raw), max_bytes=1024 * 1024)
        except (httpx.HTTPError, TimeoutError):
            raise AssertionError("independent_request_unavailable") from None

    async def get(self, path: str) -> dict:
        status, value = await self.request("GET", path)
        require(status == 200 and type(value) is dict, "expected_object_missing")
        return value

    async def objects(self, observation):
        namespace = await self.get("/api/v1/namespaces/" + self.runtime.namespace)
        lease = await self.get(
            f"/apis/coordination.k8s.io/v1/namespaces/{self.runtime.namespace}"
            f"/leases/{observation.lease.name}"
        )
        receipt = await self.get(
            f"/api/v1/namespaces/{self.runtime.namespace}/configmaps/{observation.receipt.name}"
        )
        for actual, pin in zip(
            (namespace, lease, receipt),
            (observation.namespace, observation.lease, observation.receipt),
            strict=True,
        ):
            require(actual["metadata"]["uid"] == pin.uid, "uid_mismatch")
        for actual, pin in ((lease, observation.lease), (receipt, observation.receipt)):
            require(
                actual["metadata"]["resourceVersion"] == pin.resource_version, "version_mismatch"
            )
        require(lease["spec"]["holderIdentity"] == observation.holder_identity, "holder_mismatch")
        require(receipt["data"]["state"] == observation.state, "state_mismatch")
        require(receipt["data"]["namespace_uid"] == namespace["metadata"]["uid"], "namespace_pin")
        require(receipt["data"]["lease_uid"] == lease["metadata"]["uid"], "lease_pin")
        require(
            lease["metadata"]["annotations"][_PREFIX + "attempt-receipt-uid"]
            == receipt["metadata"]["uid"],
            "receipt_pin",
        )
        require(not observation.qualified_for_runtime, "unexpected_runtime_qualification")
        return lease, receipt

    async def cleanup(self, annotations: dict, known_uid: str | None):
        path = "/api/v1/namespaces/" + self.runtime.namespace
        status, value = await self.request("GET", path)
        if status == 404:
            return
        meta = value["metadata"]
        require(
            all(meta.get("annotations", {}).get(k) == v for k, v in annotations.items())
            and (known_uid is None or meta["uid"] == known_uid),
            "cleanup_identity_changed",
        )
        # No delete until the product context has exited. A failed acquire can have
        # created the namespace; exact unique annotations bind that recovery case.
        await self.request(
            "DELETE",
            path,
            {
                "apiVersion": "v1",
                "kind": "DeleteOptions",
                "preconditions": {"uid": meta["uid"]},
                "propagationPolicy": "Foreground",
            },
        )
        deadline = monotonic() + 40
        while monotonic() < deadline:
            status, current = await self.request("GET", path)
            if status == 404:
                return
            require(current["metadata"]["uid"] == meta["uid"], "cleanup_replacement_seen")
            await asyncio.sleep(0.5)
        raise AssertionError("cleanup_not_complete")


def write_intent(path: Path, value: dict) -> None:
    with path.open("xb") as stream:
        os.chmod(path, 0o600)
        stream.write(canonical_json(value))


@asynccontextmanager
async def trial(tmp_path: Path, scenario: str, record_property):
    value = target()
    namespace = "aep-coord-test-" + value["test_id"].replace("-", "") + "-" + scenario
    require(
        re.fullmatch(r"aep-coord-test-[a-f0-9]{32}-(prepared|unknown)", namespace) is not None,
        "invalid_trial_namespace",
    )
    runtime = KubernetesRuntime(
        value["api_origin"], namespace, value["ca_file"], value["token_file"]
    )
    identity = "trial-" + value["test_id"]
    intent = {name: identity + "-" + name.replace("_", "-") for name in component._IDENTITIES}
    intent.update(
        {
            name: hashlib.sha256(("synthetic-" + name).encode()).hexdigest()
            for name in component._DIGESTS
        }
    )
    intent.update(
        schema_version=1,
        cluster_binding=value["cluster_uid"],
        control_namespace=namespace,
        api_origin=runtime.api_origin,
        ca_sha256=hashlib.sha256(runtime.ca_file.read_bytes()).hexdigest(),
        expires_at=(datetime.now(UTC) + timedelta(seconds=55)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_intent(first, intent)
    write_intent(second, intent | {"attempt_id": intent["attempt_id"] + "-next"})
    component._parse(first.read_bytes())
    component._parse(second.read_bytes())
    observer = Observer(runtime)
    owned = False
    pins = {"namespace_uid": None}
    annotations = {_PREFIX + key.replace("_", "-"): intent[key] for key in component._STABLE}
    try:
        cluster = await observer.get("/api/v1/namespaces/kube-system")
        require(cluster["metadata"]["uid"] == value["cluster_uid"], "cluster_changed")
        status, _ = await observer.request("GET", "/api/v1/namespaces/" + namespace)
        require(status == 404, "trial_namespace_already_exists")
        owned = True
        yield runtime, first, second, observer, pins
    finally:
        try:
            if owned:
                await observer.cleanup(annotations, pins["namespace_uid"])
                record_property("exact_namespace_cleanup", "verified_absent")
        finally:
            await observer.client.aclose()
            first.unlink(missing_ok=True)
            second.unlink(missing_ok=True)


def test_live_prepare_renew_contention_release_and_reacquire(
    external_network,
    tmp_path,
    record_property,
):
    async def run():
        async with trial(tmp_path, "prepared", record_property) as (
            runtime,
            first,
            second,
            api,
            pins,
        ):
            async with component.coordination(runtime, first) as owner:
                initial = await owner.acquire()
                pins["namespace_uid"] = initial.namespace.uid
                lease, receipt = await api.objects(initial)
                async with component.coordination(runtime, second) as contender:
                    with pytest.raises(component.CoordinationError, match="^holder_unresolved$"):
                        await contender.acquire()
                after_lease, after_receipt = await api.objects(initial)
                require(
                    after_lease == lease and after_receipt == receipt, "contender_changed_state"
                )
                pin = await owner.publication_lease()
                pin.check(datetime.now(UTC))
                renewed = await owner.renew()
                require(renewed.lease.uid == initial.lease.uid, "renewal_changed_uid")
                require(
                    renewed.lease.resource_version != initial.lease.resource_version,
                    "renewal_no_cas",
                )
                with pytest.raises(component.CoordinationError, match="^lease_lost$"):
                    pin.check(datetime.now(UTC))
                await api.objects(renewed)
                released = await owner.release()
                require(
                    released.holder_identity == "" and released.state == "prepared",
                    "release_failed",
                )
                await api.objects(released)
            async with component.coordination(runtime, second) as successor:
                acquired = await successor.acquire()
                require(acquired.lease.uid == initial.lease.uid, "reacquire_replaced_lock")
                require(acquired.receipt.uid != initial.receipt.uid, "reacquire_reused_attempt")
                lease, _ = await api.objects(acquired)
                require(lease["spec"]["leaseTransitions"] == 1, "transition_not_recorded")
                await api.objects(await successor.release())

    asyncio.run(run())


def test_live_unknown_attempt_cannot_release_or_be_replaced(
    external_network, tmp_path, record_property
):
    async def run():
        async with trial(tmp_path, "unknown", record_property) as (
            runtime,
            first,
            second,
            api,
            pins,
        ):
            async with component.coordination(runtime, first) as owner:
                initial = await owner.acquire()
                pins["namespace_uid"] = initial.namespace.uid
                await api.objects(await owner.submit())
                unknown = await owner.mark_unknown()
                lease, receipt = await api.objects(unknown)
                with pytest.raises(component.CoordinationError, match="^reconciliation_required$"):
                    await owner.release()
            async with component.coordination(runtime, second) as successor:
                with pytest.raises(component.CoordinationError, match="^reconciliation_required$"):
                    await successor.acquire()
            after_lease, after_receipt = await api.objects(unknown)
            require(after_lease == lease and after_receipt == receipt, "unresolved_attempt_changed")

    asyncio.run(run())
