"""Closed immutable pre-Job originals; parsing never grants launch authority."""

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from ai_support.contracts import canonical_json, strict_json
from ai_support.login_credentials import KubernetesRuntime

from .inputs import identity, timestamp
from .installation_database_io import validate_target
from .ownership_inputs import _IMAGE, _name, bounded_text

INTENT_BYTES = PLATFORM_BYTES = POLICY_INPUT_BYTES = 32768
POLICY_BUNDLE_BYTES = 262144
MATERIALS = (
    "application-runtime-password",
    "application-control-password",
    "application-database-ca",
    "session-secret",
    "control-server-tls",
    "control-peer-ca",
    "qualification-fixture-tls",
    "qualification-fixture-ca",
)


class ControlLaunchError(ValueError):
    """Only fixed nonsecret refusal codes cross the launch observation boundary."""


def require(condition):
    if not condition:
        raise ControlLaunchError("control_launch_original_invalid")


def digest(raw):
    require(type(raw) is bytes)
    return sha256(raw).hexdigest()


def closed(value, keys):
    require(type(value) is dict and set(value) == set(keys))
    return value


def text(value):
    require(type(value) is str and 0 < len(value.encode("utf-8", "strict")) <= 512)
    require(all(ord(char) >= 32 and not 127 <= ord(char) <= 159 for char in value))
    return value


def hash_value(value):
    require(type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value))
    return value


def number(value):
    require(type(value) is int and 1 <= value <= 9007199254740991)
    return value


def _canonical(raw, limit):
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    value = strict_json(raw, max_bytes=limit)
    require(canonical_json(value) == raw)
    return value


def _parent(value):
    closed(
        value,
        (
            "original_authority_sha256",
            "installation_locator_sha256",
            "installation_id",
            "installation_operation_id",
        ),
    )
    for key in ("original_authority_sha256", "installation_locator_sha256"):
        hash_value(value[key])
    for key in ("installation_id", "installation_operation_id"):
        require(type(value[key]) is str and str(UUID(value[key])) == value[key])


def _scope(value):
    for item in closed(value, ("deployment_id", "environment_id")).values():
        identity(item)


def _current(value):
    closed(
        value,
        (
            "head_revision",
            "desired_generation",
            "import_sha256",
            "configuration_sha256",
            "profile_sha256",
            "release_manifest_sha256",
            "plan_sha256",
            "recovery_generation",
        ),
    )
    number(value["head_revision"])
    number(value["desired_generation"])
    text(value["recovery_generation"])
    for key in value:
        if key.endswith("_sha256"):
            hash_value(value[key])


def _attempt(value):
    closed(value, ("operation_id", "attempt_id", "created_at", "expires_at"))
    identity(value["operation_id"])
    identity(value["attempt_id"])
    start, end = timestamp(value["created_at"]), timestamp(value["expires_at"])
    require(0 < (end - start).total_seconds() <= 60)


def _pin(value, *, namespace=False):
    closed(value, ("name", "uid"))
    _name(value["name"], namespace=namespace)
    identity(value["uid"])


def _target(value):
    closed(
        value,
        ("api_origin", "ca_sha256", "cluster_namespace", "control_namespace", "service_account"),
    )
    for key in ("cluster_namespace", "control_namespace", "service_account"):
        _pin(value[key], namespace=key.endswith("namespace"))
    require(value["cluster_namespace"]["name"] == "kube-system")
    require(value["control_namespace"]["name"] != "kube-system")
    require(value["cluster_namespace"]["uid"] != value["control_namespace"]["uid"])
    hash_value(value["ca_sha256"])
    # Reuse the selected runtime's origin grammar without reading either path.
    parsed = KubernetesRuntime(
        value["api_origin"],
        value["control_namespace"]["name"],
        Path("/unused-ca"),
        Path("/unused-token"),
    )
    require(parsed.api_origin == value["api_origin"])


