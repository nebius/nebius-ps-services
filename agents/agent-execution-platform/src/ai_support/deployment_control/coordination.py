"""Private fixed coordination primitives; protocol facts are not deployment approval.

No Helm execution, expired-holder takeover, deletion, adoption or terminal
postcondition claim. Later composition must authenticate original inputs and own
writers/reconciliation before it can add submitted-attempt completion.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Any

import httpx

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.deployment_control.inputs import identity, protected_read, timestamp
from ai_support.deployment_control.ownership_inputs import _name
from ai_support.login_credentials import KubernetesRuntime

_INPUT_BYTES = 8192
_RECEIPT_BYTES = 16384
_LEASE_SECONDS = 30
_PREFIX = "aep.nebius.com/"
_IDENTITIES = (
    "deployment_id",
    "environment_id",
    "owner_id",
    "cluster_binding",
    "operation_id",
    "attempt_id",
    "instance_id",
    "chart_artifact_id",
)
_DIGESTS = (
    "ca_sha256",
    "release_manifest_sha256",
    "configuration_manifest_sha256",
    "configuration_sha256",
    "profile_sha256",
    "plan_sha256",
    "chart_sha256",
    "values_sha256",
    "tool_sha256",
)
_STABLE = (
    "deployment_id",
    "environment_id",
    "owner_id",
    "cluster_binding",
    "control_namespace",
    "api_origin",
    "ca_sha256",
)
_STATES = ("prepared", "submitted", "unknown", "observed", "failed")
_POINTER = ("attempt-receipt-name", "attempt-receipt-uid", "attempt-intent-sha256")


class CoordinationError(ValueError):
    """Content-free refusal; ambiguity never permits another mutation."""

    def __init__(self, code: str, *, outcome_unknown: bool = False):
        super().__init__(code)
        self.outcome_unknown = outcome_unknown


class CoordinationCancelled(asyncio.CancelledError):
    def __init__(self):
        super().__init__("coordination_cancelled")
        self.outcome_unknown = True


@dataclass(frozen=True, slots=True, repr=False)
class _Intent:
    raw: bytes
    sha256: str
    expires_at: datetime

    def value(self) -> dict[str, Any]:
        return strict_json(self.raw, max_bytes=_INPUT_BYTES)


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _parse(raw: bytes) -> _Intent:
    try:
        value = strict_json(raw, max_bytes=_INPUT_BYTES)
        if type(value) is not dict or set(value) != set(_IDENTITIES + _DIGESTS) | {
            "schema_version",
            "control_namespace",
            "api_origin",
            "expires_at",
        }:
            raise ValueError
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError
        for key in _IDENTITIES:
            identity(value[key])
        for key in _DIGESTS:
            if type(value[key]) is not str or re.fullmatch(r"[0-9a-f]{64}", value[key]) is None:
                raise ValueError
        _name(value["control_namespace"], namespace=True)
        origin = value["api_origin"]
        runtime = KubernetesRuntime(origin, value["control_namespace"], "/ca", "/token")
        if runtime.api_origin != origin or canonical_json(value) != raw:
            raise ValueError
        return _Intent(raw, _digest(raw), timestamp(value["expires_at"]))
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise CoordinationError("invalid_intent") from None


def _name_for(prefix: str, value: Any) -> str:
    digest = (
        base64.b32encode(hashlib.sha256(canonical_json(value)).digest())
        .decode()
        .lower()
        .rstrip("=")
    )
    return prefix + digest


def _time() -> str:
    return kube._now().isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True, repr=False)
class CoordinationObservation:
    namespace: kube.ObservedObject
    lease: kube.ObservedObject
    receipt: kube.ObservedObject
    holder_identity: str
    intent_sha256: str
    state: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class PublicationLease:
    """Pins from an actual current Lease read, never a SQL-created lock.

    SQL owners may check the original remaining lifetime after waits without
    doing external I/O under a transaction. This is not a claim that Kubernetes
    ownership and SQL commit are one atomic operation.
    """

    deployment_id: str
    environment_id: str
    namespace_uid: str
    lease_uid: str
    lease_name: str
    resource_version: str
    holder_identity: str
    intent_sha256: str
    expires_at: datetime
    monotonic_deadline: float
    _owner: object = field(repr=False, compare=False)

    def check(self, now: datetime) -> None:
        owner = self._owner
        if (
            type(owner) is not _Coordinator
            or owner._blocked
            or owner._released
            or owner._lease is None
            or owner._ns is None
            or (self.deployment_id, self.environment_id)
            != (owner._value["deployment_id"], owner._value["environment_id"])
            or self.namespace_uid != owner._ns["metadata"]["uid"]
            or self.lease_name != owner._lease["metadata"]["name"]
            or self.resource_version != owner._lease["metadata"]["resourceVersion"]
            or self.intent_sha256 != owner._intent.sha256
            or owner._lease["metadata"]["uid"] != self.lease_uid
            or owner._lease["spec"]["holderIdentity"] != self.holder_identity
            or self.monotonic_deadline != owner._lease_deadline
            or self.expires_at
            != min(
                owner._intent.expires_at,
                kube._kube_time(owner._lease["spec"]["renewTime"])
                + timedelta(seconds=_LEASE_SECONDS),
            )
            or kube.monotonic() >= self.monotonic_deadline
            or now >= self.expires_at
        ):
            raise CoordinationError("lease_lost")


def _operation(function):
    @wraps(function)
    async def run(self, *args, **kwargs):
        async with self._mutex:
            try:
                return await function(self, *args, **kwargs)
            except (CoordinationError, asyncio.CancelledError):
                self._blocked = True
                raise
            except (
                ValueError,
                TypeError,
                KeyError,
                UnicodeError,
                RecursionError,
                OSError,
                httpx.HTTPError,
                TimeoutError,
            ):
                self._blocked = True
                raise CoordinationError("coordination_unavailable") from None

    return run


class _Coordinator:
    def __init__(self, reader: kube._Reader, intent: _Intent):
        self._reader, self._intent = reader, intent
        self._value = intent.value()
        self._namespace = self._value["control_namespace"]
        self._lease_name = _name_for("aep-lock-", self._value["deployment_id"])
        self._receipt_name = _name_for(
            "aep-try-", [self._value["deployment_id"], self._value["attempt_id"]]
        )
        self._holder = _name_for("owner-", [self._value["operation_id"], self._value["attempt_id"]])
        self._annotations = {_PREFIX + key.replace("_", "-"): self._value[key] for key in _STABLE}
        self._annotations[_PREFIX + "deployment-lock-id"] = self._lease_name
        self._ns: dict[str, Any] | None = None
        self._lease: dict[str, Any] | None = None
        self._receipt: dict[str, Any] | None = None
        self._lease_deadline = 0.0
        self._blocked = False
        self._released = False
        self._state_floor = 0
        self._mutex = asyncio.Lock()
        self._terminal_expected = None
        self._release_expected = None

    def _remaining(self) -> None:
        self._reader.remaining()
        if _digest(protected_read(self._reader.runtime.ca_file, 65536)) != self._value["ca_sha256"]:
            raise CoordinationError("target_changed")
        if self._blocked or self._released:
            raise CoordinationError("reconciliation_required", outcome_unknown=self._blocked)
        if self._lease is not None:
            spec = self._lease["spec"]
            if kube.monotonic() >= self._lease_deadline or kube._now() >= (
                kube._kube_time(spec["renewTime"]) + timedelta(seconds=_LEASE_SECONDS)
            ):
                self._blocked = True
                raise CoordinationError("lease_lost")

    def _path(self, kind: str, name: str | None = None) -> str:
        if kind == "Namespace":
            base = "/api/v1/namespaces"
        elif kind == "Lease":
            base = f"/apis/coordination.k8s.io/v1/namespaces/{self._namespace}/leases"
        elif kind == "ConfigMap":
            base = f"/api/v1/namespaces/{self._namespace}/configmaps"
        else:
            raise CoordinationError("invalid_operation")
        return base + ("/" + name if name else "")

    def _object(self, kind: str, name: str) -> dict[str, Any]:
        return {
            "apiVersion": "coordination.k8s.io/v1" if kind == "Lease" else "v1",
            "kind": kind,
            "metadata": {
                "name": name,
                "annotations": dict(self._annotations),
                **({"namespace": self._namespace} if kind != "Namespace" else {}),
            },
        }

    def _check(self, value: Any, kind: str, name: str, old: dict | None = None) -> dict[str, Any]:
        expected = self._object(kind, name)
        meta = kube._mapping(kube._mapping(value).get("metadata"))
        if (
            any(value.get(k) != expected[k] for k in ("kind", "apiVersion"))
            or any(meta.get(k) != expected["metadata"].get(k) for k in ("name", "namespace"))
            or meta.get("deletionTimestamp") is not None
            or meta.get("ownerReferences")
        ):
            raise CoordinationError("binding_changed")
        annotations = kube._mapping(meta.get("annotations"))
        if any(annotations.get(k) != v for k, v in self._annotations.items()):
            raise CoordinationError("binding_changed")
        kube.bounded_text(meta.get("uid"))
        kube.bounded_text(meta.get("resourceVersion"))
        if old is not None and meta["uid"] != old["metadata"]["uid"]:
            raise CoordinationError("binding_changed")
        if (
            kind == "Namespace"
            and kube._mapping(value.get("status", {})).get("phase", "Active") != "Active"
        ):
            raise CoordinationError("binding_changed")
        if kind == "Lease":
            spec = kube._mapping(value.get("spec"))
            if set(spec) != {
                "holderIdentity",
                "leaseDurationSeconds",
                "leaseTransitions",
                "acquireTime",
                "renewTime",
            }:
                raise CoordinationError("binding_changed")
            if spec["holderIdentity"] != "":
                kube.bounded_text(spec["holderIdentity"])
            if (
                type(spec["leaseDurationSeconds"]) is not int
                or spec["leaseDurationSeconds"] != _LEASE_SECONDS
                or type(spec["leaseTransitions"]) is not int
                or not 0 <= spec["leaseTransitions"] <= 2147483647
            ):
                raise CoordinationError("binding_changed")
            if kube._kube_time(spec["acquireTime"]) > kube._kube_time(spec["renewTime"]):
                raise CoordinationError("binding_changed")
        return value

    async def _read(self, kind: str, name: str, old: dict | None = None) -> dict | None:
        self._remaining()
        status, value = await self._reader._exchange(
            "GET", self._path(kind, name), None, frozenset({200, 404})
        )
        self._remaining()
        return None if status == 404 else self._check(value, kind, name, old)

    async def _write(self, kind: str, value: dict, *, create: bool = False) -> dict | None:
        self._remaining()
        raw = canonical_json(value)
        if len(raw) > _RECEIPT_BYTES:
            raise CoordinationError("request_limit")
        self._blocked = True
        try:
            status, result = await self._reader._exchange(
                "POST" if create else "PUT",
                self._path(kind, None if create else value["metadata"]["name"]),
                raw,
                frozenset({201, 409}) if create else frozenset({200}),
            )
            # A definite create conflict permits one exact read, never a blind write retry.
            if create and status == 409:
                self._blocked = False
                self._remaining()
                return None
            self._check(result, kind, value["metadata"]["name"], None if create else value)
            for key in ("spec", "data"):
                if key in value and result.get(key) != value[key]:
                    raise CoordinationError("binding_changed")
            if any(
                result["metadata"]["annotations"].get(k) != v
                for k, v in value["metadata"]["annotations"].items()
            ):
                raise CoordinationError("binding_changed")
            if (
                not create
                and result["metadata"]["resourceVersion"] == value["metadata"]["resourceVersion"]
            ):
                raise CoordinationError("binding_changed")
            self._blocked = False
            self._remaining()
            return result
        except asyncio.CancelledError:
            self._blocked = True
            raise CoordinationCancelled() from None
        except Exception:
            self._blocked = True
            raise CoordinationError("write_unconfirmed", outcome_unknown=True) from None

    def _pointer(self, lease: dict) -> tuple[str, str, str] | None:
        annotations = lease["metadata"]["annotations"]
        values = tuple(annotations.get(_PREFIX + key) for key in _POINTER)
        if all(v is None for v in values):
            return None
        if any(v is None for v in values):
            raise CoordinationError("binding_changed")
        if type(values[0]) is not str or re.fullmatch(r"aep-try-[a-z2-7]{52}", values[0]) is None:
            raise CoordinationError("binding_changed")
        kube.bounded_text(values[1])
        if type(values[2]) is not str or re.fullmatch(r"[0-9a-f]{64}", values[2]) is None:
            raise CoordinationError("binding_changed")
        return values

    async def _pinned_receipt(self, lease: dict, *, current: bool = False) -> dict | None:
        pin = self._pointer(lease)
        if pin is None:
            if current:
                raise CoordinationError("binding_changed")
            return None
        receipt = await self._read("ConfigMap", pin[0])
        if receipt is None or receipt["metadata"]["uid"] != pin[1]:
            raise CoordinationError("binding_changed")
        data = kube._mapping(receipt.get("data"))
        if set(data) != {
            "intent",
            "intent_sha256",
            "namespace_uid",
            "lease_uid",
            "phase",
            "state",
            "observations",
        }:
            raise CoordinationError("binding_changed")
        if any(type(v) is not str for v in data.values()):
            raise CoordinationError("binding_changed")
        intent = _parse(data["intent"].encode())
        if (
            intent.sha256 != pin[2]
            or pin[0]
            != _name_for(
                "aep-try-", [intent.value()["deployment_id"], intent.value()["attempt_id"]]
            )
            or data["intent_sha256"] != pin[2]
            or any(intent.value()[k] != self._value[k] for k in _STABLE)
        ):
            raise CoordinationError("binding_changed")
        if self._ns is None:
            raise CoordinationError("not_acquired")
        if (
            data["namespace_uid"] != self._ns["metadata"]["uid"]
            or data["lease_uid"] != lease["metadata"]["uid"]
            or data["phase"] != "foundation"
        ):
            raise CoordinationError("binding_changed")
        if data["state"] not in _STATES:
            raise CoordinationError("reconciliation_required")
        observations = strict_json(data["observations"].encode(), max_bytes=_RECEIPT_BYTES)
        if type(observations) is not list or len(observations) != (
            15 if data["state"] == "observed" else 0
        ):
            raise CoordinationError("binding_changed")
        for observation in observations:
            if type(observation) is not dict or set(observation) != {
                "api_version",
                "kind",
                "namespace",
                "name",
                "uid",
                "resource_version",
            }:
                raise CoordinationError("binding_changed")
            for key, value in observation.items():
                if key == "namespace" and value == "":
                    continue
                kube.bounded_text(value)
        if current and (pin[0] != self._receipt_name or pin[2] != self._intent.sha256):
            raise CoordinationError("binding_changed")
        return receipt

    @_operation
    async def acquire(self) -> CoordinationObservation:
        if self._ns is not None:
            raise CoordinationError("already_started")
        self._ns = await self._read("Namespace", self._namespace)
        if self._ns is None:
            self._ns = await self._write(
                "Namespace", self._object("Namespace", self._namespace), create=True
            )
            if self._ns is None:
                self._ns = await self._read("Namespace", self._namespace)
        if self._ns is None:
            raise CoordinationError("binding_changed")
        lease = await self._read("Lease", self._lease_name)
        started = kube.monotonic()
        if lease is None:
            created = self._object("Lease", self._lease_name)
            created["spec"] = {
                "holderIdentity": self._holder,
                "leaseDurationSeconds": _LEASE_SECONDS,
                "acquireTime": _time(),
                "renewTime": _time(),
                "leaseTransitions": 0,
            }
            lease = await self._write("Lease", created, create=True)
            if lease is not None:
                self._lease, self._lease_deadline = lease, started + _LEASE_SECONDS
            else:
                lease = await self._read("Lease", self._lease_name)
        if self._lease is None:
            if lease is None:
                raise CoordinationError("binding_changed")
            prior = await self._pinned_receipt(lease)
            if prior is not None and prior["data"]["state"] not in {
                "prepared",
                "observed",
                "failed",
            }:
                raise CoordinationError("reconciliation_required")
            spec = kube._mapping(lease.get("spec"))
            if (
                spec.get("holderIdentity") != ""
                or spec.get("strategy") is not None
                or spec.get("preferredHolder") is not None
            ):
                raise CoordinationError("holder_unresolved")
            transitions = spec.get("leaseTransitions")
            if type(transitions) is not int or not 0 <= transitions < 2147483647:
                raise CoordinationError("binding_changed")
            lease = copy.deepcopy(lease)
            lease["spec"] = {
                "holderIdentity": self._holder,
                "leaseDurationSeconds": _LEASE_SECONDS,
                "acquireTime": _time(),
                "renewTime": _time(),
                "leaseTransitions": transitions + 1,
            }
            started = kube.monotonic()
            self._lease = await self._write("Lease", lease)
            self._lease_deadline = started + _LEASE_SECONDS
        current_lease = await self._current(require_receipt=False)
        prepared = self._object("ConfigMap", self._receipt_name)
        prepared["data"] = {
            "intent": self._intent.raw.decode(),
            "intent_sha256": self._intent.sha256,
            "namespace_uid": self._ns["metadata"]["uid"],
            "lease_uid": current_lease["metadata"]["uid"],
            "phase": "foundation",
            "state": "prepared",
            "observations": "[]",
        }
        expected_data = prepared["data"]
        receipt = await self._write("ConfigMap", prepared, create=True)
        if receipt is None:
            receipt = await self._read("ConfigMap", self._receipt_name)
        if receipt is None or receipt.get("data") != expected_data:
            raise CoordinationError("reconciliation_required")
        lease = await self._current(require_receipt=False)
        for pointer_field, value in zip(
            _POINTER,
            (self._receipt_name, receipt["metadata"]["uid"], self._intent.sha256),
            strict=True,
        ):
            lease["metadata"]["annotations"][_PREFIX + pointer_field] = value
        self._lease = await self._write("Lease", lease)
        self._receipt = receipt
        self._lease = await self._current()
        return self._observation()

    async def _current(self, *, require_receipt: bool = True) -> dict:
        self._remaining()
        if self._ns is None or self._lease is None:
            raise CoordinationError("not_acquired")
        ns = await self._read("Namespace", self._namespace, self._ns)
        lease = await self._read("Lease", self._lease_name, self._lease)
        if (
            ns is None
            or lease is None
            or lease.get("spec") != self._lease["spec"]
            or self._pointer(lease) != self._pointer(self._lease)
        ):
            self._blocked = True
            raise CoordinationError("lease_lost")
        self._ns = ns
        if require_receipt:
            receipt = await self._pinned_receipt(lease, current=True)
            state = _STATES.index(kube._mapping(receipt)["data"]["state"])
            if state < self._state_floor:
                raise CoordinationError("binding_changed")
            self._state_floor = state
            self._receipt = receipt
        self._remaining()
        return copy.deepcopy(lease)

    def _observation(self) -> CoordinationObservation:
        if self._ns is None or self._lease is None or self._receipt is None:
            raise CoordinationError("not_acquired")

        def pin(obj):
            meta = obj["metadata"]
            return kube.ObservedObject(meta["name"], meta["uid"], meta["resourceVersion"])

        return CoordinationObservation(
            pin(self._ns),
            pin(self._lease),
            pin(self._receipt),
            self._lease["spec"]["holderIdentity"],
            self._intent.sha256,
            self._receipt["data"]["state"],
        )

    @_operation
    async def observe(self) -> CoordinationObservation:
        self._lease = await self._current()
        return self._observation()

    @_operation
    async def publication_lease(self) -> PublicationLease:
        """Read actual Namespace/Lease/receipt before a protected C10 transaction."""
        self._lease = await self._current()
        observation = self._observation()
        expires = min(
            self._intent.expires_at,
            kube._kube_time(self._lease["spec"]["renewTime"]) + timedelta(seconds=_LEASE_SECONDS),
        )
        return PublicationLease(
            self._value["deployment_id"],
            self._value["environment_id"],
            observation.namespace.uid,
            observation.lease.uid,
            observation.lease.name,
            observation.lease.resource_version,
            observation.holder_identity,
            observation.intent_sha256,
            expires,
            self._lease_deadline,
            self,
        )

    @_operation
    async def renew(self) -> CoordinationObservation:
        lease = await self._current()
        now = _time()
        if kube._kube_time(now) <= kube._kube_time(lease["spec"]["renewTime"]):
            raise CoordinationError("lease_lost")
        lease["spec"]["renewTime"] = now
        started = kube.monotonic()
        self._lease = await self._write("Lease", lease)
        self._lease_deadline = started + _LEASE_SECONDS
        return self._observation()

    @_operation
    async def submit(self) -> CoordinationObservation:
        await self._current()
        if kube._mapping(self._receipt)["data"]["state"] != "prepared":
            raise CoordinationError("reconciliation_required")
        receipt = copy.deepcopy(kube._mapping(self._receipt))
        receipt["data"]["state"] = "submitted"
        self._state_floor = 1
        self._receipt = await self._write("ConfigMap", receipt)
        await self._current()
        return self._observation()

    @_operation
    async def mark_unknown(self) -> CoordinationObservation:
        await self._current()
        if kube._mapping(self._receipt)["data"]["state"] != "submitted":
            raise CoordinationError("reconciliation_required")
        receipt = copy.deepcopy(kube._mapping(self._receipt))
        receipt["data"]["state"] = "unknown"
        self._state_floor = 2
        self._receipt = await self._write("ConfigMap", receipt)
        return self._observation()

    @_operation
    async def release(self) -> CoordinationObservation:
        lease = await self._current()
        if kube._mapping(self._receipt)["data"]["state"] != "prepared":
            raise CoordinationError("reconciliation_required")
        lease["spec"]["holderIdentity"] = ""
        self._lease = await self._write("Lease", lease)
        self._released = True
        return self._observation()

    @_operation
    async def _finish_foundation(self, prepared, objects, process, metadata, authority):
        """The fixed observer owns success; no caller-supplied outcome or quiet flag."""
        from ai_support.deployment_control.foundation_inputs import _Authority
        from ai_support.deployment_control.foundation_observation import _observe
        from ai_support.deployment_control.foundation_process import _Helm

        if type(authority) is not _Authority:
            raise CoordinationError("foundation_authority_missing")

        await self._current()
        if (
            type(process) is not _Helm
            or not process.started
            or process.commands != ["show-installed", "show-archive", "template", "install"]
            or process.child is None
            or process.child.poll() is None
            or process._group_present()
        ):
            raise CoordinationError("foundation_writer_unresolved")
        if kube._mapping(self._receipt)["data"]["state"] not in {"submitted", "unknown"}:
            raise CoordinationError("reconciliation_required")
        pins = await _observe(
            self._reader,
            prepared,
            objects,
            self._intent.sha256,
            metadata,
            cancel_event=authority.cancel_event,
        )
        await self._current()
        authority.check()
        receipt = copy.deepcopy(kube._mapping(self._receipt))
        receipt["data"].update(state="observed", observations=canonical_json(list(pins)).decode())
        self._terminal_expected = receipt
        self._state_floor = _STATES.index("observed")
        self._receipt = await self._write("ConfigMap", receipt)
        lease = await self._current()
        authority.check()
        lease["spec"]["holderIdentity"] = ""
        self._release_expected = lease
        self._lease = await self._write("Lease", lease)
        authority.check()
        self._reader.remaining()
        self._released = True
        return self._observation()

    @_operation
    async def _finish_unstarted_foundation(self, prepared, objects, process, authority):
        """Only a definite local spawn failure plus fresh absence can record failed."""
        from ai_support.deployment_control.foundation_inputs import _Authority
        from ai_support.deployment_control.foundation_observation import _absent
        from ai_support.deployment_control.foundation_process import _Helm

        if type(authority) is not _Authority:
            raise CoordinationError("foundation_authority_missing")

        await self._current()
        if (
            type(process) is not _Helm
            or process.started
            or not process.spawn_failed
            or process.child is not None
            or process.commands != ["show-installed", "show-archive", "template", "install"]
            or kube._mapping(self._receipt)["data"]["state"] != "submitted"
        ):
            raise CoordinationError("foundation_writer_unresolved")
        await _absent(self._reader, objects, strict_json(prepared.instance))
        await self._current()
        authority.check()
        receipt = copy.deepcopy(kube._mapping(self._receipt))
        receipt["data"]["state"] = "failed"
        self._terminal_expected = receipt
        self._state_floor = _STATES.index("failed")
        self._receipt = await self._write("ConfigMap", receipt)
        lease = await self._current()
        authority.check()
        lease["spec"]["holderIdentity"] = ""
        self._release_expected = lease
        self._lease = await self._write("Lease", lease)
        authority.check()
        self._reader.remaining()
        self._released = True
        return self._observation()

    async def _foundation_readback(self, authority) -> CoordinationObservation:
        """Exact same-owner readback only; never reset blocked state or replay a write."""
        async with self._mutex:
            from ai_support.deployment_control.foundation_inputs import _Authority

            if type(authority) is not _Authority:
                raise CoordinationError("foundation_authority_missing")
            authority.check()
            if self._terminal_expected is None:
                raise CoordinationError("reconciliation_required", outcome_unknown=True)
            self._reader.remaining()
            if (
                _digest(protected_read(self._reader.runtime.ca_file, 65536))
                != self._value["ca_sha256"]
            ):
                raise CoordinationError("target_changed", outcome_unknown=True)
            objects = []
            for kind, expected in (
                ("Namespace", self._ns),
                ("ConfigMap", self._terminal_expected),
                ("Lease", self._release_expected or self._lease),
            ):
                _, value = await self._reader._exchange(
                    "GET", self._path(kind, expected["metadata"]["name"]), None, frozenset({200})
                )
                value = self._check(value, kind, expected["metadata"]["name"], expected)
                if (
                    any(value.get(key) != expected.get(key) for key in ("spec", "data"))
                    or value["metadata"]["annotations"] != expected["metadata"]["annotations"]
                ):
                    raise CoordinationError("reconciliation_required", outcome_unknown=True)
                objects.append(value)
            self._reader.remaining()
            authority.check()
            self._reader.remaining()
            self._ns, self._receipt, self._lease = objects
            self._released = self._lease["spec"]["holderIdentity"] == ""
            return self._observation()


@asynccontextmanager
async def coordination(runtime: KubernetesRuntime, intent_path: Path | str):
    """Protected protocol inputs, not proof of authenticated deployment approval.

    Closing this context never clears an attempt or releases a holder implicitly.
    """
    try:
        intent = _parse(protected_read(intent_path, _INPUT_BYTES))
        value = intent.value()
        if (
            runtime.api_origin != value["api_origin"]
            or runtime.namespace != value["control_namespace"]
            or _digest(protected_read(runtime.ca_file, 65536)) != value["ca_sha256"]
        ):
            raise CoordinationError("target_changed")
        duration = min(kube.MAX_SECONDS, (intent.expires_at - kube._now()).total_seconds())
        if duration <= 0:
            raise CoordinationError("intent_expired")
        deadline = kube.monotonic() + duration
        async with httpx.AsyncClient(
            verify=kube._tls(runtime),
            trust_env=False,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
        ) as client:
            yield _Coordinator(kube._Reader(client, runtime, intent.expires_at, deadline), intent)
    except (CoordinationError, CoordinationCancelled):
        raise
    except asyncio.CancelledError:
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
        OSError,
        httpx.HTTPError,
        TimeoutError,
    ):
        raise CoordinationError("coordination_unavailable") from None
