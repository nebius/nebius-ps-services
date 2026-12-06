"""Structural compiler cases use unsigned fixtures, never runtime qualification."""

import copy
import hashlib
import importlib
import json
from pathlib import Path

import pytest

CONTRACTS = Path(__file__).resolve().parents[3] / "docs/contracts"


def digest(content):
    return hashlib.sha256(content).hexdigest()


def encoded(value):
    return json.dumps(value).encode()


def candidates(*, self_hosted=False):
    fixtures = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    values = {item["name"]: item["value"] for item in fixtures}
    profile = values["DeploymentProfile-valid"]
    profile["spec"]["namespace_bindings"] = {
        key: "fixture-" + key for key in profile["spec"]["namespace_bindings"]
    }
    manifest = values["ReleaseManifest-valid"]
    packaging = json.loads((CONTRACTS / "packaging.json").read_bytes())
    deployment = json.loads((CONTRACTS / "deployment.json").read_bytes())
    manifest["selected_workload_ids"] = [
        row["id"] for row in packaging["workloads"] if row["id"] != "cnpg-field-gap"
    ]
    if self_hosted:
        profile["spec"]["observability"].update(
            mode="self_hosted",
            self_hosted_bundle={
                "profile_id": "vm-loki-tempo-grafana-ha",
                "target_cluster_binding_id": "cluster",
                "object_storage_binding_id": "storage",
                "release_profile_id": "release",
                "failure_domain_profile_id": "domains",
                "retention_days": {"metrics": 30, "logs": 14, "traces": 7},
                "kafka_retention_hours": 24,
                "rpo_seconds": 0,
                "rto_seconds": 60,
            },
        )
        profile["spec"]["installation"]["operators"].append(
            dict(
                unit_id="kafka-operator",
                mode="reuse",
                namespace="kafka-system",
                release_name="kafka",
                owner_id="platform",
                watch_namespace_refs=["observability"],
            )
        )
    return profile, manifest, packaging, deployment


def inputs(profile, manifest, packaging, deployment):
    packaging_bytes, deployment_bytes = encoded(packaging), encoded(deployment)
    manifest["packaging_catalog_digest"] = digest(packaging_bytes)
    manifest["deployment_catalog_digest"] = digest(deployment_bytes)
    manifest["configuration_schema_digest"] = digest(
        (CONTRACTS / "schemas/domain.schema.json").read_bytes()
    )
    manifest_bytes = encoded(manifest)
    profile["spec"]["release_manifest_digest"] = digest(manifest_bytes)
    return dict(
        profile=profile,
        raw_manifest=manifest_bytes,
        packaging_catalog_bytes=packaging_bytes,
        deployment_catalog_bytes=deployment_bytes,
    )


def compile_selection(**kwargs):
    return importlib.import_module("aep_deployment.instance_bindings").compile_selection(**kwargs)


@pytest.mark.parametrize("self_hosted", [False, True])
def test_derives_closed_ordered_selection_without_qualifying_unsigned_inputs(self_hosted):
    data = candidates(self_hosted=self_hosted)
    request = inputs(*data)
    before = copy.deepcopy(request)
    result = compile_selection(**request)
    assert request == before
    expected = {
        w["id"]
        for w in data[2]["workloads"]
        if w["condition"] == "baseline" or self_hosted and w["condition"] == "self_hosted"
    }
    assert result.enabled_workload_ids == tuple(sorted(expected))
    assert result.authenticated is False
    assert result.qualified_for_apply is False
    assert result.qualified_for_runtime is False
    assert result.release_manifest_sha256 == digest(request["raw_manifest"])
    assert result.deployment_catalog_sha256 == digest(request["deployment_catalog_bytes"])
    assert result.packaging_catalog_sha256 == digest(request["packaging_catalog_bytes"])
    assert result.configuration_digest == request["profile"]["spec"]["configuration_digest"]
    assert result.profile_sha256 != result.configuration_digest
    recipes = {unit["id"]: unit for unit in result.recipes}
    assert {"bootstrap-pull-credentials", "credentials", "activation"} <= recipes.keys()
    visited = set()
    for unit in result.recipes:
        assert set(unit["needs"]) <= visited
        assert "optional_needs" not in unit
        assert set(unit["workload_ids"]) <= expected
        visited.add(unit["id"])
    assert ("grafana" in recipes) == self_hosted
    assert ("traces" in recipes["otel-node"]["needs"]) == self_hosted
    assert compile_selection(**request) == result
    request["profile"]["metadata"]["owner"] = "changed"
    assert result == compile_selection(**before)
    with pytest.raises(TypeError):
        result.recipes[0]["id"] = "changed"