def _delivery_identity(value):
    for key in ("release_instance_id", "step_id"):
        text(value[key])
    for key in ("namespace", "release_name"):
        _name(value[key], namespace=True)
    for key in ("owner_id", "cluster_binding"):
        identity(value[key])
    require(
        value["chart_artifact_id"] == "chart:aep"
        and value["image_artifact_id"] == "image:aep-backend"
    )
    for key in ("chart_sha256", "values_sha256"):
        hash_value(value[key])
    text(value["image"])
    require(_IMAGE.fullmatch(value["image"]) is not None)


_DELIVERY_KEYS = (
    "release_instance_id",
    "step_id",
    "namespace",
    "release_name",
    "owner_id",
    "cluster_binding",
    "chart_artifact_id",
    "chart_sha256",
    "values_sha256",
    "image_artifact_id",
    "image",
    "owner",
)


def _delivery(value):
    closed(value, (*_DELIVERY_KEYS, "chart_archive_sha256", "planned"))
    _delivery_identity(value)
    hash_value(value["chart_archive_sha256"])
    owner = closed(
        value["owner"],
        (
            "kind",
            "delivery_owner_ref",
            "action",
            "storage_driver",
            "storage_namespace",
            "expected_release_revision",
            "helm_version",
            "helm_executable_sha256",
        ),
    )
    require(
        owner["kind"] == "helm"
        and owner["action"] == "install"
        and owner["storage_driver"] == "secret"
        and owner["helm_version"] == "4.3.3"
    )
    require(number(owner["expected_release_revision"]) == 1)
    text(owner["delivery_owner_ref"])
    hash_value(owner["helm_executable_sha256"])
    _name(owner["storage_namespace"], namespace=True)
    require(owner["storage_namespace"] == value["namespace"])
    planned = closed(value["planned"], ("job_name", "launch_secret_name", "guard_name"))
    for item in planned.values():
        _name(item)
    expected = (
        "aep-protected-control-"
        + digest(
            (value["release_instance_id"] + "/" + value["step_id"] + "/protected-control").encode()
        )[:12]
    )
    require(
        planned
        == dict(
            job_name=expected,
            launch_secret_name=expected + "-launch",
            guard_name=expected + "-guard",
        )
    )


def _serving(value):
    closed(
        value,
        ("database_target", "recovery_file_sha256", "probe", "catalog_approvals", "materials"),
    )
    validate_target(value["database_target"])
    hash_value(value["recovery_file_sha256"])
    probe = closed(value["probe"], ("template_artifact_id", "template_sha256"))
    require(probe["template_artifact_id"] == "aep.model-probe-template.v1")
    hash_value(probe["template_sha256"])
    require(value["catalog_approvals"] is None)
    materials = closed(value["materials"], MATERIALS)
    for key, material in materials.items():
        closed(
            material,
            (
                "namespace_ref",
                "secret_name",
                "secret_uid",
                "secret_resource_version",
                "consumer_id",
                "binding_ref",
            ),
        )
        require(material["namespace_ref"] in ("control", "data") and material["consumer_id"] == key)
        _name(material["secret_name"])
        identity(material["secret_uid"])
        bounded_text(material["secret_resource_version"])
        if key in MATERIALS[:2]:
            text(material["binding_ref"])
        else:
            require(material["binding_ref"] is None)
    for key in ("secret_uid", "binding_ref"):
        require(materials[MATERIALS[0]][key] != materials[MATERIALS[1]][key])


