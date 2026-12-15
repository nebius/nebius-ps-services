"""Closed combined-chart values from explicit, unqualified runtime contracts."""

import json
from dataclasses import dataclass, field
from hashlib import sha256

import rfc8785
from jsonschema import Draft7Validator

from aep_deployment.installation_graph import _snapshot
from aep_deployment.instance_bindings import (
    DATA,
    _bind_release,
    _bounded_json,
    _decode,
    _prepare_inputs,
    _validate,
)
from aep_deployment.runtime_templates import _REPOSITORY

CHART = DATA / "charts" / "aep"
MAX_MANIFEST_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class ProductChartValues:
    canonical_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def values(self):
        return json.loads(self.canonical_bytes)


def compile_product_values(
    *,
    profile,
    raw_manifest,
    packaging_catalog_bytes,
    deployment_catalog_bytes,
    plan,
    release_instance_id,
    runtime_inputs,
    retained_manifest_bytes,
):
    """Compile structural values; source verification, readiness and apply remain separate.

    Runtime inputs must come from each image's actual handoff. No command, probe,
    writable path, resource size or image implementation is inferred here.
    """
    context = _prepare_inputs(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
    )
    plan, runtime_inputs = _snapshot(plan), _snapshot(runtime_inputs)
    _validate(plan, "deployment-plan", "ProductInstallationPlan")
    matches = [row for row in plan["releases"] if row["release_instance_id"] == release_instance_id]
    if len(matches) != 1 or matches[0]["profile"] == "upstream":
        raise ValueError("product_release")
    release = matches[0]
    if (
        plan["deployment_id"] != context.profile["metadata"]["name"]
        or plan["owner_id"] != context.profile["metadata"]["owner"]
        or plan["release_manifest_digest"] != context.selection.release_manifest_sha256
        or plan["configuration_digest"] != context.selection.configuration_digest
        or plan["deployment_catalog_digest"] != context.selection.deployment_catalog_sha256
    ):
        raise ValueError("product_plan_binding")
    steps = [row for row in plan["steps"] if row["release_instance_id"] == release_instance_id]
    build_ids = {step["build_id"] for step in steps if "workers" in step["workload_ids"]}
    builds = [row for row in plan["worker_builds"] if row["build_id"] in build_ids]
    values = _product_values(
        context, release, steps, builds, runtime_inputs, retained_manifest_bytes
    )
    controls = [step for step in steps if step["unit_id"] == "protected-control"]
    if controls:
        from aep_deployment.control_selection import compile_control_selection

        selected = json.loads(
            compile_control_selection(
                profile_bytes=rfc8785.dumps(context.profile),
                release_manifest_bytes=raw_manifest,
                plan_bytes=rfc8785.dumps(plan),
                step_id=controls[0]["step_id"],
            ).canonical_bytes
        )
        if (
            len(values["workloads"]) != 1
            or values["workloads"][0]["service_name"] != selected["service"]["name"]
        ):
            raise ValueError("product_control_selection")
    content = rfc8785.dumps(values)
    binding = dict(release, values_digest=sha256(content).hexdigest())
    _bind_release(context, binding, steps, content, builds, retained_manifest_bytes)
    return ProductChartValues(content, binding["values_digest"])


