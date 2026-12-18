"""Parse a retained post-creation record without admitting or serving an attempt."""

import re

from . import control_launch_intent as launch
from .inputs import identity
from .ownership_inputs import _name, bounded_text

_CHILD_BYTES = 32768
_SERVING_KEYS = (
    "database_target",
    "recovery_file_sha256",
    "probe",
    "catalog_approvals",
    "materials",
)
_STORAGE_KEYS = (
    "kind",
    "delivery_owner_ref",
    "release_revision",
    "storage_namespace",
    "storage_secret",
)


def _observed_pin(pin):
    launch.closed(pin, ("name", "uid", "resource_version"))
    _name(pin["name"])
    identity(pin["uid"])
    bounded_text(pin["resource_version"])


def _owner(owner):
    if owner["kind"] == "flux":
        launch.closed(
            owner,
            (
                *_STORAGE_KEYS,
                "helmrelease_namespace",
                "helmrelease",
                "helmrelease_generation",
                "source_revision",
                "source_artifact_sha256",
            ),
        )
        _name(owner["helmrelease_namespace"], namespace=True)
        _observed_pin(owner["helmrelease"])
        launch.number(owner["helmrelease_generation"])
        launch.require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", owner["source_revision"]))
        launch.hash_value(owner["source_artifact_sha256"])
    else:
        launch.closed(owner, _STORAGE_KEYS)
        launch.require(owner["kind"] == "helm")
    launch.text(owner["delivery_owner_ref"])
    launch.number(owner["release_revision"])
    _name(owner["storage_namespace"], namespace=True)
    _observed_pin(owner["storage_secret"])


def _bootstrap(value, namespace):
    target = (
        "api_origin",
        "ca_sha256",
        "cluster_namespace",
        "control_namespace",
        "service_account",
    )
    launch.closed(value, (*target, "job", "pod"))
    launch._target({key: value[key] for key in target})
    launch.require(value["control_namespace"]["name"] == namespace)
    launch._pin(value["job"])
    launch._pin(value["pod"])


def _attempt_uids(child):
    """Only material purposes may refer to a shared object."""
    bootstrap = child["bootstrap"]
    owner = child["delivery"]["owner"]
    distinct = [
        bootstrap[key]["uid"]
        for key in ("cluster_namespace", "control_namespace", "service_account", "job", "pod")
    ]
    distinct.append(owner["storage_secret"]["uid"])
    if owner["kind"] == "flux":
        distinct.append(owner["helmrelease"]["uid"])
    materials = {item["secret_uid"] for item in child["materials"].values()}
    launch.require(len(set(distinct)) == len(distinct) and materials.isdisjoint(distinct))
    return materials.union(distinct)


def _child(raw):
    value = launch.closed(
        launch._canonical(raw, _CHILD_BYTES),
        (
            "format",
            "parent",
            "scope",
            "current",
            "attempt",
            "delivery",
            "bootstrap",
            *_SERVING_KEYS,
        ),
    )
    launch.require(value["format"] == "aep.control-attempt-authority.v1")
    parent, attempt = value["parent"], value["attempt"]
    launch._parent(parent)
    launch._scope(value["scope"])
    launch._current(value["current"])
    launch._attempt(attempt)
    birth = {parent["installation_id"], parent["installation_operation_id"]}
    launch.require(birth.isdisjoint((attempt["operation_id"], attempt["attempt_id"])))
    delivery = launch.closed(value["delivery"], launch._DELIVERY_KEYS)
    launch._delivery_identity(delivery)
    _owner(delivery["owner"])
    _bootstrap(value["bootstrap"], delivery["namespace"])
    launch._serving({key: value[key] for key in _SERVING_KEYS})
    _attempt_uids(value)
    return value


def parse_control_attempt_authority(raw: bytes) -> dict:
    """Validate structure only. Current custody, live pins and expiry require independent checks."""
    return launch._parse(_child, raw)


def join_control_attempt(intent: launch.ControlLaunchIntent, raw: bytes) -> None:
    """Check the retained child against a Helm launch, without certifying live observations."""
    _joined_control_attempt(intent, raw)


def _joined_control_attempt(intent: launch.ControlLaunchIntent, raw: bytes) -> dict:
    launch.require(type(intent) is launch.ControlLaunchIntent)
    planned = intent.record
    child = parse_control_attempt_authority(raw)
    for key in ("parent", "scope", "current", "attempt"):
        launch.require(child[key] == planned[key])
    for key, value in planned["serving"].items():
        launch.require(child[key] == value)
    bootstrap = child["bootstrap"]
    for key, value in planned["target"].items():
        launch.require(bootstrap[key] == value)
    delivery = planned["delivery"]
    launch.require(bootstrap["job"]["name"] == delivery["planned"]["job_name"])
    for key in launch._DELIVERY_KEYS:
        if key != "owner":
            launch.require(child["delivery"][key] == delivery[key])
    observed, expected = child["delivery"]["owner"], delivery["owner"]
    for key in ("kind", "delivery_owner_ref", "storage_namespace"):
        launch.require(observed[key] == expected[key])
    launch.require(observed["release_revision"] == expected["expected_release_revision"])
    launch.require(observed["storage_secret"]["name"] == intent.helm_storage_name)
    return child