def _intent(raw):
    value = closed(
        _canonical(raw, INTENT_BYTES),
        (
            "format",
            "purpose",
            "parent",
            "scope",
            "current",
            "attempt",
            "delivery",
            "target",
            "policy",
            "observer",
            "serving",
        ),
    )
    require(
        value["format"] == "aep.control-launch-intent.v1"
        and value["purpose"] == "protected-control-launch"
    )
    _parent(value["parent"])
    _scope(value["scope"])
    _current(value["current"])
    _attempt(value["attempt"])
    _delivery(value["delivery"])
    _target(value["target"])
    require(value["delivery"]["namespace"] == value["target"]["control_namespace"]["name"])
    for item in closed(
        value["policy"], ("input_sha256", "bundle_sha256", "platform_original_sha256")
    ).values():
        hash_value(item)
    observer = closed(
        value["observer"],
        ("purpose", "audience", "requested_expiration_seconds", "bound_object_kind"),
    )
    require(
        observer["purpose"] == "protected-control-launch-observer"
        and observer["bound_object_kind"] == "Pod"
    )
    require(number(observer["requested_expiration_seconds"]) == 600)
    text(observer["audience"])
    _serving(value["serving"])
    return value


def _platform(raw):
    value = closed(
        _canonical(raw, PLATFORM_BYTES),
        (
            "format",
            "purpose",
            "parent",
            "scope",
            "current",
            "attempt",
            "target",
            "delivery_sha256",
            "observer_sha256",
            "policy_input_sha256",
            "policy_bundle_sha256",
        ),
    )
    require(
        value["format"] == "aep.control-launch-platform.v1"
        and value["purpose"] == "protected-control-launch-platform"
    )
    _parent(value["parent"])
    _scope(value["scope"])
    _current(value["current"])
    _attempt(value["attempt"])
    _target(value["target"])
    for key in value:
        if key.endswith("_sha256"):
            hash_value(value[key])
    return value


def _parse(parser, raw):
    try:
        return parser(raw)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        UnicodeError,
        RecursionError,
        OverflowError,
    ):
        raise ControlLaunchError("control_launch_original_invalid") from None


@dataclass(frozen=True, slots=True, repr=False)
class ControlLaunchIntent:
    canonical_bytes: bytes

    def __post_init__(self):
        _parse(_intent, self.canonical_bytes)

    @property
    def record(self):
        return _parse(_intent, self.canonical_bytes)

    @property
    def sha256(self):
        return digest(self.canonical_bytes)

    @property
    def helm_storage_name(self):
        delivery = self.record["delivery"]
        revision = delivery["owner"]["expected_release_revision"]
        return f"sh.helm.release.v1.{delivery['release_name']}.v{revision}"

    def check_time(self, now=None):
        now = datetime.now(UTC) if now is None else now
        require(type(now) is datetime and now.tzinfo is not None)
        attempt = self.record["attempt"]
        require(timestamp(attempt["created_at"]) <= now < timestamp(attempt["expires_at"]))


@dataclass(frozen=True, slots=True, repr=False)
class ControlLaunchPlatformOriginal:
    canonical_bytes: bytes

    def __post_init__(self):
        _parse(_platform, self.canonical_bytes)

    @property
    def record(self):
        return _parse(_platform, self.canonical_bytes)


def join_launch_originals(intent, platform, policy_input, policy_bundle):
    """Check the acyclic byte graph; policy semantics remain unqualified."""
    require(type(intent) is ControlLaunchIntent and type(platform) is ControlLaunchPlatformOriginal)
    _parse(lambda raw: _canonical(raw, POLICY_INPUT_BYTES), policy_input)
    _parse(lambda raw: _canonical(raw, POLICY_BUNDLE_BYTES), policy_bundle)
    value, original = intent.record, platform.record
    for key in ("parent", "scope", "current", "attempt", "target"):
        require(value[key] == original[key])
    require(original["delivery_sha256"] == digest(canonical_json(value["delivery"])))
    require(original["observer_sha256"] == digest(canonical_json(value["observer"])))
    require(
        original["policy_input_sha256"] == value["policy"]["input_sha256"] == digest(policy_input)
    )
    require(
        original["policy_bundle_sha256"]
        == value["policy"]["bundle_sha256"]
        == digest(policy_bundle)
    )
    require(value["policy"]["platform_original_sha256"] == digest(platform.canonical_bytes))