def _product_values(
    context, release, steps, worker_builds, runtime_inputs, retained_manifest_bytes
):
    """One-way structural builder shared by the producer and independent input binding."""
    spec = context.profile["spec"]
    workloads = {row["id"]: row for row in context.packaging["workloads"]}
    recipes = {row["id"]: row for row in context.selection.recipes}
    _bounded_json(worker_builds)
    if type(worker_builds) is not list:
        raise ValueError("product_worker_build")
    for build in worker_builds:
        _validate(build, "deployment-plan", "ProductWorkerBuild")
    builds = {row["build_id"]: row for row in worker_builds}
    if len(builds) != len(worker_builds) or builds.keys() != {
        step["build_id"] for step in steps if "workers" in step["workload_ids"]
    }:
        raise ValueError("product_worker_build")
    manifests = _worker_manifests(context, worker_builds, retained_manifest_bytes)
    release_instance_id = release["release_instance_id"]
    required, rows = set(), []
    schema = json.loads((CHART / "values.schema.json").read_bytes())
    runtime_validator = Draft7Validator(schema["$defs"]["Runtime"])
    for step in steps:
        recipe = recipes.get(step["unit_id"])
        if recipe is None:
            raise ValueError("product_step")
        for name in step["workload_ids"]:
            workload = workloads[name]
            if name == "foundation":
                continue
            if workload["kind"] not in {"Deployment", "Job"}:
                # Operator custom-resource assembly requires its owning typed runtime
                # contract. Generic manifests are not an escape hatch.
                raise ValueError("product_resource_contract_unavailable")
            key = step["step_id"] + "/" + name
            required.add(key)
            supplied = runtime_inputs.get(key)
            if type(supplied) is not dict or set(supplied) != {"runtime", "image_artifact_id"}:
                raise ValueError("product_runtime_inventory")
            runtime = supplied["runtime"]
            if not runtime_validator.is_valid(runtime):
                raise ValueError("product_runtime_shape")
            build = builds.get(step["build_id"]) if name == "workers" else None
            if name == "workers" and build is None:
                raise ValueError("product_worker_build")
            digest = (
                build["release_manifest_digest"]
                if build
                else context.selection.release_manifest_sha256
            )
            manifest = manifests[digest]
            artifact_id = build["image_artifact_id"] if build else supplied["image_artifact_id"]
            if supplied["image_artifact_id"] != artifact_id:
                raise ValueError("product_image")
            artifacts = [row for row in manifest["artifacts"] if row["artifact_id"] == artifact_id]
            if len(artifacts) != 1:
                raise ValueError("product_image")
            image = artifacts[0]
            if (
                image["catalog_id"] not in workload["artifact_ids"]
                or image["kind"] != "image"
                or image["transport"] != "oci"
                or image["digest_kind"] != "oci_manifest"
                or image["platforms"] != ["linux/amd64"]
                or _REPOSITORY.fullmatch(image["repository"]) is None
                or not build
                and release["artifact_bindings"].get(image["catalog_id"]) != artifact_id
            ):
                raise ValueError("product_image")
            namespace = (
                release["namespace"]
                if release["profile"] == "connector"
                else spec["namespace_bindings"].get(recipe["namespace_role"])
            )
            if namespace is None or workload["kind"] == "Job" and release["profile"] != "lifecycle":
                raise ValueError("product_placement")
            _runtime_semantics(runtime, workload["kind"], name)
            resources = _resources(spec["resource_management"], runtime["resource_profile_id"])
            if name == "workers":
                _verify_pending_worker(runtime, resources)
            object_name = (
                "aep-"
                + name[:32].strip("-")
                + "-"
                + sha256((release_instance_id + "/" + key).encode()).hexdigest()[:12]
            )
            if name == "protected-control":
                _verify_control_runtime(runtime, release_instance_id, step["step_id"])
            rows.append(
                dict(
                    workload_id=name,
                    step_id=step["step_id"],
                    build_id=step["build_id"],
                    object_name=object_name,
                    namespace=namespace,
                    kind=workload["kind"],
                    image=image["repository"] + "@sha256:" + image["digest"],
                    image_artifact_id=artifact_id,
                    release_manifest_digest=digest,
                    configuration_digest=build["configuration_digest"]
                    if build
                    else context.selection.configuration_digest,
                    runtime=runtime,
                    resources=resources,
                )
            )
            if name == "protected-control":
                rows[-1]["service_name"] = _control_service_name(context, release, step)
    if type(runtime_inputs) is not dict or runtime_inputs.keys() != required:
        raise ValueError("product_runtime_inventory")
    if len({(row["namespace"], row["runtime"]["service_account_name"]) for row in rows}) != len(
        rows
    ):
        raise ValueError("product_workload_identity")
    # Foundation compilation is an existing quota policy owner, not inferred sizing.
    from aep_deployment.foundation import compile_profile

    compiled = compile_profile(context.profile)
    quotas = {
        row["metadata"]["namespace"]: row["spec"]["hard"]
        for row in compiled["namespace_resource_quotas"]
    }
    values = dict(
        schema_version=1,
        qualified_for_runtime=False,
        profile=release["profile"],
        deployment_id=context.profile["metadata"]["name"],
        owner_id=release["owner_id"],
        cluster_binding=release["cluster_binding"],
        release_instance_id=release_instance_id,
        release_name=release["release_name"],
        release_namespace=release["namespace"],
        delivery_owner=release["delivery_owner"],
        delivery_owner_ref=release["delivery_owner_ref"],
        project_namespace_prefix=spec["project_execution"]["namespace_prefix"],
        namespaces={
            role: dict(name=name, hard=quotas[name])
            for role, name in spec["namespace_bindings"].items()
        },
        operation_id=release["operation_id"],
        attempt_id=release["attempt_id"],
        site_binding_id=release["site_binding_id"],
        source=release["source"],
        foundation=release["profile"] == "central",
        foundation_step_id=next(
            (step["step_id"] for step in steps if step["unit_id"] == "foundation"), None
        ),
        workloads=sorted(rows, key=lambda row: row["object_name"]),
        inputs=dict(
            profile_digest=context.selection.profile_sha256,
            configuration_digest=context.selection.configuration_digest,
            release_manifest_digest=context.selection.release_manifest_sha256,
            deployment_catalog_digest=context.selection.deployment_catalog_sha256,
            packaging_catalog_digest=context.selection.packaging_catalog_sha256,
        ),
    )
    if not Draft7Validator(schema).is_valid(values):
        raise ValueError("product_values")
    return values


