"""Offline comparison of the eight protected-control Secret responses.

The caller owns acquisition, profile and binding authentication, trust checks
and material custody. Successful comparison returns no credentials or grants.
"""

from base64 import b64decode, b64encode

from ai_support.contracts import strict_json

from .control_attempt_authority import parse_control_attempt_authority
from .control_launch_intent import MATERIALS, closed, digest, hash_value, require, text
from .installation_database_io import CA_BYTES, PASSWORD_BYTES, validate_password
from .kubernetes_ownership import _object
from .ownership_inputs import ObjectPin, _name

_RESPONSE_BYTES = 262144
_DECODED_BYTES = 466976
_PASSWORD = ("Opaque", {"password": PASSWORD_BYTES})
_CA = ("Opaque", {"ca.crt": CA_BYTES})
_TLS = ("kubernetes.io/tls", {"tls.crt": 65536, "tls.key": 65536})
_LAYOUT = {
    "application-runtime-password": _PASSWORD,
    "application-control-password": _PASSWORD,
    "application-database-ca": _CA,
    "session-secret": ("Opaque", {"session-secret": 32}),
    "control-server-tls": _TLS,
    "control-peer-ca": _CA,
    "qualification-fixture-tls": _TLS,
    "qualification-fixture-ca": _CA,
}


class ControlMaterialError(ValueError):
    """Content-free refusal with no decoder exception attached."""


def _check_response(purpose, raw, ref, namespace, ca_pins):
    require(type(raw) is bytes and 0 < len(raw) <= _RESPONSE_BYTES)
    obj = strict_json(raw, max_bytes=_RESPONSE_BYTES)
    observed = _object(
        obj, ObjectPin(ref["secret_name"], ref["secret_uid"]), "Secret", "v1", namespace
    )
    require(observed.resource_version == ref["secret_resource_version"])
    kind, limits = _LAYOUT[purpose]
    require(obj["type"] == kind and "stringData" not in obj)
    data = closed(obj["data"], limits)
    total = 0
    for key, limit in limits.items():
        encoded = data[key]
        require(type(encoded) is str and 0 < len(encoded) <= 4 * ((limit + 2) // 3))
        decoded = b64decode(encoded, validate=True)
        require(0 < len(decoded) <= limit and b64encode(decoded).decode("ascii") == encoded)
        if key == "password":
            validate_password(decoded)
        elif key == "session-secret":
            require(len(decoded) == 32)
        elif purpose in ca_pins:
            require(digest(decoded) == ca_pins[purpose])
        total += len(decoded)
    return total, (observed.uid, observed.resource_version, kind, data)


def validate_control_materials(
    *,
    authority: bytes,
    responses: dict[str, bytes],
    data_namespace: str,
    runtime_ref: str,
    migration_ref: str,
    fixture_ca_sha256: str,
) -> None:
    """Check supplied bytes and pins only. Do not infer TLS or session interoperability."""
    try:
        child = parse_control_attempt_authority(authority)
        closed(responses, MATERIALS)
        refs = child["materials"]
        namespaces = {
            "control": child["bootstrap"]["control_namespace"]["name"],
            "data": _name(data_namespace, namespace=True),
        }
        require(refs["application-runtime-password"]["binding_ref"] == text(runtime_ref))
        require(refs["application-control-password"]["binding_ref"] == text(migration_ref))
        ca_pins = {
            "application-database-ca": child["database_target"]["ca_sha256"],
            "qualification-fixture-ca": hash_value(fixture_ca_sha256),
        }
        # A shared Secret can serve multiple purposes only at one exact version.
        by_location: dict[tuple[str, str], tuple[str, str, str, dict[str, str]]] = {}
        by_uid: dict[str, tuple[str, str]] = {}
        total = 0
        for purpose in MATERIALS:
            ref = refs[purpose]
            namespace = namespaces[ref["namespace_ref"]]
            size, snapshot = _check_response(purpose, responses[purpose], ref, namespace, ca_pins)
            location = (namespace, ref["secret_name"])
            require(by_uid.setdefault(ref["secret_uid"], location) == location)
            require(by_location.setdefault(location, snapshot) == snapshot)
            total += size
            require(total <= _DECODED_BYTES)
        return
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        # Never chain parser exceptions that can include input bytes or values.
        pass
    raise ControlMaterialError("control_material_invalid")
