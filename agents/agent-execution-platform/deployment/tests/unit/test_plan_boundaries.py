"""Additional pure-planner edge checks; no rendering or target qualification."""

import json
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType

import pytest
from jsonschema import Draft202012Validator, ValidationError

from aep_deployment.plan import normalize_owned_resources

CASES = Path(__file__).resolve().parents[1] / "fixtures/slice008/ownership/cases"


def inputs(name="OWN-NORMALIZE"):
    value = json.loads((CASES / f"{name}.input.json").read_text())
    value["rendered"]["kind_scopes"] = {
        (row["api_group"], row["version"], row["kind"]): row["scope"]
        for row in value["rendered"]["kind_scopes"]
    }
    value["cluster_owners"] = {
        tuple(
            row["resource_key"][field]
            for field in ("cluster_binding", "api_group", "kind", "namespace", "name")
        ): row["owner_instance_id"]
        for row in value["cluster_owners"]
    }
    return value


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value


def rejected(value, code):
    with pytest.raises(ValueError) as error:
        normalize_owned_resources(**freeze(value))
    assert type(error.value) is ValueError
    assert str(error.value) == code


@pytest.mark.parametrize("suffix", ["", "-one"])
@pytest.mark.parametrize("owner_kind", ["static", "operator", "site"])
def test_dynamic_namespaces_are_reserved_without_namespace_render(suffix, owner_kind):
    value = inputs()
    spec = value["profile"]["spec"]
    namespace = spec["project_execution"]["namespace_prefix"] + suffix
    row = value["rendered"]["objects"][0]
    if owner_kind in {"static", "site"}:
        spec["namespace_bindings"]["control"] = namespace
        owner = next(item for item in value["instances"] if item["instance_id"] == "core")
        if owner_kind == "site":
            owner["unit_id"] = "site-connector"
            owner["site_binding_id"] = "central-site"
            spec["installation"]["kubernetes_sites"] = [
                {
                    "site_binding_id": "central-site",
                    "cluster_binding": spec["cluster_binding"],
                    "namespace": namespace,
                    "release_name": owner["release_name"],
                }
            ]
    else:
        row["owner_instance_id"] = "cnpg"
        owner = next(item for item in value["instances"] if item["instance_id"] == "cnpg")
        next(item for item in spec["installation"]["operators"] if item["unit_id"] == "cnpg")[
            "namespace"
        ] = namespace
    owner["namespace"] = namespace
    row["object"]["metadata"]["namespace"] = namespace
    rejected(value, "resource_scope")


