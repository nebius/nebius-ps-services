"""VPNGW service capabilities and their SDK-independent dispatch layer.

Only the owning client resolves a live SDK. Read policies, budgets and response
data belong to individual calls. Guests can import these contracts without
loading the authenticated client or the SDK.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Protocol

from . import allocations as _allocations
from . import compute as _compute
from . import operations as _operations
from . import prepared as _prepared
from . import quotas as _quotas
from . import security_groups as _security_groups
from . import vpc as _vpc
from .identities import IdempotencyKey
from .mutations import (
    MUTATIONS,
    AcceptedOperation,
    LiveOperations,
    mutation_for_class,
)
from .observations import (
    Observed,
    ObservedAccessPermit,
    ObservedAllocation,
    ObservedAuthorizedKey,
    ObservedDisk,
    ObservedGroup,
    ObservedGroupMembership,
    ObservedImage,
    ObservedInstance,
    ObservedNetwork,
    ObservedPool,
    ObservedRoute,
    ObservedRouteTable,
    ObservedSecurityGroup,
    ObservedSecurityRule,
    ObservedServiceAccount,
    ObservedSubnet,
)
from .pagination import EvidencePage
from .policy import WORKSTATION_READ, ReadPolicy

_SDKProvider = Callable[[], Any]


class ComputeServices(Protocol):
    def get_instance(
        self,
        *,
        instance_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance: ...

    def get_instance_by_name(
        self,
        *,
        project_id: str,
        name: str,
        policy: ReadPolicy = WORKSTATION_READ,
        allow_absence: bool = True,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance | None: ...

    def list_instances(
        self,
        *,
        project_id: str,
        page_size: int,
        list_context: str = "Compute instance",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[ObservedInstance, ...]: ...

    def get_disk(self, *, disk_id: str, policy: ReadPolicy = WORKSTATION_READ) -> ObservedDisk: ...

    def get_disk_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedDisk | None: ...

    def get_image(
        self, *, image_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedImage: ...

    def get_latest_image_by_family(
        self, *, family: str, parent_id: str | None, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedImage: ...


class VpcServices(Protocol):
    def get_network(
        self,
        *,
        network_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedNetwork: ...

    def get_pool(
        self, *, pool_id: str, policy: ReadPolicy = WORKSTATION_READ, retain_source: bool = False
    ) -> ObservedPool: ...

    def get_subnet(
        self,
        *,
        subnet_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSubnet: ...

    def get_route_table(
        self,
        *,
        route_table_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedRouteTable: ...

    def get_route(
        self, *, route_id: str, policy: ReadPolicy = WORKSTATION_READ, retain_source: bool = False
    ) -> ObservedRoute: ...

    def get_subnet_by_name(
        self,
        *,
        project_id: str,
        name: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSubnet | None: ...

    def get_route_table_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedRouteTable | None: ...

    def list_subnets_on(
        self,
        *,
        network_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        list_context: str = "Subnet",
        retain_source: bool = False,
    ) -> tuple[ObservedSubnet, ...]: ...

    def list_route_tables(
        self, *, project_id: str, page_size: int, context: str, policy: ReadPolicy
    ) -> tuple[ObservedRouteTable, ...]: ...

    def list_routes_in(
        self,
        *,
        route_table_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        list_context: str = "Route",
        page_size: int = 1000,
        retain_source: bool = False,
    ) -> tuple[ObservedRoute, ...]: ...

    def route_evidence_page(self, *, route_table_id: str, policy: ReadPolicy) -> EvidencePage: ...

    def security_rule_evidence(self, *, group_id: str, policy: ReadPolicy) -> EvidencePage: ...

    def has_allocation_service(self) -> bool: ...

    def get_allocation(
        self,
        *,
        allocation_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedAllocation: ...

    def get_allocation_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedAllocation | None: ...

    def observe_subnets(
        self,
        *,
        network_id: str,
        policy: ReadPolicy,
        list_context: str = "Subnet",
        retain_source: bool = False,
    ) -> _vpc.VpcObservation: ...

    def verify_workload_tenants(
        self, gateway_project: str, subnets: Iterable[ObservedSubnet], *, policy: ReadPolicy
    ) -> None: ...

    def list_allocations(
        self, *, project_id: str, context: str = "Allocation", policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[ObservedAllocation, ...]: ...

    def get_security_group(
        self,
        *,
        group_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSecurityGroup: ...

    def get_security_rule(
        self,
        *,
        rule_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSecurityRule: ...

    def list_security_groups(
        self, *, project_id: str, context: str, page_size: int, policy: ReadPolicy
    ) -> tuple[ObservedSecurityGroup, ...]: ...

    def list_security_groups_on(
        self, *, network_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[ObservedSecurityGroup, ...]: ...

    def list_security_rules(
        self,
        *,
        group_id: str,
        context: str,
        policy: ReadPolicy,
        page_size: int = 1000,
        retain_source: bool = False,
    ) -> tuple[ObservedSecurityRule, ...]: ...

    def get_vpc_object(
        self, kind: str, identifier: str, *, policy: ReadPolicy = WORKSTATION_READ
    ) -> Observed: ...

    def resolve_gateway_network(
        self,
        *,
        project_id: str,
        network_id: str | None,
        gateway_subnet_name: str | None = None,
        list_context: str = "Network",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> _vpc.NetworkSelection: ...

    def other_network_names(
        self, *, project_id: str, selected_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[str, ...]: ...

    def verify_workload_projects(
        self,
        *,
        gateway_project: str,
        additional_project_ids: Iterable[str],
        tenant_id: str,
        region_id: str,
        network: ObservedNetwork,
        subnets: Iterable[ObservedSubnet] | None = None,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> None: ...

    def read_quota(
        self,
        *,
        name: str,
        region: str,
        tenant_id: str,
        project_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> _quotas.QuotaReading: ...


class IamServices(Protocol):
    def find_service_account(self, project_id: str, name: str) -> ObservedServiceAccount | None: ...

    def find_group(self, project_id: str, name: str) -> ObservedGroup | None: ...

    def get_group(self, identifier: str, *, policy: ReadPolicy) -> ObservedGroup: ...

    def get_group_membership(
        self, identifier: str, *, policy: ReadPolicy
    ) -> ObservedGroupMembership: ...

    def get_access_permit(self, identifier: str, *, policy: ReadPolicy) -> ObservedAccessPermit: ...

    def list_group_member_ids(self, group_id: str) -> tuple[str, ...]: ...

    def list_access_permits(self, group_id: str) -> tuple[tuple[str, str], ...]: ...

    def list_service_account_keys(
        self, service_account_id: str, *, policy: ReadPolicy
    ) -> tuple[ObservedAuthorizedKey, ...]: ...

    def verify_service_account_profile(
        self,
        *,
        expected_service_account_id: str,
        expected_project_id: str | None,
        expected_service_account_name: str | None = None,
    ) -> tuple[str, str, str]: ...


class OperationServices(Protocol):
    def submit(
        self,
        request: _prepared.PreparedRequest,
        *,
        idempotency_key: IdempotencyKey | None = None,
        **options: Any,
    ) -> AcceptedOperation: ...

    def ref(self, request_name: str, identifier: str) -> _operations.OperationRef: ...

    def for_resource(self, request_name: str) -> _operations.ResourceOperations: ...


class VpcAccess(Protocol):
    """Borrow VPC access without acquiring the client lifecycle."""

    @property
    def vpc(self) -> VpcServices: ...


class CloudServices(VpcAccess, Protocol):
    """Borrow a client's service groups. The caller retains ownership."""

    @property
    def compute(self) -> ComputeServices: ...

    @property
    def iam(self) -> IamServices: ...

    @property
    def operations(self) -> OperationServices: ...


