"""Immutable VPNGW-owned observations of Nebius resources.

Adapter reads convert each generated response once, at the read boundary,
into these frozen values. Nested values are tuples or frozen dataclasses, so
mutating the original SDK message afterwards cannot change an observation.
Provider enums become their provider names, and an absent field stays
distinguishable from an empty or zero value where a decision depends on it.

This module imports no SDK or protobuf package, so guest-side imports stay
SDK-free. Conversion inspects generated messages only through their
descriptors.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

Labels = tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Fingerprint:
    """Digests of the exact read, for reviewed-intent comparison and receipts.

    ``metadata_sha256`` excludes output-only ``resource_version`` and
    ``updated_at``; ``revision_metadata_sha256`` covers the complete
    metadata of this revision. ``semantic_spec_sha256`` applies the
    documented create/readback defaults used to compare a read with its
    request.
    """

    metadata_sha256: str
    spec_sha256: str
    status_sha256: str
    semantic_spec_sha256: str
    revision_metadata_sha256: str


class ProviderSource:
    """The exact bytes of the read an observation came from.

    Retained only when a caller asks for it: the support worker's bounded
    export, or a mutation that must be prepared from the same read. Ordinary
    reads carry no provider bytes. Features cannot read it: it has no public
    fields, and only adapter functions decode it, after checking it still
    matches the observed identity. It holds no live SDK object.

    A Compute read keeps its private bootstrap (``cloud_init_user_data``) in
    these bytes whether or not the observation opted into user data, because
    a same-read update must preserve it exactly. Such a source stays in
    process: it can be copied but never serialized.
    """

    __slots__ = ("_type", "_payload", "_private")

    _type: str
    _payload: bytes
    _private: bool

    def __init__(self, protobuf: Any) -> None:
        spec = protobuf.spec if "spec" in protobuf.DESCRIPTOR.fields_by_name else None
        private = bool(
            spec is not None
            and "cloud_init_user_data" in spec.DESCRIPTOR.fields_by_name
            and spec.cloud_init_user_data
        )
        object.__setattr__(self, "_type", protobuf.DESCRIPTOR.full_name)
        object.__setattr__(self, "_payload", protobuf.SerializeToString(deterministic=True))
        object.__setattr__(self, "_private", private)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("ProviderSource is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("ProviderSource is immutable")

    @classmethod
    def _restore(cls, type_name: str, payload: bytes) -> ProviderSource:
        source = cls.__new__(cls)
        object.__setattr__(source, "_type", type_name)
        object.__setattr__(source, "_payload", payload)
        object.__setattr__(source, "_private", False)
        return source

    def __reduce__(self) -> tuple[Any, tuple[str, bytes]]:
        if self._private:
            raise TypeError("A provider source with private bootstrap is never serialized")
        return (ProviderSource._restore, (self._type, self._payload))

    def __copy__(self) -> ProviderSource:
        return self

    def __deepcopy__(self, memo: Any) -> ProviderSource:
        return self

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ProviderSource):
            return NotImplemented
        return (self._type, self._payload) == (other._type, other._payload)

    def __hash__(self) -> int:
        return hash((self._type, self._payload))

    def __repr__(self) -> str:
        return f"<ProviderSource {self._type}>"


class ObservationSourceError(ValueError):
    """An observation has no retained source, or it differs from the observation."""


def source_message(observed: Observed) -> Any:
    """Adapter-only: a fresh generated message decoded from the retained read.

    The decoded metadata must still match the observed identity and revision,
    so a value copied with changed fields never carries another read's bytes.
    """
    from google.protobuf import symbol_database  # type: ignore[import-untyped]

    source = observed._source
    if source is None:
        raise ObservationSourceError("Observation was read without its provider source")
    message_class = symbol_database.Default().GetSymbol(source._type)
    message = message_class()
    message.ParseFromString(source._payload)
    metadata = message.metadata
    if (metadata.id, metadata.parent_id, metadata.name, int(metadata.resource_version)) != (
        observed.id,
        observed.parent_id,
        observed.name,
        observed.resource_version,
    ):
        raise ObservationSourceError("Observation source differs from its observed identity")
    return message


@dataclass(frozen=True, kw_only=True)
class Observed:
    """Identity shared by every versioned Nebius resource observation."""

    id: str
    parent_id: str
    name: str
    labels: Labels
    resource_version: int
    fingerprint: Fingerprint
    reconciling: bool = False
    _source: ProviderSource | None = field(default=None, repr=False, compare=False)

    def label(self, key: str, default: str = "") -> str:
        for name, value in self.labels:
            if name == key:
                return value
        return default

    def label_items(self) -> Iterator[tuple[str, str]]:
        return iter(self.labels)


@dataclass(frozen=True)
class InterfaceAssignment:
    """The Compute network interface an allocation is assigned to."""

    instance_id: str
    name: str


@dataclass(frozen=True, kw_only=True)
class ObservedAllocation(Observed):
    """An IPv4 allocation, its requested family and observed assignment.

    ``family`` is ``ipv4_public``, ``ipv4_private`` or empty when the read
    has no IP spec. ``requested_*`` come from the spec and ``allocated_cidr``,
    ``subnet_id`` and ``pool_id`` from status details. ``assigned`` is true
    when the provider reports any assignment, including one VPNGW does not
    model, so fencing can fail closed on it. ``assignment_present`` also
    detects an explicitly empty assignment message.

    ``legacy_public_address`` keeps the historical ``ipv4_public.address``
    lookup. It is set only when the source message defines a non-empty field
    with that name. The supported SDK has no such field, so it is ``None``.
    """

    family: str
    legacy_public_address: str | None
    requested_cidr: str
    requested_subnet_id: str
    requested_pool_id: str
    state: str
    allocated_cidr: str
    subnet_id: str
    pool_id: str
    static: bool
    assigned: bool
    interface: InterfaceAssignment | None
    load_balancer_id: str | None
    assignment_present: bool = False

    @property
    def public(self) -> bool:
        return self.family == "ipv4_public"

    @property
    def private(self) -> bool:
        return self.family == "ipv4_private"


class PrivateText:
    """Private provider text, such as Compute user data, read only on request.

    Its repr is redacted and it refuses pickling, so it cannot reach a
    journal, a report or a diagnostic by accident. ``reveal()`` returns it.
    """

    __slots__ = ("_value",)

    _value: str

    def __init__(self, value: str) -> None:
        object.__setattr__(self, "_value", value)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("PrivateText is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("PrivateText is immutable")

    def reveal(self) -> str:
        return self._value

    def __reduce__(self) -> Any:
        raise TypeError("PrivateText is never serialized")

    def __copy__(self) -> PrivateText:
        return self

    def __deepcopy__(self, memo: Any) -> PrivateText:
        return self

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PrivateText):
            return NotImplemented
        return self._value == other._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return "<PrivateText redacted>"


@dataclass(frozen=True)
class PublicAddressSpec:
    """A NIC's requested public address.

    ``legacy_address`` keeps the historical ``public_ip_address.address``
    lookup. It is set only when the source schema defines that field; the
    supported SDK does not, so it is ``None``.
    """

    allocation_id: str
    static: bool
    legacy_address: str | None = None


@dataclass(frozen=True)
class NetworkInterface:
    """One specified Compute NIC: subnet, allocations and explicit groups.

    ``primary_allocation_id`` and the alias and group identifiers are copied
    as read, including empty values, so callers can reject incomplete specs.
    """

    name: str
    subnet_id: str
    primary_allocation_id: str
    public: PublicAddressSpec | None
    alias_allocation_ids: tuple[str, ...]
    security_group_ids: tuple[str, ...]


@dataclass(frozen=True)
class ObservedInstanceCreation:
    """Only the digest and ownership facts of a listed private Compute create."""

    request_sha256: str
    parent_id: str
    name: str
    labels: Labels
    boot_disk_id: str
    interfaces: tuple[NetworkInterface, ...]


@dataclass(frozen=True)
class NetworkInterfaceStatus:
    """One NIC as Compute reports it is attached."""

    name: str
    address: str
    allocation_id: str
    public_address: str
    public_allocation_id: str


@dataclass(frozen=True, kw_only=True)
class ObservedInstance(Observed):
    """A Compute instance: power state, NICs, boot disk and size.

    ``user_data_sha256`` digests the Compute-persisted cloud-init so identity
    evidence can bind it without holding it. The text itself is present only
    when the read asked for it (``include_user_data``); see :class:`PrivateText`.
    ``spec_sha256_without_public`` digests the exact spec with each NIC's
    public address cleared, so a source binding survives an approved pin;
    ``spec_sha256_without_addresses`` also clears each NIC's aliases.
    ``preset`` is ``None`` when the size oneof is unset. ``legacy_cores`` and
    ``legacy_memory_gb`` keep historical lookups of resource fields the
    supported schema lacks; they are set only when a source defines them.
    """

    state: str
    interfaces: tuple[NetworkInterface, ...]
    interface_status: tuple[NetworkInterfaceStatus, ...]
    boot_disk_id: str
    platform: str
    preset: str | None
    legacy_cores: int | None
    legacy_memory_gb: int | None
    user_data_sha256: str
    spec_sha256_without_public: str
    spec_sha256_without_addresses: str
    user_data: PrivateText | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, kw_only=True)
class ObservedDisk(Observed):
    """A Compute disk: state, source image and current attachments.

    ``legacy_status`` keeps the historical ``status.status`` lookup; the
    supported schema has no such field, so it is ``None``.
    """

    state: str
    legacy_status: str | None
    type: str
    source_image_id: str
    size_bytes: int
    block_size_bytes: int
    read_write_attachment: str
    read_only_attachments: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ObservedNetwork(Observed):
    """A VPC network: readiness, default route table and private pool references.

    Pool identifiers are copied as listed, including empty values.
    ``legacy_private_pool_ids`` keeps the historical ``pool_id`` lookup of each
    reference; it is set only when the source schema defines that field, and
    the supported SDK does not, so it is ``None``.
    """

    state: str
    default_route_table_id: str
    private_pool_ids: tuple[str, ...]
    legacy_private_pool_ids: tuple[str, ...] | None


@dataclass(frozen=True)
class AddressBlock:
    """One requested pool CIDR: its text, provider state name and mask limit."""

    cidr: str
    state: str
    max_mask_length: int


@dataclass(frozen=True)
class SubnetPools:
    """A subnet's requested pools of one family; each pool is its CIDR tuple."""

    use_network_pools: bool
    pools: tuple[tuple[AddressBlock, ...], ...]


