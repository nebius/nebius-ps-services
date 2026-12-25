"""Security Group and rule observations against the legacy SDK-shaped code.

Each ``legacy_*`` helper is the pre-observation code, kept verbatim, run on
the same generated messages the adapter now converts.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

import pytest
from google.protobuf.json_format import MessageToDict, ParseDict
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc.v1 import (
    RuleAccessAction,
    RuleEgress,
    RuleProtocol,
    RuleType,
    SecurityRule,
    SecurityRuleSpec,
)
from tests import legacy_provisioning, observed

from nebius_vpngw.deploy import repair_cloud
from nebius_vpngw.nebius import observations, provisioning, support
from nebius_vpngw.nebius import security_groups as sg
from nebius_vpngw.nebius.mutations import MUTATIONS, clone_nebius_sdk_message, message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest
from nebius_vpngw.nebius.prepared import message as prepared_message

# --- legacy code (72859117), verbatim -------------------------------------


def legacy_security_rule_spec_from_manifest(specification):
    spec = SecurityRuleSpec()
    ParseDict(specification, spec.__pb2_message__)
    return spec


def legacy_create_security_rule_request(group_id, name, *, spec):
    return MUTATIONS["CreateSecurityRuleRequest"].new_request(
        metadata=ResourceMetadata(parent_id=group_id, name=name), spec=spec
    )


def legacy_deny_ipv4_egress_spec(*, priority, destination_cidrs):
    return SecurityRuleSpec(
        access=RuleAccessAction.DENY,
        priority=priority,
        protocol=RuleProtocol.ANY,
        type=RuleType.STATELESS,
        egress=RuleEgress(destination_cidrs=list(destination_cidrs)),
    )


@dataclass(frozen=True)
class LegacyTCPIngressRule:
    destination_ports: tuple[int, ...]
    allows_access: bool
    stateful_or_unspecified: bool


def legacy_tcp_ingress_rule(spec):
    if not spec.__pb2_message__.HasField("ingress") or spec.protocol not in {
        RuleProtocol.ANY,
        RuleProtocol.TCP,
    }:
        return None
    return LegacyTCPIngressRule(
        destination_ports=tuple(spec.ingress.destination_ports),
        allows_access=spec.access == RuleAccessAction.ALLOW,
        stateful_or_unspecified=spec.type in {RuleType.STATEFUL, RuleType.RULE_TYPE_UNSPECIFIED},
    )


def legacy_narrow_tcp_ingress_spec(spec, *, port, force_stateful):
    narrowed = clone_nebius_sdk_message(spec)
    if force_stateful:
        narrowed.type = RuleType.STATEFUL
    narrowed.protocol = RuleProtocol.TCP
    narrowed.ingress.destination_ports = [port]
    return narrowed


def legacy_management_rules(rules):
    ssh_port = 22
    result = []
    has_ssh_allow = False
    for rule in rules:
        spec = rule.spec
        ingress = legacy_tcp_ingress_rule(spec)
        if ingress is None:
            continue
        if ingress.destination_ports and ssh_port not in ingress.destination_ports:
            continue
        if ingress.allows_access and not ingress.stateful_or_unspecified:
            continue
        result.append(
            legacy_narrow_tcp_ingress_spec(
                spec, port=ssh_port, force_stateful=ingress.allows_access
            )
        )
        has_ssh_allow = has_ssh_allow or ingress.allows_access
    if not has_ssh_allow:
        raise LookupError("repair-quarantine-access-unproven")
    return tuple(result)


def legacy_persisted_rules(rules):
    """The quarantine ``value["rules"][nic]`` list the legacy apply persisted."""
    selected = legacy_management_rules(rules)
    selected += (legacy_deny_ipv4_egress_spec(priority=1, destination_cidrs=("0.0.0.0/0",)),)
    return [
        MessageToDict(spec.__pb2_message__, preserving_proto_field_name=True) for spec in selected
    ]


def legacy_destroy_matches(value, expected, group):
    return not (
        str(value.metadata.parent_id) != expected["metadata"]["parent_id"]
        or str(value.metadata.name) != expected["metadata"]["name"]
        or MessageToDict(value.spec.__pb2_message__, preserving_proto_field_name=True)
        != expected.get("spec", {})
        or group
        and value.status.default
    )


# --- fixtures ------------------------------------------------------------------


def _with_unknown_fields(message: Any) -> Any:
    """``message`` whose spec carries a field this SDK does not define."""
    raw = message.__pb2_message__
    unknown = b"\xf8\x3e\x07"  # field 999, varint 7
    raw.spec.MergeFromString(unknown)
    assert raw.spec.SerializeToString().endswith(unknown)
    return message


def _rule_matrix() -> list[Any]:
    """Rules covering every branch of the management narrowing."""
    return [
        observed.security_rule_message(id="r-any", protocol="ANY", ingress_ports=()),
        observed.security_rule_message(
            id="r-deny", access="DENY", priority=100, ingress_cidrs=("192.0.2.42/32",)
        ),
        observed.security_rule_message(id="r-udp", protocol="UDP", ingress_ports=(500, 4500)),
        observed.security_rule_message(id="r-443", protocol="TCP", ingress_ports=(443,)),
        observed.security_rule_message(id="r-multi", ingress_ports=(22, 2222), priority=7),
        observed.security_rule_message(id="r-stateless-deny", access="DENY", rule_type="STATELESS"),
        observed.security_rule_message(id="r-stateless-allow", rule_type="STATELESS"),
        observed.security_rule_message(id="r-unspecified", rule_type="RULE_TYPE_UNSPECIFIED"),
        observed.security_rule_message(
            id="r-egress", ingress_ports=None, egress_cidrs=("0.0.0.0/0",)
        ),
        observed.security_rule_message(id="r-no-match", ingress_ports=None),
        _with_unknown_fields(
            observed.security_rule_message(id="r-unknown", ingress_cidrs=("198.51.100.0/24",))
        ),
    ]


# --- equivalence ---------------------------------------------------------------


def test_quarantine_rule_manifests_are_the_legacy_persisted_bytes():
    messages = _rule_matrix()
    before = [message.__pb2_message__.SerializeToString() for message in messages]
    legacy = legacy_persisted_rules(tuple(copy.deepcopy(messages)))

    rules = tuple(observations.security_rule(m, retain_source=True) for m in messages)
    current = list(repair_cloud.management_rules(rules))
    current.append(sg.deny_ipv4_egress_manifest(priority=1, destination_cidrs=("0.0.0.0/0",)))

    assert current == legacy
    assert (
        json.dumps(current, sort_keys=True).encode() == json.dumps(legacy, sort_keys=True).encode()
    )
    assert json.dumps(current).encode() == json.dumps(legacy).encode()
    # Neither path changed the reads it narrowed.
    assert [m.__pb2_message__.SerializeToString() for m in messages] == before


@pytest.mark.parametrize("manifest_index", range(7))
def test_rule_request_bytes_digest_and_readback_digest_match_legacy(manifest_index):
    messages = _rule_matrix()
    manifests = legacy_persisted_rules(tuple(messages))
    assert len(manifests) == 7
    manifest = manifests[manifest_index]
    persisted = json.loads(json.dumps(manifest))

    legacy_spec = legacy_security_rule_spec_from_manifest(persisted)
    legacy = legacy_create_security_rule_request("sg-q", "repair-0", spec=legacy_spec)
    prepared = sg.create_security_rule_request("sg-q", "repair-0", manifest=persisted)
    current = prepared_message(prepared)

    assert type(current) is type(legacy)
    assert prepared.request_type == type(legacy).__name__
    assert current.__pb2_message__.SerializeToString(
        deterministic=True
    ) == legacy.__pb2_message__.SerializeToString(deterministic=True)
    assert prepared.sha256 == message_digest(current) == message_digest(legacy)
    assert (prepared.parent_id, prepared.name) == ("sg-q", "repair-0")
    assert sg.security_rule_manifest_sha256(persisted) == message_digest(legacy_spec)

    readback = observations.security_rule(
        SecurityRule(metadata=ResourceMetadata(id="rule-q", parent_id="sg-q"), spec=legacy_spec)
    )
    # Quarantine verification: legacy compared message_digest(rule.spec).
    assert readback.fingerprint.spec_sha256 == message_digest(legacy_spec)
    assert readback.fingerprint.spec_sha256 == sg.security_rule_manifest_sha256(persisted)


def test_group_and_deletion_requests_match_the_legacy_construction_byte_for_byte():
    from nebius.api.nebius.vpc.v1 import SecurityGroupSpec

    cases = [
        (
            sg.create_security_group_request("project-a", "vpngw-repair-0", network_id="net-a"),
            MUTATIONS["CreateSecurityGroupRequest"].new_request(
                metadata=ResourceMetadata(parent_id="project-a", name="vpngw-repair-0"),
                spec=SecurityGroupSpec(network_id="net-a"),
            ),
            ("", "project-a", "vpngw-repair-0"),
        ),
        (
            sg.delete_security_group_request("sg-q"),
            MUTATIONS["DeleteSecurityGroupRequest"].new_request(id="sg-q"),
            ("sg-q", "", ""),
        ),
        (
            sg.delete_security_rule_request("rule-q"),
            MUTATIONS["DeleteSecurityRuleRequest"].new_request(id="rule-q"),
            ("rule-q", "", ""),
        ),
    ]
    for prepared, legacy, identity in cases:
        assert isinstance(prepared, PreparedRequest)
        assert prepared == PreparedRequest(legacy)
        assert prepared.request_type == type(legacy).__name__
        assert prepared_message(prepared).__pb2_message__.SerializeToString(
            deterministic=True
        ) == legacy.__pb2_message__.SerializeToString(deterministic=True)
        assert prepared.sha256 == message_digest(legacy)
        # The repair retry path reads these instead of legacy request fields.
        assert (prepared.resource_id, prepared.parent_id, prepared.name) == identity


def test_management_refusal_matches_legacy():
    stateless = (observed.security_rule_message(rule_type="STATELESS"),)
    with pytest.raises(LookupError):
        legacy_management_rules(stateless)
    from nebius_vpngw.deploy.recovery import RepairBlocked

    with pytest.raises(RepairBlocked):
        repair_cloud.management_rules(
            tuple(observations.security_rule(m, retain_source=True) for m in stateless)
        )


def test_narrowing_requires_the_exact_read():
    rule = observations.security_rule(observed.security_rule_message())
    # No access decision reads a rule's provider state, so the observation omits it.
    assert not hasattr(rule, "state")
    with pytest.raises(observations.ObservationSourceError):
        sg.narrowed_tcp_ingress_manifest(rule, port=22, force_stateful=True)


@pytest.mark.parametrize(
    "fields",
    [
        {"protocol": 77},
        {"access": 77},
        {"rule_type": 77},
        {"protocol": 77, "ingress_ports": None},
        {"protocol": 77, "ingress_ports": None, "egress_cidrs": ("0.0.0.0/0",)},
        {"protocol": "UDP", "access": 77},
        {"access": 77, "rule_type": 78},
        {"protocol": "TCP", "access": "DENY", "rule_type": "STATELESS"},
        {"protocol": "ANY", "access": "ACCESS_UNSPECIFIED"},
        {"protocol": "PROTOCOL_UNSPECIFIED"},
    ],
)
def test_tcp_ingress_classification_and_unknown_enum_failures_match_legacy(fields):
    message = observed.security_rule_message(**fields)

    def run(call):
        try:
            return "ok", call()
        except Exception as error:
            return type(error), str(error)

    legacy = run(lambda: legacy_tcp_ingress_rule(message.spec))
    current = run(lambda: sg.tcp_ingress_rule(observations.security_rule(message)))
    if legacy[0] == "ok" and legacy[1] is not None:
        assert current[0] == "ok"
        assert (
            current[1].destination_ports,
            current[1].allows_access,
            current[1].stateful_or_unspecified,
        ) == (
            legacy[1].destination_ports,
            legacy[1].allows_access,
            legacy[1].stateful_or_unspecified,
        )
    else:
        assert current == legacy


def test_deny_egress_manifest_is_the_legacy_spec_document():
    for cidrs in (("0.0.0.0/0",), ("10.0.0.0/8", "192.0.2.0/24")):
        legacy = legacy_deny_ipv4_egress_spec(priority=3, destination_cidrs=cidrs)
        manifest = sg.deny_ipv4_egress_manifest(priority=3, destination_cidrs=cidrs)
        assert manifest == MessageToDict(legacy.__pb2_message__, preserving_proto_field_name=True)
        assert sg.security_rule_manifest_sha256(manifest) == message_digest(legacy)


@pytest.mark.parametrize("group", [True, False])
@pytest.mark.parametrize("unknown", [False, True])
@pytest.mark.parametrize("change", [None, "parent", "name", "spec", "default"])
def test_quarantine_cleanup_identity_check_matches_legacy(group, unknown, change):
    if group:
        message = observed.security_group_message(
            id="sg-q", parent_id="project-1", name="vpngw-repair-x", network_id="net-1"
        )
    else:
        message = observed.security_rule_message(id="rule-q", parent_id="sg-q", name="repair-0")
    expected = {
        "metadata": {
            "parent_id": message.metadata.parent_id,
            "name": message.metadata.name,
        },
        "spec": MessageToDict(message.spec.__pb2_message__, preserving_proto_field_name=True),
    }
    if unknown:
        _with_unknown_fields(message)
    if change == "parent":
        expected["metadata"]["parent_id"] = "elsewhere"
    elif change == "name":
        expected["metadata"]["name"] = "other"
    elif change == "spec":
        expected["spec"] = {}
    elif change == "default" and group:
        message.status.default = True
    legacy = legacy_destroy_matches(message, expected, group)
    if group:
        value: Any = observations.security_group(message, retain_source=True)
    else:
        value = observations.security_rule(message, retain_source=True)
    current = not (
        value.parent_id != expected["metadata"]["parent_id"]
        or value.name != expected["metadata"]["name"]
        or not sg.spec_matches_document(value, expected.get("spec", {}))
        or isinstance(value, observations.ObservedSecurityGroup)
        and value.default
    )
    assert current == legacy


@pytest.mark.parametrize("state", ["READY", "STATE_UNSPECIFIED", None])
@pytest.mark.parametrize("default", [False, True])
def test_group_fields_match_legacy_reads(state, default):
    message = observed.security_group_message(state=state, default=default, network_id="net-7")
    value = observations.security_group(message)
    legacy_state = getattr(message.status.state, "name", str(message.status.state))
    assert value.state == legacy_state
    assert (value.state != "READY") == (legacy_state != "READY")
    assert value.network_id == message.spec.network_id
    assert value.default is bool(message.status.default)
    assert value.id == message.metadata.id and value.name == message.metadata.name


def test_unknown_group_state_still_refuses_as_value_error():
    message = observed.security_group_message()
    message.__pb2_message__.status.state = 99
    with pytest.raises(ValueError):
        getattr(message.status.state, "name", str(message.status.state))
    value = observations.security_group(message)
    assert value.state == "99" and value.state != "READY"


def test_rule_fields_match_legacy_reads():
    for message in _rule_matrix():
        value = observations.security_rule(message)
        spec = message.spec
        assert value.access == spec.access.name
        assert value.protocol == spec.protocol.name
        assert value.rule_type == spec.type.name
        if spec.__pb2_message__.HasField("ingress"):
            assert value.ingress_destination_ports == tuple(spec.ingress.destination_ports)
        else:
            assert value.ingress_destination_ports is None


@pytest.mark.parametrize("kind", ["group", "rule"])
def test_support_document_and_provisioning_snapshot_match_legacy(kind):
    if kind == "group":
        message = _with_unknown_fields(observed.security_group_message(default=True))
        value: Any = observations.security_group(message, retain_source=True)
    else:
        message = _with_unknown_fields(observed.security_rule_message())
        value = observations.security_rule(message, retain_source=True)
    legacy_raw = MessageToDict(message.__pb2_message__, preserving_proto_field_name=True)
    assert json.loads(support.document(value)) == legacy_raw
    assert support.document(value) == json.dumps(legacy_raw)
    assert provisioning.snapshot("security-group", value, status=True) == (
        legacy_provisioning.snapshot("security-group", message, status=True)
    )


def test_observations_are_detached_from_later_message_changes():
    message = observed.security_rule_message(ingress_ports=(22,))
    value = observations.security_rule(message, retain_source=True)
    message.spec.ingress.destination_ports = [80]
    message.__pb2_message__.spec.protocol = RuleProtocol.UDP.value
    assert value.ingress_destination_ports == (22,)
    assert value.protocol == "TCP"
    manifest = sg.narrowed_tcp_ingress_manifest(value, port=22, force_stateful=False)
    assert manifest["protocol"] == "TCP"
    assert manifest["ingress"]["destination_ports"] == [22]
    with pytest.raises(AttributeError):
        value.protocol = "ANY"  # type: ignore[misc]
