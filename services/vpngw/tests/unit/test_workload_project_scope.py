"""Explicit cross-project admission, regional identity and legacy no-op contract."""

from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
import yaml
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.iam import v2 as iam
from nebius.api.nebius.vpc import v1 as api
from tests.sdk_boundary import cloud_client

from nebius_vpngw.config_template import DEFAULT_CONFIG_TEMPLATE
from nebius_vpngw.nebius import observations, vpc
from nebius_vpngw.schema import GatewayGroup


def group():
    return yaml.safe_load(DEFAULT_CONFIG_TEMPLATE)["gateway_group"]


def test_empty_opt_in_preserves_normalized_configuration():
    original = GatewayGroup.model_validate(group()).model_dump()
    assert "additional_workload_project_ids" not in original
    value = group()
    value["additional_workload_project_ids"] = []
    assert GatewayGroup.model_validate(value).model_dump() == original


@pytest.mark.parametrize(
    "projects", [None, "project-b", [""], ["subnet-a"], ["project-b", "project-b"]]
)
def test_invalid_opt_in_is_rejected(projects):
    value = group()
    value.update(network_id="network-a", additional_workload_project_ids=projects)
    with pytest.raises(ValueError):
        GatewayGroup.model_validate(value)


def test_opt_in_requires_network_and_is_canonical():
    value = group()
    value.update(network_id=None, additional_workload_project_ids=["project-c", "project-b"])
    with pytest.raises(ValueError, match="explicit"):
        GatewayGroup.model_validate(value)
    value["network_id"] = "network-a"
    assert GatewayGroup.model_validate(value).additional_workload_project_ids == [
        "project-b",
        "project-c",
    ]


def resource(identifier, project, name, network="network-a"):
    return api.Subnet(
        metadata=ResourceMetadata(id=identifier, parent_id=project, name=name),
        spec=api.SubnetSpec(network_id=network),
    )


def seen(message):
    """The observation the adapter returns for one generated network or subnet."""
    if message is None:
        return None
    if isinstance(message, api.Network):
        return observations.network(message, retain_source=True)
    return observations.subnet(message, retain_source=True)


def test_inventory_does_not_shrink_with_selection_scope():
    first = seen(resource("subnet-a", "project-a", "one"))
    second = seen(resource("subnet-b", "project-b", "two"))
    third = seen(resource("subnet-c", "project-c", "three"))
    observation = vpc.VpcObservation("network-a", (first, second, third))
    scope = vpc.Scope("project-a", ("project-b",))
    assert observation.subnets_in(scope) == (first, second, third)
    assert tuple(s for s in observation.subnets if scope.selects_subnet(s)) == (first, second)
    assert not vpc.Scope("project-a").selects_subnet(second)


@pytest.fixture
def cloud(monkeypatch):
    network = api.Network(
        metadata=ResourceMetadata(id="network-a", parent_id="project-a", name="shared")
    )
    subnet = resource("subnet-b", "project-b", "workloads")
    projects = {
        p: iam.Project(
            metadata=ResourceMetadata(id=p, parent_id="tenant-a"),
            spec=iam.ProjectSpec(region="eu-north1"),
        )
        for p in ("project-a", "project-b")
    }
    state = NS(
        network=network,
        subnet=subnet,
        projects=projects,
        default_network=network,
        default_subnet=subnet,
        calls=[],
    )

    def get(request, **kwargs):
        state.calls.append(request.id)
        value = projects[request.id]
        if isinstance(value, Exception):
            raise value
        return NS(wait=lambda: value)

    monkeypatch.setattr(iam, "ProjectServiceClient", lambda sdk: NS(get=get))
    monkeypatch.setattr(vpc, "get_network_by_name", lambda *a, **kw: seen(state.default_network))
    monkeypatch.setattr(vpc, "get_subnet_by_name", lambda *a, **kw: seen(state.default_subnet))
    monkeypatch.setattr(vpc, "list_subnets_on", lambda *a, **kw: (seen(subnet),))
    return state