@dataclass(frozen=True)
class SubnetStatusPool:
    """One pool the subnet uses, as reported, with its allocated CIDRs."""

    pool_id: str
    cidrs: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ObservedSubnet(Observed):
    """A VPC subnet: network, requested and reported pools and route table.

    An unset pool family reads as not inheriting and empty, as the generated
    message's default does. ``route_table_id`` is the requested table;
    ``attached_route_table_id`` and ``attached_route_table_default`` are the
    reported one, empty and ``False`` when unreported.
    """

    state: str
    network_id: str
    route_table_id: str
    private_pools: SubnetPools
    public_pools: SubnetPools
    attached_route_table_id: str
    attached_route_table_default: bool
    status_private_pools: tuple[SubnetStatusPool, ...]
    status_private_cidrs: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ObservedPool(Observed):
    """A VPC address pool: its requested CIDR blocks."""

    cidrs: tuple[AddressBlock, ...]


@dataclass(frozen=True, kw_only=True)
class ObservedRouteTable(Observed):
    """A VPC route table: network, default flag and reported subnet assignment.

    ``assigned_subnet_ids`` is the platform's assignment in listed order.
    """

    state: str
    network_id: str
    default: bool
    assigned_subnet_ids: tuple[str, ...]


@dataclass(frozen=True)
class RouteNextHop:
    """A route's requested next hop.

    ``allocation_id`` is ``None`` when the allocation member is unset or names
    no allocation, as every legacy reader treated an empty id.
    """

    allocation_id: str | None
    default_egress_gateway: bool


