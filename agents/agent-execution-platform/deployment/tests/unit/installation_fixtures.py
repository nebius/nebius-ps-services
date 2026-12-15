"""Current installation fixtures derived from preserved unsigned historical inputs."""

import copy
import hashlib
import json
from pathlib import Path

from aep_deployment.instance_bindings import compile_selection

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "docs/contracts"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fixture(*, sites=False, self_hosted=False, optional=False, compile_values=True):
    values = {
        row["name"]: row["value"]
        for row in json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    }
    profile = values["DeploymentProfile-valid"]
    spec = profile["spec"]
    spec["namespace_bindings"] = {key: "fixture-" + key for key in spec["namespace_bindings"]}
    packaging = (CONTRACTS / "packaging.json").read_bytes()
    deployment = (CONTRACTS / "deployment.json").read_bytes()
    manifest = json.loads(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    predecessor_charts = {
        a["id"]
        for a in json.loads(packaging)["artifacts"]
        if a["kind"] == "chart" and a["origin"] == "first_party"
    }
    assert predecessor_charts == {"chart:aep"}
    chart = copy.deepcopy(
        next(a for a in manifest["artifacts"] if a["catalog_id"] == "chart:aep-core")
    )
    chart.update(
        artifact_id="chart:aep",
        catalog_id="chart:aep",
        name="aep",
        repository="fixtures.example.invalid/artifacts/aep",
    )
    manifest["artifacts"] = [
        a
        for a in manifest["artifacts"]
        if not (a["kind"] == "chart" and a["origin"] == "first_party")
    ]
    manifest["artifacts"].append(chart)
    # Current unsigned blueprint only. Preserve the historical manifest input;
    # the genuine signed fixture later supplies exact ordinary-wheel manifests.
    schema = next(a for a in manifest["artifacts"] if a["catalog_id"] == "schema:aep-schema")
    backend = next(a for a in manifest["artifacts"] if a["catalog_id"] == "image:aep-backend")
    # The current unsigned blueprint declares the selected verifier dependency;
    # the historical signed source manifest remains byte-for-byte unchanged.
    backend["dependencies"].append("tool:aep-installer-toolchain")
    for domain in ("knowledge", "memory"):
        artifact = copy.deepcopy(schema)
        identifier = "schema:aep-" + domain + "-schema"
        artifact.update(
            artifact_id=identifier,
            catalog_id=identifier,
            name="aep-" + domain + "-schema",
            dependencies=["wheel:aep-python"],
            repository="https://example.invalid/" + domain + "-schema",
        )
        manifest["artifacts"].append(artifact)
        if identifier not in backend["dependencies"]:
            backend["dependencies"].append(identifier)
    manifest.update(
        packaging_catalog_digest=digest(packaging),
        deployment_catalog_digest=digest(deployment),
        configuration_schema_digest=digest((CONTRACTS / "schemas/domain.schema.json").read_bytes()),
    )
    if sites:
        spec["installation"]["enabled_optional_workload_ids"] = ["site-gateway", "site-connector"]
        spec["installation"]["kubernetes_sites"] = [
            dict(
                site_binding_id="site-" + str(index),
                cluster_binding="remote-" + str(index),
                namespace="connector",
                release_name="connector",
            )
            for index in (1, 2)
        ]
    workloads = json.loads(packaging)["workloads"]
    if optional:
        from tests.unit.test_workload_selection import diagnostic

        for server in ("grafana", "victoriametrics"):
            diagnostic({"profile": profile}, server)
        spec["installation"]["enabled_optional_workload_ids"].extend(
            row["id"]
            for row in workloads
            if row["condition"] not in {"baseline", "self_hosted", "cnpg_field_gap", "sites"}
        )
    if self_hosted:
        spec["observability"].update(
            mode="self_hosted",
            self_hosted_bundle=dict(
                profile_id="vm-loki-tempo-grafana-ha",
                target_cluster_binding_id="cluster",
                object_storage_binding_id="storage",
                release_profile_id="release",
                failure_domain_profile_id="domains",
                retention_days=dict(metrics=30, logs=14, traces=7),
                kafka_retention_hours=24,
                rpo_seconds=0,
                rto_seconds=60,
            ),
        )
        spec["installation"]["operators"].append(
            dict(
                unit_id="kafka-operator",
                mode="reuse",
                namespace="kafka-system",
                release_name="kafka",
                owner_id="platform",
                watch_namespace_refs=["observability"],
            )
        )
    manifest["selected_workload_ids"] = sorted(
        {
            row["id"]
            for row in workloads
            if row["condition"] == "baseline" or self_hosted and row["condition"] == "self_hosted"
        }
        | set(spec["installation"]["enabled_optional_workload_ids"])
    )
    raw_manifest = json.dumps(manifest).encode()
    spec["release_manifest_digest"] = digest(raw_manifest)
    request = dict(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging,
        deployment_catalog_bytes=deployment,
    )
    selected = compile_selection(**request)
    recipes = {row["id"]: row for row in selected.recipes}
    steps, releases = [], {}
    for recipe in selected.recipes:
        unit = recipe["id"]
        targets = spec["installation"]["kubernetes_sites"] if unit == "site-connector" else [None]
        for target in targets:
            key = unit + (":" + target["site_binding_id"] if target else "")
            kind = recipe["release_profile"]
            release_key = (
                None if kind is None else ("product" if kind == "central" else key + "-release")
            )
            operation = key + "-operation" if kind == "lifecycle" else None
            attempt = "attempt-one" if kind == "lifecycle" else None
            site = target["site_binding_id"] if target else None
            steps.append(
                dict(
                    step_id=key,
                    unit_id=unit,
                    phase=recipe["phase"],
                    needs=[],
                    postcondition_ids=list(recipe["postconditions"]),
                    release_instance_id=release_key,
                    workload_ids=list(recipe["workload_ids"]),
                    site_binding_id=site,
                    operation_id=operation,
                    attempt_id=attempt,
                    build_id="candidate-build" if unit == "workers" else None,
                )
            )
            if release_key is None or release_key in releases:
                continue
            release = dict(
                release_instance_id=release_key,
                chart_id=recipe["chart_id"],
                profile=kind,
                cluster_binding=spec["cluster_binding"],
                namespace=spec["namespace_bindings"]["control"]
                if kind in {"central", "lifecycle"}
                else spec["namespace_bindings"].get(recipe["namespace_role"], ""),
                release_name=release_key.replace(":", "-"),
                owner_id=profile["metadata"]["owner"],
                delivery_owner="helm",
                delivery_owner_ref="synthetic-installation-owner",
                mode="install",
                ownership_evidence_ref=None,
                source=dict(kind="release", artifact_id=recipe["chart_id"]),
                values_digest="0" * 64,
                delivery_needs=[],
                site_binding_id=site,
                operation_id=operation,
                attempt_id=attempt,
                artifact_bindings={},
            )
            if recipe["owner"] == "platform":
                operator = next(
                    row for row in spec["installation"]["operators"] if row["unit_id"] == unit
                )
                release.update(
                    {
                        name: operator[name]
                        for name in ("mode", "namespace", "release_name", "owner_id")
                    }
                )
                if release["mode"] == "reuse":
                    release["ownership_evidence_ref"] = "synthetic-observation"
            if target:
                release.update(
                    {
                        name: target[name]
                        for name in ("cluster_binding", "namespace", "release_name")
                    }
                )
            releases[release_key] = release
    expand_dependencies(steps, recipes)
    values_by_release = {}
    for key, release in releases.items():
        owned = [step for step in steps if step["release_instance_id"] == key]
        workload_ids = {name for step in owned for name in step["workload_ids"]}
        required = {
            family
            for workload in workloads
            if workload["id"] in workload_ids
            for family in workload["artifact_ids"]
        } | {release["chart_id"]}
        for family in required:
            artifacts = [
                a["artifact_id"] for a in manifest["artifacts"] if a["catalog_id"] == family
            ]
            assert len(artifacts) == 1, family
            release["artifact_bindings"][family] = artifacts[0]
        release["source"]["artifact_id"] = release["artifact_bindings"][release["chart_id"]]
        prerequisites = (
            ["installation-reservation"]
            if release["profile"] == "central"
            else ["delivery-bootstrap"]
            if owned[0]["unit_id"] == "installation-reservation"
            else sorted({need for step in owned for need in step["needs"]})
        )
        release["delivery_needs"] = [
            dict(
                kind="postcondition",
                step_id=need,
                postcondition_id=next(step for step in steps if step["step_id"] == need)[
                    "postcondition_ids"
                ][0],
            )
            for need in prerequisites
        ]
        values = json.dumps(
            dict(profile=release["profile"], release_instance_id=key), sort_keys=True
        ).encode()
        values_by_release[key] = values
        release["values_digest"] = digest(values)
    image = next(
        a["artifact_id"] for a in manifest["artifacts"] if a["catalog_id"] == "image:aep-backend"
    )
    builds = [
        dict(
            build_id="candidate-build",
            release_manifest_digest=digest(raw_manifest),
            configuration_digest=spec["configuration_digest"],
            image_artifact_id=image,
        )
    ]
    plan = dict(
        schema_version=1,
        deployment_id=profile["metadata"]["name"],
        owner_id=profile["metadata"]["owner"],
        cluster_binding=spec["cluster_binding"],
        release_manifest_digest=digest(raw_manifest),
        configuration_digest=spec["configuration_digest"],
        deployment_catalog_digest=digest(deployment),
        enabled_workload_ids=list(selected.enabled_workload_ids),
        releases=list(releases.values()),
        steps=steps,
        worker_builds=copy.deepcopy(builds),
        retained_owners=[],
        rendered_resources=[],
        upgrade_from=None,
    )
    request.update(
        plan=plan,
        values_by_release=values_by_release,
        candidate_worker_builds=builds,
        retained_worker_builds=[],
        retained_manifest_bytes={},
        expected_release_owners={key: owner_binding(row) for key, row in releases.items()},
    )
    if compile_values:
        refresh_values(request, allow_unassembled=self_hosted or optional)
    return request


def owner_binding(release):
    return {
        name: release[name]
        for name in (
            "cluster_binding",
            "namespace",
            "release_name",
            "delivery_owner",
            "delivery_owner_ref",
        )
    }


def expand_dependencies(steps, recipes):
    for step in steps:
        step["needs"] = sorted(
            other["step_id"]
            for other in steps
            if other["unit_id"] in recipes[step["unit_id"]]["needs"]
        )


def refresh_values(request, *, allow_unassembled=False):
    """Compile current values; unassembled optional fixtures are structural-only."""
    from tests.unit.product_chart_fixtures import product_request

    from aep_deployment.product_chart import compile_product_values

    for release in request["plan"]["releases"]:
        if release["profile"] == "upstream":
            continue
        key = release["release_instance_id"]
        try:
            result = compile_product_values(**product_request(request, key))
        except ValueError as exc:
            if allow_unassembled and str(exc) == "product_resource_contract_unavailable":
                # Explicit unavailable values ensure candidate binding cannot turn
                # structural coverage into a claim of complete rendering.
                request["values_by_release"][key] = b"{}"
                release["values_digest"] = digest(b"{}")
                continue
            raise
        request["values_by_release"][key] = result.canonical_bytes
        release["values_digest"] = result.sha256
