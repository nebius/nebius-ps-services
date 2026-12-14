"""Authenticated observations of existing installation identities, never apply authority."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

import httpx
from httpx import AsyncClient

from ai_support.http_client_custody import AsyncClientOwner
from ai_support.login_credentials import KubernetesRuntime

from .inputs import protected_read
from .kubernetes_ownership import (
    GET_SECONDS,
    MAX_SECONDS,
    ObservedObject,
    _object,
    _Reader,
    _tls_bytes,
)
from .ownership_inputs import OwnershipObservationError
from .target_inputs import InstallationTargetObservationError, read_target_inputs

_CLEANUP_SECONDS = 5
_READER_CODES = frozenset(
    {
        "invalid_observation",
        "invalid_tls_input",
        "binding_changed",
        "observation_expired",
        "observation_limit",
        "incomplete_read",
    }
)


@dataclass(frozen=True, slots=True, repr=False)
class InstallationTargetObservation:
    deployment_id: str
    environment_id: str
    api_origin: str
    ca_sha256: str
    expectation_sha256: str
    cluster_namespace: ObservedObject
    control_namespace: ObservedObject
    started_at: datetime
    completed_at: datetime
    elapsed_seconds: float
    expires_at: datetime


class InstallationTargetCleanupPending(RuntimeError):
    """Retain the actual client and its original cleanup task without granting authority."""

    def __init__(self, owner):
        super().__init__("installation_target_cleanup_unconfirmed")
        self.owner = owner


def _now() -> datetime:
    return datetime.now(UTC)


async def observe_installation_target(
    runtime: KubernetesRuntime, expected_file: Path | str
) -> InstallationTargetObservation:
    """Read exactly four current Namespace observations; never create or adopt originals."""
    try:
        started, monotonic_start = _now(), monotonic()
        expected = read_target_inputs(runtime, expected_file)
        duration = min(MAX_SECONDS, (expected.expires_at - started).total_seconds())
        if duration <= 0:
            raise InstallationTargetObservationError("observation_expired")
        try:
            ca = protected_read(runtime.ca_file, 65536)
            if hashlib.sha256(ca).hexdigest() != expected.ca_sha256:
                raise ValueError
            context = _tls_bytes(ca)
        except (ValueError, TypeError, OSError):
            raise InstallationTargetObservationError("invalid_tls_input") from None
        if monotonic() >= monotonic_start + duration or _now() >= expected.expires_at:
            raise InstallationTargetObservationError("observation_expired")
        client = AsyncClient(
            verify=context, timeout=GET_SECONDS, follow_redirects=False, trust_env=False
        )
        owner = AsyncClientOwner(client, cleanup_seconds=_CLEANUP_SECONDS)
        reader = _Reader(client, runtime, expected.expires_at, monotonic_start + duration)
        try:
            await client.__aenter__()
            observations = []
            for pin in (expected.cluster_namespace, expected.control_namespace) * 2:
                observations.append(
                    _object(
                        await reader.get(f"/api/v1/namespaces/{pin.name}"), pin, "Namespace", "v1"
                    )
                )
            if observations[:2] != observations[2:]:
                raise InstallationTargetObservationError("binding_changed")
        finally:
            if not await owner.close():
                raise InstallationTargetCleanupPending(owner) from None
        # Cleanup can cross the observation deadline; it cannot extend freshness.
        reader.remaining()
        return InstallationTargetObservation(
            expected.deployment_id,
            expected.environment_id,
            expected.api_origin,
            expected.ca_sha256,
            expected.expectation_sha256,
            observations[0],
            observations[1],
            started,
            _now(),
            monotonic() - monotonic_start,
            expected.expires_at,
        )
    except (
        InstallationTargetObservationError,
        InstallationTargetCleanupPending,
        asyncio.CancelledError,
    ):
        raise
    except OwnershipObservationError as error:
        code = str(error)
        raise InstallationTargetObservationError(
            code if code in _READER_CODES else "invalid_observation"
        ) from None
    except TimeoutError:
        raise InstallationTargetObservationError("observation_expired") from None
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        raise InstallationTargetObservationError("observation_failed") from None