def _worker_manifests(context, worker_builds, supplied):
    if type(supplied) is not dict:
        raise ValueError("product_manifest_inventory")
    supplied = dict(supplied)
    current = context.selection.release_manifest_sha256
    required = {row["release_manifest_digest"] for row in worker_builds} - {current}
    if supplied.keys() != required:
        raise ValueError("product_manifest_inventory")
    if (
        any(type(raw) is not bytes for raw in supplied.values())
        or sum(map(len, supplied.values())) > MAX_MANIFEST_BYTES
    ):
        raise ValueError("product_manifest_limit")
    result = {current: context.manifest}
    for digest, raw in supplied.items():
        value = _decode(raw, 16 * 1024 * 1024)
        if sha256(raw).hexdigest() != digest:
            raise ValueError("product_manifest_identity")
        _validate(value, "domain", "ReleaseManifest")
        result[digest] = value
    return result


def _runtime_semantics(runtime, kind, workload_id):
    _bounded_json(runtime)
    deployment = kind == "Deployment"
    if deployment:
        if (
            runtime["replicas"] is None
            or runtime["active_deadline_seconds"] is not None
            or runtime["readiness"] is None
            or runtime["liveness"] is None
        ):
            raise ValueError("product_runtime_lifecycle")
    elif (
        runtime["replicas"] is not None
        or runtime["active_deadline_seconds"] is None
        or any(runtime[key] is not None for key in ("readiness", "liveness", "startup"))
        or runtime["ports"]
        and workload_id != "protected-control"
    ):
        raise ValueError("product_runtime_lifecycle")
    volumes = {row["name"]: row for row in runtime["volumes"]}
    if len(volumes) != len(runtime["volumes"]):
        raise ValueError("product_mount")
    paths, mounted = set(), set()
    for mount in runtime["volume_mounts"]:
        volume = volumes.get(mount["name"])
        path = mount["mount_path"]
        if (
            volume is None
            or path in paths
            or ".." in path.split("/")
            or path == "/"
            or "//" in path
        ):
            raise ValueError("product_mount")
        if volume["kind"] in {"secret", "config_map"} and not mount["read_only"]:
            raise ValueError("product_mount")
        if "sub_path" in mount and (
            volume["kind"] not in {"secret", "config_map"}
            or mount["sub_path"] not in {row["path"] for row in volume.get("items", [])}
        ):
            raise ValueError("product_mount")
        paths.add(path)
        mounted.add(mount["name"])
    if mounted != volumes.keys():
        raise ValueError("product_mount")
    for volume in volumes.values():
        if "items" in volume and (
            volume["kind"] not in {"secret", "config_map"}
            or len({row["path"] for row in volume["items"]}) != len(volume["items"])
            or len({row["key"] for row in volume["items"]}) != len(volume["items"])
        ):
            raise ValueError("product_mount")
        if volume["kind"] == "memory":
            if volume["source_name"] is not None or volume["size_bytes"] is None:
                raise ValueError("product_mount")
        elif not volume["source_name"] or volume["size_bytes"] is not None:
            raise ValueError("product_mount")
    if len({row["name"] for row in runtime["env"]}) != len(runtime["env"]):
        raise ValueError("product_environment")
    ports = runtime["ports"]
    if len({row["name"] for row in ports}) != len(ports) or len(
        {(row["port"], row["protocol"]) for row in ports}
    ) != len(ports):
        raise ValueError("product_ports")


