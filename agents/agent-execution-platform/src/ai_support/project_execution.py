"""Check a proposed coordinator placement against supplied lifecycle and launch owners.

The lifecycle owner supplies the immutable namespace census. Only the controller
can authenticate an observation or create a task resource. No Pod or credential
material passes through this projection.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ai_support.contracts import canonical_json
from ai_support.resource_policy import _compile_validated_resource_policy
from ai_support.task_context.inputs import decode, digest, public, require, sha, text
from ai_support.task_context.records import WorkingStateError
from ai_support.task_context.resource_view import ResourceSnapshot, project_resource
from ai_support.wire_time import instant_key

_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass(frozen=True, slots=True, repr=False)
class NamespaceBaseline:
    cluster_binding_id: str
    namespace: str
    namespace_uid: str
    ownership_sha256: str
    service_account: str
    service_account_uid: str
    workload_identity_sha256: str
    network_policy_sha256: str
    quota_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class NamespaceObservation:
    checked_at: datetime
    binding_sha256: str
    policy_sha256: str
    baseline: NamespaceBaseline
    active: bool
    deleting: bool


@dataclass(frozen=True, slots=True, repr=False)
class PlacementPins:
    deployment_id: str
    profile_sha256: str
    project_sha256: str
    binding_sha256: str
    launch_sha256: str
    resource_sha256: str
    baseline: NamespaceBaseline


@dataclass(frozen=True, slots=True, repr=False)
class CoordinatorPlacement:
    namespace: str
    namespace_uid: str
    service_account: str
    service_account_uid: str
    binding_sha256: str
    launch_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def project_namespace(prefix: str, deployment_id: str, tenant_id: str, project_id: str) -> str:
    """Derive the lifecycle name. Reuse of the name alone proves no ownership."""
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,19}", text(prefix, 20)) is not None)
    identity = ["project-namespace-v1", text(deployment_id), text(tenant_id), text(project_id)]
    return prefix + "-" + sha(canonical_json(identity))[:40]


def _check_baseline(baseline: NamespaceBaseline) -> None:
    require(type(baseline) is NamespaceBaseline)
    for value in (
        baseline.cluster_binding_id,
        baseline.namespace_uid,
        baseline.service_account_uid,
    ):
        text(value)
    text(baseline.namespace, 63)
    account = text(baseline.service_account, 253)
    require(
        account != "default" and all(_DNS_LABEL.fullmatch(label) for label in account.split("."))
    )
    require(baseline.service_account_uid != baseline.namespace_uid)
    for pin in (
        baseline.ownership_sha256,
        baseline.workload_identity_sha256,
        baseline.network_policy_sha256,
        baseline.quota_sha256,
    ):
        digest(pin)


def _original(name: str, raw: bytes, pin: str) -> dict:
    record = public(name, decode(raw))
    require(sha(raw) == digest(pin), "input_binding_mismatch")
    return record


def _utc(value: datetime) -> datetime:
    require(type(value) is datetime and value.tzinfo is UTC and value.fold == 0)
    return value


def assess_placement(
    *,
    profile: bytes,
    project: bytes,
    binding: bytes,
    launch: bytes,
    pins: PlacementPins,
    observed: NamespaceObservation,
    resources: ResourceSnapshot,
    now: datetime,
) -> CoordinatorPlacement:
    """Resolve current coordinates only. Recheck all admission owners before launch."""
    require(type(pins) is PlacementPins and type(observed) is NamespaceObservation)
    _check_baseline(pins.baseline)
    _check_baseline(observed.baseline)
    require(
        _utc(observed.checked_at) == _utc(now)
        and observed.active is True
        and observed.deleting is False
        and pins.baseline == observed.baseline,
        "authority_unavailable",
    )
    spec = _original("DeploymentProfile", profile, pins.profile_sha256)["spec"]
    policy = spec["project_execution"]
    access = _original("AccessProject", project, pins.project_sha256)
    ready = _original("ProjectExecutionBinding", binding, pins.binding_sha256)
    task = _original("TaskLaunch", launch, pins.launch_sha256)
    scope = task["binding"]
    prefix = policy["namespace_prefix"]
    namespace = project_namespace(
        prefix,
        pins.deployment_id,
        scope["tenant_id"],
        scope["application_project_id"],
    )
    baseline = pins.baseline
    # The foundation reserves the entire project prefix before any task placement.
    shared = tuple(spec["namespace_bindings"].values())
    require(
        digest(observed.binding_sha256) == pins.binding_sha256
        and digest(observed.policy_sha256) == sha(canonical_json(policy))
        and access["status"] == "active"
        and not access["blocking_codes"]
        and ready["readiness"] == "ready"
        and ready["tenant_id"] == access["tenant_id"] == scope["tenant_id"]
        and ready["application_project_id"]
        == access["application_project_id"]
        == scope["application_project_id"]
        and ready["binding_id"] == access["execution_binding_id"]
        and ready["project_revision"] == access["revision"]
        and ready["project_authorization_revision"]
        == access["authorization_revision"]
        == scope["project_authorization_revision"]
        and ready["deployment_id"] == pins.deployment_id
        and ready["cluster_binding_id"] == spec["cluster_binding"] == baseline.cluster_binding_id
        and ready["namespace"] == namespace == baseline.namespace
        and ready["namespace_uid"] == baseline.namespace_uid
        and ready["policy_digest"] == policy["baseline_policy_digest"]
        and len(set(shared)) == len(shared)
        and all(
            _DNS_LABEL.fullmatch(name) and name != prefix and not name.startswith(prefix + "-")
            for name in shared
        ),
        "input_binding_mismatch",
    )
    current = project_resource(resources, task, now)
    try:
        capacity = _compile_validated_resource_policy(
            policy=spec["resource_management"], cancel_event=None
        )
    except ValueError:
        raise WorkingStateError("shape_rejected") from None
    require(
        task["resource_policy_digest"] == capacity.policy_sha256
        and any(
            row.profile_id == resources.profile_id and row.workload_class == "runtime"
            for row in capacity.profiles
        ),
        "input_binding_mismatch",
    )
    require(
        sha(resources.decision) == digest(pins.resource_sha256)
        and "new_task" in current["allowed_work_classes"]
        and instant_key(now.isoformat()) < instant_key(task["budget"]["deadline"]),
        "authority_unavailable",
    )
    return CoordinatorPlacement(
        namespace,
        baseline.namespace_uid,
        baseline.service_account,
        baseline.service_account_uid,
        pins.binding_sha256,
        pins.launch_sha256,
    )
