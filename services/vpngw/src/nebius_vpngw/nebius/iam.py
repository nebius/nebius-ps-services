"""Synchronous Nebius IAM requests and identity observations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from . import observations
from .auth import VMHACredentialIdentityError, identity_failure_reason
from .errors import NebiusResponseError
from .mutations import MUTATIONS
from .observations import (
    ObservedAccessPermit,
    ObservedAuthorizedKey,
    ObservedGroup,
    ObservedGroupMembership,
    ObservedServiceAccount,
)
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
from .prepared import PreparedRequest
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
    except (AssertionError, AttributeError, TypeError, NameError):
        raise
    except Exception as error:
        raise VMHACredentialIdentityError(identity_failure_reason(error), cause=error) from error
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


def find_service_account(service: Any, project_id: str, name: str) -> ObservedServiceAccount | None:
    from nebius.api.nebius.iam.v1 import GetServiceAccountByNameRequest

    found = get_by_name_or_none(
        service,
        GetServiceAccountByNameRequest(parent_id=project_id, name=name),
        kind="Service Account",
        project_id=project_id,
        name=name,
        policy=WORKSTATION_EXACT_READ,
    )
    return None if found is None else observations.service_account(found)


def find_group(service: Any, project_id: str, name: str) -> ObservedGroup | None:
    from nebius.api.nebius.iam.v1 import GetGroupByNameRequest

    found = get_by_name_or_none(
        service,
        GetGroupByNameRequest(parent_id=project_id, name=name),
        kind="IAM Group",
        project_id=project_id,
        name=name,
        policy=WORKSTATION_EXACT_READ,
    )
    return None if found is None else observations.group(found)


def get_group(service: Any, identifier: str, *, policy: ReadPolicy) -> ObservedGroup:
    return observations.group(_get_iam_resource(service, "Group", identifier, policy=policy))


def get_group_membership(
    service: Any, identifier: str, *, policy: ReadPolicy
) -> ObservedGroupMembership:
    return observations.group_membership(
        _get_iam_resource(service, "GroupMembership", identifier, policy=policy)
    )


def get_access_permit(service: Any, identifier: str, *, policy: ReadPolicy) -> ObservedAccessPermit:
    return observations.access_permit(
        _get_iam_resource(service, "AccessPermit", identifier, policy=policy)
    )


def created_grant_matches(
    observed: ObservedGroupMembership | ObservedAccessPermit,
    *,
    parent_id: str,
    request: PreparedRequest,
) -> bool:
    """True when a created membership or permit reads back as ``request`` made it.

    A matching grant alone cannot adopt a replaced edge: the parent and the
    exact spec digest must both match the submitted request.
    """
    if not isinstance(request, PreparedRequest):
        raise TypeError("A created grant compares with a prepared request")
    return (
        observed.parent_id == parent_id
        and observed.fingerprint.spec_sha256 == request.facts.spec_sha256
    )


def _get_iam_resource(service: Any, kind: str, identifier: str, *, policy: ReadPolicy) -> Any:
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
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import ServiceAccountSpec

    return PreparedRequest(
        MUTATIONS["CreateServiceAccountRequest"].new_request(
            metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
            spec=ServiceAccountSpec(description=description),
        )
    )


def create_group_request(
    project_id: str, name: str, *, labels: Mapping[str, str]
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import GroupSpec

    return PreparedRequest(
        MUTATIONS["CreateGroupRequest"].new_request(
            metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
            spec=GroupSpec(),
        )
    )


def create_membership_request(group_id: str, member_id: str) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import GroupMembershipSpec

    return PreparedRequest(
        MUTATIONS["CreateGroupMembershipRequest"].new_request(
            metadata=ResourceMetadata(parent_id=group_id),
            spec=GroupMembershipSpec(member_id=member_id),
        )
    )


def create_access_permit_request(group_id: str, resource_id: str, *, role: str) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import AccessPermitSpec

    return PreparedRequest(
        MUTATIONS["CreateAccessPermitRequest"].new_request(
            metadata=ResourceMetadata(parent_id=group_id),
            spec=AccessPermitSpec(resource_id=resource_id, role=role),
        )
    )


def create_authorized_key_request(
    project_id: str,
    name: str,
    *,
    service_account_id: str,
    labels: Mapping[str, str],
    description: str,
    public_key: str,
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import Account, AuthPublicKeySpec

    account = Account(service_account=Account.ServiceAccount(id=service_account_id))
    return PreparedRequest(
        MUTATIONS["CreateAuthPublicKeyRequest"].new_request(
            metadata=ResourceMetadata(parent_id=project_id, name=name, labels=dict(labels)),
            spec=AuthPublicKeySpec(account=account, description=description, data=public_key),
        )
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
            ),
            kind="Group membership",
            action="list",
            service=getattr(service, "__service_name__", None),
            resource_id=group_id,
        ),
        context="Service account group membership",
        items_field="memberships",
        item_identity=nebius_resource_id,
    )
    for membership in memberships:
        member_id = str(getattr(getattr(membership, "spec", None), "member_id", "") or "")
        if not member_id:
            raise NebiusResponseError("Service Account group contains a malformed membership")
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
            raise NebiusResponseError(
                "Dedicated Service Account group has a malformed access permit"
            )
        permits.append((resource_id, role))
    return tuple(permits)


def list_service_account_keys(
    service: Any,
    service_account_id: str,
    *,
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[ObservedAuthorizedKey, ...]:
    from nebius.api.nebius.iam.v1 import Account, ListAuthPublicKeyByAccountRequest

    account = Account(service_account=Account.ServiceAccount(id=service_account_id))
    listed = collect_nebius_pages(
        lambda page_token: policy.issue(
            lambda options: resolve_response(
                service.list_by_account(
                    ListAuthPublicKeyByAccountRequest(
                        account=account, page_size=_IAM_PAGE_SIZE, page_token=page_token
                    ),
                    **options,
                )
            ),
            kind="Authorized key",
            action="list",
            service=getattr(service, "__service_name__", None),
            resource_id=service_account_id,
        ),
        context="Authorized key",
        item_identity=nebius_resource_id,
    )
    return tuple(observations.authorized_key(item) for item in listed)