@pytest.mark.parametrize(
    "case",
    [
        "unknown_optional",
        "duplicate_optional",
        "backend_in_external",
        "excluded",
        "missing_decoder",
        "missing_connector",
        "missing_site",
        "extra_site",
        "duplicate_site",
        "site_collision",
        "missing_operator",
        "duplicate_operator",
        "operator_collision",
        "invalid_watch",
        "missing_watch",
        "barman_namespace",
        "invalid_namespace",
        "shared_namespace",
        "missing_workload",
        "unknown_inventory",
        "duplicate_unit",
        "duplicate_workload",
        "missing_recipe",
        "unknown_recipe_workload",
        "dangling",
        "cycle",
        "backward",
        "inactive_required",
        "runtime_owner",
        "chart_owner",
    ],
)
def test_rejects_inconsistent_selection_and_recipe_inputs(case):
    profile, manifest, packaging, deployment = data = candidates()
    # Every mutation begins from an accepted candidate, preventing vacuous rejection.
    compile_selection(**inputs(*data))
    settings = profile["spec"]["installation"]
    units = {row["id"]: row for row in deployment["units"]}
    site = dict(
        site_binding_id="site", cluster_binding="remote", namespace="site", release_name="site"
    )
    if case in {"unknown_optional", "backend_in_external", "excluded"}:
        settings["enabled_optional_workload_ids"] = [
            {
                "unknown_optional": "unknown",
                "backend_in_external": "grafana",
                "excluded": "cnpg-field-gap",
            }[case]
        ]
    elif case == "duplicate_optional":
        settings["enabled_optional_workload_ids"] = ["grafana-mcp"] * 2
    elif case in {"missing_decoder", "missing_connector"}:
        settings["enabled_optional_workload_ids"] = [
            "temporal-ui" if case == "missing_decoder" else "site-gateway"
        ]
    elif case in {"missing_site", "duplicate_site", "site_collision"}:
        settings["enabled_optional_workload_ids"] = ["site-gateway", "site-connector"]
        if case != "missing_site":
            other = (
                {**site, "release_name": "other"}
                if case == "duplicate_site"
                else {**site, "site_binding_id": "other"}
            )
            settings["kubernetes_sites"] = [site, other]
    elif case == "extra_site":
        settings["kubernetes_sites"] = [site]
    elif case == "missing_operator":
        settings["operators"].pop()
    elif case == "duplicate_operator":
        settings["operators"].append({**settings["operators"][0], "release_name": "other"})
    elif case == "operator_collision":
        settings["operators"][2]["release_name"] = "cnpg"
    elif case == "invalid_watch":
        settings["operators"][1]["watch_namespace_refs"].append("unknown")
    elif case == "missing_watch":
        settings["operators"][1]["watch_namespace_refs"].remove("temporal")
    elif case == "barman_namespace":
        settings["operators"][2]["namespace"] = "different"
    elif case == "invalid_namespace":
        profile["spec"]["namespace_bindings"]["control"] = "INVALID"
    elif case == "shared_namespace":
        profile["spec"]["namespace_bindings"]["control"] = profile["spec"]["namespace_bindings"][
            "data"
        ]
    elif case == "missing_workload":
        manifest["selected_workload_ids"].remove("runner")
    elif case == "unknown_inventory":
        manifest["selected_workload_ids"].append("unknown")
    elif case == "duplicate_unit":
        deployment["units"].append({**units["core"], "postconditions": ["other"]})
    elif case == "duplicate_workload":
        packaging["workloads"].append({**packaging["workloads"][0], "entrypoint": "other"})
    elif case == "missing_recipe":
        units["runtime-content"]["workload_ids"].remove("runner")
    elif case == "unknown_recipe_workload":
        units["core"]["workload_ids"].append("unknown")
    elif case == "dangling":
        units["foundation"]["needs"].append("absent")
    elif case == "cycle":
        units["installer"]["needs"].append("platform")
        units["platform"]["needs"].append("installer")
    elif case == "backward":
        units["platform"]["needs"].append("foundation")
    elif case == "inactive_required":
        units["otel-node"]["needs"].append("grafana")
    elif case == "runtime_owner":
        units["runtime-content"]["namespace_role"] = "data"
    elif case == "chart_owner":
        workload = next(row for row in packaging["workloads"] if row["id"] == "api")
        workload["chart_id"] = "chart:temporal"
        workload["artifact_ids"].append("chart:temporal")
    errors = {
        **dict.fromkeys(
            (
                "unknown_optional",
                "duplicate_optional",
                "backend_in_external",
                "excluded",
                "shared_namespace",
            ),
            "selection_profile",
        ),
        **dict.fromkeys(("missing_decoder", "missing_connector"), "selection_partner"),
        **dict.fromkeys(("missing_site", "extra_site"), "selection_site"),
        **dict.fromkeys(
            ("duplicate_site", "duplicate_operator", "duplicate_unit", "duplicate_workload"),
            "selection_duplicate",
        ),
        **dict.fromkeys(
            ("site_collision", "operator_collision", "invalid_watch"), "selection_namespace"
        ),
        "missing_watch": "selection_operator_watch",
        **dict.fromkeys(("missing_workload", "unknown_inventory"), "selection_inventory"),
        **dict.fromkeys(("missing_recipe", "unknown_recipe_workload"), "selection_coverage"),
        "dangling": "selection_prerequisite",
        "inactive_required": "selection_unit_dependency",
        "missing_operator": "selection_operator",
        "barman_namespace": "selection_operator_namespace",
        "invalid_namespace": "selection_profile",
        "cycle": "selection_cycle",
        "backward": "selection_phase",
        "runtime_owner": "selection_runtime_owner",
        "chart_owner": "selection_chart_owner",
    }
    with pytest.raises(ValueError, match=f"^{errors[case]}$"):
        compile_selection(**inputs(*data))


