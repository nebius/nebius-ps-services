"""Public SDK read primitives shared by service-specific resource readers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .errors import FailureKind, NebiusIdentityError, NebiusReadUnavailable
from .observations import Observed
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import WORKSTATION_READ, ReadPolicy


def field_text(owner: Any, field: str) -> str:
    return str(getattr(owner, field, "") or "")


def metadata_text(resource: Any, field: str) -> str:
    if isinstance(resource, Observed):
        return str(getattr(resource, field, "") or "")
    return field_text(getattr(resource, "metadata", None), field)


def resolve_response(value: Any) -> Any:
    """Wait for an SDK request, so a policy runner's attempt covers the whole RPC.

    List pages are fetched as ``policy.issue(lambda kwargs:
    resolve_response(service.list(..., **kwargs)))`` written inline in each
    ``collect_nebius_pages`` call (the pagination audit requires the SDK list
    call to sit lexically inside it): one ``issue`` per page, so every page
    gets fresh request options.
    """

    wait = getattr(value, "wait", None)
    return wait() if callable(wait) else value


def get_by_id(
    service: Any,
    request: Any,
    *,
    kind: str,
    expected_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any:
    return read_exact_id(
        lambda kwargs: resolve_response(service.get(request, **kwargs)),
        kind=kind,
        service_name=getattr(service, "__service_name__", None),
        expected_id=expected_id,
        policy=policy,
    )


def read_exact_id(
    read: Callable[[Mapping[str, Any]], Any],
    *,
    kind: str,
    expected_id: str,
    policy: ReadPolicy,
    service_name: str | None = None,
) -> Any:
    """Read one object by id; it must come back with that same id.

    A required read raises even for verified absence. Only metadata.id
    establishes the requested identity.
    """

    resource = policy.issue(read, service=service_name, kind=kind, resource_id=expected_id)
    returned_id = getattr(getattr(resource, "metadata", None), "id", None)
    if not isinstance(returned_id, str) or not returned_id:
        raise NebiusIdentityError(
            kind,
            "id-missing",
            response_missing=resource is None,
            service=service_name,
            resource_id=expected_id,
        )
    if returned_id != expected_id:
        raise NebiusIdentityError(kind, "id", service=service_name, resource_id=expected_id)
    return resource


def get_by_name_or_none(
    service: Any,
    request: Any,
    *,
    kind: str,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any | None:
    return read_exact_name(
        lambda kwargs: resolve_response(service.get_by_name(request, **kwargs)),
        kind=kind,
        service_name=getattr(service, "__service_name__", None),
        project_id=project_id,
        name=name,
        policy=policy,
        allow_absence=True,
    )


def read_exact_name(
    read: Callable[[Mapping[str, Any]], Any],
    *,
    kind: str,
    project_id: str,
    name: str,
    policy: ReadPolicy,
    allow_absence: bool,
    service_name: str | None = None,
) -> Any | None:
    """Read one object by name; ``None`` only for a typed ``NOT_FOUND``.

    A found object must have a non-empty id, the requested name, and the
    requested project as its parent; ``NebiusIdentityError.field`` says which
    check failed (checked in that order: id, name, parent).
    """

    identity = f"{project_id}/{name}"
    try:
        resource = policy.issue(
            read, service=service_name, kind=kind, action="get_by_name", resource_id=identity
        )
    except NebiusReadUnavailable as error:
        if allow_absence and error.attempts and error.category is FailureKind.NOT_FOUND:
            return None
        raise
    identifier = getattr(getattr(resource, "metadata", None), "id", None)
    if not isinstance(identifier, str) or not identifier:
        mismatch = "id-missing"
    elif metadata_text(resource, "name") != name:
        mismatch = "name"
    elif metadata_text(resource, "parent_id") != project_id:
        mismatch = "parent"
    else:
        return resource
    raise NebiusIdentityError(
        kind,
        mismatch,
        response_missing=resource is None,
        action="get_by_name",
        resource_id=identity,
        service=service_name,
    )


def list_by_parent(
    service: Any,
    request_type: Any,
    *,
    parent_id: str,
    context: str,
    policy: ReadPolicy = WORKSTATION_READ,
    page_size: int = 1000,
) -> tuple[Any, ...]:
    """Read every page under one parent with fresh request options per page."""

    return collect_nebius_pages(
        lambda token: policy.issue(
            lambda kwargs: resolve_response(
                service.list(
                    request_type(parent_id=parent_id, page_size=page_size, page_token=token),
                    **kwargs,
                )
            ),
            kind=context,
            service=getattr(service, "__service_name__", None),
            action="list",
            resource_id=parent_id,
        ),
        context=context,
        item_identity=nebius_resource_id,
    )