class _ComputeServices:
    """Exact Compute reads against the owning client's SDK."""

    def __init__(self, sdk: _SDKProvider) -> None:
        self._provider = sdk

    def get_instance(
        self,
        *,
        instance_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance:
        """Read one instance; a runner policy builds a fresh service per attempt.

        ``retain_source`` keeps the exact read for a same-read Compute update;
        ``include_user_data`` keeps the private cloud-init text.
        """
        return _compute.get_instance(
            self._provider(),
            instance_id=instance_id,
            policy=policy,
            retain_source=retain_source,
            include_user_data=include_user_data,
        )

    def get_instance_by_name(
        self,
        *,
        project_id: str,
        name: str,
        policy: ReadPolicy = WORKSTATION_READ,
        allow_absence: bool = True,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance | None:
        return _compute.get_instance_by_name(
            self._provider(),
            project_id=project_id,
            name=name,
            policy=policy,
            allow_absence=allow_absence,
            retain_source=retain_source,
            include_user_data=include_user_data,
        )

    def list_instances(
        self,
        *,
        project_id: str,
        page_size: int,
        list_context: str = "Compute instance",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[ObservedInstance, ...]:
        return _compute.list_instances(
            self._provider(),
            project_id=project_id,
            page_size=page_size,
            list_context=list_context,
            policy=policy,
        )

    def get_disk(self, *, disk_id: str, policy: ReadPolicy = WORKSTATION_READ) -> ObservedDisk:
        return _compute.get_disk(self._provider(), disk_id=disk_id, policy=policy)

    def get_disk_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedDisk | None:
        return _compute.get_disk_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def get_image(self, *, image_id: str, policy: ReadPolicy = WORKSTATION_READ) -> ObservedImage:
        return _compute.get_image(self._provider(), image_id=image_id, policy=policy)

    def get_latest_image_by_family(
        self,
        *,
        family: str,
        parent_id: str | None,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> ObservedImage:
        return _compute.get_latest_image_by_family(
            self._provider(), family=family, parent_id=parent_id, policy=policy
        )


class _VpcServices:
    """Exact VPC reads and complete lists against the owning client's SDK.

    The two ``*_evidence`` reads are the only bounded pages: each returns an
    ``EvidencePage`` that keeps its continuation marker.
    """

    def __init__(self, sdk: _SDKProvider) -> None:
        self._provider = sdk

    def get_network(
        self,
        *,
        network_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedNetwork:
        """Read one network; ``retain_source`` keeps it for a support export."""
        return _vpc.get_network(
            self._provider(), network_id=network_id, policy=policy, retain_source=retain_source
        )

    def get_pool(
        self, *, pool_id: str, policy: ReadPolicy = WORKSTATION_READ, retain_source: bool = False
    ) -> ObservedPool:
        """Read one pool; ``retain_source`` keeps it for a same-read pool update."""
        return _vpc.get_pool(
            self._provider(), pool_id=pool_id, policy=policy, retain_source=retain_source
        )

    def get_subnet(
        self,
        *,
        subnet_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSubnet:
        """Read one subnet; ``retain_source`` keeps it for an update or support export."""
        return _vpc.get_subnet(
            self._provider(), subnet_id=subnet_id, policy=policy, retain_source=retain_source
        )

    def get_route_table(
        self,
        *,
        route_table_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedRouteTable:
        return _vpc.get_route_table(
            self._provider(),
            route_table_id=route_table_id,
            policy=policy,
            retain_source=retain_source,
        )

    def get_route(
        self, *, route_id: str, policy: ReadPolicy = WORKSTATION_READ, retain_source: bool = False
    ) -> ObservedRoute:
        return _vpc.get_route(
            self._provider(), route_id=route_id, policy=policy, retain_source=retain_source
        )

    def get_subnet_by_name(
        self,
        *,
        project_id: str,
        name: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSubnet | None:
        return _vpc.get_subnet_by_name(
            self._provider(),
            project_id=project_id,
            name=name,
            policy=policy,
            retain_source=retain_source,
        )

    def get_route_table_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedRouteTable | None:
        return _vpc.get_route_table_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def list_subnets_on(
        self,
        *,
        network_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        list_context: str = "Subnet",
        retain_source: bool = False,
    ) -> tuple[ObservedSubnet, ...]:
        return _vpc.list_subnets_on(
            self._provider(),
            network_id=network_id,
            policy=policy,
            list_context=list_context,
            retain_source=retain_source,
        )

    def list_route_tables(
        self, *, project_id: str, page_size: int, context: str, policy: ReadPolicy
    ) -> tuple[ObservedRouteTable, ...]:
        return _vpc.list_route_tables(
            self._provider(),
            project_id=project_id,
            page_size=page_size,
            context=context,
            policy=policy,
        )

    def list_routes_in(
        self,
        *,
        route_table_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        list_context: str = "Route",
        page_size: int = 1000,
        retain_source: bool = False,
    ) -> tuple[ObservedRoute, ...]:
        return _vpc.list_routes_in(
            self._provider(),
            route_table_id=route_table_id,
            policy=policy,
            list_context=list_context,
            page_size=page_size,
            retain_source=retain_source,
        )

    def route_evidence_page(self, *, route_table_id: str, policy: ReadPolicy) -> EvidencePage:
        return _vpc.route_evidence_page(
            self._provider(), route_table_id=route_table_id, policy=policy
        )

    def security_rule_evidence(self, *, group_id: str, policy: ReadPolicy) -> EvidencePage:
        return _security_groups.security_rule_evidence(
            _security_groups.security_rule_service(self._provider()),
            group_id=group_id,
            policy=policy,
        )

    def has_allocation_service(self) -> bool:
        """Whether this SDK can construct the Allocation service; no request is sent."""
        sdk = self._provider()
        try:
            _allocations.allocation_service(sdk)
        except Exception:
            return False
        return True

    def get_allocation(
        self,
        *,
        allocation_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedAllocation:
        """Read one allocation; ``retain_source`` keeps its bytes for support export."""
        return _allocations.get_allocation(
            _allocations.allocation_service(self._provider()),
            allocation_id=allocation_id,
            policy=policy,
            retain_source=retain_source,
        )

    def get_allocation_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> ObservedAllocation | None:
        return _allocations.find_allocation(
            _allocations.allocation_service(self._provider()),
            project_id=project_id,
            name=name,
            policy=policy,
        )

    def observe_subnets(
        self,
        *,
        network_id: str,
        policy: ReadPolicy,
        list_context: str = "Subnet",
        retain_source: bool = False,
    ) -> _vpc.VpcObservation:
        return _vpc.observe_vpc_subnets(
            self._provider(),
            network_id=network_id,
            policy=policy,
            list_context=list_context,
            retain_source=retain_source,
        )

    def verify_workload_tenants(
        self, gateway_project: str, subnets: Iterable[ObservedSubnet], *, policy: ReadPolicy
    ) -> None:
        _vpc.verify_workload_tenants(self._provider(), gateway_project, subnets, policy=policy)

    def list_allocations(
        self,
        *,
        project_id: str,
        context: str = "Allocation",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[ObservedAllocation, ...]:
        return _allocations.list_allocations(
            _allocations.allocation_service(self._provider()),
            project_id=project_id,
            context=context,
            policy=policy,
        )

    def get_security_group(
        self,
        *,
        group_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSecurityGroup:
        return _security_groups.get_security_group(
            _security_groups.security_group_service(self._provider()),
            group_id=group_id,
            policy=policy,
            retain_source=retain_source,
        )

    def get_security_rule(
        self,
        *,
        rule_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        retain_source: bool = False,
    ) -> ObservedSecurityRule:
        return _security_groups.get_security_rule(
            _security_groups.security_rule_service(self._provider()),
            rule_id=rule_id,
            policy=policy,
            retain_source=retain_source,
        )

    def list_security_groups(
        self, *, project_id: str, context: str, page_size: int, policy: ReadPolicy
    ) -> tuple[ObservedSecurityGroup, ...]:
        return _security_groups.list_security_groups(
            _security_groups.security_group_service(self._provider()),
            project_id=project_id,
            context=context,
            page_size=page_size,
            policy=policy,
        )

    def list_security_groups_on(
        self, *, network_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[ObservedSecurityGroup, ...]:
        return _security_groups.list_security_groups_on(
            _security_groups.security_group_service(self._provider()),
            network_id=network_id,
            policy=policy,
        )

    def list_security_rules(
        self,
        *,
        group_id: str,
        context: str,
        policy: ReadPolicy,
        page_size: int = 1000,
        retain_source: bool = False,
    ) -> tuple[ObservedSecurityRule, ...]:
        return _security_groups.list_security_rules(
            _security_groups.security_rule_service(self._provider()),
            group_id=group_id,
            context=context,
            policy=policy,
            page_size=page_size,
            retain_source=retain_source,
        )

    def get_vpc_object(
        self, kind: str, identifier: str, *, policy: ReadPolicy = WORKSTATION_READ
    ) -> Observed:
        return _vpc.get_vpc_object(self._provider(), kind, identifier, policy=policy)

    def resolve_gateway_network(
        self,
        *,
        project_id: str,
        network_id: str | None,
        gateway_subnet_name: str | None = None,
        list_context: str = "Network",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> _vpc.NetworkSelection:
        return _vpc.resolve_gateway_network(
            self._provider(),
            project_id=project_id,
            network_id=network_id,
            gateway_subnet_name=gateway_subnet_name,
            list_context=list_context,
            policy=policy,
        )

    def other_network_names(
        self, *, project_id: str, selected_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[str, ...]:
        return _vpc.other_network_names(
            self._provider(), project_id=project_id, selected_id=selected_id, policy=policy
        )

    def verify_workload_projects(
        self,
        *,
        gateway_project: str,
        additional_project_ids: Iterable[str],
        tenant_id: str,
        region_id: str,
        network: ObservedNetwork,
        subnets: Iterable[ObservedSubnet] | None = None,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> None:
        _vpc.verify_workload_projects(
            self._provider(),
            gateway_project=gateway_project,
            additional_project_ids=additional_project_ids,
            tenant_id=tenant_id,
            region_id=region_id,
            network=network,
            subnets=subnets,
            policy=policy,
        )

    def read_quota(
        self,
        *,
        name: str,
        region: str,
        tenant_id: str,
        project_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> _quotas.QuotaReading:
        return _quotas.read_quota(
            self._provider(),
            name=name,
            region=region,
            tenant_id=tenant_id,
            project_id=project_id,
            policy=policy,
        )


class _OperationServices:
    """Operation endpoints of the services that accepted each mutation."""

    def __init__(self, sdk: _SDKProvider) -> None:
        self._provider = sdk
        self._live = LiveOperations(self._require_open)

    def _require_open(self) -> None:
        self._provider()

    def submit(
        self,
        request: _prepared.PreparedRequest,
        *,
        idempotency_key: IdempotencyKey | None = None,
        **options: Any,
    ) -> AcceptedOperation:
        """Submit the exact request on its registered service and resolve acceptance."""
        if not isinstance(request, _prepared.PreparedRequest):
            raise TypeError("Submission requires an adapter-prepared request")
        dispatched = _prepared.message(request)
        if idempotency_key is not None:
            metadata = tuple(options.get("metadata") or ())
            options["metadata"] = (
                *metadata,
                ("x-idempotency-key", IdempotencyKey(idempotency_key)),
            )
        sdk = self._provider()
        return mutation_for_class(type(dispatched)).accept(
            sdk, dispatched, live=self._live, **options
        )

    def ref(self, request_name: str, identifier: str) -> _operations.OperationRef:
        """Reopen a known operation on the service that accepted ``request_name``."""
        return _operations.OperationRef.for_request(
            self._provider(), request_name, identifier, self._live
        )

    def for_resource(self, request_name: str) -> _operations.ResourceOperations:
        """Use the owning resource's endpoint for its operation inventory."""
        return _operations.ResourceOperations(
            MUTATIONS[request_name].service(self._provider()), self._live
        )
