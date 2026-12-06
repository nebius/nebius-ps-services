"""The WireGuard operator group and its command-line flag."""

from __future__ import annotations

from contextlib import nullcontext

import pytest

from nebius_cxcli import cli, wireguard_secret_api
from nebius_cxcli.wireguard_access import validate_access


def _payload(*gateways: str) -> dict:
    return {
        "client_info": {"nebius": {"tenant_id": "tenant-1", "project_id": "project-1"}},
        "infra": {
            "components": [
                {"id": "wireguard-gw", "instance_id": name, "enabled": True, "inputs": {}}
                for name in gateways
            ]
        },
    }


@pytest.fixture
def groups(monkeypatch):
    checked: list[tuple[str, str, str]] = []

    class Api:
        def validate_group(self, group_id, tenant, project):
            checked.append((group_id, tenant, project))
            if group_id == "group-missing":
                raise RuntimeError("not found")

    monkeypatch.setattr(wireguard_secret_api, "wireguard_api", lambda **_kw: nullcontext(Api()))
    return checked


def _access(payload: dict, index: int = 0) -> dict:
    return payload["infra"]["components"][index].get("access", {})


def test_old_config_key_is_rejected_as_unknown() -> None:
    with pytest.raises(ValueError, match="must contain only operator_group_id"):
        validate_access({"enabled": True, "access": {"admin_group_id": "group-1"}})


def test_bare_group_is_applied_to_the_single_selected_gateway(groups) -> None:
    payload = _payload("vpn")

    cli._apply_wireguard_operator_groups(
        payload=payload, selected_infra={"vpn"}, operator_groups=["group-ops"]
    )

    assert _access(payload) == {"operator_group_id": "group-ops"}
    assert groups == [("group-ops", "tenant-1", "project-1")]


def test_scoped_groups_are_applied_per_gateway(groups) -> None:
    payload = _payload("east", "west")

    cli._apply_wireguard_operator_groups(
        payload=payload,
        selected_infra={"east", "west"},
        operator_groups=[
            "infra:wireguard-gw@east=group-east",
            "infra:wireguard-gw@west=group-west",
        ],
    )

    assert _access(payload, 0) == {"operator_group_id": "group-east"}
    assert _access(payload, 1) == {"operator_group_id": "group-west"}


@pytest.mark.parametrize(
    ("gateways", "values", "message"),
    [
        (("east", "west"), ["group-ops"], "More than one WireGuard gateway is selected"),
        (("vpn",), ["infra:wireguard-gw@other=group-ops"], "which is not selected"),
        (("vpn",), ["infra:vm@vpn=group-ops"], "applies only to wireguard-gw"),
        ((), ["group-ops"], "applies only when a wireguard-gw component is selected"),
        (("vpn",), ["group-missing"], "could not be confirmed as an IAM group .*: not found"),
    ],
)
def test_unusable_group_options_fail_before_the_config_changes(
    groups, gateways, values, message
) -> None:
    payload = _payload(*gateways)

    with pytest.raises(RuntimeError, match=message):
        cli._apply_wireguard_operator_groups(
            payload=payload, selected_infra=set(gateways), operator_groups=values
        )

    assert all("access" not in row for row in payload["infra"]["components"])


def test_adding_an_unrelated_component_cannot_rewrite_an_existing_gateway(groups) -> None:
    payload = _payload("vpn")
    payload["infra"]["components"][0]["access"] = {"operator_group_id": "group-original"}

    with pytest.raises(RuntimeError, match="applies only when a wireguard-gw component"):
        cli._apply_wireguard_operator_groups(
            payload=payload, selected_infra=set(), operator_groups=["group-ops"]
        )

    assert _access(payload) == {"operator_group_id": "group-original"} and groups == []


def test_no_option_leaves_the_config_and_iam_untouched(groups) -> None:
    payload = _payload("vpn")

    cli._apply_wireguard_operator_groups(
        payload=payload, selected_infra={"vpn"}, operator_groups=None
    )

    assert _access(payload) == {} and groups == []


def test_catalog_supplies_every_module_input_a_headless_create_cannot_prompt_for() -> None:
    """A headless create must produce a gateway row that validates and deploys as written."""
    import re
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[1]
    catalog = yaml.safe_load((root / "component_sources.yaml").read_text(encoding="utf-8"))
    defaults = catalog["components"]["infra"]["wireguard-gw"]["defaults"]
    variables = (root.parents[1] / "platform-infra/modules/wireguard-gw/variables.tf").read_text(
        encoding="utf-8"
    )
    required = {
        name
        for name, body in re.findall(r'^variable "([^"]+)" \{\n(.*?)^\}', variables, re.M | re.S)
        if not re.search(r"^  default\s*=", body, re.M)
    }
    # Supplied by cxcli itself (project, placement flags, instance name) rather than the catalog.
    supplied_elsewhere = {"parent_id", "network_id", "subnet_id", "name"}

    missing = required - supplied_elsewhere - {key.removeprefix("inputs.") for key in defaults}

    assert missing == set()
    assert defaults["inputs.local_subnets"] == []