@dataclass(frozen=True, kw_only=True)
class ObservedRoute(Observed):
    """A VPC route: destination, next hop and platform redistribution.

    ``redistributed`` is true only when the platform reports the route as
    redistributed into every table of the network. ``next_hop_sha256`` is
    the digest of the exact requested next hop, unknown fields included.
    """

    description: str
    destination: str
    next_hop: RouteNextHop
    next_hop_sha256: str
    redistributed: bool


@dataclass(frozen=True, kw_only=True)
class ObservedSecurityGroup(Observed):
    """A VPC Security Group: its network and whether it is the VPC default."""

    state: str
    network_id: str
    default: bool


@dataclass(frozen=True, kw_only=True)
class ObservedSecurityRule(Observed):
    """A Security Group rule, as much as access decisions read.

    Enum fields are provider names, or decimal text for a number this SDK does
    not define. ``ingress_destination_ports`` is ``None`` unless the rule
    matches ingress traffic.
    """

    access: str
    protocol: str
    rule_type: str
    ingress_destination_ports: tuple[int, ...] | None


@dataclass(frozen=True, kw_only=True)
class ObservedServiceAccount(Observed):
    """An IAM Service Account: identity and ownership labels only."""


@dataclass(frozen=True, kw_only=True)
class ObservedGroup(Observed):
    """An IAM group: identity and ownership labels only."""


