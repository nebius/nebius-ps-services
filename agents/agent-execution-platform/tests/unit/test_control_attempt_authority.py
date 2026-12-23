"""Post-creation record parsing. Synthetic observations grant no runtime authority."""

import pytest
from tests.unit.test_control_launch_intent import documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control.control_attempt_authority import (
    join_control_attempt,
    parse_control_attempt_authority,
)
from ai_support.deployment_control.control_launch_intent import (
    ControlLaunchError,
    ControlLaunchIntent,
)


def child(kind="helm"):
    intent = documents()[0]
    delivery = intent["delivery"]
    planned = delivery.pop("planned")
    del delivery["chart_archive_sha256"]
    owner = dict(
        kind=kind,
        delivery_owner_ref="controller",
        release_revision=2,
        storage_namespace="control",
        storage_secret=dict(name="release.v2", uid="release-uid", resource_version="opaque-v2"),
    )
    if kind == "flux":
        owner.update(
            helmrelease_namespace="delivery",
            helmrelease=dict(name="release", uid="flux-uid", resource_version="v7"),
            helmrelease_generation=3,
            source_revision="a" * 40,
            source_artifact_sha256="f" * 64,
        )
    delivery["owner"] = owner
    bootstrap = dict(
        intent["target"],
        job=dict(name=planned["job_name"], uid="job-uid"),
        pod=dict(name="control-pod", uid="pod-uid"),
    )
    return dict(
        format="aep.control-attempt-authority.v1",
        **{key: intent[key] for key in ("parent", "scope", "current", "attempt")},
        delivery=delivery,
        bootstrap=bootstrap,
        **intent["serving"],
    )


@pytest.mark.parametrize("kind", ["helm", "flux"])
def test_closed_child_is_data_only(kind):
    value = child(kind)
    raw = canonical_json(value)
    parsed = parse_control_attempt_authority(raw)
    assert parsed == value
    parsed["delivery"]["owner"].clear()
    assert parse_control_attempt_authority(raw) == value
    with pytest.raises(ControlLaunchError):
        ControlLaunchIntent(raw)


def refuse(raw):
    with pytest.raises(ControlLaunchError, match="^control_launch_original_invalid$"):
        parse_control_attempt_authority(raw)


def test_wire_closure_and_pre_job_separation():
    raw = canonical_json(child())
    for invalid in (
        None,
        bytearray(raw),
        raw + b"\n",
        b"\xff",
        b"[]",
        b'{"nested":NaN}',
        raw.replace(b'"uid":"job-uid"', b'"uid":"job-uid","uid":"job-uid"'),
        canonical_json(documents()[0]),
        b"[" * 2000 + b"]" * 2000,
    ):
        refuse(invalid)


def test_missing_fields_and_extra_nested_keys_are_rejected():
    value = child()

    def check_fields(node):
        for key in tuple(node):
            saved = node.pop(key)
            refuse(canonical_json(value))
            node[key] = saved
            if isinstance(saved, dict):
                check_fields(saved)
        node["extra"] = True
        refuse(canonical_json(value))
        del node["extra"]

    check_fields(value)


def test_child_size_limit_precedes_decoding(monkeypatch):
    from ai_support.deployment_control import control_launch_intent

    def unexpected_decode(*args, **kwargs):
        pytest.fail("oversized record reached the decoder")

    monkeypatch.setattr(control_launch_intent, "strict_json", unexpected_decode)
    refuse(b" " * 32769)


@pytest.mark.parametrize(
    ("path", "invalid"),
    [
        ("format", "aep.control-launch-intent.v1"),
        ("extra", "caller-approval"),
        ("parent.installation_id", "invalid"),
        ("scope.deployment_id", "bad id"),
        ("current.desired_generation", True),
        ("current.head_revision", 0),
        ("attempt.created_at", "2026-01-01T00:01:00Z"),
        ("attempt.expires_at", "2026-01-01T00:01:01Z"),
        ("attempt.operation_id", "00000000-0000-4000-8000-000000000002"),
        ("attempt.attempt_id", "00000000-0000-4000-8000-000000000001"),
        ("bootstrap.control_namespace.name", "other"),
        ("bootstrap.cluster_namespace.name", "control"),
        ("bootstrap.api_origin", "http://cluster.example.invalid"),
        ("bootstrap.pod.name", "-bad"),
        ("bootstrap.pod.uid", "job-uid"),
        ("bootstrap.job.resource_version", "unexpected"),
        ("bootstrap.job.uid", None),
        ("bootstrap.service_account.name", "invalid/role"),
        ("bootstrap.untrusted", True),
        ("delivery.namespace", "bad.name"),
        ("delivery.image", "example.invalid/image:latest"),
        ("delivery.chart_sha256", "G" * 64),
        ("delivery.chart_archive_sha256", "a" * 64),
        ("delivery.owner.kind", "unknown"),
        ("delivery.owner.release_revision", False),
        ("delivery.owner.delivery_owner_ref", "é" * 257),
        ("delivery.owner.storage_secret.name", "bad/name"),
        ("delivery.owner.storage_secret.resource_version", "1" * 129),
        ("delivery.owner.storage_secret.resource_version", 2),
        ("delivery.owner.source_revision", "f" * 40),
        ("database_target.port", True),
        ("database_target.hostname", "127.0.0.1"),
        ("catalog_approvals", {}),
        ("probe.template_artifact_id", "other"),
        ("materials.session-secret.binding_ref", "unexpected"),
        ("materials.application-runtime-password.secret_uid", "uid-1"),
        ("materials.application-control-password.binding_ref", "binding-0"),
        ("materials.control-peer-ca.consumer_id", "session-secret"),
        ("materials.control-server-tls.secret_resource_version", "bad\nvalue"),
    ],
)
def test_rejects_invalid_child_field(path, invalid):
    value = child()
    node = value
    *parents, leaf = path.split(".")
    for field in parents:
        node = node[field]
    node[leaf] = invalid
    refuse(canonical_json(value))


