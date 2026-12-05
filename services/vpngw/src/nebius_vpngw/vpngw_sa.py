from __future__ import annotations

import os
import re
import typing as t
from dataclasses import dataclass, field
from typing import Literal

from .deploy.vm_ha_cloud import VM_HA_EXACT_READ, nebius_request_error_code_is
from .nebius import auth, iam
from .nebius.mutations import MUTATIONS, message_digest
from .nebius.operations import accepted_operation
from .nebius.sdk import close_sdk_quietly

if t.TYPE_CHECKING:
    from .deploy.replacement_cloud import Cloud

"""
Service Account management for Nebius VPNGW.

This module ensures the exact dedicated Service Account, custom group,
membership, and project permission used by an explicit ordinary ``apply --sa``
or the product-managed VM-HA identity. It uses the generated IAM clients from
the pinned Nebius SDK and obtains only a short-lived impersonated token from
the installed Nebius CLI. Authorized-key enrollment remains owned by the
VM-HA credential store.
"""


# Current Nebius IAM does not expose service-specific Compute/VPC editor roles,
# and access permits cannot be attached directly to all VPC resource types.
# Project-level editor is therefore the narrowest current role boundary that
# covers the required Compute ownership and VPC allocation/route mutations.
VM_HA_ROLE_ALLOWLIST = frozenset({"editor"})
_SERVICE_ACCOUNT_DESCRIPTION = "Nebius VPNGW orchestrator"


@dataclass(frozen=True)
class ServiceAccountIdentity:
    """One reconciled service-account identity, without issuing credentials."""

    service_account_id: str
    service_account_name: str


@dataclass(frozen=True)
class ServiceAccountTokenIdentity:
    """One exact selected service account and its short-lived token."""

    token: str = field(repr=False, compare=False)
    service_account_id: str
    service_account_name: str


def _init_client(tenant_id: str | None, project_id: str | None, region_id: str | None):
    """Initialize the SDK from the explicit token or renewable CLI profile."""

    del tenant_id, project_id, region_id
    try:
        from .nebius.sdk import build_operator_sdk_client

        explicit_token = os.environ.get("NEBIUS_IAM_TOKEN") or None
        return build_operator_sdk_client(explicit_token=explicit_token), True
    except Exception as error:  # pragma: no cover - runtime import/config guard
        raise RuntimeError(
            "Failed to initialize the Nebius SDK with operator credentials; refresh "
            "the Nebius CLI profile or explicit token and retry."
        ) from error


def _wait_operation(value: t.Any) -> t.Any:
    """Wait for both the create request and its terminal long-running operation."""

    operation = accepted_operation(value)
    from .deploy.vm_ha_cloud import wait_vm_ha_operation

    wait_vm_ha_operation(operation)
    return operation


def _is_already_exists_error(error: Exception) -> bool:
    return nebius_request_error_code_is(error, "ALREADY_EXISTS")


def _resource_identity(resource: t.Any) -> tuple[str, str, str]:
    metadata = getattr(resource, "metadata", None)
    return (
        str(getattr(metadata, "id", "") or ""),
        str(getattr(metadata, "parent_id", "") or ""),
        str(getattr(metadata, "name", "") or ""),
    )


def _require_named_identity(
    resource: t.Any,
    *,
    kind: str,
    project_id: str,
    expected_name: str,
    ownership_labels: t.Mapping[str, str] | None = None,
) -> str:
    resource_id, parent_id, name = _resource_identity(resource)
    if not resource_id or parent_id != project_id or name != expected_name:
        raise RuntimeError(f"{kind} identity did not reread exactly")
    if ownership_labels is not None:
        labels = dict(getattr(getattr(resource, "metadata", None), "labels", {}) or {})
        if labels != dict(ownership_labels):
            raise RuntimeError(f"{kind} has foreign or incomplete ownership metadata")
    return resource_id