@dataclass(frozen=True, kw_only=True)
class ObservedGroupMembership(Observed):
    """One IAM group membership; ``fingerprint.spec_sha256`` identifies the grant."""


@dataclass(frozen=True, kw_only=True)
class ObservedAccessPermit(Observed):
    """One IAM access permit; ``fingerprint.spec_sha256`` identifies the grant."""


@dataclass(frozen=True, kw_only=True)
class ObservedAuthorizedKey(Observed):
    """A Service Account authorized public key.

    ``public_key`` is the provider text as read (public material only).
    ``expires`` is true only for a present, non-zero expiry timestamp: the
    provider returns a zero timestamp for a key without one.
    """

    service_account_id: str
    public_key: str
    description: str
    expires: bool


@dataclass(frozen=True, kw_only=True)
class ObservedImage(Observed):
    """A Compute boot image: identity and the family it was resolved from."""

    image_family: str


# --- adapter-side conversion (descriptor access only, no SDK imports) -------


def _pb(message: Any) -> Any:
    protobuf = getattr(message, "__pb2_message__", None)
    if protobuf is None:
        raise TypeError("Observation requires a generated Nebius message")
    return protobuf


def _sha(protobuf: Any) -> str:
    return hashlib.sha256(protobuf.SerializeToString(deterministic=True)).hexdigest()


def _field(protobuf: Any, name: str) -> Any | None:
    """A present singular submessage, else ``None``."""
    if name not in protobuf.DESCRIPTOR.fields_by_name or not protobuf.HasField(name):
        return None
    return getattr(protobuf, name)


def enum_name(protobuf: Any, name: str) -> str:
    """The provider name of an enum field, or its number if unrecognized."""
    number = getattr(protobuf, name)
    value = protobuf.DESCRIPTOR.fields_by_name[name].enum_type.values_by_number.get(number)
    return value.name if value is not None else str(number)


