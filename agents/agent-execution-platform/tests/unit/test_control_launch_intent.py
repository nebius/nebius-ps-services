"""Pure closed-wire controls; synthetic records establish no custodian authority."""

from copy import deepcopy
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control.control_launch_intent import (
    MATERIALS,
    ControlLaunchError,
    ControlLaunchIntent,
    ControlLaunchPlatformOriginal,
    digest,
    join_launch_originals,
)


def documents():
    """Synthetic pre-Job input graph with no approval or ownership flags."""
    job = "aep-protected-control-" + digest(b"control-release/control-step/protected-control")[:12]
    intent = dict(
        format="aep.control-launch-intent.v1",
        purpose="protected-control-launch",
        parent=dict(
            original_authority_sha256="a" * 64,
            installation_locator_sha256="b" * 64,
            installation_id="00000000-0000-4000-8000-000000000001",
            installation_operation_id="00000000-0000-4000-8000-000000000002",
        ),
        scope=dict(deployment_id="deployment", environment_id="environment"),
        current=dict(
            head_revision=1,
            desired_generation=1,
            import_sha256="c" * 64,
            configuration_sha256="d" * 64,
            profile_sha256="e" * 64,
            release_manifest_sha256="f" * 64,
            plan_sha256="1" * 64,
            recovery_generation="recovery-one",
        ),
        attempt=dict(
            operation_id="operation",
            attempt_id="attempt",
            created_at="2026-01-01T00:00:00Z",
            expires_at="2026-01-01T00:01:00Z",
        ),
        delivery=dict(
            release_instance_id="control-release",
            step_id="control-step",
            namespace="control",
            release_name="control-release",
            owner_id="owner",
            cluster_binding="cluster",
            chart_artifact_id="chart:aep",
            chart_sha256="2" * 64,
            chart_archive_sha256="3" * 64,
            values_sha256="4" * 64,
            image_artifact_id="image:aep-backend",
            image="registry.example.invalid/aep@sha256:" + "5" * 64,
            owner=dict(
                kind="helm",
                delivery_owner_ref="helm-main",
                action="install",
                storage_driver="secret",
                storage_namespace="control",
                expected_release_revision=1,
                helm_version="4.3.3",
                helm_executable_sha256="6" * 64,
            ),
            planned=dict(
                job_name=job, launch_secret_name=job + "-launch", guard_name=job + "-guard"
            ),
        ),
        target=dict(
            api_origin="https://cluster.example.invalid",
            ca_sha256="7" * 64,
            cluster_namespace=dict(name="kube-system", uid="cluster-uid"),
            control_namespace=dict(name="control", uid="control-uid"),
            service_account=dict(name="control-account", uid="account-uid"),
        ),
        policy=dict(
            input_sha256="0" * 64, bundle_sha256="0" * 64, platform_original_sha256="0" * 64
        ),
        observer=dict(
            purpose="protected-control-launch-observer",
            audience="launch-observer",
            requested_expiration_seconds=600,
            bound_object_kind="Pod",
        ),
        serving=dict(
            database_target=dict(
                hostname="database.example.invalid", port=5432, ca_sha256="8" * 64
            ),
            recovery_file_sha256="9" * 64,
            probe=dict(
                template_artifact_id="aep.model-probe-template.v1", template_sha256="a" * 64
            ),
            catalog_approvals=None,
            materials={
                key: dict(
                    namespace_ref="control",
                    secret_name="material-" + str(index),
                    secret_uid="uid-" + str(index),
                    secret_resource_version="opaque-" + str(index),
                    consumer_id=key,
                    binding_ref="binding-" + str(index) if index < 2 else None,
                )
                for index, key in enumerate(MATERIALS)
            },
        ),
    )
    return graph(intent)