def test_flux_requires_complete_observations_and_exact_source_revision():
    value = child("flux")
    owner = value["delivery"]["owner"]
    owner["source_revision"] = "1" * 64
    assert parse_control_attempt_authority(canonical_json(value)) == value
    for key in tuple(owner):
        original = owner.pop(key)
        refuse(canonical_json(value))
        owner[key] = original
    for key, invalid in (
        ("source_revision", "a" * 41),
        ("source_revision", "A" * 40),
        ("source_artifact_sha256", None),
        ("helmrelease_generation", 0),
        ("helmrelease_namespace", "invalid.namespace"),
        ("helmrelease", {"name": "foo", "uid": "bar"}),
    ):
        original = owner[key]
        owner[key] = invalid
        refuse(canonical_json(value))
        owner[key] = original


def matching_launch():
    intent = ControlLaunchIntent(canonical_json(documents()[0]))
    value = child()
    delivery = value["delivery"]
    delivery["owner"].update(delivery_owner_ref="helm-main", release_revision=1)
    delivery["owner"]["storage_secret"]["name"] = "sh.helm.release.v1.control-release.v1"
    return intent, value


def test_same_helm_launch_matches_without_issuing_authority():
    intent, value = matching_launch()
    assert join_control_attempt(intent, canonical_json(value)) is None
    with pytest.raises(ControlLaunchError):
        join_control_attempt(intent.record, canonical_json(value))
    with pytest.raises(ControlLaunchError):
        join_control_attempt(intent, canonical_json(child("flux")))


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        ("parent.original_authority_sha256", "c" * 64),
        ("scope.environment_id", "another"),
        ("current.desired_generation", 2),
        ("attempt.attempt_id", "new-attempt"),
        ("attempt.expires_at", "2026-01-01T00:00:59Z"),
        ("delivery.values_sha256", "9" * 64),
        ("delivery.owner.delivery_owner_ref", "helm-secondary"),
        ("delivery.owner.release_revision", 2),
        ("delivery.owner.storage_namespace", "alternate"),
        ("delivery.owner.storage_secret.name", "other.v1"),
        ("bootstrap.job.name", "different"),
        ("bootstrap.service_account.uid", "changed-uid"),
        ("bootstrap.control_namespace.uid", "different-control"),
        ("bootstrap.api_origin", "https://alternate.example.invalid"),
        ("database_target.port", 5433),
        ("probe.template_sha256", "1" * 64),
        ("recovery_file_sha256", "a" * 64),
        ("materials.session-secret.secret_resource_version", "changed"),
    ],
)
def test_valid_but_different_child_cannot_join_launch(path, replacement):
    intent, value = matching_launch()
    node = value
    *parents, key = path.split(".")
    for parent in parents:
        node = node[parent]
    node[key] = replacement
    raw = canonical_json(value)
    assert parse_control_attempt_authority(raw) == value
    with pytest.raises(ControlLaunchError, match="^control_launch_original_invalid$"):
        join_control_attempt(intent, raw)


@pytest.mark.parametrize("field", ["job", "pod", "cluster_namespace", "control_namespace"])
def test_service_account_cannot_alias_other_workload_objects(field):
    value = child()
    value["bootstrap"][field]["uid"] = value["bootstrap"]["service_account"]["uid"]
    refuse(canonical_json(value))


@pytest.mark.parametrize("owner_key", ["helmrelease", "storage_secret"])
def test_owner_uid_cannot_alias_a_workload_or_material(owner_key):
    value = child("flux")
    pin = value["delivery"]["owner"][owner_key]
    for uid in (
        value["bootstrap"]["pod"]["uid"],
        value["materials"]["session-secret"]["secret_uid"],
    ):
        pin["uid"] = uid
        refuse(canonical_json(value))