@dataclass(frozen=True)
class VMHAIAMReconciliationPlan:
    """Read-only, approval-bound plan for the managed VM-HA IAM graph."""

    mode: Literal["create", "reuse", "resume"]
    project_id: str
    service_account_name: str
    ownership_labels: tuple[tuple[str, str], ...]
    service_account_action: Literal["create", "reuse"]
    service_account_id: str | None
    group_action: Literal["create", "reuse"]
    group_id: str | None
    membership_action: Literal["create", "reuse"]
    permit_action: Literal["create", "reuse"]

    def approval_record(self) -> dict[str, object]:
        return {
            "group": {"action": self.group_action, "id": self.group_id},
            "membership": {
                "action": self.membership_action,
                "member_id": self.service_account_id,
            },
            "project_editor_permit": {
                "action": self.permit_action,
                "resource_id": self.project_id,
                "role": "editor",
            },
            "service_account": {
                "action": self.service_account_action,
                "id": self.service_account_id,
            },
        }


def _read_named_resource(
    reader: t.Callable[[], t.Any],
    *,
    failure_message: str,
) -> t.Any | None:
    try:
        return reader()
    except Exception as error:
        raise RuntimeError(failure_message) from error


def inspect_vm_ha_service_account_identity(
    sa_name: str,
    tenant_id: str | None,
    project_id: str,
    region_id: str | None,
    *,
    mode: Literal["create", "reuse", "resume"],
    expected_service_account_id: str | None,
    ownership_labels: t.Mapping[str, str],
    client_factory: t.Callable[..., tuple[t.Any, bool]] = _init_client,
) -> VMHAIAMReconciliationPlan:
    """Inspect the complete managed IAM graph without mutating it."""

    if mode not in {"create", "reuse", "resume"}:
        raise ValueError("managed VM-HA IAM inspection mode is invalid")
    client, _ = client_factory(tenant_id, project_id, region_id)
    try:
        service_accounts, groups, memberships, permits = iam.iam_services(client)
        service_account = _read_named_resource(
            lambda: iam.find_service_account(service_accounts, project_id, sa_name),
            failure_message="Failed to read the managed VM-HA Service Account",
        )
        group = _read_named_resource(
            lambda: iam.find_group(groups, project_id, sa_name),
            failure_message="Failed to read the managed VM-HA Service Account group",
        )

        if mode == "create" and (service_account is not None or group is not None):
            raise RuntimeError(
                "managed VM-HA IAM state exists without recoverable enrollment state"
            )
        if mode == "reuse" and (service_account is None or group is None):
            raise RuntimeError("managed VM-HA IAM reuse graph is incomplete")

        service_account_id: str | None = None
        if service_account is not None:
            service_account_id = _require_named_identity(
                service_account,
                kind="Managed VM-HA Service Account",
                project_id=project_id,
                expected_name=sa_name,
                ownership_labels=ownership_labels,
            )
            if (
                expected_service_account_id is not None
                and service_account_id != expected_service_account_id
            ):
                raise RuntimeError("managed VM-HA Service Account identity changed")
        elif expected_service_account_id is not None:
            raise RuntimeError("managed VM-HA Service Account identity is missing")

        group_id: str | None = None
        if group is not None:
            group_id = _require_named_identity(
                group,
                kind="Managed VM-HA Service Account group",
                project_id=project_id,
                expected_name=sa_name,
                ownership_labels=ownership_labels,
            )

        membership_action: Literal["create", "reuse"] = "create"
        permit_action: Literal["create", "reuse"] = "create"
        if group_id is not None:
            member_ids = iam.list_group_member_ids(memberships, group_id)
            if member_ids:
                if service_account_id is None or member_ids != (service_account_id,):
                    raise RuntimeError(
                        "managed VM-HA Service Account group has foreign or duplicate members"
                    )
                membership_action = "reuse"
            access_permits = iam.list_access_permits(permits, group_id)
            if access_permits:
                if access_permits != ((project_id, "editor"),):
                    raise RuntimeError(
                        "managed VM-HA Service Account group has unexpected access permits"
                    )
                permit_action = "reuse"
        if mode == "reuse" and (membership_action != "reuse" or permit_action != "reuse"):
            raise RuntimeError("managed VM-HA IAM reuse graph is incomplete")

        return VMHAIAMReconciliationPlan(
            mode=mode,
            project_id=project_id,
            service_account_name=sa_name,
            ownership_labels=tuple(sorted(ownership_labels.items())),
            service_account_action="reuse" if service_account is not None else "create",
            service_account_id=service_account_id,
            group_action="reuse" if group is not None else "create",
            group_id=group_id,
            membership_action=membership_action,
            permit_action=permit_action,
        )
    finally:
        close_sdk_quietly(client)