def semantic_digest(spec: Any) -> str:
    """Compare intent with documented defaults, preserving unknown fields.

    Subnet create/readback expands omitted pool inheritance and CIDR defaults:
    https://docs.nebius.com/terraform-provider/reference/resources/vpc_v1_subnet
    Allocation CIDRs default to /32:
    https://docs.nebius.com/rest-api/vpc/v1/allocations/create
    Normalize copies only; the original request remains the replay authority.
    """
    protobuf = type(spec)()
    protobuf.CopyFrom(spec)

    def normalize(value: Any) -> None:
        if value.DESCRIPTOR.full_name == "nebius.vpc.v1.SubnetSpec":
            for name in ("ipv4_private_pools", "ipv4_public_pools"):
                if not value.HasField(name):
                    getattr(value, name).use_network_pools = True
        elif value.DESCRIPTOR.full_name == "nebius.vpc.v1.SubnetCidr":
            if value.max_mask_length == 0:
                value.max_mask_length = 32
            if value.state == 0:
                value.state = (
                    value.DESCRIPTOR.fields_by_name["state"]
                    .enum_type.values_by_name["AVAILABLE"]
                    .number
                )
        elif value.DESCRIPTOR.full_name in {
            "nebius.vpc.v1.IPv4PrivateAllocationSpec",
            "nebius.vpc.v1.IPv4PublicAllocationSpec",
        }:
            if not value.cidr:
                value.cidr = "/32"
        for descriptor, content in value.ListFields():
            if descriptor.message_type is None:
                continue
            if descriptor.is_repeated:
                if descriptor.message_type.GetOptions().map_entry:
                    continue
                for item in content:
                    normalize(item)
            else:
                normalize(content)
                if content.ByteSize() == 0:
                    value.ClearField(descriptor.name)

    normalize(protobuf)
    return _sha(protobuf)


def fingerprint(resource: Any) -> Fingerprint:
    """Digests of one generated read."""
    protobuf = _pb(resource)
    metadata = type(protobuf.metadata)()
    metadata.CopyFrom(protobuf.metadata)
    metadata.ClearField("resource_version")
    metadata.ClearField("updated_at")
    fields = protobuf.DESCRIPTOR.fields_by_name
    spec = protobuf.spec if "spec" in fields else None
    status = protobuf.status if "status" in fields else None
    return Fingerprint(
        metadata_sha256=_sha(metadata),
        spec_sha256=_sha(spec) if spec is not None else "",
        status_sha256=_sha(status) if status is not None else "",
        semantic_spec_sha256=semantic_digest(spec) if spec is not None else "",
        revision_metadata_sha256=_sha(protobuf.metadata),
    )


def identity(resource: Any, *, retain_source: bool = False) -> dict[str, Any]:
    """Keyword arguments for :class:`Observed` from one generated read."""
    protobuf = _pb(resource)
    metadata = protobuf.metadata
    status = _field(protobuf, "status")
    reconciling = bool(
        status is not None
        and "reconciling" in status.DESCRIPTOR.fields_by_name
        and status.reconciling
    )
    return {
        "id": metadata.id,
        "parent_id": metadata.parent_id,
        "name": metadata.name,
        "labels": tuple(sorted((str(k), str(v)) for k, v in metadata.labels.items())),
        "resource_version": int(metadata.resource_version),
        "fingerprint": fingerprint(resource),
        "reconciling": reconciling,
        "_source": ProviderSource(protobuf) if retain_source else None,
    }


def allocation(resource: Any, *, retain_source: bool = False) -> ObservedAllocation:
    """Convert one generated Allocation read."""
    protobuf = _pb(resource)
    spec = protobuf.spec
    family = spec.WhichOneof("ip_spec") or ""
    requested: Any = getattr(spec, family) if family else None
    pool = requested.WhichOneof("pool") if requested is not None else None
    legacy_public_address = None
    if family == "ipv4_public" and "address" in requested.DESCRIPTOR.fields_by_name:
        legacy_public_address = str(requested.address) or None
    status = protobuf.status
    details = status.details
    assignment: Any = _field(status, "assignment")
    kind = assignment.WhichOneof("type") if assignment is not None else None
    interface = None
    load_balancer_id = None
    if kind == "network_interface":
        interface = InterfaceAssignment(
            assignment.network_interface.instance_id, assignment.network_interface.name
        )
    elif kind == "load_balancer":
        load_balancer_id = assignment.load_balancer.id
    return ObservedAllocation(
        **identity(resource, retain_source=retain_source),
        family=family,
        legacy_public_address=legacy_public_address,
        requested_cidr=requested.cidr if requested is not None else "",
        requested_subnet_id=requested.subnet_id if pool == "subnet_id" else "",
        requested_pool_id=requested.pool_id if pool == "pool_id" else "",
        state=enum_name(status, "state"),
        allocated_cidr=details.allocated_cidr,
        subnet_id=details.subnet_id,
        pool_id=details.pool_id,
        static=bool(status.static),
        assigned=bool(assignment is not None and assignment.ByteSize()),
        interface=interface,
        load_balancer_id=load_balancer_id,
        assignment_present=assignment is not None,
    )