def check(cloud, **changes):
    args = dict(
        gateway_project="project-a",
        additional_project_ids=("project-b",),
        tenant_id="tenant-a",
        region_id="eu-north1",
        network=seen(cloud.network),
    )
    args.update(changes)
    if "subnets" in args:
        args["subnets"] = tuple(seen(subnet) for subnet in args["subnets"])
    return vpc.verify_workload_projects(object(), **args)


def test_admits_exact_same_tenant_region_and_vpc(cloud):
    check(cloud)
    assert cloud.calls == ["project-a", "project-b"]


@pytest.mark.parametrize("project", ["project-a", "project-b"])
@pytest.mark.parametrize("kind", ["tenant", "region", "missing", "denied", "wrong-id"])
def test_project_proof_fails_closed(cloud, project, kind):
    if kind == "denied":
        cloud.projects[project] = PermissionError()
    elif kind in {"region", "missing"}:
        cloud.projects[project].spec.region = "eu-west1" if kind == "region" else ""
    elif kind == "wrong-id":
        cloud.projects[project].metadata.id = "project-other"
    else:
        cloud.projects[project].metadata.parent_id = "tenant-other"
    with pytest.raises((ValueError, vpc.NebiusReadUnavailable, vpc.NebiusIdentityError)):
        check(cloud)


@pytest.mark.parametrize(
    "kind", ["network", "subnet", "missing-network", "missing-subnet", "wrong-vpc", "wrong-owner"]
)
def test_matching_project_defaults_do_not_prove_resource_region(cloud, kind):
    if kind == "network":
        cloud.default_network = deepcopy(cloud.network)
        cloud.default_network.metadata.id = "network-in-default-region"
    elif kind == "subnet":
        cloud.default_subnet = deepcopy(cloud.subnet)
        cloud.default_subnet.metadata.id = "subnet-in-default-region"
    elif kind == "missing-network":
        cloud.default_network = None
    elif kind == "missing-subnet":
        cloud.default_subnet = None
    elif kind == "wrong-vpc":
        cloud.subnet.spec.network_id = "network-other"
    else:
        cloud.network.metadata.parent_id = "project-other"
    with pytest.raises(ValueError):
        check(cloud, subnets=(cloud.subnet,))


def test_no_opt_in_requires_no_cloud_reads(cloud):
    check(cloud, additional_project_ids=())
    assert cloud.calls == []


def test_existing_shared_static_plan_remains_unchanged(tmp_path, monkeypatch):
    from tests.unit.test_ordinary_route_emptied_source import _discovery, _prepare, _world

    scene = _world(tmp_path, monkeypatch.setattr, applied=True)
    prepared = _prepare(_discovery(scene.cloud, scene.journal, isolate_tables=False))
    assert not prepared.required
    assert prepared.intent["conversions"] == {}
    assert scene.platform.effects == []


def test_plain_ha_keeps_singleton_default_without_opt_in():
    from nebius_vpngw.deploy.ha_enforced_tables import freeze
    from nebius_vpngw.deploy.vm_ha_routes import VMHARouteTarget

    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="table-default",
    )
    assert (
        freeze(
            project="project-a",
            gateway="gateway",
            cluster="cluster",
            allocation="",
            targets=(target,),
            subnets={},
            routes={"table-default": ()},
            consumers={"table-default": {"subnet-a"}},
            desired={},
            previous={},
            default_tables=frozenset({"table-default"}),
            isolate_tables=False,
        )
        is None
    )