def _ensure_service_account(
    service: t.Any,
    project_id: str,
    name: str,
    *,
    ownership_labels: t.Mapping[str, str] | None = None,
) -> str:
    try:
        existing = iam.find_service_account(service, project_id, name)
    except Exception as error:
        raise RuntimeError("Failed to read the requested Service Account") from error
    if existing is not None:
        return _require_named_identity(
            existing,
            kind="Service Account",
            project_id=project_id,
            expected_name=name,
            ownership_labels=ownership_labels,
        )

    try:
        request = iam.create_service_account_request(
            project_id,
            name,
            labels=ownership_labels or {},
            description=_SERVICE_ACCOUNT_DESCRIPTION,
        )
        _wait_operation(MUTATIONS["CreateServiceAccountRequest"].submit_on(service, request))
    except Exception as error:
        if not _is_already_exists_error(error):
            raise RuntimeError("Failed to create the requested Service Account") from error

    try:
        current = iam.find_service_account(service, project_id, name)
    except Exception as error:
        raise RuntimeError("Created Service Account could not be reread") from error
    return _require_named_identity(
        current,
        kind="Service Account",
        project_id=project_id,
        expected_name=name,
        ownership_labels=ownership_labels,
    )


def _ensure_group(
    service: t.Any,
    project_id: str,
    name: str,
    *,
    ownership_labels: t.Mapping[str, str] | None = None,
) -> str:
    try:
        existing = iam.find_group(service, project_id, name)
    except Exception as error:
        raise RuntimeError("Failed to read the dedicated Service Account group") from error
    if existing is not None:
        return _require_named_identity(
            existing,
            kind="Service Account group",
            project_id=project_id,
            expected_name=name,
            ownership_labels=ownership_labels,
        )

    try:
        request = iam.create_group_request(project_id, name, labels=ownership_labels or {})
        _wait_operation(MUTATIONS["CreateGroupRequest"].submit_on(service, request))
    except Exception as error:
        if not _is_already_exists_error(error):
            raise RuntimeError("Failed to create the dedicated Service Account group") from error

    try:
        current = iam.find_group(service, project_id, name)
    except Exception as error:
        raise RuntimeError("Created Service Account group could not be reread") from error
    return _require_named_identity(
        current,
        kind="Service Account group",
        project_id=project_id,
        expected_name=name,
        ownership_labels=ownership_labels,
    )


def _ensure_exact_group_membership(service: t.Any, group_id: str, member_id: str) -> None:
    members = iam.list_group_member_ids(service, group_id)
    if members == (member_id,):
        return
    if members:
        raise RuntimeError("Dedicated Service Account group has foreign or duplicate members")
    try:
        request = iam.create_membership_request(group_id, member_id)
        _wait_operation(MUTATIONS["CreateGroupMembershipRequest"].submit_on(service, request))
    except Exception as error:
        if not _is_already_exists_error(error):
            raise RuntimeError("Failed to create the Service Account group membership") from error
    if iam.list_group_member_ids(service, group_id) != (member_id,):
        raise RuntimeError("Service Account group membership did not reread exactly")


