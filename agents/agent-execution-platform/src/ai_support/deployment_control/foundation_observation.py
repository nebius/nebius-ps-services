"""Bounded independent Foundation spec and deployed Helm-record observations."""

from __future__ import annotations

import base64
import re
import threading
import zlib
from decimal import Decimal

import yaml

from ai_support._protected_key import check_cancelled
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.ownership_inputs import bounded_text
from ai_support.release_archives import _chart_metadata, _ChartLoader

_LIMIT = 1024**2


def _documents(raw: bytes) -> tuple[dict, ...]:
    if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
        raise ValueError("foundation_render_limit")
    depth = count = 0
    for index, event in enumerate(yaml.parse(raw, Loader=_ChartLoader)):
        if (
            index >= 100000
            or isinstance(event, yaml.AliasEvent)
            or getattr(event, "anchor", None) is not None
        ):
            raise ValueError("foundation_render_limit")
        if isinstance(event, yaml.DocumentStartEvent):
            count += 1
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1
        if depth > 32 or count > 14:
            raise ValueError("foundation_render_limit")
    objects = tuple(yaml.load_all(raw, Loader=_ChartLoader))
    if len(objects) != 14 or any(type(value) is not dict for value in objects):
        raise ValueError("foundation_render_count")
    # Reject non-JSON scalar extensions and non-finite values before comparison.
    canonical_json(list(objects))
    return objects


def _key(value: dict) -> tuple[str, str, str, str]:
    meta = value["metadata"]
    return value["apiVersion"], value["kind"], meta.get("namespace", ""), meta["name"]


def _path(value: dict) -> str:
    api, kind, namespace, name = _key(value)
    if (api, kind) == ("v1", "Namespace") and not namespace:
        return "/api/v1/namespaces/" + name
    if (api, kind) == ("v1", "ResourceQuota") and namespace:
        return f"/api/v1/namespaces/{namespace}/resourcequotas/{name}"
    if (api, kind) == ("networking.k8s.io/v1", "NetworkPolicy") and namespace:
        return f"/apis/networking.k8s.io/v1/namespaces/{namespace}/networkpolicies/{name}"
    raise ValueError("foundation_resource_kind")


def _quantity(value: object) -> Decimal:
    if type(value) is not str or len(value) > 96:
        raise ValueError("foundation_quantity")
    match = re.fullmatch(
        r"([+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))((?:[eE][+-]?[0-9]{1,3})|(?:[KMGTPE]i)|[numkKMGTPE]?)",
        value,
    )
    if match is None:
        raise ValueError("foundation_quantity")
    number, suffix = match.groups()
    decimal = {
        "": 0,
        "n": -9,
        "u": -6,
        "m": -3,
        "k": 3,
        "K": 3,
        "M": 6,
        "G": 9,
        "T": 12,
        "P": 15,
        "E": 18,
    }
    if suffix in decimal:
        exponent, base = decimal[suffix], 10
    elif suffix.endswith("i"):
        exponent, base = ("KMGTPE".index(suffix[0]) + 1) * 10, 2
    else:
        exponent, base = int(suffix[1:]), 10
    # The finite input bound and integer exponent avoid float/rounding equality.
    from decimal import localcontext

    with localcontext() as context:
        context.prec = 1024
        return Decimal(number) * (Decimal(base) ** exponent)