def _legacy_text(protobuf: Any, name: str) -> str | None:
    """A non-empty string field the supported schema lacks, if a source has it."""
    if protobuf is None or name not in protobuf.DESCRIPTOR.fields_by_name:
        return None
    return str(getattr(protobuf, name)) or None


def _legacy_int(protobuf: Any, name: str) -> int | None:
    """An integer field the supported schema lacks, if a source defines it."""
    if protobuf is None or name not in protobuf.DESCRIPTOR.fields_by_name:
        return None
    return int(getattr(protobuf, name))


def _network_interface(nic: Any) -> NetworkInterface:
    public = _field(nic, "public_ip_address")
    primary = _field(nic, "ip_address")
    return NetworkInterface(
        name=nic.name,
        subnet_id=nic.subnet_id,
        primary_allocation_id=primary.allocation_id if primary is not None else "",
        public=(
            PublicAddressSpec(
                allocation_id=public.allocation_id,
                static=bool(public.static),
                legacy_address=_legacy_text(public, "address"),
            )
            if public is not None
            else None
        ),
        alias_allocation_ids=tuple(alias.allocation_id for alias in nic.aliases),
        security_group_ids=tuple(group.id for group in nic.security_groups),
    )


def instance_creation(request: Any, request_sha256: str) -> ObservedInstanceCreation:
    """Read ownership evidence without retaining the private request."""
    protobuf = _pb(request)
    metadata, spec = protobuf.metadata, protobuf.spec
    return ObservedInstanceCreation(
        request_sha256=request_sha256,
        parent_id=metadata.parent_id,
        name=metadata.name,
        labels=tuple(sorted(metadata.labels.items())),
        boot_disk_id=spec.boot_disk.existing_disk.id,
        interfaces=tuple(_network_interface(nic) for nic in spec.network_interfaces),
    )


def _network_interface_status(nic: Any) -> NetworkInterfaceStatus:
    primary = _field(nic, "ip_address")
    public = _field(nic, "public_ip_address")
    return NetworkInterfaceStatus(
        name=nic.name,
        address=primary.address if primary is not None else "",
        allocation_id=primary.allocation_id if primary is not None else "",
        public_address=public.address if public is not None else "",
        public_allocation_id=public.allocation_id if public is not None else "",
    )


def instance(
    resource: Any, *, retain_source: bool = False, include_user_data: bool = False
) -> ObservedInstance:
    """Convert one generated Compute Instance read."""
    protobuf = _pb(resource)
    spec = protobuf.spec
    boot_disk = _field(spec, "boot_disk")
    existing = _field(boot_disk, "existing_disk") if boot_disk is not None else None
    boot_disk_id = (existing.id if existing is not None else "") or (
        _legacy_text(boot_disk, "disk_id") or ""
    )
    resources = spec.resources
    user_data = str(spec.cloud_init_user_data)
    without_public = type(spec)()
    without_public.CopyFrom(spec)
    for nic in without_public.network_interfaces:
        nic.ClearField("public_ip_address")
    without_addresses = type(spec)()
    without_addresses.CopyFrom(without_public)
    for nic in without_addresses.network_interfaces:
        nic.ClearField("aliases")
    return ObservedInstance(
        **identity(resource, retain_source=retain_source),
        state=enum_name(protobuf.status, "state"),
        interfaces=tuple(_network_interface(nic) for nic in spec.network_interfaces),
        interface_status=tuple(
            _network_interface_status(nic) for nic in protobuf.status.network_interfaces
        ),
        boot_disk_id=boot_disk_id,
        platform=resources.platform,
        preset=resources.preset if resources.WhichOneof("size") == "preset" else None,
        legacy_cores=_legacy_int(resources, "cores"),
        legacy_memory_gb=_legacy_int(resources, "memory_gb"),
        user_data_sha256=hashlib.sha256(user_data.encode("utf-8")).hexdigest(),
        spec_sha256_without_public=_sha(without_public),
        spec_sha256_without_addresses=_sha(without_addresses),
        user_data=PrivateText(user_data) if include_user_data else None,
    )


