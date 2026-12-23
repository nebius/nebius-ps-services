"""Current release/custody edge controls; historical fixtures stay independently bound."""

import copy
import json
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError
from tests.unit.test_installation_resource_ownership import (
    freeze,
    observation,
    request,
    retained_namespace,
)

from aep_deployment.plan import normalize_owned_resources


def rejected(value, code):
    with pytest.raises(ValueError, match="^" + code + "$") as error:
        normalize_owned_resources(**freeze(value))
    assert type(error.value) is ValueError


def observed_request():
    value = request()
    value["observations"] = dict(
        cluster_binding="cluster",
        observed_resources=[observation()],
        api_capabilities=[],
        schema_digests=[],
    )
    return value


@pytest.mark.parametrize("suffix", ["", "-one"])
@pytest.mark.parametrize("role", ["control", "integrations", "data", "temporal", "observability"])
def test_dynamic_namespaces_are_reserved_without_namespace_render(suffix, role):
    value = request()
    namespace = value["profile"]["spec"]["project_execution"]["namespace_prefix"] + suffix
    value["profile"]["spec"]["namespace_bindings"][role] = namespace
    rejected(value, "resource_scope")


@pytest.mark.parametrize("owner_id", ["unknown", "platform"])
def test_empty_list_still_requires_an_authorized_selected_owner(owner_id):
    value = request()
    value["rendered"]["objects"] = [
        dict(owner_instance_id=owner_id, object=dict(apiVersion="v1", kind="List", items=[]))
    ]
    rejected(value, "schema")


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("duplicate_release", "resource_identity"),
        ("duplicate_observation", "resource_identity"),
        ("foreign_envelope", "resource_scope"),
        ("foreign_observation_target", "resource_scope"),
        ("extra_observation_field", "schema"),
        ("missing_observation_uid", "schema"),
        ("unknown_render_owner", "schema"),
        ("extra_render_field", "schema"),
        ("wrong_deployment", "resource_ownership"),
        ("owner_reference", "schema"),
    ],
)
def test_malformed_or_conflicting_inputs_fail_closed(mutation, code):
    value = observed_request()
    if mutation == "duplicate_release":
        value["releases"].append(copy.deepcopy(value["releases"][0]))
    elif mutation == "duplicate_observation":
        value["observations"]["observed_resources"].append(
            copy.deepcopy(value["observations"]["observed_resources"][0])
        )
    elif mutation == "foreign_envelope":
        value["observations"]["cluster_binding"] = "foreign"
    elif mutation == "foreign_observation_target":
        value["observations"]["observed_resources"][0]["cluster_binding"] = "foreign"
    elif mutation == "extra_observation_field":
        value["observations"]["observed_resources"][0]["unexpected"] = True
    elif mutation == "missing_observation_uid":
        del value["observations"]["observed_resources"][0]["resource_uid"]
    elif mutation == "unknown_render_owner":
        value["rendered"]["objects"][0]["owner_instance_id"] = "unknown"
    elif mutation == "extra_render_field":
        value["rendered"]["objects"][0]["trusted"] = True
    elif mutation == "wrong_deployment":
        value["deployment_id"] = "foreign"
    else:
        value["releases"][0]["mode"] = "reference"
    rejected(value, code)


@pytest.mark.parametrize(
    "shape,code", [("depth", "json_limit"), ("bytes", "json_limit"), ("nonfinite", "json_shape")]
)
def test_render_payload_is_bounded_even_when_not_used_for_identity(shape, code):
    value = request()
    obj = value["rendered"]["objects"][0]["object"]
    if shape == "depth":
        child = {}
        obj["unused"] = child
        for _ in range(33):
            child["next"] = {}
            child = child["next"]
    elif shape == "bytes":
        obj["unused"] = "x" * (1024 * 1024 + 1)
    else:
        obj["unused"] = float("nan")
    rejected(value, code)


def test_cyclic_list_is_rejected_without_recursion_failure():
    value = freeze(request())
    obj = dict(apiVersion="v1", kind="List")
    obj["items"] = (obj,)
    value["rendered"]["objects"] = (dict(owner_instance_id="product", object=obj),)
    with pytest.raises(ValueError, match="^json_shape$"):
        normalize_owned_resources(**value)


@pytest.mark.parametrize("role", ["control", "integrations", "data", "temporal", "observability"])
def test_each_static_namespace_requires_separate_retained_custody(role):
    value, key = retained_namespace()
    key["name"] = role
    value["retained_owners"][0]["resource_keys"] = [copy.deepcopy(key)]
    value["rendered"]["objects"][0]["object"]["metadata"]["name"] = role
    value["cluster_owners"] = {tuple(key.values()): "bootstrap"}
    result = normalize_owned_resources(**freeze(value))
    assert dict(result[0]) == dict(key, owner_instance_id="bootstrap", owner_kind="retained")


