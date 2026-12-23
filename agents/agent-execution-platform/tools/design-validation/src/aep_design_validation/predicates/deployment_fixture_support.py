"""Synthetic whole-catalog fixture construction, never a deployment compiler."""

import copy
import hashlib

from .packaging_validation import compatibility_bytes, compatibility_subject


def synthetic_context(packaging, catalog, base_manifest, mode, catalog_digest, *, profile):
    """Expand synthetic metadata only; no artifact/evidence bytes are generated."""
    manifest = copy.deepcopy(base_manifest)
    template = manifest["artifacts"][0]
    manifest["artifacts"] = []
    for family in packaging["artifacts"]:
        artifact = copy.deepcopy(template)
        artifact.update(
            artifact_id=family["id"],
            catalog_id=family["id"],
            name=family["name"],
            kind=family["kind"],
            origin=family["origin"],
            digest=hashlib.sha256(family["id"].encode()).hexdigest(),
            repository="registry.example.invalid/synthetic/" + family["name"],
            platforms=["linux/amd64"] if family["kind"] == "image" else [],
            dependencies=[],
        )
        if family["kind"] != "chart":
            artifact.pop("archive_digest")
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
        manifest["artifacts"].append(artifact)
    artifacts = {a["catalog_id"]: a for a in manifest["artifacts"]}
    for row in catalog["required_artifact_dependencies"]:
        artifacts[row["catalog_id"]]["dependencies"] = row["requires"][:]
    manifest["selected_workload_ids"] = [
        w["id"] for w in packaging["workloads"] if w["id"] not in catalog["excluded_workload_ids"]
    ]
    manifest["deployment_catalog_digest"] = catalog_digest
    # This is only the expanded synthetic subject, never a qualified evidence record.
    manifest["compatibility_record"]["subject_digest"] = hashlib.sha256(
        compatibility_bytes(compatibility_subject(manifest))
    ).hexdigest()
    digest = "a" * 64
    selected = [
        w["id"]
        for w in packaging["workloads"]
        if w["condition"] == "baseline"
        or (mode == "self_hosted" and w["condition"] == "self_hosted")
        or (mode == "optional" and w["condition"] not in {"cnpg_field_gap", "self_hosted"})
    ]
    active = [
        unit
        for unit in catalog["units"]
        if not unit["workload_ids"] or set(selected) & set(unit["workload_ids"])
    ]
    active_ids = {unit["id"] for unit in active}
    workloads = {row["id"]: row for row in packaging["workloads"]}
    operator_ids = ["certificates", "cnpg", "barman"]
    if mode == "self_hosted":
        operator_ids.append("kafka-operator")
    operator_namespaces = {
        "certificates": "certificate-operator",
        "cnpg": "cnpg-operator",
        "barman": "cnpg-operator",
        "kafka-operator": "kafka-operator",
    }
    installation = dict(
        operators=[
            dict(
                unit_id=unit,
                mode="install",
                namespace=operator_namespaces[unit],
                release_name="synthetic-" + unit,
                owner_id="synthetic-owner",
                watch_namespace_refs=["data", "temporal", "observability"],
            )
            for unit in operator_ids
        ],
        enabled_optional_workload_ids=[
            row["id"]
            for row in packaging["workloads"]
            if row["id"] in selected and row["condition"] not in {"baseline", "self_hosted"}
        ],
        kubernetes_sites=[
            dict(
                site_binding_id="synthetic-site",
                cluster_binding="synthetic-cluster",
                namespace="site",
                release_name="synthetic-site-connector",
            )
        ]
        if mode == "optional"
        else [],
    )
    plan = dict(
        schema_version=1,
        deployment_id="synthetic",
        owner_id="synthetic-owner",
        cluster_binding="synthetic-cluster",
        release_manifest_digest=digest,
        configuration_digest="b" * 64,
        deployment_catalog_digest=catalog_digest,
        enabled_workload_ids=selected,
        releases=[],
        steps=[],
        retained_owners=[],
        worker_builds=[
            dict(
                build_id="synthetic-current-build",
                release_manifest_digest=digest,
                configuration_digest="b" * 64,
                image_artifact_id="image:aep-backend",
            )
        ],
        rendered_resources=[
            dict(
                cluster_binding="synthetic-cluster",
                api_group="apps",
                kind="Deployment",
                namespace="control",
                name="synthetic-api",
                owner_instance_id="product",
                owner_kind="release",
                placement_step_id="core",
                api_version="apps/v1",
            )
        ],
        upgrade_from=None,
    )
    releases = {}
    for unit in active:
        kind = unit["release_profile"]
        key = None if kind is None else "product" if kind == "central" else unit["id"]
        operation = unit["id"] + "-operation" if kind == "lifecycle" else None
        attempt = "first-attempt" if kind == "lifecycle" else None
        site = "synthetic-site" if kind == "connector" else None
        step = dict(
            step_id=unit["id"],
            unit_id=unit["id"],
            phase=unit["phase"],
            needs=unit["needs"] + [need for need in unit["optional_needs"] if need in active_ids],
            postcondition_ids=unit["postconditions"][:],
            release_instance_id=key,
            workload_ids=[name for name in unit["workload_ids"] if name in selected],
            site_binding_id=site,
            operation_id=operation,
            attempt_id=attempt,
            build_id="synthetic-current-build" if unit["id"] == "workers" else None,
        )
        plan["steps"].append(step)
        if key is None or key in releases:
            continue
        namespace = (
            "control"
            if kind in {"central", "lifecycle"}
            else "site"
            if kind == "connector"
            else operator_namespaces.get(unit["id"], unit["namespace_role"])
        )
        releases[key] = dict(
            release_instance_id=key,
            chart_id=unit["chart_id"],
            profile=kind,
            cluster_binding="synthetic-cluster",
            namespace=namespace,
            release_name="synthetic-" + ("site-connector" if kind == "connector" else key),
            owner_id="synthetic-owner",
            delivery_owner="helm",
            delivery_owner_ref="synthetic-delivery-owner",
            mode="install",
            ownership_evidence_ref=None,
            source=dict(kind="release", artifact_id=unit["chart_id"]),
            values_digest="c" * 64,
            delivery_needs=[],
            site_binding_id=site,
            operation_id=operation,
            attempt_id=attempt,
            artifact_bindings={},
        )
    manifests = {digest: manifest}
    if mode == "coexist":
        old_digest = "d" * 64
        manifests[old_digest] = copy.deepcopy(manifest)
        manifest["upgrade_edges"] = [
            dict(
                from_release_manifest_digest=old_digest,
                from_data_version=1,
                to_data_version=1,
                ordered_unit_ids=["core", "workers"],
                migration_checksums=[],
                retained_build_policy="coexist",
                compatible_build_manifest_digests=[old_digest],
                rollback_policy="binary_only",
                qualification_ref="synthetic-only",
            )
        ]
        build = dict(
            build_id="synthetic-retained-build",
            release_manifest_digest=old_digest,
            configuration_digest="f" * 64,
            image_artifact_id="image:aep-backend",
        )
        plan["worker_builds"].append(build)
        plan["upgrade_from"] = dict(
            release_manifest_digest=old_digest,
            data_version=1,
            active_build_manifest_digests=[old_digest],
            rollback_requested=False,
            retained_worker_builds=[copy.deepcopy(build)],
        )
        worker = copy.deepcopy(next(row for row in plan["steps"] if row["unit_id"] == "workers"))
        worker.update(step_id="workers-old", build_id=build["build_id"])
        plan["steps"].append(worker)
        for step in plan["steps"]:
            if "workers" in step["needs"]:
                step["needs"].append("workers-old")
    steps = {row["step_id"]: row for row in plan["steps"]}
    for key, release in releases.items():
        owned = [row for row in steps.values() if row["release_instance_id"] == key]
        required = {
            family
            for step in owned
            for name in step["workload_ids"]
            for family in workloads[name]["artifact_ids"]
        } | {release["chart_id"]}
        release["artifact_bindings"] = {family: family for family in sorted(required)}
        needs = (
            ["installation-reservation"]
            if release["profile"] == "central"
            else ["delivery-bootstrap"]
            if key == "installation-reservation"
            else sorted({need for step in owned for need in step["needs"]})
        )
        release["delivery_needs"] = [
            dict(
                kind="postcondition",
                step_id=need,
                postcondition_id=steps[need]["postcondition_ids"][0],
            )
            for need in needs
        ]
    plan["releases"] = list(releases.values())
    services = copy.deepcopy(profile["spec"]["services"])
    integrations = copy.deepcopy(profile["spec"]["integration_profiles"])
    if mode == "optional":
        for server in ("grafana", "victoriametrics"):
            target = "synthetic-" + server
            services.append(
                dict(
                    binding_id=target,
                    kind="telemetry",
                    endpoint="https://" + server + ".example.invalid",
                    secret_refs=[
                        dict(
                            namespace_ref="integrations",
                            secret_name=target,
                            key="token",
                            consumer_id=target,
                        )
                    ],
                    scope_profile_id=target + "-scope",
                    capability_profile_id=target + "-capability",
                    residency="synthetic-region",
                )
            )
            integrations.append(
                dict(
                    profile_id=target,
                    binding_id=target,
                    transport="streamable_http",
                    protocol_revision="synthetic-only",
                    auth_profile="service_api_key",
                    tool_schema_digest="a" * 64,
                    allowed_read_tools=["read"],
                    writer_route_id=None,
                    source_allowlist=[target],
                    max_entitlement_age_seconds=60,
                    max_concurrency=1,
                    deadline_seconds=10,
                    mcp_server_id=server,
                    tool_definition_ids=[server + "#read"],
                    connection_id=target + "-connection",
                    authentication_profile_id=target + "-authentication",
                    identity_binding=dict(
                        identity_id=target + "-identity", generation=1, intent_digest="a" * 64
                    ),
                    telemetry_query_policy=dict(
                        source_ids=[target],
                        signals=["metrics"],
                        datasource_uids=[target],
                        query_profile_id="synthetic-bounded-query",
                        selector_policy_id="synthetic-target-only",
                        max_window_seconds=60,
                        max_series=100,
                        max_result_bytes=1000,
                        max_scanned_bytes=1000,
                        max_query_cost_units=1,
                        min_step_seconds=10,
                        max_concurrency=1,
                        deadline_seconds=10,
                        fallback="none",
                    ),
                )
            )
    return dict(
        plan=plan,
        manifests=manifests,
        selection=dict(
            release_owners={
                key: {
                    name: row[name]
                    for name in (
                        "cluster_binding",
                        "namespace",
                        "release_name",
                        "delivery_owner",
                        "delivery_owner_ref",
                    )
                }
                for key, row in releases.items()
            },
            services=services,
            integration_profiles=integrations,
            installation=installation,
            namespace_bindings={
                role: role
                for role in ["control", "integrations", "data", "temporal", "observability"]
            },
            observability_mode="self_hosted" if mode == "self_hosted" else "external",
            configuration_digest="b" * 64,
        ),
        observed_resources=[],
    )


def _select(rows, key):
    matches = [
        row
        for row in rows
        if key
        in tuple(
            row.get(field)
            for field in (
                "step_id",
                "release_instance_id",
                "build_id",
                "owner_instance_id",
                "artifact_id",
                "unit_id",
                "id",
            )
        )
    ]
    if len(matches) != 1:
        raise ValueError("Ambiguous or missing deployment fixture selector")
    return matches[0]


def apply_patches(context, patches):
    """Select exact semantic owners; ambiguous identifiers fail closed."""
    for patch in patches:
        value = context
        for part in patch["path"][:-1]:
            value = (
                _select(value, part)
                if isinstance(value, list) and isinstance(part, str)
                else value[part]
            )
        key = patch["path"][-1]
        if patch["op"] == "remove":
            if isinstance(value, list) and isinstance(key, str):
                value.remove(_select(value, key))
            else:
                del value[key]
        elif patch["op"] == "append":
            value[key].append(copy.deepcopy(patch["value"]))
        elif patch["op"] == "replace":
            value[key] = copy.deepcopy(patch["value"])
        else:
            raise ValueError("Unknown deployment fixture patch operation")