def _spec(expected: dict, actual: dict) -> None:
    kind = expected["kind"]
    if kind == "Namespace":
        if actual.get("status", {}).get("phase", "Active") != "Active":
            raise ValueError("foundation_namespace_state")
        # Kubernetes adds its own finalizer; arbitrary Namespace spec fields fail.
        value = actual.get("spec", {})
        if set(value) - {"finalizers"} or value.get("finalizers", []) not in ([], ["kubernetes"]):
            raise ValueError("foundation_namespace_spec")
    elif kind == "ResourceQuota":
        target, value = expected["spec"], actual.get("spec")
        if (
            type(value) is not dict
            or set(value) != {"hard"}
            or set(value["hard"]) != set(target["hard"])
        ):
            raise ValueError("foundation_quota_spec")
        if any(
            _quantity(value["hard"][key]) != _quantity(quantity)
            for key, quantity in target["hard"].items()
        ):
            raise ValueError("foundation_quota_spec")
    elif kind == "NetworkPolicy":
        spec = actual.get("spec")
        if (
            type(spec) is not dict
            or set(spec) - {"podSelector", "policyTypes", "ingress", "egress"}
            or spec.get("podSelector") != {}
            or sorted(spec.get("policyTypes", [])) != ["Egress", "Ingress"]
            or spec.get("ingress", []) != []
            or spec.get("egress", []) != []
        ):
            raise ValueError("foundation_policy_spec")
    else:
        raise ValueError("foundation_resource_kind")


def _resource(expected: dict, actual: dict, instance: dict) -> dict:
    if _key(expected) != _key(actual):
        raise ValueError("foundation_resource_identity")
    meta = actual["metadata"]
    if meta.get("deletionTimestamp") is not None or meta.get("ownerReferences"):
        raise ValueError("foundation_resource_owner")
    annotations = meta.get("annotations", {})
    required = expected["metadata"].get("annotations", {}) | {
        "meta.helm.sh/release-name": instance["release_name"],
        "meta.helm.sh/release-namespace": instance["namespace"],
    }
    if (
        any(annotations.get(key) != value for key, value in required.items())
        or meta.get("labels", {}).get("app.kubernetes.io/managed-by") != "Helm"
    ):
        raise ValueError("foundation_resource_owner")
    _spec(expected, actual)
    return {
        "api_version": actual["apiVersion"],
        "kind": actual["kind"],
        "namespace": meta.get("namespace", ""),
        "name": meta["name"],
        "uid": bounded_text(meta.get("uid")),
        "resource_version": bounded_text(meta.get("resourceVersion")),
    }


def _release_path(instance: dict) -> str:
    return f"/api/v1/namespaces/{instance['namespace']}/secrets/sh.helm.release.v1.{instance['release_name']}.v1"


async def _absent(reader, objects: tuple[dict, ...], instance: dict) -> None:
    for path in (*map(_path, objects), _release_path(instance)):
        status, _ = await reader._exchange("GET", path, None, frozenset({200, 404}))
        if status != 404:
            raise ValueError("foundation_existing_resource")
    # Any previous revision also denies a first install, including unlabelled v1.
    path = f"/api/v1/namespaces/{instance['namespace']}/secrets?labelSelector=owner%3Dhelm%2Cname%3D{instance['release_name']}&limit=1"
    listing = await reader.get(path)
    if (
        listing.get("kind") != "SecretList"
        or listing.get("items") != []
        or listing.get("metadata", {}).get("continue")
    ):
        raise ValueError("foundation_existing_release")


def _decoded_release(secret: dict) -> dict:
    data = secret.get("data")
    if (
        type(data) is not dict
        or set(data) != {"release"}
        or type(data["release"]) is not str
        or len(data["release"]) > _LIMIT
    ):
        raise ValueError("foundation_release_encoding")
    compressed = base64.b64decode(base64.b64decode(data["release"], validate=True), validate=True)
    if not compressed.startswith(b"\x1f\x8b"):
        raise ValueError("foundation_release_encoding")
    decoder = zlib.decompressobj(31)
    raw = decoder.decompress(compressed, _LIMIT + 1)
    if len(raw) > _LIMIT or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("foundation_release_encoding")
    return strict_json(raw)


