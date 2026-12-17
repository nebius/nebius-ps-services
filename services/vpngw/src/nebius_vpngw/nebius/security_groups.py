"""Nebius security-group and rule requests, exact reads and bounded evidence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .mutations import MUTATIONS, clone_nebius_sdk_message
from .pagination import EvidencePage, collect_nebius_pages, nebius_resource_id
from .policy import WORKSTATION_READ, ReadPolicy
from .reads import get_by_id, list_by_parent, resolve_response


def security_group_service(sdk: Any) -> Any:
    return MUTATIONS["CreateSecurityGroupRequest"].service(sdk)


def security_rule_service(sdk: Any) -> Any:
    return MUTATIONS["CreateSecurityRuleRequest"].service(sdk)


def get_security_group(
    service: Any, *, group_id: str, policy: ReadPolicy = WORKSTATION_READ
) -> Any:
    from nebius.api.nebius.vpc.v1 import GetSecurityGroupRequest

    return get_by_id(
        service,
        GetSecurityGroupRequest(id=group_id),
        kind="Security Group",
        expected_id=group_id,
        policy=policy,
    )


def get_security_rule(service: Any, *, rule_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    from nebius.api.nebius.vpc.v1 import GetSecurityRuleRequest

    return get_by_id(
        service,
        GetSecurityRuleRequest(id=rule_id),
        kind="Security Rule",
        expected_id=rule_id,
        policy=policy,
    )


def list_security_groups(
    service: Any, *, project_id: str, context: str, page_size: int, policy: ReadPolicy
) -> tuple[Any, ...]:
    from nebius.api.nebius.vpc.v1 import ListSecurityGroupsRequest

    return list_by_parent(
        service,
        ListSecurityGroupsRequest,
        parent_id=project_id,
        context=context,
        page_size=page_size,
        policy=policy,
    )


def list_security_groups_on(
    service: Any, *, network_id: str, policy: ReadPolicy
) -> tuple[Any, ...]:
    from nebius.api.nebius.vpc.v1 import ListSecurityGroupsByNetworkRequest

    return collect_nebius_pages(
        lambda token: policy.issue(
            lambda options: resolve_response(
                service.list_by_network(
                    ListSecurityGroupsByNetworkRequest(
                        network_id=network_id, page_token=token, page_size=100
                    ),
                    **options,
                )
            )
        ),
        context="Default Security Group",
        item_identity=nebius_resource_id,
    )


def _rule_page(
    service: Any, *, group_id: str, page_size: int, token: str, policy: ReadPolicy
) -> Any:
    from nebius.api.nebius.vpc.v1 import ListSecurityRulesRequest

    return policy.issue(
        lambda options: resolve_response(
            service.list(
                ListSecurityRulesRequest(parent_id=group_id, page_size=page_size, page_token=token),
                **options,
            )
        )
    )


def list_security_rules(
    service: Any,
    *,
    group_id: str,
    context: str,
    policy: ReadPolicy,
    page_size: int = 1000,
) -> tuple[Any, ...]:
    return collect_nebius_pages(
        lambda token: _rule_page(
            service, group_id=group_id, page_size=page_size, token=token, policy=policy
        ),
        context=context,
        item_identity=nebius_resource_id,
    )


def security_rule_evidence(service: Any, *, group_id: str, policy: ReadPolicy) -> EvidencePage:
    """Read one bounded page, retaining its continuation marker for support diagnostics."""
    return EvidencePage.of(
        _rule_page(service, group_id=group_id, page_size=1000, token="", policy=policy)
    )


def create_security_group_request(project_id: str, name: str, *, network_id: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import SecurityGroupSpec

    return MUTATIONS["CreateSecurityGroupRequest"].new_request(
        metadata=ResourceMetadata(parent_id=project_id, name=name),
        spec=SecurityGroupSpec(network_id=network_id),
    )


def create_security_rule_request(group_id: str, name: str, *, spec: Any) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata

    return MUTATIONS["CreateSecurityRuleRequest"].new_request(
        metadata=ResourceMetadata(parent_id=group_id, name=name), spec=spec
    )


def delete_security_group_request(group_id: str) -> Any:
    return MUTATIONS["DeleteSecurityGroupRequest"].new_request(id=group_id)


def delete_security_rule_request(rule_id: str) -> Any:
    return MUTATIONS["DeleteSecurityRuleRequest"].new_request(id=rule_id)


def security_rule_spec_from_manifest(specification: Mapping[str, Any]) -> Any:
    from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]
    from nebius.api.nebius.vpc.v1 import SecurityRuleSpec

    spec = SecurityRuleSpec()
    ParseDict(specification, spec.__pb2_message__)
    return spec


def deny_ipv4_egress_spec(*, priority: int, destination_cidrs: tuple[str, ...]) -> Any:
    from nebius.api.nebius.vpc.v1 import (
        RuleAccessAction,
        RuleEgress,
        RuleProtocol,
        RuleType,
        SecurityRuleSpec,
    )

    return SecurityRuleSpec(
        access=RuleAccessAction.DENY,
        priority=priority,
        protocol=RuleProtocol.ANY,
        type=RuleType.STATELESS,
        egress=RuleEgress(destination_cidrs=list(destination_cidrs)),
    )


@dataclass(frozen=True)
class TCPIngressRule:
    destination_ports: tuple[int, ...]
    allows_access: bool
    stateful_or_unspecified: bool


def tcp_ingress_rule(spec: Any) -> TCPIngressRule | None:
    from nebius.api.nebius.vpc.v1 import RuleAccessAction, RuleProtocol, RuleType

    if not spec.__pb2_message__.HasField("ingress") or spec.protocol not in {
        RuleProtocol.ANY,
        RuleProtocol.TCP,
    }:
        return None
    return TCPIngressRule(
        destination_ports=tuple(spec.ingress.destination_ports),
        allows_access=spec.access == RuleAccessAction.ALLOW,
        stateful_or_unspecified=spec.type in {RuleType.STATEFUL, RuleType.RULE_TYPE_UNSPECIFIED},
    )


def narrow_tcp_ingress_spec(spec: Any, *, port: int, force_stateful: bool) -> Any:
    from nebius.api.nebius.vpc.v1 import RuleProtocol, RuleType

    narrowed = clone_nebius_sdk_message(spec)
    if force_stateful:
        narrowed.type = RuleType.STATEFUL
    narrowed.protocol = RuleProtocol.TCP
    narrowed.ingress.destination_ports = [port]
    return narrowed