@pytest.mark.parametrize(
    "owner_id,code", [("unknown", "schema"), ("platform", "resource_ownership")]
)
def test_empty_list_still_requires_an_authorized_selected_owner(owner_id, code):
    value = inputs()
    value["rendered"]["objects"] = [
        {"owner_instance_id": owner_id, "object": {"apiVersion": "v1", "kind": "List", "items": []}}
    ]
    rejected(value, code)


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("duplicate_instance", "resource_identity"),
        ("duplicate_observation", "resource_identity"),
        ("foreign_envelope", "resource_scope"),
        ("foreign_observation_target", "resource_scope"),
        ("extra_observation_field", "schema"),
        ("missing_observation_uid", "schema"),
        ("unknown_render_owner", "schema"),
        ("extra_render_field", "schema"),
        ("wrong_deployment", "resource_ownership"),
        ("owner_reference", "resource_ownership"),
    ],
)
def test_malformed_or_conflicting_inputs_fail_closed(mutation, code):
    value = inputs("OWN-SAME-OWNER")
    if mutation == "duplicate_instance":
        value["instances"].append(value["instances"][0])
    elif mutation == "duplicate_observation":
        value["observations"]["observed_resources"].append(
            value["observations"]["observed_resources"][0]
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
    elif mutation == "owner_reference":
        next(row for row in value["instances"] if row["instance_id"] == "core")["mode"] = (
            "reference"
        )
    rejected(value, code)


def test_cluster_grant_cannot_promote_an_application_owner():
    value = inputs("OWN-OPERATOR-CLUSTER")
    key = next(iter(value["cluster_owners"]))
    value["cluster_owners"][key] = "core"
    value["rendered"]["objects"][0]["owner_instance_id"] = "core"
    rejected(value, "resource_ownership")


def test_operator_must_match_explicit_owner_binding():
    value = inputs("OWN-OPERATOR-CLUSTER")
    next(row for row in value["instances"] if row["instance_id"] == "cnpg")["owner_id"] = "foreign"
    rejected(value, "resource_ownership")


@pytest.mark.parametrize(
    "shape,code", [("depth", "json_limit"), ("bytes", "json_limit"), ("nonfinite", "json_shape")]
)
def test_render_payload_is_bounded_even_when_not_used_for_identity(shape, code):
    value = inputs()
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
    value = dict(freeze(inputs()))
    obj = {"apiVersion": "v1", "kind": "List"}
    obj["items"] = (obj,)
    value["rendered"] = {
        **value["rendered"],
        "objects": ({"owner_instance_id": "core", "object": obj},),
    }
    with pytest.raises(ValueError, match="^json_shape$"):
        normalize_owned_resources(**value)


def test_remote_site_namespace_is_not_reserved_by_local_project_prefix():
    value = inputs("OWN-SITE-TARGET")
    spec = value["profile"]["spec"]
    namespace = spec["project_execution"]["namespace_prefix"] + "-remote"
    site = spec["installation"]["kubernetes_sites"][0]
    site["namespace"] = namespace
    owner = next(
        row for row in value["instances"] if row["site_binding_id"] == site["site_binding_id"]
    )
    owner["namespace"] = namespace
    for row in value["rendered"]["objects"]:
        if row["owner_instance_id"] == owner["instance_id"]:
            row["object"]["metadata"]["namespace"] = namespace
    result = normalize_owned_resources(**freeze(value))
    assert any(
        row["cluster_binding"] == site["cluster_binding"] and row["namespace"] == namespace
        for row in result
    )


def foundation_resource(group="", version="v1", kind="ResourceQuota"):
    value = inputs("OWN-FOUNDATION-NAMESPACE")
    owner = next(row for row in value["instances"] if row["unit_id"] == "foundation")
    value["observations"] = None
    value["rendered"]["kind_scopes"][(group, version, kind)] = "Namespaced"
    value["rendered"]["objects"] = [
        {
            "owner_instance_id": owner["instance_id"],
            "object": {
                "apiVersion": f"{group}/{version}" if group else version,
                "kind": kind,
                "metadata": {
                    "name": "foundation-object",
                    "namespace": value["profile"]["spec"]["namespace_bindings"]["data"],
                },
            },
        }
    ]
    return value, owner


@pytest.mark.parametrize("render_control", [False, True])
def test_foundation_rejects_bootstrap_control_namespace_grant_even_unused(render_control):
    value = inputs("OWN-FOUNDATION-NAMESPACE")
    owner = next(row for row in value["instances"] if row["unit_id"] == "foundation")
    control = value["profile"]["spec"]["namespace_bindings"]["control"]
    value["cluster_owners"][(owner["cluster_binding"], "", "Namespace", "", control)] = owner[
        "instance_id"
    ]
    if render_control:
        value["rendered"]["objects"][0]["object"]["metadata"]["name"] = control
    rejected(value, "resource_scope")


@pytest.mark.parametrize("role", ["integrations", "data", "temporal", "observability"])
def test_foundation_owns_only_the_four_nonbootstrap_static_namespaces(role):
    value = inputs("OWN-FOUNDATION-NAMESPACE")
    owner = next(row for row in value["instances"] if row["unit_id"] == "foundation")
    namespace = value["profile"]["spec"]["namespace_bindings"][role]
    value["cluster_owners"] = {
        (owner["cluster_binding"], "", "Namespace", "", namespace): owner["instance_id"]
    }
    value["rendered"]["objects"][0]["object"]["metadata"]["name"] = namespace
    result = normalize_owned_resources(**freeze(value))
    assert len(result) == 1
    assert dict(result[0]) == {
        "cluster_binding": owner["cluster_binding"],
        "api_group": "",
        "kind": "Namespace",
        "namespace": "",
        "name": namespace,
        "owner_instance_id": owner["instance_id"],
    }


@pytest.mark.parametrize(
    "group,kind", [("", "ResourceQuota"), ("networking.k8s.io", "NetworkPolicy")]
)
@pytest.mark.parametrize("role", ["control", "integrations", "data", "temporal", "observability"])
def test_foundation_exact_gvks_may_use_all_static_namespaces(group, kind, role):
    value, owner = foundation_resource(group, "v1", kind)
    namespace = value["profile"]["spec"]["namespace_bindings"][role]
    value["rendered"]["objects"][0]["object"]["metadata"]["namespace"] = namespace
    result = normalize_owned_resources(**freeze(value))
    assert len(result) == 1 and result[0]["namespace"] == namespace
    assert result[0]["owner_instance_id"] == owner["instance_id"]
    assert owner["namespace"] == value["profile"]["spec"]["namespace_bindings"]["control"]


@pytest.mark.parametrize(
    "group,version,kind",
    [
        ("", "v2", "ResourceQuota"),
        ("other.example", "v1", "ResourceQuota"),
        ("networking.k8s.io", "v2", "NetworkPolicy"),
        ("", "v1", "ConfigMap"),
    ],
)
def test_foundation_cross_namespace_exception_is_exact_gvk(group, version, kind):
    value, _ = foundation_resource(group, version, kind)
    rejected(value, "resource_scope")


@pytest.mark.parametrize(
    "mutation",
    [
        "foreign",
        "dynamic",
        "reserved_static",
        "overlap",
        "bad_namespace",
        "bad_prefix",
        "missing_role",
        "extra_role",
        "other_unit",
        "reuse",
        "release_namespace",
        "site",
        "foreign_cluster",
    ],
)
def test_foundation_cross_namespace_exception_preserves_scope_checks(mutation):
    value, owner = foundation_resource()
    spec = value["profile"]["spec"]
    meta = value["rendered"]["objects"][0]["object"]["metadata"]
    if mutation == "foreign":
        meta["namespace"] = "other"
    elif mutation == "dynamic":
        meta["namespace"] = spec["project_execution"]["namespace_prefix"] + "-one"
    elif mutation == "reserved_static":
        spec["namespace_bindings"]["data"] = meta["namespace"] = spec["project_execution"][
            "namespace_prefix"
        ]
    elif mutation == "overlap":
        spec["namespace_bindings"]["temporal"] = spec["namespace_bindings"]["data"]
    elif mutation == "bad_namespace":
        spec["namespace_bindings"]["data"] = meta["namespace"] = "INVALID"
    elif mutation == "bad_prefix":
        spec["project_execution"]["namespace_prefix"] = "INVALID"
    elif mutation == "missing_role":
        del spec["namespace_bindings"]["temporal"]
    elif mutation == "extra_role":
        spec["namespace_bindings"]["extra"] = "extra"
    elif mutation == "other_unit":
        owner["unit_id"] = "core"
    elif mutation == "reuse":
        owner["mode"] = "reuse"
    elif mutation == "release_namespace":
        owner["namespace"] = meta["namespace"]
    elif mutation == "site":
        owner["site_binding_id"] = "other"
    else:
        owner["cluster_binding"] = "other"
    # The preexisting Namespace grant is independent of this namespaced test.
    value["cluster_owners"] = {}
    rejected(value, "resource_scope")


def test_installed_plan_schema_matches_canonical_and_rejects_unowned_instance_fields():
    raw = files("aep_deployment").joinpath("data/deployment-plan.schema.json").read_bytes()
    canonical = (
        Path(__file__).resolve().parents[3] / "docs/contracts/schemas/deployment-plan.schema.json"
    )
    assert raw == canonical.read_bytes()
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    instance_schema = {"$defs": schema["$defs"], "$ref": "#/$defs/Instance"}
    instance = inputs()["instances"][0]
    validator = Draft202012Validator(instance_schema)
    validator.validate(instance)
    with pytest.raises(ValidationError):
        validator.validate({**instance, "approved": True})