def _ensure_exact_project_permit(service: t.Any, group_id: str, project_id: str) -> None:
    expected = ((project_id, "editor"),)
    permits = iam.list_access_permits(service, group_id)
    if permits == expected:
        return
    if permits:
        raise RuntimeError("Dedicated Service Account group has unexpected access permits")
    try:
        request = iam.create_access_permit_request(group_id, project_id, role="editor")
        _wait_operation(MUTATIONS["CreateAccessPermitRequest"].submit_on(service, request))
    except Exception as error:
        if not _is_already_exists_error(error):
            raise RuntimeError("Failed to create the reviewed project access permit") from error
    if iam.list_access_permits(service, group_id) != expected:
        raise RuntimeError("Reviewed project access permit did not reread exactly")


def _reconcile_planned_service_account(
    service: t.Any,
    plan: VMHAIAMReconciliationPlan,
    *,
    cloud: Cloud | None = None,
) -> str:
    completed = cloud.completed("service-account") if cloud is not None else None
    labels = dict(plan.ownership_labels)
    current = _read_named_resource(
        lambda: iam.find_service_account(service, plan.project_id, plan.service_account_name),
        failure_message="Failed to reread the managed VM-HA Service Account",
    )
    if plan.service_account_action == "reuse" or completed is not None:
        if current is None:
            raise RuntimeError("managed VM-HA Service Account disappeared after approval")
        resource_id = _require_named_identity(
            current,
            kind="Managed VM-HA Service Account",
            project_id=plan.project_id,
            expected_name=plan.service_account_name,
            ownership_labels=labels,
        )
        if resource_id != (completed or plan.service_account_id):
            raise RuntimeError("managed VM-HA Service Account identity changed after approval")
        return resource_id
    if current is not None:
        raise RuntimeError("managed VM-HA Service Account appeared after approval")
    request = iam.create_service_account_request(
        plan.project_id,
        plan.service_account_name,
        labels=labels,
        description=_SERVICE_ACCOUNT_DESCRIPTION,
    )
    mutation = MUTATIONS["CreateServiceAccountRequest"]
    if cloud is None:
        _wait_operation(mutation.submit_on(service, request))
    else:
        completed = cloud.mutate("service-account", request, mutation.bind_service(service))
    created = _read_named_resource(
        lambda: iam.find_service_account(service, plan.project_id, plan.service_account_name),
        failure_message="Created managed VM-HA Service Account could not be reread",
    )
    if created is None:
        raise RuntimeError("Created managed VM-HA Service Account could not be reread")
    identifier = _require_named_identity(
        created,
        kind="Managed VM-HA Service Account",
        project_id=plan.project_id,
        expected_name=plan.service_account_name,
        ownership_labels=labels,
    )
    if completed is not None and identifier != completed:
        raise RuntimeError("Created service account differs from its operation receipt")
    return identifier


def _reconcile_planned_group(
    service: t.Any,
    plan: VMHAIAMReconciliationPlan,
    *,
    cloud: Cloud | None = None,
) -> str:
    completed = cloud.completed("group") if cloud is not None else None
    labels = dict(plan.ownership_labels)
    current = _read_named_resource(
        lambda: iam.find_group(service, plan.project_id, plan.service_account_name),
        failure_message="Failed to reread the managed VM-HA Service Account group",
    )
    if plan.group_action == "reuse" or completed is not None:
        if current is None:
            raise RuntimeError("managed VM-HA Service Account group disappeared after approval")
        resource_id = _require_named_identity(
            current,
            kind="Managed VM-HA Service Account group",
            project_id=plan.project_id,
            expected_name=plan.service_account_name,
            ownership_labels=labels,
        )
        if resource_id != (completed or plan.group_id):
            raise RuntimeError("managed VM-HA Service Account group changed after approval")
        return resource_id
    if current is not None:
        raise RuntimeError("managed VM-HA Service Account group appeared after approval")
    request = iam.create_group_request(plan.project_id, plan.service_account_name, labels=labels)
    mutation = MUTATIONS["CreateGroupRequest"]
    if cloud is None:
        _wait_operation(mutation.submit_on(service, request))
    else:
        completed = cloud.mutate("group", request, mutation.bind_service(service))
    created = _read_named_resource(
        lambda: iam.find_group(service, plan.project_id, plan.service_account_name),
        failure_message="Created managed VM-HA Service Account group could not be reread",
    )
    if created is None:
        raise RuntimeError("Created managed VM-HA Service Account group could not be reread")
    identifier = _require_named_identity(
        created,
        kind="Managed VM-HA Service Account group",
        project_id=plan.project_id,
        expected_name=plan.service_account_name,
        ownership_labels=labels,
    )
    if completed is not None and identifier != completed:
        raise RuntimeError("Created group differs from its operation receipt")
    return identifier


