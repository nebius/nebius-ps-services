"""Exact Compute reads and bounded retries for an authority observation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from . import observations
from .errors import FailureKind, NebiusError, NebiusIdentityError, failure_kind
from .observations import ObservedDisk, ObservedInstance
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


class ComputeReadError(NebiusError):
    """Failed bounded Compute read with attempt count and original cause."""

    def __init__(self, error: Exception | None, *, attempts: int) -> None:
        super().__init__(
            "Compute authority read unavailable",
            cause=error if isinstance(error, NebiusError) else None,
            attempts=attempts,
        )
        self.error = error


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
            except (AssertionError, AttributeError, TypeError, NameError):
                raise
            except Exception as error:
                kind = failure_kind(error)
                if kind is FailureKind.NOT_FOUND:
                    # Absence can authorize creation, so it needs a timely reply too.
                    remaining()
                retryable = kind in {
                    FailureKind.LOCAL_DEADLINE,
                    FailureKind.PROVIDER_DEADLINE,
                    FailureKind.UNAVAILABLE,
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


def get_instance(
    sdk: Any,
    *,
    instance_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
    include_user_data: bool = False,
) -> ObservedInstance:
    from nebius.api.nebius.compute.v1 import GetInstanceRequest, InstanceServiceClient

    request = GetInstanceRequest(id=instance_id)
    return observations.instance(
        read_exact_id(
            lambda options: resolve_response(InstanceServiceClient(sdk).get(request, **options)),
            kind="Compute instance",
            service_name=getattr(InstanceServiceClient, "__service_name__", None),
            expected_id=instance_id,
            policy=policy,
        ),
        retain_source=retain_source,
        include_user_data=include_user_data,
    )


def get_instance_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
    allow_absence: bool = True,
    retain_source: bool = False,
    include_user_data: bool = False,
) -> ObservedInstance | None:
    from nebius.api.nebius.common.v1 import GetByNameRequest
    from nebius.api.nebius.compute.v1 import InstanceServiceClient

    request = GetByNameRequest(parent_id=project_id, name=name)
    found = read_exact_name(
        lambda options: resolve_response(
            InstanceServiceClient(sdk).get_by_name(request, **options)
        ),
        kind="Compute instance",
        service_name=getattr(InstanceServiceClient, "__service_name__", None),
        project_id=project_id,
        name=name,
        policy=policy,
        allow_absence=allow_absence,
    )
    if found is None:
        return None
    return observations.instance(
        found, retain_source=retain_source, include_user_data=include_user_data
    )


def list_instances(
    sdk: Any,
    *,
    project_id: str,
    page_size: int,
    list_context: str = "Compute instance",
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[ObservedInstance, ...]:
    from nebius.api.nebius.compute.v1 import InstanceServiceClient, ListInstancesRequest

    return tuple(
        observations.instance(item)
        for item in list_by_parent(
            InstanceServiceClient(sdk),
            ListInstancesRequest,
            parent_id=project_id,
            page_size=page_size,
            context=list_context,
            policy=policy,
        )
    )


def read_disk(service: Any, *, disk_id: str, policy: ReadPolicy) -> ObservedDisk:
    """Read an exact disk from an already-owned SDK service."""
    from nebius.api.nebius.compute.v1 import GetDiskRequest

    return observations.disk(
        get_by_id(
            service,
            GetDiskRequest(id=disk_id),
            kind="Compute disk",
            expected_id=disk_id,
            policy=policy,
        )
    )


def get_disk(sdk: Any, *, disk_id: str, policy: ReadPolicy = WORKSTATION_READ) -> ObservedDisk:
    from nebius.api.nebius.compute.v1 import DiskServiceClient

    return read_disk(DiskServiceClient(sdk), disk_id=disk_id, policy=policy)


def read_disk_by_name(
    service: Any, *, project_id: str, name: str, policy: ReadPolicy
) -> ObservedDisk | None:
    from nebius.api.nebius.common.v1 import GetByNameRequest

    found = get_by_name_or_none(
        service,
        GetByNameRequest(parent_id=project_id, name=name),
        kind="Compute disk",
        project_id=project_id,
        name=name,
        policy=policy,
    )
    return observations.disk(found) if found is not None else None


def get_disk_by_name(
    sdk: Any, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
) -> ObservedDisk | None:
    from nebius.api.nebius.compute.v1 import DiskServiceClient

    return read_disk_by_name(
        DiskServiceClient(sdk),
        project_id=project_id,
        name=name,
        policy=policy,
    )


def list_disks(
    sdk: Any, *, project_id: str, policy: ReadPolicy = WORKSTATION_READ
) -> tuple[ObservedDisk, ...]:
    from nebius.api.nebius.compute.v1 import DiskServiceClient, ListDisksRequest

    return tuple(
        observations.disk(item)
        for item in list_by_parent(
            DiskServiceClient(sdk),
            ListDisksRequest,
            parent_id=project_id,
            page_size=500,
            context="Compute disk",
            policy=policy,
        )
    )


def get_image(
    sdk: Any, *, image_id: str, policy: ReadPolicy = WORKSTATION_READ
) -> observations.ObservedImage:
    from nebius.api.nebius.compute.v1 import GetImageRequest, ImageServiceClient

    return observations.image(
        get_by_id(
            ImageServiceClient(sdk),
            GetImageRequest(id=image_id),
            kind="Compute image",
            expected_id=image_id,
            policy=policy,
        )
    )


def get_latest_image_by_family(
    sdk: Any,
    *,
    family: str,
    parent_id: str | None,
    policy: ReadPolicy = WORKSTATION_READ,
) -> observations.ObservedImage:
    from nebius.api.nebius.compute.v1 import GetImageLatestByFamilyRequest, ImageServiceClient

    request = GetImageLatestByFamilyRequest(image_family=family)
    if parent_id:
        request.parent_id = parent_id
    service = ImageServiceClient(sdk)
    image = policy.issue(
        lambda options: resolve_response(service.get_latest_by_family(request, **options)),
        kind="Compute image",
        action="get_latest_by_family",
        service=getattr(service, "__service_name__", None),
        resource_id=family,
    )
    identifier = getattr(getattr(image, "metadata", None), "id", None)
    if not isinstance(identifier, str) or not identifier:
        raise NebiusIdentityError("Compute image", "id-missing")
    if getattr(getattr(image, "spec", None), "image_family", None) != family:
        raise NebiusIdentityError("Compute image", "family")
    if parent_id and image.metadata.parent_id != parent_id:
        raise NebiusIdentityError("Compute image", "parent")
    return observations.image(image)