def graph(intent):
    """Construct declared content-addressed evidence before parsing."""
    policy_input, policy_bundle = (
        canonical_json({"inert_input": 1}),
        canonical_json({"inert_bundle": 1}),
    )
    intent["policy"]["input_sha256"] = digest(policy_input)
    intent["policy"]["bundle_sha256"] = digest(policy_bundle)
    platform = dict(
        format="aep.control-launch-platform.v1",
        purpose="protected-control-launch-platform",
        **{
            key: deepcopy(intent[key])
            for key in ("parent", "scope", "current", "attempt", "target")
        },
        delivery_sha256=digest(canonical_json(intent["delivery"])),
        observer_sha256=digest(canonical_json(intent["observer"])),
        policy_input_sha256=digest(policy_input),
        policy_bundle_sha256=digest(policy_bundle),
    )
    intent["policy"]["platform_original_sha256"] = digest(canonical_json(platform))
    return intent, platform, policy_input, policy_bundle


def test_unicode_control_is_not_public_text():
    value, _, _, _ = documents()
    value["serving"]["materials"]["application-runtime-password"]["binding_ref"] = "ref\u0085"
    with pytest.raises(ValueError):
        ControlLaunchIntent(canonical_json(value))


def test_exact_graph_immutable_detached_records_and_no_renewal():
    value, platform, policy_input, policy_bundle = documents()
    intent = ControlLaunchIntent(canonical_json(value))
    parsed = ControlLaunchPlatformOriginal(canonical_json(platform))
    assert join_launch_originals(intent, parsed, policy_input, policy_bundle) is None
    changed = intent.record
    changed["current"]["desired_generation"] = 99
    assert intent.record["current"]["desired_generation"] == 1
    with pytest.raises(FrozenInstanceError):
        intent.canonical_bytes = b"{}"
    start = datetime(2026, 1, 1, tzinfo=UTC)
    intent.check_time(start)
    intent.check_time(start + timedelta(seconds=59.999))
    for now in (
        start - timedelta(microseconds=1),
        start + timedelta(seconds=60),
        start + timedelta(days=1),
    ):
        with pytest.raises(ControlLaunchError):
            ControlLaunchIntent(intent.canonical_bytes).check_time(now)


@pytest.mark.parametrize(
    "path",
    [
        (),
        ("parent",),
        ("scope",),
        ("current",),
        ("attempt",),
        ("delivery",),
        ("delivery", "owner"),
        ("delivery", "planned"),
        ("target",),
        ("target", "service_account"),
        ("policy",),
        ("observer",),
        ("serving",),
        ("serving", "database_target"),
        ("serving", "probe"),
        ("serving", "materials"),
        ("serving", "materials", "session-secret"),
    ],
)
@pytest.mark.parametrize("fault", ("missing", "extra"))
def test_every_closed_record_rejects_missing_and_extra_members(path, fault):
    value = documents()[0]
    current = value
    for key in path:
        current = current[key]
    if fault == "missing":
        del current[next(iter(current))]
    else:
        current["issuer_authenticated"] = True
    with pytest.raises(ControlLaunchError):
        ControlLaunchIntent(canonical_json(value))


@pytest.mark.parametrize(
    "path",
    [
        ("current", "head_revision"),
        ("current", "desired_generation"),
        ("delivery", "owner", "expected_release_revision"),
        ("observer", "requested_expiration_seconds"),
        ("serving", "database_target", "port"),
    ],
)
@pytest.mark.parametrize("invalid", (True, False, 0, -1, "1", None))
def test_exact_integer_types_and_bounds(path, invalid):
    value = documents()[0]
    current = value
    for key in path[:-1]:
        current = current[key]
    current[path[-1]] = invalid
    with pytest.raises(ControlLaunchError):
        ControlLaunchIntent(canonical_json(value))


@pytest.mark.parametrize(
    "fault", ("duplicate", "noncanonical", "float", "oversize", "bytes-type", "invalid-utf8")
)
def test_encoding_and_size_are_checked_before_graph(fault):
    raw = canonical_json(documents()[0])
    if fault == "duplicate":
        raw = raw[:-1] + b',"format":"aep.control-launch-intent.v1"}'
    elif fault == "noncanonical":
        raw += b"\n"
    elif fault == "float":
        raw = raw.replace(b'"head_revision":1', b'"head_revision":1.0')
    elif fault == "oversize":
        raw = b" " * 32769
    elif fault == "bytes-type":
        raw = bytearray(raw)
    else:
        raw = bytes([255])
    with pytest.raises(ControlLaunchError):
        ControlLaunchIntent(raw)


