"""Read-only SDK and configured-peer boundary for ordinary route planning."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, cast

from ..enforced_routing import compile_policies, resolve_sources
from ..nebius.errors import NebiusIdentityError, NetworkResolutionError
from ..nebius.policy import ReadPolicy
from ..nebius.vpc import (
    CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY,
    DETACHED_ROUTE_RECEIPTS_CAPABILITY,
    Scope,
    VpcObservation,
    exact_or_none,
    get_network,
    get_pool,
    get_route_table,
    list_routes_in,
    observe_vpc_subnets,
    resolve_gateway_network,
    route_is_redistributed,
    route_table_isolated,
    verify_workload_tenants,
)
from ..nebius_pagination import NebiusPaginationError
from .ordinary_route_ownership import RouteJournal
from .ordinary_route_policy import Policy, freeze, prefix
from .replacement_cloud import message_digest, resource_id, single_nic_status
from .route_manager import AGENT_CAPABILITIES_SCHEMA, RouteManager
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    InstanceCloudState,
    allocation_observation,
    instance_cloud_state,
    vm_ha_request_kwargs,
)

_LIST_CONTEXT = "Ordinary route resource"


def _get(service: Any, request: Any) -> Any:
    return service.get(request, **vm_ha_request_kwargs()).wait()


def bound_subnets(infrastructure: dict) -> frozenset[str]:
    """The workload subnet ids a frozen ``infrastructure`` names as route targets.

    The admission rule for re-observing a reviewed binding or intent
    (``Discovery.admitted_foreign``): a subnet of another project is a
    candidate only when the frozen infrastructure already names it, so one
    frozen before stage 4b, which names none, re-observes as it was frozen.
    Infrastructure without targets admits none.
    """

    return frozenset(str(target["subnet_id"]) for target in infrastructure.get("targets", ()))


def _ready(resource: Any) -> bool:
    state = getattr(getattr(resource, "status", None), "state", None)
    return getattr(state, "name", str(state)) == "READY"


def _effective_table(
    observation: VpcObservation,
    subnet: Any,
    default_table: str,
    observed_tables: frozenset[str] | None = None,
) -> str:
    """The route table ``subnet`` uses, or ``""`` when it has none (D-b).

    A settled attachment, or the VPC default when nothing is attached, is the
    answer, as before, and so is a pending detachment (``spec.route_table_id``
    cleared while ``status.route_table`` still names the old, non-default
    table): the status table, as at HEAD. An attachment that is pending
    (requested in ``spec.route_table_id`` but not in status) or that disagrees
    with the requested table is not settled evidence:
    ``RuntimeError("Route table assignment evidence is incomplete")``. A subnet
    with nothing attached or requested in a VPC without a default table still
    has no table (``""``), as before; the caller decides whether that matters.

    ``observed_tables`` is the set of tables vpngw reads this tick. Given it, an
    unsettled attachment fails closed only when it can involve one of them:
    the requested table or the attached table is observed, or nothing is
    attached and the VPC default is observed. Any other subnet is not evidence
    about an observed table's membership; it gets the answer HEAD computed
    (``status.route_table.id`` or the default), so a subnet moving between two
    tables vpngw does not observe cannot fail the tick. Without it (a selected
    workload subnet, whose table is what vpngw acts on) every unsettled
    attachment fails closed.
    """

    try:
        return observation.effective_route_table_id(subnet, default_route_table_id=default_table)
    except NebiusIdentityError:
        # Raised for an unsettled attachment, or for no table at all with no
        # default; only a requested table tells the first case from the second.
        requested = str(getattr(getattr(subnet, "spec", None), "route_table_id", "") or "")
    if not requested:
        return ""
    status = getattr(getattr(subnet, "status", None), "route_table", None)
    attached = str(getattr(status, "id", "") or "")
    # What HEAD used: the attached table, else the VPC default.
    head_table = attached or default_table
    if observed_tables is not None and not ({requested, head_table} & observed_tables):
        return head_table
    raise RuntimeError("Route table assignment evidence is incomplete")


@dataclass
class Discovery:
    manager: Any
    deployment: Any
    local: dict
    journal: RouteJournal
    routes: RouteManager
    summarize: bool = False
    force_copy: bool = False
    # Which active tables need a private copy (see ``observe_infrastructure``).
    # Only workstation planning passes True; the default is the runtime owner's
    # rule, so an agent never changes rule by omission.
    isolate_tables: bool = False
    # Which workload subnets of other projects on the VPC may be selected
    # (REQ-048, stage 4b). None admits every one: workstation planning of a
    # new intent or binding. A set admits only those ids: re-observing a
    # frozen binding or intent passes ``bound_subnets`` of it. The default
    # admits none, the rule before stage 4b, so no caller widens by omission.
    admitted_foreign: frozenset[str] | None = frozenset()
    # Never carry capability evidence across discovery instances or Compute IDs.
    _capable: set[tuple[str, str, str]] = field(
        default_factory=set, init=False, repr=False, compare=False
    )

    def verify_workload_owners(self, sdk: Any, subnets: Iterable[Any], policy: ReadPolicy) -> None:
        subnets = tuple(subnets)
        verify_workload_tenants(sdk, self.manager.project_id, subnets, policy=policy)
        if self.admitted_foreign is None:
            from ..nebius.vpc import verify_workload_projects

            group = self.local.get("gateway_group", {})
            additional = tuple(group.get("additional_workload_project_ids") or ())
            if additional:
                verify_workload_projects(
                    sdk,
                    gateway_project=self.manager.project_id,
                    additional_project_ids=additional,
                    tenant_id=str(self.local.get("tenant_id") or ""),
                    region_id=str(self.local.get("region_id") or ""),
                    network=get_network(sdk, network_id=group["network_id"], policy=policy),
                    subnets=subnets,
                    policy=policy,
                )

    def routing_admission(self) -> dict[str, str]:
        """Reprove installed guest protection before workstation cloud effects.

        Planning intentionally works before an upgrade. Mutation uses the
        installed verifier, so a newer workstation cannot enable aggregate
        routing on an older, unprepared guest.
        """
        import hashlib
        import json
        import re
        import shlex

        from .ordinary_handoff import _connection
        from .ssh_push import SSHPush

        instances = tuple(self.deployment.iter_instance_configs())
        targets = self.manager.inspect_ordinary_targets(item.hostname for item in instances)
        if not instances or set(targets) != {item.hostname for item in instances}:
            raise RuntimeError("Routing admission requires every configured gateway")
        ssh = SSHPush(ssh_policy=self.routes._ssh_policy)
        result = {}
        for instance in instances:
            generation = hashlib.sha256(instance.config_yaml.encode()).hexdigest()
            probe = (
                "import hashlib,json\nfrom nebius_vpngw import routing_semantics as s\n"
                "raw,cfg=s._configuration()\n"
                f"if hashlib.sha256(raw).hexdigest()!={generation!r} or cfg.get('vm_ha') is not None:\n"
                "    raise RuntimeError('Routing configuration changed')\n"
                "print(json.dumps(s.require()))\n"
            )
            with _connection(ssh, targets[instance.hostname][1], instance, self.local) as client:
                _, stdout, _ = client.exec_command(
                    "sudo -n /usr/bin/python3 -B -c " + shlex.quote(probe), timeout=30
                )
                raw = stdout.read(1025)
                if len(raw) > 1024 or stdout.channel.recv_exit_status() != 0:
                    raise RuntimeError("Gateway routing requires verified normal apply admission")
            try:
                admission = json.loads(raw)
            except (ValueError, UnicodeError):
                raise RuntimeError("Gateway routing admission is unavailable") from None
            if not isinstance(admission, str) or not re.fullmatch("[0-9a-f]{64}", admission):
                raise RuntimeError("Gateway routing admission is malformed")
            result[instance.hostname] = admission
        return result

    def require_cross_project_agents(self, subnet_ids: Iterable[str]) -> None:
        """Refuse route effects on a VPC shared with other projects on an older gateway.

        ``subnet_ids`` is an observation's ``cross_project_subnets``: the
        subnets of other projects attached to the VPC. A gateway's route owner
        re-observes the VPC with its installed release, and a release before
        stage 4b reads only gateway-project subnets, so it cannot reproduce
        infrastructure that subnets of other projects shaped (REQ-048 version
        skew). With any such subnet, every configured gateway must advertise
        ``CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY``; otherwise
        ``CrossProjectAgentRequired``. Call it before any route or runtime
        binding effect. No gateway is contacted when ``subnet_ids`` is empty.
        """
        if tuple(subnet_ids):
            self._require_feature(CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY)

    def require_detached_agent(self) -> None:
        self._require_feature(DETACHED_ROUTE_RECEIPTS_CAPABILITY)

    def _require_feature(self, feature: str) -> None:
        import json
        import shlex

        from .ordinary_handoff import _connection
        from .recovery import CrossProjectAgentRequired, DetachedRouteAgentRequired
        from .ssh_push import SSHPush

        pending = tuple(self.deployment.iter_instance_configs())
        if not pending:
            raise RuntimeError("Routing admission has no configured gateway")
        targets = self.manager.inspect_ordinary_targets(item.hostname for item in pending)
        if set(targets) != {item.hostname for item in pending}:
            raise RuntimeError("Routing admission requires every configured gateway")
        ssh = SSHPush(ssh_policy=self.routes._ssh_policy)
        command = "sudo -n /usr/bin/python3 -B -m nebius_vpngw.agent.main " + shlex.quote(
            "--agent-capabilities"
        )
        for instance in pending:
            key = (instance.hostname, targets[instance.hostname][0], feature)
            if key in self._capable:
                continue
            with _connection(ssh, targets[instance.hostname][1], instance, self.local) as client:
                _, stdout, _ = client.exec_command(command, timeout=30)
                raw = stdout.read(65537)
                status = stdout.channel.recv_exit_status()
            payload: Any = None
            if status == 0 and len(raw) <= 65536:
                try:
                    payload = json.loads(raw)
                except (ValueError, UnicodeError):
                    payload = None
            features = payload.get("features") if isinstance(payload, dict) else None
            if (
                not isinstance(payload, dict)
                or payload.get("schema") != AGENT_CAPABILITIES_SCHEMA
                or not isinstance(features, list)
                or feature not in features
            ):
                if feature == DETACHED_ROUTE_RECEIPTS_CAPABILITY:
                    raise DetachedRouteAgentRequired(
                        f"Gateway {instance.hostname} needs an approved in-place upgrade before route swap"
                    )
                raise CrossProjectAgentRequired(
                    f"Gateway {instance.hostname} does not support workload subnets of other "
                    "projects on this VPC; run apply with this CLI version first"
                )
            self._capable.add(key)

    def observe_infrastructure(self, *, completed: bool = False) -> dict:
        """Read the frozen VPC boundary: network, workload subnets, tables, routes.

        Every VPC read goes through ``nebius.vpc`` with bounded VM-HA request
        options. REQ-048 (stage 4b): a workload subnet of any project qualifies
        when it is attached to the selected VPC; the network, pools, route
        tables, gateway subnet and gateway NIC must belong to the gateway
        project. ``self.admitted_foreign`` chooses which subnets of other
        projects may be selected (None: all); the rest count only as route
        table consumers, never as selection carve-outs, so a frozen binding
        reproduces whatever is attached later. A selected subnet on a route
        table of another project is ``ForeignRouteTable``. A table's expected
        consumers are every subnet on the VPC that uses it, of any project, and
        must equal its ``status.assignment``. ``cross_project_subnets`` (not persisted) lists
        the VPC's subnets of other projects for ``require_cross_project_agents``.

        ``self.isolate_tables`` chooses which active tables need a private
        copy. True is the workstation planning rule (stage 4a): every active table
        that is not isolated (``nebius.vpc.route_table_isolated``) for a
        selected subnet using it. False is the rule the runtime route owner
        has always applied, kept so a running gateway bound before 4a keeps
        reconciling: the VPC default table, a table another gateway-project
        subnet also uses, or, with enforced routing, any table with more than
        one consumer. Either way ``force_copy`` and an unowned route to an
        enforced mandatory destination also convert, and the persisted
        ``infrastructure`` is the same.
        """
        from nebius.api.nebius.vpc import v1 as vpc

        sdk = self.manager._get_client()
        if sdk is None or not self.manager.project_id:
            raise RuntimeError("Ordinary route discovery requires an exact project and SDK")
        project = self.manager.project_id
        scope = Scope(
            project,
            tuple(self.local.get("gateway_group", {}).get("additional_workload_project_ids") or ()),
        )
        reads = ReadPolicy(request_kwargs=vm_ha_request_kwargs)
        network_id = str(self.local.get("gateway_group", {}).get("network_id") or "")
        if not network_id:
            try:
                selection = resolve_gateway_network(
                    sdk,
                    project_id=project,
                    network_id=None,
                    gateway_subnet_name=self.routes._gateway_subnet_name(self.local),
                    list_context=_LIST_CONTEXT,
                    policy=reads,
                )
            except NetworkResolutionError as error:
                reason = error.reason
                if reason in ("no-networks", "ambiguous"):
                    raise RuntimeError("Ordinary route VPC discovery is ambiguous") from error
                if reason == "gateway-subnet-inexact":
                    raise RuntimeError(
                        "Gateway subnet discovery returned foreign identity"
                    ) from error
                if reason == "gateway-subnet-unavailable":
                    raise RuntimeError("Gateway subnet discovery is unavailable") from error
                if reason == "gateway-subnet-elsewhere":
                    raise RuntimeError(
                        "Gateway subnet is not in the discovered gateway VPC; "
                        "set gateway_group.network_id explicitly"
                    ) from error
                if reason == "default-unavailable":
                    raise RuntimeError("Ordinary route VPC discovery is unavailable") from error
                if reason in ("default-inexact", "missing-id", "foreign-project"):
                    raise RuntimeError("Ordinary route network identity changed") from error
                raise
            network_id = selection.network_id
        network = exact_or_none(get_network, sdk, policy=VM_HA_EXACT_READ, network_id=network_id)
        if network is None or not scope.owns(network) or not _ready(network):
            raise RuntimeError("Ordinary route network identity changed")
        default_table = str(
            getattr(getattr(network, "status", None), "default_route_table_id", "") or ""
        )
        try:
            observation = observe_vpc_subnets(
                sdk, network_id=network_id, policy=reads, list_context=_LIST_CONTEXT
            )
        except NebiusIdentityError as error:
            # A subnet listed on another network: the listing cannot be
            # trusted, the same failure as any incomplete page.
            raise NebiusPaginationError(
                "Ordinary route resource inventory is unavailable"
            ) from error
        # Every subnet attached to the selected VPC, of any project, in listed
        # order (REQ-048). Candidates for selection are the gateway project's
        # and the admitted subnets of other projects.
        attached = observation.subnets_in(scope)
        candidates = tuple(
            subnet
            for subnet in attached
            if scope.owns(subnet)
            or (
                scope.selects_subnet(subnet)
                if self.admitted_foreign is None
                else resource_id(subnet) in self.admitted_foreign
            )
        )
        prefixes: set[str] = set()
        for reference in network.spec.ipv4_private_pools.pools:
            pool = exact_or_none(get_pool, sdk, policy=VM_HA_EXACT_READ, pool_id=reference.id)
            if pool is None or not pool.spec.cidrs:
                raise RuntimeError("VPC private pool observation is incomplete")
            prefixes.update(prefix(cidr.cidr) for cidr in pool.spec.cidrs)
        gateway_subnet_name = self.routes._gateway_subnet_name(self.local)
        # Only candidates carve their explicit CIDRs out of an inheriting
        # candidate. An unadmitted subnet of another project never changes the
        # selection: a binding frozen before stage 4b (admitting none) selects
        # as it did then, and one admitting the subnets it names selects as the
        # workstation did, since an unselected subnet's explicit CIDRs never
        # overlap the local prefixes.
        selected_raw, _diagnostics = self.routes._select_local_prefix_subnets(
            candidates,
            [
                ipaddress.IPv4Network(p)
                for p in self.local.get("gateway", {}).get("local_prefixes", [])
            ],
            target_network_id=network_id,
            gateway_subnet_name=gateway_subnet_name,
        )
        selected = cast(list[tuple[Any, list[ipaddress.IPv4Network]]], selected_raw)
        if not selected:
            from .recovery import WorkloadCoverageUnavailable

            raise WorkloadCoverageUnavailable(
                "No workload subnets match the approved local-prefix intent"
            )
        self.verify_workload_owners(sdk, (subnet for subnet, _ in selected), reads)
        selected_ids = {resource_id(subnet) for subnet, _ in selected}
        # The subnets whose addresses vpngw excludes and may enforce on: every
        # gateway-project subnet, as before stage 4b, and the selected subnets
        # of other projects. An unselected subnet of another project never
        # changes the persisted infrastructure or policy.
        subnets = tuple(
            subnet
            for subnet in attached
            if scope.owns(subnet) or resource_id(subnet) in selected_ids
        )
        subnet_map = {resource_id(subnet): subnet for subnet in subnets}
        for subnet in subnets:
            prefixes.update(str(cidr) for cidr in self.routes._effective_subnet_cidrs(subnet))
        policy = freeze(
            self.local, network_prefixes=tuple(sorted(prefixes)), summarize=self.summarize
        )
        enforcement = compile_policies(self.local)
        gateway_ids = {
            resource_id(s)
            for s in subnets
            if scope.owns(s) and s.metadata.name == gateway_subnet_name
        }
        if enforcement and len(gateway_ids) > 1:
            raise RuntimeError("Enforced routing gateway subnet identity is ambiguous")
        enforced_sources = (
            resolve_sources(
                enforcement,
                {
                    resource_id(s): tuple(str(p) for p in self.routes._effective_subnet_cidrs(s))
                    for s in subnets
                    if not s.spec.ipv4_private_pools.use_network_pools
                },
                gateway_subnet_id=next(iter(gateway_ids), ""),
            )
            if enforcement
            else {}
        )
        targets = []
        for subnet, _ in selected:
            if not _ready(subnet):
                raise RuntimeError("Workload subnet is not ready")
            table = _effective_table(observation, subnet, default_table)
            if not table:
                raise RuntimeError("Workload subnet has no exact current route table")
            targets.append(
                {
                    "subnet_id": resource_id(subnet),
                    "table_id": table,
                    "spec_sha256": message_digest(subnet.spec),
                }
            )
        active_tables = tuple(sorted({target["table_id"] for target in targets}))
        ledger = self.journal.inventory()
        transaction = self.journal.transaction()
        retained_tables = set()
        if transaction and (transaction["phase"] != "complete" or completed):
            retained_tables.update(transaction["intent"]["infrastructure"]["table_ids"])
            retained_tables.update(
                operation["resource_id"]
                for operation in transaction["operations"].values()
                if operation["request_type"] == "CreateRouteTableRequest"
                and operation["status"] == "settled"
            )
        table_ids = sorted(
            set(active_tables)
            | retained_tables
            | {record["table_id"] for record in self.journal.enforced_predecessors().values()}
            | {record["snapshot"]["parent_id"] for record in ledger.values()}
        )
        tables: dict[str, dict] = {}
        inventory: dict[str, tuple[Any, ...]] = {}
        conversions: list[dict] = []
        table_resources = {}
        observed_tables = frozenset(table_ids)
        for identifier in table_ids:
            table = exact_or_none(
                get_route_table, sdk, policy=VM_HA_EXACT_READ, route_table_id=identifier
            )
            if table is not None and identifier in active_tables and not scope.owns(table):
                from .recovery import ForeignRouteTable

                raise ForeignRouteTable(
                    "A selected workload subnet uses a route table of another project"
                )
            if (
                table is None
                or not scope.owns(table)
                or table.spec.network_id != network_id
                or not _ready(table)
            ):
                raise RuntimeError("Route table inventory crossed approved project or VPC")
            # The expected consumers are every subnet on the VPC that uses the
            # table, of any project (REQ-048), as its status.assignment lists.
            assigned = {
                resource_id(subnet)
                for subnet in attached
                if _effective_table(observation, subnet, default_table, observed_tables)
                == identifier
            }
            if set(table.status.assignment.subnets) != assigned:
                raise RuntimeError("Route table assignment evidence is incomplete")
            tables[identifier] = {
                "spec_sha256": message_digest(table.spec),
                "default": bool(table.status.default),
                "subnets": sorted(assigned),
            }
            table_resources[identifier] = table
            try:
                inventory[identifier] = list_routes_in(
                    sdk, route_table_id=identifier, policy=reads, list_context=_LIST_CONTEXT
                )
            except NebiusIdentityError as error:
                # A route listed from another table: as any incomplete page.
                raise NebiusPaginationError(
                    "Ordinary route resource inventory is unavailable"
                ) from error
            if self.isolate_tables:
                table_is_default = bool(table.status.default) or identifier == default_table
                shared = any(
                    not route_table_isolated(
                        target["subnet_id"], table_is_default=table_is_default, consumers=assigned
                    )
                    for target in targets
                    if target["table_id"] == identifier
                )
            else:
                shared = bool(
                    table.status.default
                    or assigned - selected_ids
                    or enforcement
                    and len(assigned) > 1
                )
            if identifier in active_tables and (
                self.force_copy
                or shared
                or any(
                    prefix(snapshot_route.spec.destination.cidr)
                    in policy.mandatory(tuple(assigned), enforced_sources)
                    and resource_id(snapshot_route) not in ledger
                    for snapshot_route in inventory[identifier]
                )
            ):
                conversions.extend(target for target in targets if target["table_id"] == identifier)
        from .ha_to_ordinary_routes import observe as observe_ha_conversion

        ha_conversion = observe_ha_conversion(
            project, self.journal.gateway, self.journal.snapshot(), targets, inventory
        )
        if ha_conversion is not None:
            selected_conversion = {t["subnet_id"]: t for t in conversions}
            ha_ids = {t["workload_subnet_id"] for t in ha_conversion["targets"]}
            selected_conversion.update(
                {t["subnet_id"]: t for t in targets if t["subnet_id"] in ha_ids}
            )
            conversions = list(selected_conversion.values())
        from .ordinary_route_conversion import copy_inventory
        from .ordinary_route_plan import request_record
        from .vm_ha_cloud import clone_nebius_sdk_message

        conversion_requests: dict[str, dict] = {}
        for target in conversions:
            source = target["table_id"]
            subnet = subnet_map[target["subnet_id"]]
            if subnet.metadata.resource_version <= 0:
                raise RuntimeError(
                    "Subnet conversion requires an exact optimistic-concurrency revision"
                )
            conversion = conversion_requests.setdefault(
                target["subnet_id"],
                {
                    "source": source,
                    # The platform adds redistributed routes to every table of
                    # the network, the new copy included: never copy them.
                    "routes": copy_inventory(
                        tuple(
                            route
                            for route in inventory[source]
                            if not route_is_redistributed(route)
                        )
                    ),
                    "subnets": {},
                },
            )
            conversion["subnets"][target["subnet_id"]] = request_record(
                vpc.UpdateSubnetRequest(
                    metadata=clone_nebius_sdk_message(subnet.metadata),
                    spec=clone_nebius_sdk_message(subnet.spec),
                )
            )
        return {
            "infrastructure": {
                "project": project,
                "network_id": network_id,
                "network_spec_sha256": message_digest(network.spec),
                "table_ids": table_ids,
                "tables": tables,
                "targets": sorted(targets, key=lambda item: item["subnet_id"]),
                "gateways": {},
                "excluded_prefixes": list(policy.excluded_prefixes),
                **(
                    {"enforced_sources": {k: list(v) for k, v in enforced_sources.items()}}
                    if enforcement
                    else {}
                ),
            },
            "allocations": {},
            "routes": inventory,
            "active_tables": active_tables,
            "conversions": sorted(conversions, key=lambda item: item["subnet_id"]),
            "conversion_requests": conversion_requests,
            "table_resources": table_resources,
            "subnet_resources": subnet_map,
            "policy": policy,
            # Not persisted: the VPC's subnets of other projects, for the
            # REQ-048 version-skew gate (``require_cross_project_agents``).
            "cross_project_subnets": tuple(
                sorted(resource_id(subnet) for subnet in attached if not scope.owns(subnet))
            ),
            **({"ha_conversion": ha_conversion} if ha_conversion is not None else {}),
        }

    def observe(self, *, completed: bool = False) -> dict:
        """Add exact Running gateway ownership to the frozen VPC boundary."""
        observation = self.observe_infrastructure(completed=completed)
        gateways, allocations = self.gateway_owners(
            observation, tuple(self.deployment.iter_instance_configs())
        )
        observation["infrastructure"]["gateways"] = gateways
        observation["allocations"] = allocations
        return observation

    def gateway_owners(self, observation: dict, instances: tuple) -> tuple[dict, dict]:
        """Observe only the supplied configured members, with exact ownership."""
        from nebius.api.nebius.vpc import v1 as vpc

        sdk = self.manager._get_client()
        project = self.manager.project_id
        scope = Scope(project or "")
        network_id = observation["infrastructure"]["network_id"]
        subnet_map = observation["subnet_resources"]
        found = self.manager.inspect_ordinary_targets(instance.hostname for instance in instances)
        if set(found) != {instance.hostname for instance in instances}:
            raise RuntimeError("Ordinary routes require all planned gateway identities")
        gateways, allocations = {}, {}
        for instance in instances:
            compute_id, _transport = found[instance.hostname]
            compute = self.manager.get_ha_instance(compute_id)
            if (
                resource_id(compute) != compute_id
                or compute.metadata.parent_id != project
                or instance_cloud_state(compute) is not InstanceCloudState.RUNNING
            ):
                raise RuntimeError("Ordinary route gateway is not the exact Running Compute")
            nic = single_nic_status(compute)
            spec_nic = next(
                item for item in compute.spec.network_interfaces if item.name == nic.name
            )
            subnet = subnet_map.get(str(spec_nic.subnet_id))
            # The gateway NIC is on a gateway-project subnet, never on a
            # selected workload subnet of another project.
            if subnet is None or not scope.owns(subnet) or subnet.spec.network_id != network_id:
                raise RuntimeError("Ordinary route gateway NIC crossed the selected VPC")
            allocation_id = str(nic.ip_address.allocation_id)
            allocation = _get(
                vpc.AllocationServiceClient(sdk), vpc.GetAllocationRequest(id=allocation_id)
            )
            owner = allocation_observation(allocation_id, allocation).owner
            if (
                resource_id(allocation) != allocation_id
                or allocation.metadata.parent_id != project
                or owner is None
                or owner.instance_id != compute_id
                or owner.network_interface_name != nic.name
                or allocation.status.details.subnet_id != subnet.metadata.id
            ):
                raise RuntimeError("Gateway primary allocation ownership is not exact")
            address = ipaddress.ip_network(
                str(allocation.status.details.allocated_cidr), strict=True
            )
            if (
                address.version != 4
                or address.prefixlen != 32
                or str(address.network_address) != str(nic.ip_address.address).split("/")[0]
            ):
                raise RuntimeError("Gateway route next hop lacks an exact IPv4 host allocation")
            allocations[instance.instance_index] = allocation_id
            gateways[str(instance.instance_index)] = {
                "name": instance.hostname,
                "compute_id": compute_id,
                "nic": nic.name,
                "subnet_id": subnet.metadata.id,
                "allocation_id": allocation_id,
            }
        return gateways, allocations

    def learned(self, policy: Policy) -> dict[str, tuple[str, ...]]:
        configured = {
            connection["name"]: connection for connection in self.local.get("connections", [])
        }
        return {
            connection.name: tuple(
                self.routes._get_bgp_learned_routes(
                    self.deployment, configured[connection.name], self.local
                )
            )
            for connection in policy.connections
            if connection.mode == "bgp"
        }
