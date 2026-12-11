"""Release/retained ownership predicates; no live observation or exclusion proof."""

import copy
import json

import pytest
from tests.unit.test_installation_graph import release

from aep_deployment.instance_bindings import DATA
from aep_deployment.plan import RELEASE_FIELDS, normalize_owned_resources


def freeze(value):
    if isinstance(value, dict):
        return {key: freeze(item) for key, item in value.items()}
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value


def request():
    return dict(
        profile=dict(
            metadata=dict(name="installation", owner="operator"),
            spec=dict(
                cluster_binding="cluster",
                namespace_bindings={
                    role: role
                    for role in ("control", "integrations", "data", "temporal", "observability")
                },
                project_execution=dict(namespace_prefix="aep-project"),
                installation=dict(operators=[], kubernetes_sites=[]),
            ),
        ),
        deployment_id="installation",
        releases=[release("product", "central")],
        retained_owners=[],
        cluster_owners={},
        observations=None,
        rendered=dict(
            objects=[
                dict(
                    owner_instance_id="product",
                    object=dict(
                        apiVersion="v1",
                        kind="ConfigMap",
                        metadata=dict(name="settings", namespace="control"),
                    ),
                )
            ],
            kind_scopes={("", "v1", "ConfigMap"): "Namespaced", ("", "v1", "Namespace"): "Cluster"},
        ),
    )


def run(value):
    return normalize_owned_resources(**freeze(value))


def observation(owner_kind="release"):
    return dict(
        cluster_binding="cluster",
        api_group="",
        kind="ConfigMap",
        namespace="control",
        name="settings",
        owner_instance_id="product",
        owner_deployment_id="installation",
        owner_id="operator",
        owner_release_name="product",
        owner_release_namespace="control",
        owner_kind=owner_kind,
        delivery_owner="flux",
        delivery_owner_ref="flux-controller",
        resource_uid="observed-uid",
    )


def test_release_fields_match_closed_schema():
    schema = json.loads((DATA / "deployment-plan.schema.json").read_bytes())
    assert set(schema["$defs"]["ProductRelease"]["required"]) == RELEASE_FIELDS


def test_central_resources_preserve_five_namespace_boundary_and_detached_ownership():
    value = request()
    extra = copy.deepcopy(value["rendered"]["objects"][0])
    extra["object"]["metadata"]["namespace"] = "integrations"
    value["rendered"]["objects"].append(extra)
    before = copy.deepcopy(value)
    result = run(value)
    assert value == before
    assert {row["namespace"] for row in result} == {"control", "integrations"}
    assert all(row["owner_kind"] == "release" for row in result)
    with pytest.raises(TypeError):
        result[0]["owner_instance_id"] = "other"
    extra["object"]["metadata"]["namespace"] = "unrelated"
    with pytest.raises(ValueError, match="^resource_scope$"):
        run(value)


def test_central_release_cannot_acquire_namespace_even_with_cluster_grant():
    value = request()
    value["rendered"]["objects"] = [
        dict(
            owner_instance_id="product",
            object=dict(apiVersion="v1", kind="Namespace", metadata=dict(name="control")),
        )
    ]
    value["cluster_owners"] = {("cluster", "", "Namespace", "", "control"): "product"}
    with pytest.raises(ValueError, match="^resource_ownership$"):
        run(value)


def retained_namespace():
    value = request()
    key = dict(
        cluster_binding="cluster", api_group="", kind="Namespace", namespace="", name="control"
    )
    value["retained_owners"] = [
        dict(
            owner_instance_id="bootstrap",
            owner_id="operator",
            cluster_binding="cluster",
            custody_kind="installation-lifecycle",
            resource_keys=[key],
        )
    ]
    value["rendered"]["objects"] = [
        dict(
            owner_instance_id="bootstrap",
            object=dict(apiVersion="v1", kind="Namespace", metadata=dict(name="control")),
        )
    ]
    value["cluster_owners"] = {tuple(key.values()): "bootstrap"}
    return value, key


def test_retained_bootstrap_has_exact_separate_custody_and_observed_identity():
    value, key = retained_namespace()
    row = dict(
        key,
        owner_instance_id="bootstrap",
        owner_deployment_id="installation",
        owner_id="operator",
        owner_release_name="",
        owner_release_namespace="",
        owner_kind="retained",
        delivery_owner=None,
        delivery_owner_ref=None,
        resource_uid="original-uid",
    )
    value["observations"] = dict(
        cluster_binding="cluster", observed_resources=[row], api_capabilities=[], schema_digests=[]
    )
    result = run(value)
    assert result[0]["owner_kind"] == "retained"
    assert result[0]["owner_instance_id"] == "bootstrap"
    row["owner_kind"] = "release"
    row["delivery_owner"] = "helm"
    row["delivery_owner_ref"] = "native"
    with pytest.raises(ValueError, match="^resource_ownership$"):
        run(value)


@pytest.mark.parametrize("case", ["missing-key", "missing-grant", "other-resource", "wrong-owner"])
def test_retained_custody_cannot_expand_or_adopt_implicitly(case):
    value, _ = retained_namespace()
    if case == "missing-key":
        value["retained_owners"][0]["resource_keys"].clear()
    elif case == "missing-grant":
        value["cluster_owners"].clear()
    elif case == "other-resource":
        value["rendered"]["objects"][0]["object"]["metadata"]["name"] = "data"
    else:
        value["retained_owners"][0]["owner_id"] = "other"
    with pytest.raises(ValueError, match="^resource_ownership$"):
        run(value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("delivery_owner", "helm"),
        ("delivery_owner_ref", "another-controller"),
        ("owner_release_name", "another-release"),
        ("owner_release_namespace", "data"),
        ("owner_id", "another-owner"),
        ("owner_instance_id", "another-instance"),
        ("owner_deployment_id", "another-installation"),
    ],
)
def test_observed_release_owner_must_match_exact_delivery_identity(field, value):
    request_value = request()
    row = observation()
    request_value["observations"] = dict(
        cluster_binding="cluster", observed_resources=[row], api_capabilities=[], schema_digests=[]
    )
    run(request_value)
    row[field] = value
    with pytest.raises(ValueError, match="^resource_ownership$"):
        run(request_value)


def test_duplicate_resource_and_dynamic_project_namespace_are_rejected():
    value = request()
    value["rendered"]["objects"].append(copy.deepcopy(value["rendered"]["objects"][0]))
    with pytest.raises(ValueError, match="^resource_identity$"):
        run(value)
    value = request()
    value["rendered"]["objects"][0]["object"]["metadata"]["namespace"] = "aep-project-private"
    with pytest.raises(ValueError, match="^resource_scope$"):
        run(value)
