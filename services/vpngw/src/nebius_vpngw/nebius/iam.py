"""Synchronous Nebius IAM requests and identity observations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .auth import VMHACredentialIdentityError, identity_failure_reason
from .mutations import MUTATIONS
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import (
    VM_HA_IDENTITY_AUTH_TIMEOUT_SECONDS,
    VM_HA_IDENTITY_PER_RETRY_TIMEOUT_SECONDS,
    VM_HA_IDENTITY_REQUEST_TIMEOUT_SECONDS,
    VM_HA_IDENTITY_RETRIES,
    WORKSTATION_EXACT_READ,
    WORKSTATION_READ,
    ReadPolicy,
)
from .reads import get_by_id, get_by_name_or_none, list_by_parent, resolve_response

_IAM_PAGE_SIZE = 1000


def verify_sdk_service_account_profile(
    sdk: Any,
    *,
    expected_service_account_id: str,
    expected_project_id: str | None,
    expected_service_account_name: str | None = None,
) -> tuple[str, str, str]:
    """Force token renewal and return exact authenticated SA metadata."""

    try:
        from nebius.aio.token.renewable import (
            OPTION_RENEW_REQUEST_TIMEOUT,
            OPTION_RENEW_REQUIRED,
            OPTION_RENEW_SYNCHRONOUS,
        )

        response = sdk.whoami(
            auth_timeout=VM_HA_IDENTITY_AUTH_TIMEOUT_SECONDS,
            timeout=VM_HA_IDENTITY_REQUEST_TIMEOUT_SECONDS,
            retries=VM_HA_IDENTITY_RETRIES,
            per_retry_timeout=VM_HA_IDENTITY_PER_RETRY_TIMEOUT_SECONDS,
            auth_options={
                OPTION_RENEW_REQUIRED: "true",
                OPTION_RENEW_SYNCHRONOUS: "true",
                OPTION_RENEW_REQUEST_TIMEOUT: str(VM_HA_IDENTITY_REQUEST_TIMEOUT_SECONDS),
            },
        ).wait()
    except Exception as error:
        raise VMHACredentialIdentityError(identity_failure_reason(error)) from None
    profile = getattr(response, "service_account_profile", None)
    info = getattr(profile, "info", None)
    metadata = getattr(info, "metadata", None)
    service_account_id = str(getattr(metadata, "id", "") or "")
    project_id = str(getattr(metadata, "parent_id", "") or "")
    service_account_name = str(getattr(metadata, "name", "") or "")
    if not service_account_id or not project_id or not service_account_name:
        raise VMHACredentialIdentityError("profile-not-service-account")
    if service_account_id != expected_service_account_id:
        raise VMHACredentialIdentityError("service-account-mismatch")
    if expected_project_id is not None and project_id != expected_project_id:
        raise VMHACredentialIdentityError("project-mismatch")
    if (
        expected_service_account_name is not None
        and service_account_name != expected_service_account_name
    ):
        raise VMHACredentialIdentityError("requested-service-account-mismatch")
    return service_account_id, project_id, service_account_name


def iam_services(sdk: Any) -> tuple[Any, Any, Any, Any]:
    return (
        MUTATIONS["CreateServiceAccountRequest"].service(sdk),
        MUTATIONS["CreateGroupRequest"].service(sdk),
        MUTATIONS["CreateGroupMembershipRequest"].service(sdk),
        MUTATIONS["CreateAccessPermitRequest"].service(sdk),
    )


def authorized_key_service(sdk: Any) -> Any:
    return MUTATIONS["CreateAuthPublicKeyRequest"].service(sdk)


def find_service_account(service: Any, project_id: str, name: str) -> Any | None:
    from nebius.api.nebius.iam.v1 import GetServiceAccountByNameRequest

    return get_by_name_or_none(
        service,
        GetServiceAccountByNameRequest(parent_id=project_id, name=name),
        kind="Service Account",
        project_id=project_id,
        name=name,
        policy=WORKSTATION_EXACT_READ,
    )


def find_group(service: Any, project_id: str, name: str) -> Any | None:
    from nebius.api.nebius.iam.v1 import GetGroupByNameRequest

    return get_by_name_or_none(
        service,
        GetGroupByNameRequest(parent_id=project_id, name=name),
        kind="IAM Group",
        project_id=project_id,
        name=name,
        policy=WORKSTATION_EXACT_READ,
    )


def get_iam_resource(service: Any, kind: str, identifier: str, *, policy: ReadPolicy) -> Any:
    from nebius.api.nebius.iam import v1 as iam_api

    return get_by_id(
        service,
        getattr(iam_api, f"Get{kind}Request")(id=identifier),
        kind=kind,
        expected_id=identifier,
        policy=policy,
    )


def create_service_account_request(
    project_id: str, name: str, *, labels: Mapping[str, str], description: str
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import ServiceAccountSpec

    return MUTATIONS["CreateServiceAccountRequest"].new_request(
        metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
        spec=ServiceAccountSpec(description=description),
    )


def create_group_request(project_id: str, name: str, *, labels: Mapping[str, str]) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import GroupSpec

    return MUTATIONS["CreateGroupRequest"].new_request(
        metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
        spec=GroupSpec(),
    )


def create_membership_request(group_id: str, member_id: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import GroupMembershipSpec

    return MUTATIONS["CreateGroupMembershipRequest"].new_request(
        metadata=ResourceMetadata(parent_id=group_id), spec=GroupMembershipSpec(member_id=member_id)
    )


def create_access_permit_request(group_id: str, resource_id: str, *, role: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import AccessPermitSpec

    return MUTATIONS["CreateAccessPermitRequest"].new_request(
        metadata=ResourceMetadata(parent_id=group_id),
        spec=AccessPermitSpec(resource_id=resource_id, role=role),
    )


def create_authorized_key_request(
    project_id: str,
    name: str,
    *,
    service_account_id: str,
    labels: Mapping[str, str],
    description: str,
    public_key: str,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import Account, AuthPublicKeySpec

    account = Account(service_account=Account.ServiceAccount(id=service_account_id))
    return MUTATIONS["CreateAuthPublicKeyRequest"].new_request(
        metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
        spec=AuthPublicKeySpec(account=account, description=description, data=public_key),
    )


def list_group_member_ids(
    service: Any, group_id: str, *, policy: ReadPolicy = WORKSTATION_READ
) -> tuple[str, ...]:
    from nebius.api.nebius.iam.v1 import ListGroupMembershipsRequest  # type: ignore

    members: list[str] = []
    memberships = collect_nebius_pages(
        lambda page_token: policy.issue(
            lambda options: resolve_response(
                service.list_members(
                    ListGroupMembershipsRequest(
                        parent_id=group_id, page_size=_IAM_PAGE_SIZE, page_token=page_token
                    ),
                    **options,
                )
            )
        ),
        context="Service account group membership",
        items_field="memberships",
        item_identity=nebius_resource_id,
    )
    for membership in memberships:
        member_id = str(getattr(getattr(membership, "spec", None), "member_id", "") or "")
        if not member_id:
            raise RuntimeError("Service Account group contains a malformed membership")
        members.append(member_id)
    return tuple(members)


def list_access_permits(
    service: Any, group_id: str, *, policy: ReadPolicy = WORKSTATION_READ
) -> tuple[tuple[str, str], ...]:
    from nebius.api.nebius.iam.v1 import ListAccessPermitRequest  # type: ignore

    permits: list[tuple[str, str]] = []
    items = list_by_parent(
        service,
        ListAccessPermitRequest,
        parent_id=group_id,
        context="Service account access permit",
        policy=policy,
    )
    for permit in items:
        spec = getattr(permit, "spec", None)
        resource_id = str(getattr(spec, "resource_id", "") or "")
        role = str(getattr(spec, "role", "") or "")
        if not resource_id or not role:
            raise RuntimeError("Dedicated Service Account group has a malformed access permit")
        permits.append((resource_id, role))
    return tuple(permits)


def _protobuf_timestamp_is_configured(value: Any, field: str) -> bool:
    """Treat the provider's present zero Timestamp as an omitted optional value."""

    raw = getattr(value, "__pb2_message__", value)
    has_field = getattr(raw, "HasField", None)
    if callable(has_field):
        try:
            if not has_field(field):
                return False
            timestamp = getattr(raw, field, None)
            seconds = getattr(timestamp, "seconds", None)
            nanos = getattr(timestamp, "nanos", None)
            if isinstance(seconds, int) and isinstance(nanos, int):
                return bool(seconds or nanos)
            return True
        except (TypeError, ValueError):
            pass
    return getattr(value, field, None) is not None


