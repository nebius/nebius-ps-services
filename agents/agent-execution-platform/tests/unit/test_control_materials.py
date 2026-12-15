"""Synthetic byte vectors only. No cluster, credential store or filesystem."""

from base64 import b64encode

import pytest
from tests.unit.test_control_attempt_authority import child

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import control_materials as materials
from ai_support.deployment_control.control_launch_intent import digest


def inputs(maximum=False):
    original = child()
    responses = {}
    ca = b"x" * (65536 if maximum else 1)
    original["database_target"]["ca_sha256"] = digest(ca)
    for key, ref in original["materials"].items():
        kind = "Opaque"
        namespace = "control"
        if key.startswith("application-"):
            ref["namespace_ref"] = "data"
            namespace = "storage"
        if key.endswith("-password"):
            raw = {"password": b"p" * (4096 if maximum else 1)}
        elif key.endswith("-tls"):
            kind = "kubernetes.io/tls"
            raw = {"tls.crt": ca, "tls.key": ca}
        elif key == "session-secret":
            raw = {key: bytes(32)}
        else:
            raw = {"ca.crt": ca}
        responses[key] = canonical_json(
            dict(
                apiVersion="v1",
                kind="Secret",
                type=kind,
                metadata=dict(
                    namespace=namespace,
                    name=ref["secret_name"],
                    uid=ref["secret_uid"],
                    resourceVersion=ref["secret_resource_version"],
                ),
                data={k: b64encode(v).decode() for k, v in raw.items()},
            )
        )
    return dict(
        authority=canonical_json(original),
        responses=responses,
        data_namespace="storage",
        runtime_ref="binding-0",
        migration_ref="binding-1",
        fixture_ca_sha256=digest(ca),
    )


def check_bad(values):
    with pytest.raises(materials.ControlMaterialError, match="^control_material_invalid$") as error:
        materials.validate_control_materials(**values)
    assert error.value.__context__ is None


@pytest.mark.parametrize("maximum", [True, False])
def test_exact_material_set_and_limits(maximum):
    assert materials.validate_control_materials(**inputs(maximum)) is None


@pytest.mark.parametrize("key", tuple(child()["materials"]))
def test_every_association_and_data_closed(key):
    values = inputs()
    responses = values["responses"]
    original = strict_json(responses.pop(key))
    check_bad(values)
    for field in ("namespace", "uid", "resourceVersion", "name", "deletionTimestamp"):
        responses[key] = canonical_json(
            dict(original, metadata=dict(original["metadata"], **{field: "other"}))
        )
        check_bad(values)
    for overrides in (
        dict(type="wrong"),
        dict(kind="ConfigMap"),
        dict(apiVersion="v2"),
        dict(stringData=None),
        dict(data={}),
        dict(data=dict(original["data"], extra="extra")),
    ):
        responses[key] = canonical_json(dict(original, **overrides))
        check_bad(values)
    for field in original["data"]:
        for invalid in ("!", "", 1, None, b64encode(bytes(65537)).decode()):
            responses[key] = canonical_json(
                dict(original, data=dict(original["data"], **{field: invalid}))
            )
            check_bad(values)


@pytest.mark.parametrize(
    "key,invalid",
    [
        ("application-runtime-password", b"\0"),
        ("application-control-password", b"\xff"),
        ("application-control-password", b"x" * 4097),
        ("session-secret", bytes(31)),
        ("session-secret", bytes(33)),
        ("application-database-ca", b"other"),
        ("qualification-fixture-ca", b"other"),
    ],
)
def test_consumer_specific_refusal(key, invalid):
    values = inputs()
    obj = strict_json(values["responses"][key])
    obj["data"][next(iter(obj["data"]))] = b64encode(invalid).decode()
    values["responses"][key] = canonical_json(obj)
    check_bad(values)


def test_input_custody_and_wire_limits():
    values = inputs()
    for field, bad in (
        ("authority", b"{}"),
        ("runtime_ref", "binding-1"),
        ("migration_ref", "binding-0"),
        ("fixture_ca_sha256", None),
        ("data_namespace", "wrong"),
        ("data_namespace", "bad/name"),
        ("responses", dict(values["responses"], extra=b"{}")),
    ):
        check_bad(dict(values, **{field: bad}))
    key = "control-peer-ca"
    raw = values["responses"][key]
    for invalid in (
        bytearray(raw),
        b" " * 262145,
        b"[]",
        b'{"data":{},"data":{}}',
        b"\xff",
        raw + b" " * (262145 - len(raw)),
    ):
        values["responses"][key] = invalid
        check_bad(values)


@pytest.mark.parametrize("conflict", ["name", "uid", "version", "bytes", None])
def test_shared_ca_requires_same_object_and_data(conflict):
    values = inputs()
    child_record = strict_json(values["authority"])
    first = "control-peer-ca"
    second = "qualification-fixture-ca"
    refs = child_record["materials"]
    shared = dict(refs[first], consumer_id=second)
    obj = strict_json(values["responses"][first])
    if conflict in ("name", "uid", "version"):
        field, key = {
            "name": ("secret_name", "name"),
            "uid": ("secret_uid", "uid"),
            "version": ("secret_resource_version", "resourceVersion"),
        }[conflict]
        shared[field] = obj["metadata"][key] = "other"
    elif conflict == "bytes":
        obj["data"]["ca.crt"] = b64encode(b"other").decode()
        values["fixture_ca_sha256"] = digest(b"other")
    refs[second] = shared
    values["authority"] = canonical_json(child_record)
    values["responses"][second] = canonical_json(obj)
    if conflict is None:
        assert materials.validate_control_materials(**values) is None
    else:
        check_bad(values)
