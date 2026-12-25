"""Nebius security-group and rule requests, exact reads and bounded evidence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import observations
from .mutations import MUTATIONS, message_digest
from .observations import ObservedSecurityGroup, ObservedSecurityRule, source_message
from .pagination import EvidencePage, collect_nebius_pages, nebius_resource_id
from .policy import WORKSTATION_READ, ReadPolicy
from .prepared import PreparedRequest
from .reads import get_by_id, list_by_parent, resolve_response


def security_group_service(sdk: Any) -> Any:
    return MUTATIONS["CreateSecurityGroupRequest"].service(sdk)


def security_rule_service(sdk: Any) -> Any:
    return MUTATIONS["CreateSecurityRuleRequest"].service(sdk)


def get_security_group(
    service: Any,
    *,
    group_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedSecurityGroup:
    from nebius.api.nebius.vpc.v1 import GetSecurityGroupRequest

    return observations.security_group(
        get_by_id(
            service,
            GetSecurityGroupRequest(id=group_id),
            kind="Security Group",
            expected_id=group_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def get_security_rule(
    service: Any,
    *,
    rule_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedSecurityRule:
    from nebius.api.nebius.vpc.v1 import GetSecurityRuleRequest

    return observations.security_rule(
        get_by_id(
            service,
            GetSecurityRuleRequest(id=rule_id),
            kind="Security Rule",
            expected_id=rule_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def list_security_groups(
    service: Any, *, project_id: str, context: str, page_size: int, policy: ReadPolicy
) -> tuple[ObservedSecurityGroup, ...]:
    from nebius.api.nebius.vpc.v1 import ListSecurityGroupsRequest

    listed = list_by_parent(
        service,
        ListSecurityGroupsRequest,
        parent_id=project_id,
        context=context,
        page_size=page_size,
        policy=policy,
    )
    return tuple(observations.security_group(item) for item in listed)


def list_security_groups_on(
    service: Any, *, network_id: str, policy: ReadPolicy
) -> tuple[ObservedSecurityGroup, ...]:
    from nebius.api.nebius.vpc.v1 import ListSecurityGroupsByNetworkRequest

    listed = collect_nebius_pages(
        lambda token: policy.issue(
            lambda options: resolve_response(
                service.list_by_network(
                    ListSecurityGroupsByNetworkRequest(
                        network_id=network_id, page_token=token, page_size=100
                    ),
                    **options,
                )
            ),
            kind="Security Group",
            action="list",
            service=getattr(service, "__service_name__", None),
            resource_id=network_id,
        ),
        context="Default Security Group",
        item_identity=nebius_resource_id,
    )
    return tuple(observations.security_group(item) for item in listed)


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
        ),
        kind="Security Rule",
        action="list",
        service=getattr(service, "__service_name__", None),
        resource_id=group_id,
    )


def list_security_rules(
    service: Any,
    *,
    group_id: str,
    context: str,
    policy: ReadPolicy,
    page_size: int = 1000,
    retain_source: bool = False,
) -> tuple[ObservedSecurityRule, ...]:
    listed = collect_nebius_pages(
        lambda token: _rule_page(
            service, group_id=group_id, page_size=page_size, token=token, policy=policy
        ),
        context=context,
        item_identity=nebius_resource_id,
    )
    return tuple(observations.security_rule(item, retain_source=retain_source) for item in listed)


def security_rule_evidence(service: Any, *, group_id: str, policy: ReadPolicy) -> EvidencePage:
    """Read one bounded page, retaining its continuation marker for support diagnostics."""
    return EvidencePage.of(
        _rule_page(service, group_id=group_id, page_size=1000, token="", policy=policy)
    )


def create_security_group_request(
    project_id: str, name: str, *, network_id: str
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import SecurityGroupSpec

    return PreparedRequest(
        MUTATIONS["CreateSecurityGroupRequest"].new_request(
            metadata=ResourceMetadata(parent_id=project_id, name=name),
            spec=SecurityGroupSpec(network_id=network_id),
        )
    )


def create_security_rule_request(
    group_id: str, name: str, *, manifest: Mapping[str, Any]
) -> PreparedRequest:
    """A rule creation whose spec is the persisted rule manifest, exactly."""
    from nebius.api.nebius.common.v1 import ResourceMetadata

    return PreparedRequest(
        MUTATIONS["CreateSecurityRuleRequest"].new_request(
            metadata=ResourceMetadata(parent_id=group_id, name=name), spec=_spec(manifest)
        )
    )


def delete_security_group_request(group_id: str) -> PreparedRequest:
    return PreparedRequest(MUTATIONS["DeleteSecurityGroupRequest"].new_request(id=group_id))


def delete_security_rule_request(rule_id: str) -> PreparedRequest:
    return PreparedRequest(MUTATIONS["DeleteSecurityRuleRequest"].new_request(id=rule_id))


def _spec(manifest: Mapping[str, Any]) -> Any:
    from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]
    from nebius.api.nebius.vpc.v1 import SecurityRuleSpec

    spec = SecurityRuleSpec()
    ParseDict(manifest, spec.__pb2_message__)
    return spec


def _manifest(spec: Any) -> dict[str, Any]:
    return _manifest_of(spec.__pb2_message__)


def security_rule_manifest_sha256(manifest: Mapping[str, Any]) -> str:
    """The digest a rule created from ``manifest`` reads back with as its spec."""
    return message_digest(_spec(manifest))


def deny_ipv4_egress_manifest(*, priority: int, destination_cidrs: tuple[str, ...]) -> dict:
    """A stateless rule denying all IPv4 egress to ``destination_cidrs``, as a manifest."""
    from nebius.api.nebius.vpc.v1 import (
        RuleAccessAction,
        RuleEgress,
        RuleProtocol,
        RuleType,
        SecurityRuleSpec,
    )

    return _manifest(
        SecurityRuleSpec(
            access=RuleAccessAction.DENY,
            priority=priority,
            protocol=RuleProtocol.ANY,
            type=RuleType.STATELESS,
            egress=RuleEgress(destination_cidrs=list(destination_cidrs)),
        )
    )


@dataclass(frozen=True)
class TCPIngressRule:
    destination_ports: tuple[int, ...]
    allows_access: bool
    stateful_or_unspecified: bool


def _known(name: str, enum: str) -> str:
    """A rule enum name; a number this SDK does not define fails as the SDK getter did."""
    if name.lstrip("-").isdecimal():
        raise ValueError(f"{int(name)} is not a valid {enum}")
    return name


def tcp_ingress_rule(rule: ObservedSecurityRule) -> TCPIngressRule | None:
    """How an ingress rule treats TCP, or ``None`` when it never matches TCP ingress."""
    if rule.ingress_destination_ports is None or _known(rule.protocol, "RuleProtocol") not in {
        "ANY",
        "TCP",
    }:
        return None
    return TCPIngressRule(
        destination_ports=rule.ingress_destination_ports,
        allows_access=_known(rule.access, "RuleAccessAction") == "ALLOW",
        stateful_or_unspecified=_known(rule.rule_type, "RuleType")
        in {"STATEFUL", "RULE_TYPE_UNSPECIFIED"},
    )


def narrowed_tcp_ingress_manifest(
    rule: ObservedSecurityRule, *, port: int, force_stateful: bool
) -> dict[str, Any]:
    """The exact read rule narrowed to TCP ``port``, as a manifest.

    Every other field of the read, unknown ones aside, is kept as read.
    """
    from nebius.api.nebius.vpc.v1 import RuleProtocol, RuleType, SecurityRuleSpec

    current = source_message(rule).spec
    narrowed = SecurityRuleSpec(type(current).FromString(current.SerializeToString()))
    if force_stateful:
        narrowed.type = RuleType.STATEFUL
    narrowed.protocol = RuleProtocol.TCP
    ingress = narrowed.ingress
    if ingress is None:
        raise ValueError("Only an ingress rule can be narrowed to a TCP port")
    ingress.destination_ports = [port]
    return _manifest(narrowed)


def spec_matches_document(
    resource: ObservedSecurityGroup | ObservedSecurityRule, document: Mapping[str, Any]
) -> bool:
    """True when the exact read's spec renders as ``document`` (a recorded request spec)."""
    return _manifest_of(source_message(resource).spec) == dict(document)


def _manifest_of(protobuf: Any) -> dict[str, Any]:
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

    return dict(MessageToDict(protobuf, preserving_proto_field_name=True))
