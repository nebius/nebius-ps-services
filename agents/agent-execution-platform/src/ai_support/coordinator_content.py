"""Review the deployment compiler's C-21 document before controller binding.

The controller supplies independent original pins. This consumer never accepts
overrides or returns executable content. It cannot authenticate a release,
observe admission mutations, or prove credential or metadata isolation.
"""

from dataclasses import dataclass, field
from datetime import datetime

from ai_support.contracts import canonical_json
from ai_support.project_execution import (
    CoordinatorPlacement,
    NamespaceObservation,
    PlacementPins,
    assess_placement,
)
from ai_support.task_context.inputs import (
    closed,
    decode,
    digest,
    exact_correspondence,
    public,
    require,
    sha,
)
from ai_support.task_context.resource_view import ResourceSnapshot


@dataclass(frozen=True, slots=True, repr=False)
class CoordinatorReview:
    placement: CoordinatorPlacement
    content_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _runner(manifest: bytes, expected: str, runtime_digest: str) -> dict:
    release = public("ReleaseManifest", decode(manifest, canonical=False))
    require(sha(manifest) == expected, "input_binding_mismatch")
    rows = release["artifacts"]
    images = [row for row in rows if row["catalog_id"] == "image:aep-agent-runner"]
    require(len({row["artifact_id"] for row in rows}) == len(rows) and len(images) == 1)
    image = images[0]
    require(
        image["kind"] == "image"
        and image["origin"] == "first_party"
        and image["transport"] == "oci"
        and image["digest_kind"] == "oci_manifest"
        and image["platforms"] == ["linux/amd64"]
        and image["digest"] == runtime_digest,
        "input_binding_mismatch",
    )
    # The release schema checks the OCI path. Require an explicit registry
    # as well, so a short name cannot be resolved by a node-local default.
    repository = image["repository"]
    host, port_sep, port = repository.split("/", 1)[0].partition(":")
    require("." in host and "\n" not in repository)
    if port_sep:
        require(1 <= len(port) <= 5 and 0 < int(port) <= 65535)
    return image


def _check_template(template: dict, image: dict, resource: dict) -> None:
    # Compare closed, typed fields at the consumer. A recomputed hash of a
    # patched template or JSON integer 0 in place of false is insufficient.
    closed(template, ("metadata", "spec"))
    spec = closed(
        template["spec"],
        (
            "os",
            "restartPolicy",
            "automountServiceAccountToken",
            "nodeSelector",
            "securityContext",
            "containers",
            "volumes",
        ),
    )
    scratch = resource["limits"]["ephemeral_bytes"] - resource["storage_reserve_bytes"]
    require(
        template["metadata"] == {}
        and spec["os"] == {"name": "linux"}
        and spec["restartPolicy"] == "Never"
        and spec["automountServiceAccountToken"] is False
        and spec["nodeSelector"]
        == {
            "kubernetes.io/os": "linux",
            "kubernetes.io/arch": "amd64",
            "scheduling.agent-execution-platform.io/pool": "core",
        }
        and exact_correspondence(
            spec["securityContext"],
            {
                "runAsNonRoot": True,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
        )
        and scratch > 0
        and spec["volumes"] == [{"name": "tmp", "emptyDir": {"sizeLimit": str(scratch)}}]
    )
    quantities = {
        side: {
            "cpu": f"{resource[side]['cpu_millicores']}m",
            "memory": str(resource[side]["memory_bytes"]),
            "ephemeral-storage": str(resource[side]["ephemeral_bytes"]),
        }
        for side in ("requests", "limits")
    }
    require(
        exact_correspondence(
            spec["containers"],
            [
                {
                    "name": "coordinator",
                    "image": image["repository"] + "@sha256:" + image["digest"],
                    "resources": quantities,
                    "securityContext": {
                        "readOnlyRootFilesystem": True,
                        "allowPrivilegeEscalation": False,
                        "privileged": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                }
            ],
        )
    )


def assess_coordinator(
    *,
    profile: bytes,
    project: bytes,
    binding: bytes,
    launch: bytes,
    pins: PlacementPins,
    observed: NamespaceObservation,
    resources: ResourceSnapshot,
    now: datetime,
    content: bytes,
    content_sha256: str,
    manifest: bytes,
) -> CoordinatorReview:
    """Check only the original unbound template, never a rendered or running Pod."""
    placement = assess_placement(
        profile=profile,
        project=project,
        binding=binding,
        launch=launch,
        pins=pins,
        observed=observed,
        resources=resources,
        now=now,
    )
    document = closed(
        decode(content),
        (
            "format",
            "qualified_for_runtime",
            "inputs",
            "template_sha256",
            "pod_template",
            "unresolved_obligations",
        ),
    )
    template = document["pod_template"]
    require(
        digest(content_sha256) == sha(content)
        and document["format"] == "aep-c21-runtime-content-v1"
        and document["qualified_for_runtime"] is False
        and document["template_sha256"] == sha(canonical_json(template))
        and document["unresolved_obligations"]
        == [
            "authenticated_release_and_configuration_provenance",
            "current_full_resource_policy_admission",
            "ready_project_execution_binding_and_namespace",
            "dedicated_coordinator_service_account_never_default",
            "current_task_epoch_lease_and_capabilities",
            "image_entrypoint_nonroot_user_group_and_writable_volume_qualification",
            "core_node_default_runtime_seccomp_and_namespace_pod_security_qualification",
            "measured_response_reserve_storage_pid_inode_and_node_capacity",
        ],
        "input_binding_mismatch",
    )
    # Placement already validated the immutable originals and proved unique
    # runtime profile selection under the decision and launch policy.
    spec = decode(profile)["spec"]
    policy = spec["resource_management"]
    selected = next(
        p for p in policy["workload_profiles"] if p["profile_id"] == resources.profile_id
    )
    task = decode(launch)
    image = _runner(manifest, spec["release_manifest_digest"], task["runtime_digest"])
    require(
        document["inputs"]
        == {
            "profile_sha256": pins.profile_sha256,
            "resource_profile_id": resources.profile_id,
            "resource_profile_sha256": sha(canonical_json(selected)),
            "resource_policy_sha256": task["resource_policy_digest"],
            "release_manifest_sha256": spec["release_manifest_digest"],
            "artifact_id": image["artifact_id"],
            "image_digest": image["digest"],
        },
        "input_binding_mismatch",
    )
    _check_template(template, image, selected)
    return CoordinatorReview(placement, content_sha256)
