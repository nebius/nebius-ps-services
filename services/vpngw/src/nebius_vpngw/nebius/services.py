"""SDK-free typed service groups over a borrowed or owned Nebius SDK.

These groups hold no SDK service handles: each call resolves the live SDK from
its provider and delegates to the helper in this package. They never import
the SDK-owning ``client`` module, so a bundle that ships them to a host without
the SDK still imports them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from . import allocations as _allocations
from . import compute as _compute
from . import operations as _operations
from . import security_groups as _security_groups
from . import vpc as _vpc
from .identities import IdempotencyKey
from .mutations import MUTATIONS, AcceptedOperation, MutationRequest, mutation_for_class
from .pagination import EvidencePage
from .policy import WORKSTATION_READ, ReadPolicy

SDKProvider = Callable[[], Any]


class ComputeServices:
    """Exact Compute reads against the owning client's SDK."""

    def __init__(self, sdk: SDKProvider) -> None:
        self._provider = sdk

    def get_instance(self, *, instance_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        """Read one instance; a runner policy builds a fresh service per attempt."""
        return _compute.get_instance(self._provider(), instance_id=instance_id, policy=policy)

    def get_instance_by_name(
        self,
        *,
        project_id: str,
        name: str,
        policy: ReadPolicy = WORKSTATION_READ,
        allow_absence: bool = True,
    ) -> Any | None:
        return _compute.get_instance_by_name(
            self._provider(),
            project_id=project_id,
            name=name,
            policy=policy,
            allow_absence=allow_absence,
        )

    def list_instances(
        self,
        *,
        project_id: str,
        page_size: int,
        list_context: str = "Compute instance",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[Any, ...]:
        return _compute.list_instances(
            self._provider(),
            project_id=project_id,
            page_size=page_size,
            list_context=list_context,
            policy=policy,
        )

    def get_disk(self, *, disk_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _compute.get_disk(self._provider(), disk_id=disk_id, policy=policy)

    def get_disk_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> Any | None:
        return _compute.get_disk_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def list_disks(
        self, *, project_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[Any, ...]:
        return _compute.list_disks(self._provider(), project_id=project_id, policy=policy)

    def get_image(self, *, image_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _compute.get_image(self._provider(), image_id=image_id, policy=policy)

    def get_latest_image_by_family(
        self,
        *,
        family: str,
        parent_id: str | None,
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> Any:
        return _compute.get_latest_image_by_family(
            self._provider(), family=family, parent_id=parent_id, policy=policy
        )


class VpcServices:
    """Exact VPC reads and complete lists against the owning client's SDK.

    The two ``*_evidence`` reads are the only bounded pages: each returns an
    ``EvidencePage`` that keeps its continuation marker.
    """

    def __init__(self, sdk: SDKProvider) -> None:
        self._provider = sdk

    def get_network(self, *, network_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _vpc.get_network(self._provider(), network_id=network_id, policy=policy)

    def get_pool(self, *, pool_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _vpc.get_pool(self._provider(), pool_id=pool_id, policy=policy)

    def get_subnet(self, *, subnet_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _vpc.get_subnet(self._provider(), subnet_id=subnet_id, policy=policy)

    def get_route_table(self, *, route_table_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _vpc.get_route_table(self._provider(), route_table_id=route_table_id, policy=policy)

    def get_route(self, *, route_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _vpc.get_route(self._provider(), route_id=route_id, policy=policy)

    def get_network_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> Any | None:
        return _vpc.get_network_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def get_subnet_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> Any | None:
        return _vpc.get_subnet_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def get_route_table_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> Any | None:
        return _vpc.get_route_table_by_name(
            self._provider(), project_id=project_id, name=name, policy=policy
        )

    def list_networks(
        self,
        *,
        project_id: str,
        list_context: str = "Network",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[Any, ...]:
        return _vpc.list_networks(
            self._provider(), project_id=project_id, list_context=list_context, policy=policy
        )

    def list_subnets_on(
        self,
        *,
        network_id: str,
        policy: ReadPolicy = WORKSTATION_READ,
        list_context: str = "Subnet",
    ) -> tuple[Any, ...]:
        return _vpc.list_subnets_on(
            self._provider(), network_id=network_id, policy=policy, list_context=list_context
        )

    def list_route_tables(
        self, *, project_id: str, page_size: int, context: str, policy: ReadPolicy
    ) -> tuple[Any, ...]:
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
    ) -> tuple[Any, ...]:
        return _vpc.list_routes_in(
            self._provider(),
            route_table_id=route_table_id,
            policy=policy,
            list_context=list_context,
            page_size=page_size,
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
        try:
            _allocations.allocation_service(self._provider())
        except Exception:
            return False
        return True

    def get_allocation(self, *, allocation_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _allocations.get_allocation(
            _allocations.allocation_service(self._provider()),
            allocation_id=allocation_id,
            policy=policy,
        )

    def get_allocation_by_name(
        self, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> Any | None:
        return _allocations.find_allocation(
            _allocations.allocation_service(self._provider()),
            project_id=project_id,
            name=name,
            policy=policy,
        )

    def observe_subnets(self, *, network_id: str, policy: ReadPolicy) -> _vpc.VpcObservation:
        return _vpc.observe_vpc_subnets(self._provider(), network_id=network_id, policy=policy)

    def verify_workload_tenants(
        self, gateway_project: str, subnets: Iterable[Any], *, policy: ReadPolicy
    ) -> None:
        _vpc.verify_workload_tenants(self._provider(), gateway_project, subnets, policy=policy)

    def list_allocations(
        self,
        *,
        project_id: str,
        context: str = "Allocation",
        policy: ReadPolicy = WORKSTATION_READ,
    ) -> tuple[Any, ...]:
        return _allocations.list_allocations(
            _allocations.allocation_service(self._provider()),
            project_id=project_id,
            context=context,
            policy=policy,
        )

    def get_security_group(self, *, group_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _security_groups.get_security_group(
            _security_groups.security_group_service(self._provider()),
            group_id=group_id,
            policy=policy,
        )

    def get_security_rule(self, *, rule_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
        return _security_groups.get_security_rule(
            _security_groups.security_rule_service(self._provider()), rule_id=rule_id, policy=policy
        )

    def list_security_groups(
        self, *, project_id: str, context: str, page_size: int, policy: ReadPolicy
    ) -> tuple[Any, ...]:
        return _security_groups.list_security_groups(
            _security_groups.security_group_service(self._provider()),
            project_id=project_id,
            context=context,
            page_size=page_size,
            policy=policy,
        )

    def list_security_groups_on(
        self, *, network_id: str, policy: ReadPolicy = WORKSTATION_READ
    ) -> tuple[Any, ...]:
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
    ) -> tuple[Any, ...]:
        return _security_groups.list_security_rules(
            _security_groups.security_rule_service(self._provider()),
            group_id=group_id,
            context=context,
            policy=policy,
            page_size=page_size,
        )


class OperationServices:
    """Operation endpoints of the services that accepted each mutation."""

    def __init__(self, sdk: SDKProvider) -> None:
        self._provider = sdk

    def submit(
        self,
        request: MutationRequest,
        *,
        idempotency_key: IdempotencyKey | None = None,
        **options: Any,
    ) -> AcceptedOperation:
        """Submit the generated request on its registered service and resolve acceptance."""
        if idempotency_key is not None:
            metadata = tuple(options.get("metadata") or ())
            options["metadata"] = (
                *metadata,
                ("x-idempotency-key", IdempotencyKey(idempotency_key)),
            )
        return mutation_for_class(type(request)).accept(self._provider(), request, **options)

    def ref(self, request_name: str, identifier: str) -> _operations.OperationRef:
        """Reopen a known operation on the service that accepted ``request_name``."""
        return _operations.OperationRef.for_request(self._provider(), request_name, identifier)

    def for_resource(self, request_name: str) -> _operations.ResourceOperations:
        """Use the owning resource's endpoint for its operation inventory."""
        return _operations.ResourceOperations(MUTATIONS[request_name].service(self._provider()))


class CloudServices:
    """Typed service groups. Each call resolves the live SDK of its owner."""

    def __init__(self, sdk: SDKProvider) -> None:
        self.compute = ComputeServices(sdk)
        self.vpc = VpcServices(sdk)
        self.operations = OperationServices(sdk)

    @classmethod
    def over(cls, sdk: Any) -> CloudServices:
        """Typed groups over an SDK that another owner closes.

        Journal and manager code is still handed the owning client's SDK handle.
        This builds the same groups the client exposes, never a second SDK.
        """
        return cls(lambda: sdk)