def _resources(policy, profile_id):
    matches = [row for row in policy["workload_profiles"] if row["profile_id"] == profile_id]
    if len(matches) != 1 or matches[0]["workload_class"] != "control":
        raise ValueError("product_resource_profile")
    row = matches[0]
    if any(
        row["requests"][key] > row["limits"][key]
        for key in ("cpu_millicores", "memory_bytes", "ephemeral_bytes")
    ):
        raise ValueError("product_resource_profile")
    return {
        side: dict(
            cpu=str(row[side]["cpu_millicores"]) + "m",
            memory=str(row[side]["memory_bytes"]),
            **{"ephemeral-storage": str(row[side]["ephemeral_bytes"])},
        )
        for side in ("requests", "limits")
    }


def _verify_product_values(
    context, release, steps, content, worker_builds, retained_manifest_bytes
):
    values = _decode(content, 16 * 1024 * 1024)
    schema = json.loads((CHART / "values.schema.json").read_bytes())
    if not Draft7Validator(schema).is_valid(values):
        raise ValueError("binding_product_values_schema")
    rows = values["workloads"]
    runtimes = {
        row["step_id"] + "/" + row["workload_id"]: dict(
            runtime=row["runtime"], image_artifact_id=row["image_artifact_id"]
        )
        for row in rows
    }
    if len(runtimes) != len(rows):
        raise ValueError("binding_product_values_identity")
    expected = _product_values(
        context, release, steps, worker_builds, runtimes, retained_manifest_bytes
    )
    if values != expected:
        raise ValueError("binding_product_values_identity")


_WORKER_COMMAND = ["/opt/aep/venv/bin/python", "-I", "-B", "-m", "ai_support.case_worker"]
IDENTITY_BYTES = 1024 * 1024


def pending_worker_runtime(
    *,
    environment_id,
    resource_profile_id,
    service_account_name,
    issuer_config_map,
    image_pull_secrets,
):
    """Exact implemented pending process handoff; environment intent remains unqualified."""

    def probe(action):
        return dict(
            command=[*_WORKER_COMMAND, action],
            timeout_seconds=2,
            period_seconds=10,
            failure_threshold=3,
        )

    result = dict(
        container_name="case-worker",
        environment_id=environment_id,
        command=[*_WORKER_COMMAND, "run"],
        args=[],
        working_directory="/opt/aep",
        uid=65532,
        gid=65532,
        service_account_name=service_account_name,
        resource_profile_id=resource_profile_id,
        replicas=1,
        termination_grace_seconds=10,
        active_deadline_seconds=None,
        env=[dict(name="AEP_POD_UID", field_path="metadata.uid")],
        volumes=[
            dict(
                name="aep-worker-identity",
                kind="memory",
                source_name=None,
                size_bytes=IDENTITY_BYTES,
            ),
            dict(
                name="aep-worker-trust",
                kind="config_map",
                source_name=issuer_config_map,
                size_bytes=None,
                items=[dict(key="issuer.pem", path="issuer.pem")],
            ),
        ],
        volume_mounts=[
            dict(
                name="aep-worker-identity", mount_path="/run/aep/worker-identity", read_only=False
            ),
            dict(
                name="aep-worker-trust",
                mount_path="/run/aep/worker-trust/issuer.pem",
                read_only=True,
                sub_path="issuer.pem",
            ),
        ],
        image_pull_secrets=image_pull_secrets,
        ports=[],
        readiness=probe("ready"),
        liveness=probe("live"),
        startup=None,
    )
    schema = json.loads((CHART / "values.schema.json").read_bytes())
    if not Draft7Validator(schema["$defs"]["PendingWorkerRuntime"]).is_valid(result):
        raise ValueError("product_pending_worker")
    return _snapshot(result)