@pytest.mark.parametrize(
    "fault",
    (
        "expiry",
        "fractional-time",
        "uuid",
        "upper-hash",
        "hostname",
        "api-origin",
        "job",
        "guard",
        "storage",
        "helm",
        "approvals",
        "material-purpose",
        "shared-password",
        "unexpected-binding",
        "resource-version",
        "utf8-bound",
    ),
)
def test_semantic_cross_associations_and_finite_allowlists(fault):
    value = documents()[0]
    if fault == "expiry":
        value["attempt"]["expires_at"] = "2026-01-01T00:01:01Z"
    elif fault == "fractional-time":
        value["attempt"]["created_at"] = "2026-01-01T00:00:00.0Z"
    elif fault == "uuid":
        value["parent"]["installation_id"] = "1234"
    elif fault == "upper-hash":
        value["current"]["import_sha256"] = "A" * 64
    elif fault == "hostname":
        value["serving"]["database_target"]["hostname"] = "127.0.0.1"
    elif fault == "api-origin":
        value["target"]["api_origin"] = "http://cluster.example.invalid"
    elif fault == "job":
        value["delivery"]["planned"]["job_name"] = "foreign"
    elif fault == "guard":
        value["delivery"]["planned"]["guard_name"] = "foreign"
    elif fault == "storage":
        value["delivery"]["owner"]["storage_driver"] = "configmap"
    elif fault == "helm":
        value["delivery"]["owner"]["helm_version"] = "4.3.4"
    elif fault == "approvals":
        value["serving"]["catalog_approvals"] = {}
    elif fault == "material-purpose":
        value["serving"]["materials"]["session-secret"]["consumer_id"] = "other"
    elif fault == "shared-password":
        value["serving"]["materials"][MATERIALS[1]]["secret_uid"] = value["serving"]["materials"][
            MATERIALS[0]
        ]["secret_uid"]
    elif fault == "unexpected-binding":
        value["serving"]["materials"]["session-secret"]["binding_ref"] = "extra"
    elif fault == "resource-version":
        value["serving"]["materials"]["session-secret"]["secret_resource_version"] = " "
    else:
        value["observer"]["audience"] = "é" * 257
    with pytest.raises(ControlLaunchError):
        ControlLaunchIntent(canonical_json(value))


@pytest.mark.parametrize(
    "fault",
    (
        "parent",
        "scope",
        "current",
        "attempt",
        "target",
        "delivery_sha256",
        "observer_sha256",
        "policy_input_sha256",
        "policy_bundle_sha256",
        "input-bytes",
        "bundle-bytes",
        "platform-hash",
    ),
)
def test_acyclic_graph_rejects_changed_bytes_and_associations(fault):
    value, platform, policy_input, policy_bundle = documents()
    if fault in {"parent", "scope", "current", "attempt", "target"}:
        source = deepcopy(value)
        if fault == "parent":
            source[fault]["installation_id"] = "00000000-0000-4000-8000-000000000009"
        elif fault == "scope":
            source[fault]["deployment_id"] = "foreign"
        elif fault == "current":
            source[fault]["head_revision"] = 2
        elif fault == "attempt":
            source[fault]["operation_id"] = "foreign"
        else:
            source[fault]["service_account"]["uid"] = "foreign"
        platform[fault] = source[fault]
    elif fault == "input-bytes":
        policy_input = b"{}"
    elif fault == "bundle-bytes":
        policy_bundle = b"{}"
    elif fault == "platform-hash":
        value["policy"]["platform_original_sha256"] = "0" * 64
    else:
        platform[fault] = "0" * 64
    with pytest.raises(ControlLaunchError):
        join_launch_originals(
            ControlLaunchIntent(canonical_json(value)),
            ControlLaunchPlatformOriginal(canonical_json(platform)),
            policy_input,
            policy_bundle,
        )