def _reconcile_planned_membership(
    service: t.Any,
    plan: VMHAIAMReconciliationPlan,
    *,
    group_id: str,
    service_account_id: str,
    cloud: Cloud | None = None,
) -> None:
    request = iam.create_membership_request(group_id, service_account_id)
    completed = cloud.completed("membership") if cloud is not None else None
    members = iam.list_group_member_ids(service, group_id)
    if plan.membership_action == "reuse" or completed is not None:
        if members != (service_account_id,):
            raise RuntimeError("managed VM-HA group membership changed after approval")
        if completed is not None:
            _verify_created_iam_edge(
                service, "GroupMembership", completed, group_id, request.spec
            )
        return
    if members:
        raise RuntimeError("managed VM-HA group membership appeared after approval")
    mutation = MUTATIONS["CreateGroupMembershipRequest"]
    if cloud is None:
        _wait_operation(mutation.submit_on(service, request))
    else:
        completed = cloud.mutate("membership", request, mutation.bind_service(service))
        _verify_created_iam_edge(
            service, "GroupMembership", completed, group_id, request.spec
        )
    if iam.list_group_member_ids(service, group_id) != (service_account_id,):
        raise RuntimeError("managed VM-HA group membership did not reread exactly")


def _reconcile_planned_permit(
    service: t.Any,
    plan: VMHAIAMReconciliationPlan,
    *,
    group_id: str,
    cloud: Cloud | None = None,
) -> None:
    request = iam.create_access_permit_request(group_id, plan.project_id, role="editor")
    completed = cloud.completed("permit") if cloud is not None else None
    expected = ((plan.project_id, "editor"),)
    permits = iam.list_access_permits(service, group_id)
    if plan.permit_action == "reuse" or completed is not None:
        if permits != expected:
            raise RuntimeError("managed VM-HA project access permit changed after approval")
        if completed is not None:
            _verify_created_iam_edge(
                service,
                "AccessPermit",
                completed,
                group_id,
                request.spec,
            )
        return
    if permits:
        raise RuntimeError("managed VM-HA project access permit appeared after approval")
    mutation = MUTATIONS["CreateAccessPermitRequest"]
    if cloud is None:
        _wait_operation(mutation.submit_on(service, request))
    else:
        completed = cloud.mutate("permit", request, mutation.bind_service(service))
        _verify_created_iam_edge(
            service,
            "AccessPermit",
            completed,
            group_id,
            request.spec,
        )
    if iam.list_access_permits(service, group_id) != expected:
        raise RuntimeError("managed VM-HA project access permit did not reread exactly")


def _verify_created_iam_edge(
    service: t.Any, kind: str, identifier: str, parent: str, expected_spec: t.Any
) -> None:
    """A matching grant alone cannot adopt a replaced membership or permit."""
    observed = iam.get_iam_resource(service, kind, identifier, policy=VM_HA_EXACT_READ)
    if observed.metadata.parent_id != parent or message_digest(observed.spec) != message_digest(
        expected_spec
    ):
        raise RuntimeError("Created IAM edge differs from its exact operation receipt")