@pytest.mark.parametrize(
    "field", ["raw_manifest", "packaging_catalog_bytes", "deployment_catalog_bytes"]
)
def test_identity_binds_exact_bytes(field):
    request = inputs(*candidates())
    request[field] += b" "
    with pytest.raises(ValueError, match="selection_digest"):
        compile_selection(**request)


def test_explicit_options_and_two_sites_preserve_recipe_level_boundary():
    data = candidates()
    from tests.unit.test_workload_selection import diagnostic

    for server in ("grafana", "victoriametrics"):
        diagnostic({"profile": data[0]}, server)
    settings = data[0]["spec"]["installation"]
    settings["enabled_optional_workload_ids"] = [
        "temporal-ui",
        "codec-decoder",
        "site-gateway",
        "site-connector",
        "grafana-mcp",
        "victoriametrics-mcp",
        "observability-resources",
    ]
    settings["kubernetes_sites"] = [
        dict(site_binding_id=name, cluster_binding=name, namespace="site", release_name="site")
        for name in ("site-one", "site-two")
    ]
    result = compile_selection(**inputs(*data))
    assert set(settings["enabled_optional_workload_ids"]) <= set(result.enabled_workload_ids)
    assert len([r for r in result.recipes if r["id"] == "site-connector"]) == 1
    # Selection never fabricates concrete target/site/worker instances.
    assert not hasattr(result, "instances")
    for rows in (data[2]["workloads"], data[3]["units"], settings["operators"]):
        rows.reverse()
    reordered = compile_selection(**inputs(*data))
    assert reordered.recipes == result.recipes
    assert reordered.enabled_workload_ids == result.enabled_workload_ids
    assert reordered.profile_sha256 != result.profile_sha256


def test_omitted_observability_mode_uses_declared_external_default():
    data = candidates()
    del data[0]["spec"]["observability"]["mode"]
    result = compile_selection(**inputs(*data))
    assert "grafana" not in result.enabled_workload_ids


@pytest.mark.parametrize(
    "case",
    ["missing_kafka", "missing_observability_watch", "missing_kafka_watch", "partial_inventory"],
)
def test_self_hosted_requires_complete_bundle_and_operator_scopes(case):
    data = candidates(self_hosted=True)
    compile_selection(**inputs(*data))
    operators = data[0]["spec"]["installation"]["operators"]
    if case == "missing_kafka":
        operators.pop()
    elif case == "missing_observability_watch":
        operators[1]["watch_namespace_refs"].remove("observability")
    elif case == "missing_kafka_watch":
        operators[-1]["watch_namespace_refs"] = []
    else:
        data[1]["selected_workload_ids"].remove("logs")
    with pytest.raises(ValueError):
        compile_selection(**inputs(*data))


def test_profile_and_byte_resource_limits_reject_before_compilation():
    request = inputs(*candidates())
    request["profile"]["cycle"] = request["profile"]
    with pytest.raises(ValueError, match="selection_json_limit"):
        compile_selection(**request)
    request = inputs(*candidates())
    request["packaging_catalog_bytes"] = b" " * (1024 * 1024 + 1)
    with pytest.raises(ValueError, match="selection_bytes"):
        compile_selection(**request)


@pytest.mark.parametrize(
    "content",
    [b'{"secret":"marker","secret":2}', b'{"x":NaN}', b"[]", b'"\xff"', b"[" * 70 + b"]" * 70],
)
def test_malformed_json_is_rejected_without_input_diagnostics(content):
    request = inputs(*candidates())
    request["raw_manifest"] = content
    with pytest.raises(ValueError) as caught:
        compile_selection(**request)
    assert "marker" not in str(caught.value)
    assert caught.value.__suppress_context__ or caught.value.__context__ is None


def test_packaged_schemas_match_canonical_sources():
    module = importlib.import_module("aep_deployment.instance_bindings")
    for name in ("domain", "packaging", "deployment"):
        assert (module.DATA / f"{name}.schema.json").read_bytes() == (
            CONTRACTS / f"schemas/{name}.schema.json"
        ).read_bytes()
