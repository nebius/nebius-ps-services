"""Attribution and namespace placement regressions for the combined release."""

import copy
import json
from types import MappingProxyType

import pytest
from tests.unit.installation_fixtures import fixture

from aep_deployment.plan import normalize_installation_resources


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value


@pytest.fixture(scope="module")
def base():
    request = fixture()
    return dict(
        profile=request["profile"],
        plan=request["plan"],
        catalog=json.loads(request["deployment_catalog_bytes"]),
        rendered=dict(objects=[], kind_scopes={}),
        cluster_owners={},
        observations=None,
    )


def obj(value, *, unit="core", role="control", group="", version="v1", kind="ConfigMap"):
    step = next(row for row in value["plan"]["steps"] if row["unit_id"] == unit)
    namespace = value["profile"]["spec"]["namespace_bindings"][role]
    row = dict(
        owner_instance_id=step["release_instance_id"],
        placement_step_id=step["step_id"],
        object=dict(
            apiVersion=(group + "/" if group else "") + version,
            kind=kind,
            metadata=dict(name="placement-object", namespace=namespace),
        ),
    )
    value["rendered"]["objects"].append(row)
    value["rendered"]["kind_scopes"][(group, version, kind)] = "Namespaced"
    return row


@pytest.mark.parametrize(
    "unit,role", [("core", "control"), ("workers", "control"), ("integrations", "integrations")]
)
def test_shared_release_preserves_each_workloads_placement(base, unit, role):
    value = copy.deepcopy(base)
    obj(value, unit=unit, role=role)
    before = copy.deepcopy(value)
    result = normalize_installation_resources(**freeze(value))
    assert value == before
    assert result[0]["owner_instance_id"] == "product"
    assert result[0]["placement_step_id"] == unit
    with pytest.raises(TypeError):
        result[0]["placement_step_id"] = "other"


@pytest.mark.parametrize(
    "unit,role", [("core", "integrations"), ("workers", "data"), ("integrations", "control")]
)
def test_release_custody_does_not_authorize_wrong_trust_zone(base, unit, role):
    value = copy.deepcopy(base)
    obj(value, unit=unit, role=role)
    with pytest.raises(ValueError, match="^resource_scope$"):
        normalize_installation_resources(**freeze(value))


@pytest.mark.parametrize("role", ["control", "integrations", "data", "temporal", "observability"])
@pytest.mark.parametrize(
    "group,kind",
    [("", "ResourceQuota"), ("", "LimitRange"), ("networking.k8s.io", "NetworkPolicy")],
)
def test_explicit_shared_resources_cover_all_declared_static_zones(base, role, group, kind):
    value = copy.deepcopy(base)
    obj(value, unit="foundation", role=role, group=group, kind=kind)
    result = normalize_installation_resources(**freeze(value))
    assert result[0]["namespace"] == value["profile"]["spec"]["namespace_bindings"][role]


@pytest.mark.parametrize(
    "group,version,kind",
    [
        ("", "v2", "ResourceQuota"),
        ("other.example", "v1", "ResourceQuota"),
        ("networking.k8s.io", "v2", "NetworkPolicy"),
        ("", "v1", "ConfigMap"),
    ],
)
def test_shared_resource_exception_is_exact_gvk(base, group, version, kind):
    value = copy.deepcopy(base)
    obj(value, unit="foundation", role="data", group=group, version=version, kind=kind)
    with pytest.raises(ValueError, match="^resource_scope$"):
        normalize_installation_resources(**freeze(value))


@pytest.mark.parametrize(
    "case,code",
    [
        ("missing", "schema"),
        ("unknown", "resource_placement"),
        ("other-release", "resource_placement"),
        ("duplicate", "resource_identity"),
        ("unselected-runtime", "resource_placement"),
    ],
)
def test_attribution_is_complete_unique_and_owned(base, case, code):
    value = copy.deepcopy(base)
    row = obj(value)
    if case == "missing":
        del row["placement_step_id"]
    elif case == "unknown":
        row["placement_step_id"] = "unknown"
    elif case == "other-release":
        row["placement_step_id"] = "application-schema"
    elif case == "unselected-runtime":
        row["placement_step_id"] = "runtime-content"
    else:
        value["rendered"]["objects"].append(copy.deepcopy(row))
    with pytest.raises(ValueError, match="^" + code + "$"):
        normalize_installation_resources(**freeze(value))


def test_list_members_preserve_attribution_and_identity_collisions(base):
    value = copy.deepcopy(base)
    row = obj(value)
    leaf = row["object"]
    row["object"] = dict(apiVersion="v1", kind="List", items=[leaf])
    assert normalize_installation_resources(**freeze(value))[0]["placement_step_id"] == "core"
    row["object"]["items"].append(copy.deepcopy(leaf))
    with pytest.raises(ValueError, match="^resource_identity$"):
        normalize_installation_resources(**freeze(value))


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_step",
        "duplicate_recipe",
        "unknown_zone",
        "duplicate_gvk",
        "unknown_gvk",
        "unpaired",
        "foreign_grant",
    ],
)
def test_placement_refuses_ambiguous_or_expanded_catalog(base, case):
    value = copy.deepcopy(base)
    obj(value)
    foundation = next(row for row in value["catalog"]["units"] if row["id"] == "foundation")
    if case == "duplicate_step":
        value["plan"]["steps"].append(copy.deepcopy(value["plan"]["steps"][0]))
    elif case == "duplicate_recipe":
        value["catalog"]["units"].append(copy.deepcopy(foundation))
    elif case == "unknown_zone":
        foundation["shared_namespace_refs"].append("foreign")
    elif case == "duplicate_gvk":
        foundation["shared_resource_gvks"].append(
            copy.deepcopy(foundation["shared_resource_gvks"][0])
        )
    elif case == "unknown_gvk":
        foundation["shared_resource_gvks"][0]["kind"] = "Secret"
    elif case == "unpaired":
        foundation["shared_namespace_refs"] = []
    else:
        core = next(row for row in value["catalog"]["units"] if row["id"] == "core")
        core["shared_namespace_refs"] = foundation["shared_namespace_refs"]
        core["shared_resource_gvks"] = foundation["shared_resource_gvks"]
    with pytest.raises(ValueError, match="^resource_placement$"):
        normalize_installation_resources(**freeze(value))