def inspect_service_account_and_token(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
) -> str:
    """Select a complete existing IAM graph without provisioning or repairing it."""

    if project_id is None or not project_id.strip():
        raise ValueError("Service Account inspection requires project_id")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", sa_name):
        raise ValueError("Service Account name must be a canonical Nebius resource name")
    plan = inspect_vm_ha_service_account_identity(
        sa_name,
        tenant_id,
        project_id,
        region_id,
        mode="reuse",
        expected_service_account_id=None,
        ownership_labels={},
        client_factory=_init_client,
    )
    assert plan.service_account_id is not None
    token = auth._cli_access_token(timeout_seconds=60, service_account_id=plan.service_account_id)
    if token is None:
        raise RuntimeError("Nebius CLI could not obtain an impersonated Service Account token")
    return token


def ensure_service_account_and_token(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
    *,
    role_ids: tuple[str, ...] = ("editor",),
    strict_role_grants: bool = True,
) -> str | None:
    """Ensure the exact reviewed identity and return its impersonated token.

    ``strict_role_grants`` remains in the internal signature for supported
    callers, but explicit Service Account selection is always fail-closed.
    """

    del strict_role_grants
    if project_id is None or not project_id.strip():
        raise ValueError("Service Account provisioning requires project_id")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", sa_name):
        raise ValueError("Service Account name must be a canonical Nebius resource name")
    roles = tuple(dict.fromkeys(role.strip() for role in role_ids if role.strip()))
    if roles != ("editor",):
        raise ValueError("Service Account provisioning accepts only project role 'editor'")

    return ensure_service_account_identity_and_token(
        sa_name,
        tenant_id,
        project_id,
        region_id,
        role_ids=roles,
    ).token


def ensure_service_account_identity(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
    *,
    role_ids: tuple[str, ...] = ("editor",),
    ownership_labels: t.Mapping[str, str] | None = None,
    reconciliation_plan: VMHAIAMReconciliationPlan | None = None,
    cloud_factory: t.Callable[[t.Any], Cloud] | None = None,
) -> ServiceAccountIdentity:
    """Ensure the exact selected IAM identity without requesting a token."""

    if project_id is None or not project_id.strip():
        raise ValueError("Service Account provisioning requires project_id")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", sa_name):
        raise ValueError("Service Account name must be a canonical Nebius resource name")
    roles = tuple(dict.fromkeys(role.strip() for role in role_ids if role.strip()))
    if roles != ("editor",):
        raise ValueError("Service Account provisioning accepts only project role 'editor'")
    if reconciliation_plan is not None and (
        reconciliation_plan.project_id != project_id
        or reconciliation_plan.service_account_name != sa_name
        or reconciliation_plan.ownership_labels != tuple(sorted((ownership_labels or {}).items()))
    ):
        raise ValueError("managed VM-HA IAM plan does not match this apply")

    client, _ = _init_client(tenant_id, project_id, region_id)
    try:
        if cloud_factory is not None and reconciliation_plan is None:
            raise ValueError("Journaled IAM effects require an exact reconciliation plan")
        cloud = cloud_factory(client) if cloud_factory is not None else None
        service_accounts, groups, memberships, permits = iam.iam_services(client)
        if reconciliation_plan is None:
            service_account_id = _ensure_service_account(
                service_accounts,
                project_id,
                sa_name,
                ownership_labels=ownership_labels,
            )
            group_id = _ensure_group(
                groups,
                project_id,
                sa_name,
                ownership_labels=ownership_labels,
            )
            _ensure_exact_group_membership(memberships, group_id, service_account_id)
            _ensure_exact_project_permit(permits, group_id, project_id)
        else:
            service_account_id = _reconcile_planned_service_account(
                service_accounts, reconciliation_plan, cloud=cloud
            )
            group_id = _reconcile_planned_group(groups, reconciliation_plan, cloud=cloud)
            _reconcile_planned_membership(
                memberships,
                reconciliation_plan,
                group_id=group_id,
                service_account_id=service_account_id,
                cloud=cloud,
            )
            _reconcile_planned_permit(
                permits,
                reconciliation_plan,
                group_id=group_id,
                cloud=cloud,
            )
            if cloud is not None and (
                iam.list_group_member_ids(memberships, group_id) != (service_account_id,)
                or iam.list_access_permits(permits, group_id) != ((project_id, "editor"),)
            ):
                raise RuntimeError("Dedicated IAM group changed after permission verification")
    finally:
        close_sdk_quietly(client)

    return ServiceAccountIdentity(service_account_id=service_account_id, service_account_name=sa_name)


