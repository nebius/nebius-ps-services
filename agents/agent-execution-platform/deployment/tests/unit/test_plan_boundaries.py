"""Additional pure-planner edge checks; no rendering or target qualification."""

import json
from pathlib import Path
from types import MappingProxyType

import pytest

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


def foundation_quota(namespace_role="data"):
    value = inputs()
    value["cluster_owners"] = {}
    value["observations"] = None
    value["rendered"] = {
        "kind_scopes": {("", "v1", "ResourceQuota"): "Namespaced"},
        "objects": [
            {
                "owner_instance_id": "foundation",
                "object": {
                    "apiVersion": "v1",
                    "kind": "ResourceQuota",
                    "metadata": {
                        "name": "aep-foundation",
                        "namespace": value["profile"]["spec"]["namespace_bindings"][namespace_role],
                    },
                    "spec": {"hard": {"pods": "10"}},
                },
            }
        ],
    }
    return value


@pytest.mark.parametrize("role", ["control", "data", "integrations", "observability", "temporal"])
def test_foundation_owns_explicit_quotas_in_every_static_namespace(role):
    value = foundation_quota(role)
    result = normalize_owned_resources(**freeze(value))
    assert len(result) == 1
    assert result[0]["owner_instance_id"] == "foundation"
    assert result[0]["namespace"] == value["profile"]["spec"]["namespace_bindings"][role]


@pytest.mark.parametrize("case", ["foreign", "project", "project_suffix", "ordinary_owner"])
def test_foundation_namespace_exception_does_not_admit_foreign_or_dynamic_resources(case):
    value = foundation_quota()
    item = value["rendered"]["objects"][0]
    if case == "ordinary_owner":
        item["owner_instance_id"] = "core"
    elif case == "foreign":
        item["object"]["metadata"]["namespace"] = "foreign"
    else:
        namespace = value["profile"]["spec"]["project_execution"]["namespace_prefix"]
        if case == "project_suffix":
            namespace += "-one"
        value["profile"]["spec"]["namespace_bindings"]["data"] = namespace
        item["object"]["metadata"]["namespace"] = namespace
    rejected(value, "resource_scope")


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