def _chart_record(
    chart: dict, installed: dict[str, bytes], metadata: dict, *, cancel_event: threading.Event
) -> None:
    if (
        type(chart) is not dict
        or set(chart)
        - {"metadata", "lock", "templates", "values", "schema", "schemamodtime", "files", "modtime"}
        or chart.get("lock") is not None
        or canonical_json(chart.get("metadata")) != canonical_json(metadata)
    ):
        raise ValueError("foundation_release_chart")
    members = {}
    for key in ("templates", "files"):
        rows = chart.get(key)
        if type(rows) is not list or len(rows) > 9:
            raise ValueError("foundation_release_chart")
        for row in rows:
            if (
                type(row) is not dict
                or set(row) - {"name", "data", "modtime"}
                or type(row.get("name")) is not str
                or row["name"] in members
                or type(row.get("data")) is not str
                or len(row["data"]) > _LIMIT
            ):
                raise ValueError("foundation_release_chart")
            members[row["name"]] = base64.b64decode(row["data"], validate=True)
    expected = {
        key: value
        for key, value in installed.items()
        if key.startswith("templates/") or key == "README.md"
    }
    if (
        members != expected
        or base64.b64decode(chart["schema"], validate=True) != installed["values.schema.json"]
        or canonical_json(chart["values"])
        != _chart_metadata(installed["values.yaml"], cancel_event=cancel_event)[1]
    ):
        raise ValueError("foundation_release_chart")


def _release(
    secret: dict,
    instance: dict,
    intent_digest: str,
    values: bytes,
    objects: tuple[dict, ...],
    installed: dict[str, bytes],
    metadata: dict,
    *,
    cancel_event: threading.Event,
) -> dict:
    check_cancelled(cancel_event)
    meta = secret["metadata"]
    if (
        secret.get("apiVersion") != "v1"
        or secret.get("kind") != "Secret"
        or secret.get("type") != "helm.sh/release.v1"
        or meta.get("name") != f"sh.helm.release.v1.{instance['release_name']}.v1"
        or meta.get("namespace") != instance["namespace"]
        or meta.get("deletionTimestamp") is not None
        or meta.get("ownerReferences")
    ):
        raise ValueError("foundation_release_identity")
    labels = meta.get("labels", {})
    if any(
        labels.get(key) != value
        for key, value in {
            "name": instance["release_name"],
            "owner": "helm",
            "version": "1",
            "status": "deployed",
        }.items()
    ):
        raise ValueError("foundation_release_status")
    release = _decoded_release(secret)
    if (
        release.get("name") != instance["release_name"]
        or release.get("namespace") != instance["namespace"]
        or type(release.get("version")) is not int
        or release["version"] != 1
        or release.get("info", {}).get("status") != "deployed"
        or release.get("info", {}).get("description") != "aep-foundation:" + intent_digest
        or release.get("hooks")
        or canonical_json(release.get("config")) != values
    ):
        raise ValueError("foundation_release_binding")
    rendered = _documents(release["manifest"].encode())
    if sorted(map(canonical_json, rendered)) != sorted(map(canonical_json, objects)):
        raise ValueError("foundation_release_manifest")
    _chart_record(release["chart"], installed, metadata, cancel_event=cancel_event)
    return {
        "api_version": "v1",
        "kind": "Secret",
        "namespace": instance["namespace"],
        "name": meta["name"],
        "uid": bounded_text(meta.get("uid")),
        "resource_version": bounded_text(meta.get("resourceVersion")),
    }


async def _observe(
    reader,
    prepared,
    objects: tuple[dict, ...],
    intent_digest: str,
    metadata: dict,
    *,
    cancel_event: threading.Event,
) -> tuple[dict, ...]:
    check_cancelled(cancel_event)
    instance = strict_json(prepared.instance)
    pins = []
    for expected in objects:
        observed = await reader.get(_path(expected))
        check_cancelled(cancel_event)
        pins.append(_resource(expected, observed, instance))
    secret = await reader.get(_release_path(instance))
    check_cancelled(cancel_event)
    pins.append(
        _release(
            secret,
            instance,
            intent_digest,
            prepared.values,
            objects,
            dict(prepared.installed),
            metadata,
            cancel_event=cancel_event,
        )
    )
    return tuple(pins)
