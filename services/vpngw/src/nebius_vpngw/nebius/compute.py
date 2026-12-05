"""Exact Compute reads and bounded retries for an authority observation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from .errors import NebiusIdentityError, nebius_request_error_code
from .policy import WORKSTATION_READ, ReadPolicy
from .reads import (
    get_by_id,
    get_by_name_or_none,
    list_by_parent,
    read_exact_id,
    read_exact_name,
    resolve_response,
)

T = TypeVar("T")

_AUTHORITY_ATTEMPTS = 3
_AUTHORITY_REQUEST_CAP_SECONDS = 10.0
_SDK_SYNC_AUTH_CLEANUP_SECONDS = 0.2


class ComputeReadError(RuntimeError):
    """Failed bounded Compute read with attempt count and original cause."""

    def __init__(self, error: Exception | None, *, attempts: int) -> None:
        super().__init__("Compute authority read unavailable")
        self.error = error
        self.attempts = attempts


def retry_authority_read(
    read: Callable[[dict[str, Any]], T],
    *,
    remaining: Callable[[], float],
    sleep: Callable[[float], None],
    jitter: Callable[[], float],
) -> T:
    """Retry a pure Compute read under the caller-owned cumulative deadline."""
    attempts = 0
    try:
        while True:
            allowance = min(
                _AUTHORITY_REQUEST_CAP_SECONDS, remaining() - _SDK_SYNC_AUTH_CLEANUP_SECONDS
            )
            if allowance <= 0:
                raise TimeoutError("Compute observation budget exhausted")

            attempts += 1
            try:
                value = read(
                    dict(
                        timeout=allowance,
                        auth_timeout=allowance,
                        per_retry_timeout=allowance,
                        retries=1,
                    )
                )
            except Exception as error:
                retryable = isinstance(error, TimeoutError) or nebius_request_error_code(error) in {
                    "DEADLINE_EXCEEDED",
                    "UNAVAILABLE",
                }
                if not retryable or attempts >= _AUTHORITY_ATTEMPTS:
                    raise ComputeReadError(error, attempts=attempts) from error
                budget = remaining()
                delay = min(0.2 * 2 ** (attempts - 1) * (0.5 + 0.5 * jitter()), budget)
                sleep(delay)
                continue

            remaining()  # A late response grants no authority.
            if value is None:
                raise ComputeReadError(None, attempts=attempts)
            return value
    except TimeoutError as error:
        raise ComputeReadError(error, attempts=attempts) from error


def _read_instance(service: Callable[[], Any], *, instance_id: str, policy: ReadPolicy) -> Any:
    from nebius.api.nebius.compute.v1 import GetInstanceRequest

    request = GetInstanceRequest(id=instance_id)
    return read_exact_id(
        lambda options: resolve_response(service().get(request, **options)),
        kind="Compute instance",
        expected_id=instance_id,
        policy=policy,
    )


def read_instance(service: Any, *, instance_id: str, policy: ReadPolicy) -> Any:
    """Read an exact instance from an already-owned SDK service."""
    return _read_instance(lambda: service, instance_id=instance_id, policy=policy)


def get_instance(sdk: Any, *, instance_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    from nebius.api.nebius.compute.v1 import InstanceServiceClient

    return _read_instance(
        lambda: InstanceServiceClient(sdk), instance_id=instance_id, policy=policy
    )


def _read_instance_by_name(
    service: Callable[[], Any],
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy,
    allow_absence: bool,
) -> Any | None:
    from nebius.api.nebius.common.v1 import GetByNameRequest

    request = GetByNameRequest(parent_id=project_id, name=name)
    return read_exact_name(
        lambda options: resolve_response(service().get_by_name(request, **options)),
        kind="Compute instance",
        project_id=project_id,
        name=name,
        policy=policy,
        allow_absence=allow_absence,
    )


def read_instance_by_name(
    service: Any, *, project_id: str, name: str, policy: ReadPolicy
) -> Any | None:
    return _read_instance_by_name(
        lambda: service, project_id=project_id, name=name, policy=policy, allow_absence=True
    )


def get_instance_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
    allow_absence: bool = True,
) -> Any | None:
    from nebius.api.nebius.compute.v1 import InstanceServiceClient

    return _read_instance_by_name(
        lambda: InstanceServiceClient(sdk),
        project_id=project_id,
        name=name,
        policy=policy,
        allow_absence=allow_absence,
    )


def list_instances(
    sdk: Any,
    *,
    project_id: str,
    page_size: int,
    list_context: str = "Compute instance",
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[Any, ...]:
    from nebius.api.nebius.compute.v1 import InstanceServiceClient, ListInstancesRequest

    return list_by_parent(
        InstanceServiceClient(sdk),
        ListInstancesRequest,
        parent_id=project_id,
        page_size=page_size,
        context=list_context,
        policy=policy,
    )


def read_disk(service: Any, *, disk_id: str, policy: ReadPolicy) -> Any:
    """Read an exact disk from an already-owned SDK service."""
    from nebius.api.nebius.compute.v1 import GetDiskRequest

    return get_by_id(
        service,
        GetDiskRequest(id=disk_id),
        kind="Compute disk",
        expected_id=disk_id,
        policy=policy,
    )


def get_disk(sdk: Any, *, disk_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    from nebius.api.nebius.compute.v1 import DiskServiceClient

    return read_disk(DiskServiceClient(sdk), disk_id=disk_id, policy=policy)


def read_disk_by_name(
    service: Any, *, project_id: str, name: str, policy: ReadPolicy
) -> Any | None:
    from nebius.api.nebius.common.v1 import GetByNameRequest

    return get_by_name_or_none(
        service,
        GetByNameRequest(parent_id=project_id, name=name),
        kind="Compute disk",
        project_id=project_id,
        name=name,
        policy=policy,
    )


def get_disk_by_name(
    sdk: Any, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
) -> Any | None:
    from nebius.api.nebius.compute.v1 import DiskServiceClient

    return read_disk_by_name(
        DiskServiceClient(sdk),
        project_id=project_id,
        name=name,
        policy=policy,
    )


def list_disks(
    sdk: Any, *, project_id: str, policy: ReadPolicy = WORKSTATION_READ
) -> tuple[Any, ...]:
    from nebius.api.nebius.compute.v1 import DiskServiceClient, ListDisksRequest

    return list_by_parent(
        DiskServiceClient(sdk),
        ListDisksRequest,
        parent_id=project_id,
        page_size=500,
        context="Compute disk",
        policy=policy,
    )


def get_image(sdk: Any, *, image_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    from nebius.api.nebius.compute.v1 import GetImageRequest, ImageServiceClient

    return get_by_id(
        ImageServiceClient(sdk),
        GetImageRequest(id=image_id),
        kind="Compute image",
        expected_id=image_id,
        policy=policy,
    )


def get_latest_image_by_family(
    sdk: Any,
    *,
    family: str,
    parent_id: str | None,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any:
    from nebius.api.nebius.compute.v1 import GetImageLatestByFamilyRequest, ImageServiceClient

    request = GetImageLatestByFamilyRequest(image_family=family)
    if parent_id:
        request.parent_id = parent_id
    service = ImageServiceClient(sdk)
    image = policy.issue(
        lambda options: resolve_response(service.get_latest_by_family(request, **options))
    )
    identifier = getattr(getattr(image, "metadata", None), "id", None)
    if not isinstance(identifier, str) or not identifier:
        raise NebiusIdentityError("Compute image", "id-missing")
    if getattr(getattr(image, "spec", None), "image_family", None) != family:
        raise NebiusIdentityError("Compute image", "family")
    if parent_id and image.metadata.parent_id != parent_id:
        raise NebiusIdentityError("Compute image", "parent")
    return image
