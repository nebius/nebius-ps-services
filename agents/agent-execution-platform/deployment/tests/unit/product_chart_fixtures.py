"""Explicit synthetic process handoffs for source and installed artifact checks."""

import hashlib
import json


def product_request(source, release_id="product"):
    manifest = json.loads(source["raw_manifest"])
    packaging = json.loads(source["packaging_catalog_bytes"])
    workloads = {row["id"]: row for row in packaging["workloads"]}
    builds = {row["build_id"]: row for row in source["plan"]["worker_builds"]}
    retained = source.get("retained_manifest_bytes", {})
    manifests = {hashlib.sha256(source["raw_manifest"]).hexdigest(): manifest}
    manifests.update({digest: json.loads(raw) for digest, raw in retained.items()})
    used_manifests = set()
    runtimes = {}
    for step in source["plan"]["steps"]:
        if step["release_instance_id"] != release_id:
            continue
        for name in step["workload_ids"]:
            workload = workloads[name]
            if workload["kind"] not in {"Deployment", "Job"}:
                continue
            build = builds[step["build_id"]] if name == "workers" else None
            selected = manifests[build["release_manifest_digest"]] if build else manifest
            if build:
                used_manifests.add(build["release_manifest_digest"])
            image = next(
                row
                for row in selected["artifacts"]
                if row["kind"] == "image"
                and row["catalog_id"] in workload["artifact_ids"]
                and (build is None or row["artifact_id"] == build["image_artifact_id"])
            )
            job = workload["kind"] == "Job"
            key = step["step_id"] + "/" + name
            # Explicit synthetic handoff: these commands claim no packaged process.
            runtime = dict(
                container_name=name,
                environment_id=None,
                command=["/synthetic/test-process"],
                args=[],
                working_directory="/synthetic",
                uid=65532,
                gid=65532,
                service_account_name="test-" + hashlib.sha256(key.encode()).hexdigest()[:12],
                resource_profile_id="control-test",
                replicas=None if job else 1,
                termination_grace_seconds=10,
                active_deadline_seconds=300 if job else None,
                env=[],
                volumes=[],
                volume_mounts=[],
                image_pull_secrets=[],
                ports=[],
                readiness=None
                if job
                else dict(
                    command=["/synthetic/ready"],
                    timeout_seconds=2,
                    period_seconds=10,
                    failure_threshold=3,
                ),
                liveness=None
                if job
                else dict(
                    command=["/synthetic/live"],
                    timeout_seconds=2,
                    period_seconds=10,
                    failure_threshold=3,
                ),
                startup=None,
            )
            if name == "workers":
                from aep_deployment.product_chart import pending_worker_runtime

                runtime = pending_worker_runtime(
                    environment_id="synthetic-environment",
                    resource_profile_id=runtime["resource_profile_id"],
                    service_account_name=runtime["service_account_name"],
                    issuer_config_map="synthetic-public-issuer",
                    image_pull_secrets=[],
                )
            if name == "protected-control":
                from aep_deployment.product_chart import protected_control_runtime

                runtime = protected_control_runtime(
                    release_instance_id=release_id,
                    step_id=step["step_id"],
                    **{
                        field: runtime[field]
                        for field in (
                            "service_account_name",
                            "resource_profile_id",
                            "image_pull_secrets",
                            "termination_grace_seconds",
                            "active_deadline_seconds",
                        )
                    },
                )
            runtimes[key] = dict(runtime=runtime, image_artifact_id=image["artifact_id"])
    return dict(
        **{
            key: source[key]
            for key in (
                "profile",
                "raw_manifest",
                "packaging_catalog_bytes",
                "deployment_catalog_bytes",
                "plan",
            )
        },
        release_instance_id=release_id,
        runtime_inputs=runtimes,
        retained_manifest_bytes={
            key: raw for key, raw in retained.items() if key in used_manifests
        },
    )