@pytest.mark.parametrize("opt_in,bad_region", [(False, False), (True, False), (True, True)])
def test_validate_config_checks_cloud_only_for_opt_in(
    tmp_path, monkeypatch, cloud, opt_in, bad_region
):
    from typer.testing import CliRunner

    from nebius_vpngw import cli, config_loader

    path = tmp_path / "gateway.config.yaml"
    path.write_text("version: 1\n")
    config = {
        "version": 1,
        "tenant_id": "tenant-a",
        "project_id": "project-a",
        "region_id": "eu-north1",
        "gateway_group": {"network_id": "network-a"},
        "connections": [],
    }
    if opt_in:
        config["gateway_group"]["additional_workload_project_ids"] = ["project-b"]
    if bad_region:
        cloud.projects["project-b"].spec.region = "eu-west1"
    events = []
    monkeypatch.setattr(config_loader, "load_local_config", lambda path: config)
    monkeypatch.setattr(cli, "_ensure_authentication", lambda **kw: events.append("auth"))
    monkeypatch.setattr(
        cli,
        "VMManager",
        lambda **kw: NS(_get_client=cloud_client, close=lambda: events.append("closed")),
    )
    monkeypatch.setattr(vpc, "get_network", lambda *a, **kw: seen(cloud.network))
    result = CliRunner().invoke(cli.app, ["validate-config", str(path)])
    assert result.exit_code == (1 if bad_region else 0)
    if opt_in:
        assert events == ["auth", "closed"]
        assert cloud.calls == ["project-a", "project-b"]
    else:
        assert events == [] and cloud.calls == []
    if bad_region:
        assert "configured common default region" in result.output


@pytest.mark.parametrize("public_command", [False, True])
@pytest.mark.parametrize("repair", [False, True])
def test_apply_and_repair_refuse_wrong_region_before_artifacts_or_mutation(
    tmp_path, monkeypatch, cloud, repair, public_command
):
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ordinary_apply

    config = {
        "tenant_id": "tenant-a",
        "project_id": "project-a",
        "region_id": "eu-north1",
        "gateway_group": {
            "network_id": "network-a",
            "additional_workload_project_ids": ["project-b"],
        },
    }
    plan = NS(vm_ha=None, gateway_group=NS(region="eu-north1"), validate=lambda: None)
    monkeypatch.setattr(
        cli, "_resolve_local_config", lambda *a, **kw: tmp_path / "gateway.config.yaml"
    )
    monkeypatch.setattr(cli, "_load_config_with_region_override", lambda *a, **kw: config)
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *a: plan)
    monkeypatch.setattr(
        ordinary_apply,
        "pin_agent_artifact",
        lambda *a: pytest.fail("artifact path reached before admission"),
    )
    events = []

    class Manager:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("closed")

        def _get_client(self):
            return cloud_client()

    monkeypatch.setattr(cli, "VMManager", Manager)
    monkeypatch.setattr(vpc, "get_network", lambda *a, **kw: seen(cloud.network))
    cloud.projects["project-b"].spec.region = "eu-west1"
    if public_command:
        import json

        from typer.testing import CliRunner

        path = tmp_path / "gateway.config.yaml"
        path.write_text("version: 1\n")
        monkeypatch.setattr(cli, "load_local_config", lambda *a, **kw: config)
        command = ["apply", "-c", str(path), "--output-format", "json"]
        if repair:
            command.append("--repair")
        result = CliRunner().invoke(cli.app, command)
        assert result.exit_code == 1
        report = json.loads(result.stdout.strip().splitlines()[-1])
        assert report["recovery"]["reason_code"] == "configuration-invalid"
        assert report["latest_failure"]["predicate"] == "configuration-invalid"
    else:
        with pytest.raises(ValueError, match="configured common default region"):
            cli._apply_impl(
                local_config_file=tmp_path / "gateway.config.yaml",
                recreate_gw=False,
                sa=None,
                project_id=None,
                region=None,
                dry_run=False,
                prepare_vm_ha_peer_rotation=False,
                approve_vm_ha_migration=None,
                recover_vm_ha_migration=None,
                replace_failed_vm_ha_passive=None,
                repair=repair,
            )
    assert events == ["closed"]
    assert cloud.calls == ["project-a", "project-b"]