def disk(resource: Any, *, retain_source: bool = False) -> ObservedDisk:
    """Convert one generated Compute Disk read."""
    protobuf = _pb(resource)
    status = protobuf.status
    return ObservedDisk(
        **identity(resource, retain_source=retain_source),
        state=enum_name(status, "state"),
        legacy_status=_legacy_text(status, "status"),
        type=enum_name(protobuf.spec, "type"),
        source_image_id=status.source_image_id,
        size_bytes=int(status.size_bytes),
        block_size_bytes=int(status.block_size_bytes),
        read_write_attachment=status.read_write_attachment,
        read_only_attachments=tuple(status.read_only_attachments),
    )


def network(resource: Any, *, retain_source: bool = False) -> ObservedNetwork:
    """Convert one generated VPC Network read."""
    protobuf = _pb(resource)
    spec = protobuf.spec

    group = spec.ipv4_private_pools
    references = group.pools
    reference_fields = group.DESCRIPTOR.fields_by_name["pools"].message_type.fields_by_name
    legacy = (
        tuple(str(ref.pool_id) for ref in references) if "pool_id" in reference_fields else None
    )
    return ObservedNetwork(
        **identity(resource, retain_source=retain_source),
        state=enum_name(protobuf.status, "state"),
        default_route_table_id=protobuf.status.default_route_table_id,
        private_pool_ids=tuple(ref.id for ref in references),
        legacy_private_pool_ids=legacy,
    )


def _address_block(cidr: Any) -> AddressBlock:
    return AddressBlock(
        cidr=cidr.cidr,
        state=enum_name(cidr, "state"),
        max_mask_length=int(cidr.max_mask_length),
    )


def _subnet_pools(group: Any) -> SubnetPools:
    use_network_pools = bool(group.use_network_pools)
    pools = []
    for pool in group.pools:
        blocks = []
        for cidr in pool.cidrs:
            blocks.append(_address_block(cidr))
        pools.append(tuple(blocks))
    return SubnetPools(use_network_pools=use_network_pools, pools=tuple(pools))


def subnet(resource: Any, *, retain_source: bool = False) -> ObservedSubnet:
    """Convert one generated VPC Subnet read."""
    protobuf = _pb(resource)
    spec = protobuf.spec
    status = protobuf.status
    return ObservedSubnet(
        **identity(resource, retain_source=retain_source),
        state=enum_name(status, "state"),
        network_id=spec.network_id,
        route_table_id=spec.route_table_id,
        private_pools=_subnet_pools(spec.ipv4_private_pools),
        public_pools=_subnet_pools(spec.ipv4_public_pools),
        attached_route_table_id=status.route_table.id,
        attached_route_table_default=bool(status.route_table.default),
        status_private_pools=tuple(
            SubnetStatusPool(pool_id=pool.pool_id, cidrs=tuple(pool.cidrs))
            for pool in status.ipv4_private_pools
        ),
        status_private_cidrs=tuple(status.ipv4_private_cidrs),
    )


def pool(resource: Any, *, retain_source: bool = False) -> ObservedPool:
    """Convert one generated VPC Pool read."""
    protobuf = _pb(resource)
    return ObservedPool(
        **identity(resource, retain_source=retain_source),
        cidrs=tuple(_address_block(cidr) for cidr in protobuf.spec.cidrs),
    )


def route_table(resource: Any, *, retain_source: bool = False) -> ObservedRouteTable:
    """Convert one generated VPC RouteTable read."""
    protobuf = _pb(resource)
    status = protobuf.status
    return ObservedRouteTable(
        **identity(resource, retain_source=retain_source),
        state=enum_name(status, "state"),
        network_id=protobuf.spec.network_id,
        default=bool(status.default),
        assigned_subnet_ids=tuple(status.assignment.subnets),
    )


_ROUTE_STATUS_TYPE_FIELD = 3
_ROUTE_STATUS_REDISTRIBUTED = 2


