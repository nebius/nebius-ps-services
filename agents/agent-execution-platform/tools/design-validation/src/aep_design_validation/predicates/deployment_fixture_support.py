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
    plan = dict(
        schema_version=1,
        deployment_id="synthetic",
        cluster_binding="synthetic-cluster",
        release_manifest_digest=digest,
        configuration_digest="b" * 64,
        deployment_catalog_digest=catalog_digest,
        enabled_workload_ids=selected,
        instances=[],
        rendered_resources=[],
        upgrade_from=None,
    )
    active = [
        u
        for u in catalog["units"]
        if not u["workload_ids"] or set(selected) & set(u["workload_ids"])
    ]
    active_ids = {u["id"] for u in active}
    workloads = {w["id"]: w for w in packaging["workloads"]}
    for unit in active:
        families = {
            a for w in unit["workload_ids"] if w in selected for a in workloads[w]["artifact_ids"]
        }
        helm = unit["kind"] in {"release", "job"}
        instance = dict(
            instance_id=unit["id"],
            unit_id=unit["id"],
            mode="install" if helm or unit["kind"] == "credential" else "reference",
            cluster_binding="synthetic-cluster",
            namespace=unit["namespace_role"].replace("_", "-")
            if unit["namespace_role"] != "none"
            else "",
            release_name="synthetic-" + unit["id"] if helm else "",
            owner_id="synthetic-owner",
            ownership_evidence_ref=None,
            site_binding_id="synthetic-site" if unit["id"] == "site-connector" else None,
            configuration_digest="b" * 64,
            build_id="synthetic-current-build" if unit["id"] == "workers" else None,
            release_manifest_digest=digest,
            artifact_bindings={f: f for f in sorted(families)},
            values_digest="c" * 64 if helm else None,
            needs=unit["needs"] + [n for n in unit["optional_needs"] if n in active_ids],
            postcondition_ids=unit["postconditions"][:],
        )
        plan["instances"].append(instance)
    # Representative resource identity only, not rendered output from nonexistent charts.
    plan["rendered_resources"] = [
        dict(
            cluster_binding="synthetic-cluster",
            api_group="apps",
            kind="Deployment",
            namespace="control",
            name="synthetic-api",
            owner_instance_id="core",
        )
    ]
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
        plan["upgrade_from"] = dict(
            release_manifest_digest=old_digest,
            data_version=1,
            active_build_manifest_digests=[old_digest],
            rollback_requested=False,
        )
        worker = copy.deepcopy(next(i for i in plan["instances"] if i["unit_id"] == "workers"))
        worker.update(
            instance_id="workers-old",
            release_name="synthetic-workers-old",
            release_manifest_digest=old_digest,
            configuration_digest="f" * 64,
            values_digest="e" * 64,
            build_id="synthetic-retained-build",
        )
        plan["instances"].append(worker)
        plan["upgrade_from"]["retained_worker_instances"] = [copy.deepcopy(worker)]
        for instance in plan["instances"]:
            if "workers" in instance["needs"]:
                instance["needs"].append("workers-old")
    operator_ids = ["certificates", "cnpg", "barman"]
    if mode == "self_hosted":
        operator_ids.append("kafka-operator")
    namespaces = {
        "certificates": "certificate-operator",
        "cnpg": "cnpg-operator",
        "barman": "cnpg-operator",
        "kafka-operator": "kafka-operator",
    }
    installation = dict(
        operators=[
            dict(
                unit_id=u,
                mode="install",
                namespace=namespaces[u],
                release_name="synthetic-" + u,
                owner_id="synthetic-owner",
                watch_namespace_refs=["data", "temporal", "observability"],
            )
            for u in operator_ids
        ],
        enabled_optional_workload_ids=[
            w["id"]
            for w in packaging["workloads"]
            if w["id"] in selected and w["condition"] not in {"baseline", "self_hosted"}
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


def apply_patches(context, patches):
    """Use keyed instance/artifact selectors so fixtures survive catalog reordering."""
    for patch in patches:
        value = context
        for part in patch["path"][:-1]:
            if isinstance(value, list) and isinstance(part, str):
                value = next(
                    v
                    for v in value
                    if part
                    in (v.get("instance_id"), v.get("artifact_id"), v.get("unit_id"), v.get("id"))
                )
            else:
                value = value[part]
        key = patch["path"][-1]
        if patch["op"] == "remove":
            if isinstance(value, list) and isinstance(key, str):
                value[:] = [
                    v for v in value if key not in (v.get("instance_id"), v.get("artifact_id"))
                ]
            else:
                del value[key]
        elif patch["op"] == "append":
            value[key].append(copy.deepcopy(patch["value"]))
        elif patch["op"] == "replace":
            value[key] = copy.deepcopy(patch["value"])
        else:
            raise ValueError("Unknown deployment fixture patch operation")