def authorized_key_identity(item: Any) -> tuple[str, str, str, dict[str, str], str, str, str, bool]:
    metadata = getattr(item, "metadata", None)
    spec = getattr(item, "spec", None)
    account = getattr(getattr(spec, "account", None), "service_account", None)
    return (
        str(getattr(metadata, "id", "") or ""),
        str(getattr(metadata, "parent_id", "") or ""),
        str(getattr(metadata, "name", "") or ""),
        dict(getattr(metadata, "labels", {}) or {}),
        str(getattr(account, "id", "") or ""),
        str(getattr(spec, "data", "") or "").strip(),
        str(getattr(spec, "description", "") or ""),
        _protobuf_timestamp_is_configured(spec, "expires_at"),
    )


def list_service_account_keys(
    service: Any,
    service_account_id: str,
    *,
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[Any, ...]:
    from nebius.api.nebius.iam.v1 import Account, ListAuthPublicKeyByAccountRequest

    account = Account(service_account=Account.ServiceAccount(id=service_account_id))
    return collect_nebius_pages(
        lambda page_token: policy.issue(
            lambda options: resolve_response(
                service.list_by_account(
                    ListAuthPublicKeyByAccountRequest(
                        account=account, page_size=_IAM_PAGE_SIZE, page_token=page_token
                    ),
                    **options,
                )
            )
        ),
        context="Authorized key",
        item_identity=nebius_resource_id,
    )
