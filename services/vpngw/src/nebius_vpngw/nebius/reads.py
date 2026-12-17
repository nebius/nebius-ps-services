"""Public SDK read primitives shared by service-specific resource readers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .errors import NebiusIdentityError, NebiusReadUnavailable, nebius_request_error_code_is
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import WORKSTATION_READ, ReadPolicy


def field_text(owner: Any, field: str) -> str:
    return str(getattr(owner, field, "") or "")


def metadata_text(resource: Any, field: str) -> str:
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
        expected_id=expected_id,
        policy=policy,
    )


def read_exact_id(
    read: Callable[[Mapping[str, Any]], Any],
    *,
    kind: str,
    expected_id: str,
    policy: ReadPolicy,
) -> Any:
    """Read one object by id; it must come back with that same id.

    Without a runner, every failure, ``NOT_FOUND`` included, raises
    ``NebiusReadUnavailable``: a caller that holds an id cannot treat its
    absence as an answer. ``TimeoutError`` propagates unwrapped: it means the
    caller's own deadline (a ``ReadPolicy`` budget) expired, not that the read
    failed. With a runner, everything the runner raises propagates unwrapped:
    the runner is the error authority (it already retried what it treats as
    transient and raised ``TimeoutError`` when its deadline ran out), and its
    caller classifies the rest, for example by SDK ``RequestError`` code.
    Either way an object that does come back with another id is a
    ``NebiusIdentityError``. The id is ``metadata.id`` only, never a top-level
    ``id``.
    """

    try:
        resource = policy.issue(read)
    except TimeoutError:
        raise
    except Exception as error:
        if policy.runner is not None:
            raise
        raise NebiusReadUnavailable(kind, cause=error) from error
    returned_id = getattr(getattr(resource, "metadata", None), "id", None)
    if not isinstance(returned_id, str) or not returned_id:
        raise NebiusIdentityError(kind, "id-missing", response_missing=resource is None)
    if returned_id != expected_id:
        raise NebiusIdentityError(kind, "id")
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
) -> Any | None:
    """Read one object by name; ``None`` only for a typed ``NOT_FOUND``.

    A found object must have a non-empty id, the requested name, and the
    requested project as its parent; ``NebiusIdentityError.field`` says which
    check failed (checked in that order: id, name, parent). The id is
    ``metadata.id`` only. ``TimeoutError`` (an expired caller deadline)
    propagates unwrapped, and so does any other failure a runner raises, as in
    ``get_by_id``; a typed ``NOT_FOUND`` is ``None`` when the caller allows absence.
    """

    try:
        resource = policy.issue(read)
    except TimeoutError:
        raise
    except Exception as error:
        if allow_absence and nebius_request_error_code_is(error, "NOT_FOUND"):
            return None
        if policy.runner is not None:
            raise
        raise NebiusReadUnavailable(kind, cause=error) from error
    identifier = getattr(getattr(resource, "metadata", None), "id", None)
    if not isinstance(identifier, str) or not identifier:
        raise NebiusIdentityError(kind, "id-missing", response_missing=resource is None)
    if metadata_text(resource, "name") != name:
        raise NebiusIdentityError(kind, "name")
    if metadata_text(resource, "parent_id") != project_id:
        raise NebiusIdentityError(kind, "parent")
    return resource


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
            )
        ),
        context=context,
        item_identity=nebius_resource_id,
    )