def _verify_pending_worker(runtime, resources):
    schema = json.loads((CHART / "values.schema.json").read_bytes())
    if not Draft7Validator(schema["$defs"]["PendingWorkerRuntime"]).is_valid(runtime):
        raise ValueError("product_pending_worker")
    if (
        resources["requests"]["memory"] != resources["limits"]["memory"]
        or int(resources["limits"]["memory"]) < IDENTITY_BYTES
    ):
        raise ValueError("product_pending_worker_memory")


_CONTROL_COMMAND = [
    "/opt/aep/venv/bin/python",
    "-I",
    "-B",
    "-m",
    "ai_support.deployment_control.control_supervisor",
    "serve",
]
_CONTROL_KEYS = ("control-attempt-authority.json", "kubernetes-ca.pem", "launch-observer-token")
CONTROL_BYTES = 8 * 1024 * 1024


def protected_control_runtime(
    *,
    release_instance_id,
    step_id,
    service_account_name,
    resource_profile_id,
    image_pull_secrets,
    termination_grace_seconds,
    active_deadline_seconds,
):
    """Fixed launch-preflight shape only; no Secret, mount or authority qualification."""
    if any(
        type(value) is not str or not 0 < len(value) <= 512
        for value in (release_instance_id, step_id)
    ):
        raise ValueError("product_control_runtime")
    name = (
        "aep-protected-control-"
        + sha256((release_instance_id + "/" + step_id + "/protected-control").encode()).hexdigest()[
            :12
        ]
    )
    result = dict(
        container_name="protected-control",
        environment_id=None,
        command=list(_CONTROL_COMMAND),
        args=[],
        working_directory="/opt/aep",
        uid=65532,
        gid=65532,
        fs_group=65532,
        service_account_name=service_account_name,
        resource_profile_id=resource_profile_id,
        replicas=None,
        termination_grace_seconds=termination_grace_seconds,
        active_deadline_seconds=active_deadline_seconds,
        env=[],
        volumes=[
            dict(name="aep-control", kind="memory", source_name=None, size_bytes=CONTROL_BYTES),
            dict(
                name="aep-control-launch",
                kind="secret",
                source_name=name + "-launch",
                size_bytes=None,
                items=[dict(key=key, path=key) for key in _CONTROL_KEYS],
            ),
        ],
        volume_mounts=[dict(name="aep-control", mount_path="/run/aep-control", read_only=False)]
        + [
            dict(
                name="aep-control-launch",
                mount_path="/run/aep-bootstrap/" + key,
                read_only=True,
                sub_path=key,
            )
            for key in _CONTROL_KEYS
        ],
        image_pull_secrets=image_pull_secrets,
        ports=[dict(name="control-mtls", port=8443, protocol="TCP", service=True)],
        readiness=None,
        liveness=None,
        startup=None,
    )
    schema = json.loads((CHART / "values.schema.json").read_bytes())
    if not Draft7Validator(schema["$defs"]["ProtectedControlRuntime"]).is_valid(result):
        raise ValueError("product_control_runtime")
    return _snapshot(result)


def _verify_control_runtime(runtime, release_id, step_id):
    expected = protected_control_runtime(
        release_instance_id=release_id,
        step_id=step_id,
        **{
            key: runtime[key]
            for key in (
                "service_account_name",
                "resource_profile_id",
                "image_pull_secrets",
                "termination_grace_seconds",
                "active_deadline_seconds",
            )
        },
    )
    if runtime != expected:
        raise ValueError("product_control_runtime")


def _control_service_name(context, release, step):
    # The release-only binder can reproduce this identity without inventing a
    # whole plan. The full compiler also requires the canonical ControlSelection
    # owner to validate the actual plan and return this exact service name.
    if len(step["needs"]) != 1:
        raise ValueError("product_control_selection")
    identity = {
        key: release[key]
        for key in (
            "release_instance_id",
            "release_name",
            "operation_id",
            "attempt_id",
            "owner_id",
            "namespace",
            "cluster_binding",
        )
    }
    identity.update(
        deployment_id=context.profile["metadata"]["name"],
        release_id=context.manifest["release_id"],
        step_id=step["step_id"],
        unit_id="protected-control",
        workload_id="protected-control",
        phase=9,
        configuration_import_step_id=step["needs"][0],
    )
    return "aep-protected-control-" + sha256(rfc8785.dumps(identity)).hexdigest()[:20]