@pytest.mark.parametrize(
    "case,code",
    [
        ("unlisted-grant", "resource_ownership"),
        ("chart-grant", "resource_ownership"),
        ("unrelated-object", "resource_ownership"),
        ("foreign-namespace", "resource_scope"),
        ("foreign-owner", "resource_ownership"),
    ],
)
def test_retained_namespace_custody_cannot_expand_through_grants(case, code):
    value, key = retained_namespace()
    if case == "unlisted-grant":
        value["cluster_owners"][("cluster", "", "Namespace", "", "data")] = "bootstrap"
    elif case == "chart-grant":
        value["cluster_owners"][tuple(key.values())] = "product"
    elif case == "unrelated-object":
        value["rendered"]["objects"][0]["object"]["metadata"]["name"] = "data"
    elif case == "foreign-namespace":
        value["retained_owners"][0]["resource_keys"][0]["name"] = "foreign"
    else:
        value["retained_owners"][0]["owner_id"] = "foreign"
    rejected(value, code)


@pytest.mark.parametrize(
    "mutation", ["overlap", "bad_namespace", "bad_prefix", "missing_role", "extra_role"]
)
def test_five_zone_scope_is_closed_before_rendering(mutation):
    value = request()
    spec = value["profile"]["spec"]
    if mutation == "overlap":
        spec["namespace_bindings"]["temporal"] = spec["namespace_bindings"]["data"]
    elif mutation == "bad_namespace":
        spec["namespace_bindings"]["data"] = "INVALID"
    elif mutation == "bad_prefix":
        spec["project_execution"]["namespace_prefix"] = "INVALID"
    elif mutation == "missing_role":
        del spec["namespace_bindings"]["temporal"]
    else:
        spec["namespace_bindings"]["extra"] = "extra"
    rejected(value, "resource_scope")


def test_installed_plan_schema_matches_canonical_and_rejects_unowned_release_fields():
    raw = files("aep_deployment").joinpath("data/deployment-plan.schema.json").read_bytes()
    canonical = (
        Path(__file__).resolve().parents[3] / "docs/contracts/schemas/deployment-plan.schema.json"
    )
    assert raw == canonical.read_bytes()
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    assert "Instance" not in schema["$defs"]
    validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/ProductRelease"})
    release = request()["releases"][0]
    validator.validate(release)
    with pytest.raises(ValidationError):
        validator.validate(dict(release, approved=True))


def control_fixture():
    from tests.unit.installation_fixtures import fixture

    return fixture(compile_values=False)


def test_current_structural_plan_contains_control_after_import_without_chart_qualification():
    from aep_deployment.plan import protected_control_plan_errors

    value = control_fixture()
    assert protected_control_plan_errors(value["plan"], json.loads(value["raw_manifest"])) == []
    control = next(row for row in value["plan"]["steps"] if row["unit_id"] == "protected-control")
    imported = next(
        row for row in value["plan"]["steps"] if row["unit_id"] == "configuration-import"
    )
    assert control["phase"] == 9 and control["needs"] == [imported["step_id"]]
    assert imported["phase"] == 7 and imported["workload_ids"] == ["lifecycle"]
    assert control["workload_ids"] == ["protected-control"]
    assert control["release_instance_id"] != imported["release_instance_id"]
    manifest = json.loads(value["raw_manifest"])
    backend = next(row for row in manifest["artifacts"] if row["catalog_id"] == "image:aep-backend")
    assert "tool:aep-installer-toolchain" in backend["dependencies"]


@pytest.mark.parametrize(
    "case",
    [
        "phase",
        "needs",
        "activation",
        "flux",
        "wrong-image",
        "duplicate-image",
        "origin",
        "platform",
    ],
)
def test_current_control_plan_refuses_substituted_selection(case):
    from aep_deployment.plan import protected_control_plan_errors

    value = control_fixture()
    plan, manifest = value["plan"], json.loads(value["raw_manifest"])
    step = next(row for row in plan["steps"] if row["unit_id"] == "protected-control")
    release = next(
        row for row in plan["releases"] if row["release_instance_id"] == step["release_instance_id"]
    )
    image = next(
        row
        for row in manifest["artifacts"]
        if row["artifact_id"] == release["artifact_bindings"]["image:aep-backend"]
    )
    if case == "phase":
        step["phase"] = 8
    elif case in {"needs", "activation"}:
        step["needs"] = [] if case == "needs" else ["activation"]
    elif case == "flux":
        release["delivery_owner"] = "flux"
    elif case == "wrong-image":
        release["artifact_bindings"]["image:aep-backend"] = "wheel:aep-python"
    elif case == "duplicate-image":
        manifest["artifacts"].append(copy.deepcopy(image))
    elif case == "origin":
        image["origin"] = "upstream_vendor"
    else:
        image["platforms"] = []
    assert protected_control_plan_errors(plan, manifest) == ["DEP_PROTECTED_CONTROL_PLAN"]