def ensure_service_account_identity_and_token(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
    *,
    role_ids: tuple[str, ...] = ("editor",),
    ownership_labels: t.Mapping[str, str] | None = None,
    reconciliation_plan: VMHAIAMReconciliationPlan | None = None,
    cloud_factory: t.Callable[[t.Any], Cloud] | None = None,
) -> ServiceAccountTokenIdentity:
    """Issue an ephemeral token only for an explicitly selected token workflow."""
    identity = ensure_service_account_identity(
        sa_name, tenant_id, project_id, region_id, role_ids=role_ids,
        ownership_labels=ownership_labels, reconciliation_plan=reconciliation_plan,
        cloud_factory=cloud_factory,
    )
    service_account_id = identity.service_account_id

    token = auth._cli_access_token(
        timeout_seconds=60,
        service_account_id=service_account_id,
    )
    if token is None:
        raise RuntimeError("Nebius CLI could not obtain an impersonated Service Account token")
    return ServiceAccountTokenIdentity(
        token=token,
        service_account_id=service_account_id,
        service_account_name=sa_name,
    )


def ensure_vm_ha_service_account_and_token(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
    *,
    verified_role_ids: tuple[str, ...],
) -> str | None:
    """Provision VM-HA identity only from the reviewed current project role."""

    roles = tuple(dict.fromkeys(role.strip() for role in verified_role_ids if role.strip()))
    if not roles:
        raise ValueError("VM HA service-account provisioning requires verified role IDs")
    unexpected = sorted(set(roles) - VM_HA_ROLE_ALLOWLIST)
    if unexpected:
        raise ValueError(f"VM HA rejects roles outside its reviewed allowlist: {unexpected}")
    if set(roles) != VM_HA_ROLE_ALLOWLIST:
        raise ValueError("VM HA requires the reviewed project role 'editor'")
    return ensure_service_account_and_token(
        sa_name,
        tenant_id,
        project_id,
        region_id,
        role_ids=roles,
        strict_role_grants=True,
    )


def ensure_vm_ha_service_account_identity(
    sa_name: str,
    tenant_id: str | None,
    project_id: str | None,
    region_id: str | None,
    *,
    verified_role_ids: tuple[str, ...],
    ownership_labels: t.Mapping[str, str] | None = None,
    reconciliation_plan: VMHAIAMReconciliationPlan | None = None,
    cloud_factory: t.Callable[[t.Any], Cloud] | None = None,
) -> ServiceAccountIdentity:
    """Provision and return the exact reviewed VM-HA service account identity."""

    roles = tuple(dict.fromkeys(role.strip() for role in verified_role_ids if role.strip()))
    if not roles:
        raise ValueError("VM HA service-account provisioning requires verified role IDs")
    unexpected = sorted(set(roles) - VM_HA_ROLE_ALLOWLIST)
    if unexpected:
        raise ValueError(f"VM HA rejects roles outside its reviewed allowlist: {unexpected}")
    if set(roles) != VM_HA_ROLE_ALLOWLIST:
        raise ValueError("VM HA requires the reviewed project role 'editor'")
    return ensure_service_account_identity(
        sa_name,
        tenant_id,
        project_id,
        region_id,
        role_ids=roles,
        ownership_labels=ownership_labels,
        reconciliation_plan=reconciliation_plan,
        **({"cloud_factory": cloud_factory} if cloud_factory is not None else {}),
    )