def _redistributed(status: Any) -> bool:
    """The platform's redistributed route type, also from an older schema.

    A schema without ``RouteStatus.type`` keeps it in the unknown fields as a
    varint; as with a known singular enum, the last encoded value wins.
    """
    if "type" in status.DESCRIPTOR.fields_by_name:
        return int(status.type) == _ROUTE_STATUS_REDISTRIBUTED
    from google.protobuf.unknown_fields import UnknownFieldSet  # type: ignore[import-untyped]

    kind = None
    for item in UnknownFieldSet(status):
        if item.field_number == _ROUTE_STATUS_TYPE_FIELD and item.wire_type == 0:
            kind = item.data
    return kind == _ROUTE_STATUS_REDISTRIBUTED


def route(resource: Any, *, retain_source: bool = False) -> ObservedRoute:
    """Convert one generated VPC Route read."""
    protobuf = _pb(resource)
    spec = protobuf.spec
    next_hop = spec.next_hop
    return ObservedRoute(
        **identity(resource, retain_source=retain_source),
        description=spec.description,
        destination=spec.destination.cidr,
        next_hop=RouteNextHop(
            allocation_id=(next_hop.allocation.id or None)
            if next_hop.HasField("allocation")
            else None,
            default_egress_gateway=bool(next_hop.default_egress_gateway),
        ),
        next_hop_sha256=_sha(next_hop),
        redistributed=_redistributed(protobuf.status),
    )


def security_group(resource: Any, *, retain_source: bool = False) -> ObservedSecurityGroup:
    """Convert one generated VPC SecurityGroup read."""
    protobuf = _pb(resource)
    return ObservedSecurityGroup(
        **identity(resource, retain_source=retain_source),
        state=enum_name(protobuf.status, "state"),
        network_id=protobuf.spec.network_id,
        default=bool(protobuf.status.default),
    )


def security_rule(resource: Any, *, retain_source: bool = False) -> ObservedSecurityRule:
    """Convert one generated VPC SecurityRule read."""
    protobuf = _pb(resource)
    spec = protobuf.spec
    return ObservedSecurityRule(
        **identity(resource, retain_source=retain_source),
        access=enum_name(spec, "access"),
        protocol=enum_name(spec, "protocol"),
        rule_type=enum_name(spec, "type"),
        ingress_destination_ports=(
            tuple(spec.ingress.destination_ports) if spec.HasField("ingress") else None
        ),
    )


def service_account(resource: Any, *, retain_source: bool = False) -> ObservedServiceAccount:
    """Convert one generated IAM ServiceAccount read."""
    return ObservedServiceAccount(**identity(resource, retain_source=retain_source))


def group(resource: Any, *, retain_source: bool = False) -> ObservedGroup:
    """Convert one generated IAM Group read."""
    return ObservedGroup(**identity(resource, retain_source=retain_source))


def group_membership(resource: Any, *, retain_source: bool = False) -> ObservedGroupMembership:
    """Convert one generated IAM GroupMembership read."""
    return ObservedGroupMembership(**identity(resource, retain_source=retain_source))


def access_permit(resource: Any, *, retain_source: bool = False) -> ObservedAccessPermit:
    """Convert one generated IAM AccessPermit read."""
    return ObservedAccessPermit(**identity(resource, retain_source=retain_source))


def authorized_key(resource: Any, *, retain_source: bool = False) -> ObservedAuthorizedKey:
    """Convert one generated IAM AuthPublicKey read."""
    spec = _pb(resource).spec
    account = _field(spec, "account")
    service_account = _field(account, "service_account") if account is not None else None
    expiry = _field(spec, "expires_at")
    return ObservedAuthorizedKey(
        **identity(resource, retain_source=retain_source),
        service_account_id=service_account.id if service_account is not None else "",
        public_key=spec.data,
        description=spec.description,
        expires=expiry is not None and bool(expiry.seconds or expiry.nanos),
    )


def image(resource: Any, *, retain_source: bool = False) -> ObservedImage:
    """Convert one generated Compute Image read."""
    return ObservedImage(
        **identity(resource, retain_source=retain_source),
        image_family=_pb(resource).spec.image_family,
    )
