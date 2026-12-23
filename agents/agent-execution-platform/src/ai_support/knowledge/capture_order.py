"""Private capture-order proposals over trusted owner snapshots, never authority.

The caller authenticates provider observations and proof instances under the
selected capability/deletion profiles and performs the eventual fenced CAS.
This kernel does no acquisition, persistence, permission check or physical purge.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from ai_support.contracts import canonical_json

_ERROR = "knowledge_capture_order"
_AVAILABILITY = frozenset(
    {
        "available",
        "unobserved",
        "inaccessible",
        "out_of_scope",
        "trashed_or_archived",
        "confirmed_deleted",
    }
)
_DELETION = frozenset({"none", "provider_confirmed", "local_corpus_policy"})
_MODES = frozenset({"qualified_monotonic_integer", "fenced_opaque"})
_CODES = frozenset(
    {
        "publish",
        "unchanged",
        "refresh_acl",
        "stale_fence",
        "version_regressed",
        "version_conflict",
        "refetch_required",
        "unobserved",
        "rights_uncertain",
        "confirmed_deletion",
        "local_removal",
    }
)


def _reject():
    raise ValueError(_ERROR) from None


def _identifier(value):
    if type(value) is not str or not 1 <= len(value) <= 512:
        _reject()
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        _reject()


def _digest(value, *, optional=False):
    if optional and value is None:
        return
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        _reject()


def _integer(value, *, optional=False):
    if optional and value is None:
        return
    if type(value) is not int or value < 0:
        _reject()


def _enum(value, choices):
    if type(value) is not str or value not in choices:
        _reject()


def _decimal(value):
    """Exact nonnegative decimal without Python's process-wide int/string cap."""
    chunks = []
    while value >= 1_000_000_000:
        value, remainder = divmod(value, 1_000_000_000)
        chunks.append(f"{remainder:09d}")
    return str(value) + "".join(reversed(chunks))


@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str

    def __post_init__(self):
        _validate_scope(self)


@dataclass(frozen=True, slots=True, repr=False)
class CaptureFence:
    scope: Scope
    source_profile_id: str
    object_id: str
    capability_digest: str
    connection_epoch: int
    corpus_epoch: int
    acquisition_generation: int
    lease_generation: int | None

    def __post_init__(self):
        _validate_fence(self)


@dataclass(frozen=True, slots=True, repr=False)
class Head:
    fence: CaptureFence
    version: int | None
    content_digest: str | None
    acl_digest: str | None
    placement_digest: str | None
    availability: str

    def __post_init__(self):
        _validate_head(self)

    @property
    def sha256(self) -> str:
        """Complete private head identity, not a provider or authorization proof."""
        _validate_head(self)
        return hashlib.sha256(
            canonical_json(
                {
                    "version": 1,
                    "kind": "knowledge-capture-head-v1",
                    "value": {
                        "fence": _fence_value(self.fence),
                        "version": None if self.version is None else _decimal(self.version),
                        "content_digest": self.content_digest,
                        "acl_digest": self.acl_digest,
                        "placement_digest": self.placement_digest,
                        "availability": self.availability,
                    },
                }
            )
        ).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class Observation:
    fence: CaptureFence
    version: int | None
    content_digest: str | None
    acl_digest: str | None
    placement_digest: str | None
    availability: str
    inventory_complete: bool
    omitted: bool
    authoritative_refetch: bool
    proof_id: str | None
    deletion_basis: str
    expected_head_sha256: str | None
    refetch_head_sha256: str | None

    def __post_init__(self):
        _validate_observation(self)


@dataclass(frozen=True, slots=True, repr=False)
class Policy:
    version_mode: str
    capability_digest: str
    deletion_proof_profile: str

    def __post_init__(self):
        _validate_policy(self)


@dataclass(frozen=True, slots=True, repr=False)
class CaptureResult:
    code: str
    content_action: str
    acl_action: str
    availability: str
    requires_refetch: bool
    purge_basis: str
    qualified_for_runtime: bool = field(default=False, init=False)

    def __post_init__(self):
        _enum(self.code, _CODES)
        _enum(self.content_action, {"retain", "replace", "quarantine"})
        _enum(self.acl_action, {"retain", "refresh", "deny"})
        _enum(self.availability, _AVAILABILITY)
        _enum(self.purge_basis, _DELETION)
        if type(self.requires_refetch) is not bool:
            _reject()


def _validate_scope(value):
    if type(value) is not Scope:
        _reject()
    _identifier(value.tenant_id)
    _identifier(value.application_project_id)


def _validate_fence(value):
    if type(value) is not CaptureFence:
        _reject()
    _validate_scope(value.scope)
    _identifier(value.source_profile_id)
    _identifier(value.object_id)
    _digest(value.capability_digest)
    for number in (value.connection_epoch, value.corpus_epoch, value.acquisition_generation):
        _integer(number)
    _integer(value.lease_generation, optional=True)


def _validate_facets(value):
    _validate_fence(value.fence)
    _integer(value.version, optional=True)
    for pin in (value.content_digest, value.acl_digest, value.placement_digest):
        _digest(pin, optional=True)
    _enum(value.availability, _AVAILABILITY)


def _validate_head(value):
    if type(value) is not Head:
        _reject()
    _validate_facets(value)


def _validate_observation(value):
    if type(value) is not Observation:
        _reject()
    _validate_facets(value)
    for flag in (value.inventory_complete, value.omitted, value.authoritative_refetch):
        if type(flag) is not bool:
            _reject()
    if value.proof_id is not None:
        _identifier(value.proof_id)
    _enum(value.deletion_basis, _DELETION)
    _digest(value.expected_head_sha256, optional=True)
    _digest(value.refetch_head_sha256, optional=True)


def _validate_policy(value):
    if type(value) is not Policy:
        _reject()
    _enum(value.version_mode, _MODES)
    _digest(value.capability_digest)
    _identifier(value.deletion_proof_profile)


def _fence_value(value):
    return {
        "scope": {
            "tenant_id": value.scope.tenant_id,
            "application_project_id": value.scope.application_project_id,
        },
        "source_profile_id": value.source_profile_id,
        "object_id": value.object_id,
        "capability_digest": value.capability_digest,
        "connection_epoch": _decimal(value.connection_epoch),
        "corpus_epoch": _decimal(value.corpus_epoch),
        "acquisition_generation": _decimal(value.acquisition_generation),
        "lease_generation": None
        if value.lease_generation is None
        else _decimal(value.lease_generation),
    }


def _identity(fence):
    return fence.scope, fence.source_profile_id, fence.object_id


def _complete(value):
    return all(
        pin is not None
        for pin in (
            value.content_digest,
            value.acl_digest,
            value.placement_digest,
        )
    )


def _refetched(observation, head_sha256):
    # The evidence instance is authenticated by the future capture owner under
    # the current capability profile. Its identifier is not a profile identifier.
    return (
        observation.authoritative_refetch
        and observation.proof_id is not None
        and observation.refetch_head_sha256 == head_sha256
    )


def _classify_capture(
    head: Head | None,
    observation: Observation,
    policy: Policy,
    *,
    current_fence: CaptureFence,
) -> CaptureResult:
    """Classify one coherent snapshot; the owner must recheck fences at commit.

    Inventory coverage is independent of a positively observed object. Omission
    never supplies deletion authority, even after a complete inventory. Neither
    a proof identifier nor an authoritative-refetch flag authenticates itself.
    """
    if head is not None:
        _validate_head(head)
    _validate_observation(observation)
    _validate_policy(policy)
    _validate_fence(current_fence)
    retained_availability = "unobserved" if head is None else head.availability

    def deny(code, *, quarantine=False, availability=None):
        return CaptureResult(
            code,
            "quarantine" if quarantine else "retain",
            "deny",
            retained_availability if availability is None else availability,
            True,
            "none",
        )

    if (
        observation.fence != current_fence
        or policy.capability_digest != current_fence.capability_digest
    ):
        return deny("stale_fence")
    if head is not None:
        previous = head.fence
        if (
            _identity(previous) != _identity(current_fence)
            or previous.connection_epoch > current_fence.connection_epoch
            or previous.corpus_epoch > current_fence.corpus_epoch
            or previous.acquisition_generation > current_fence.acquisition_generation
            or (
                previous.lease_generation is not None
                and current_fence.lease_generation is not None
                and previous.lease_generation > current_fence.lease_generation
            )
        ):
            return deny("stale_fence")
    head_sha256 = None if head is None else head.sha256
    if (
        observation.expected_head_sha256 is not None
        and observation.expected_head_sha256 != head_sha256
    ):
        # A fresh refetch hash cannot repair a different stale intent in-place.
        return deny("refetch_required")
    if (
        observation.refetch_head_sha256 is not None
        and observation.refetch_head_sha256 != head_sha256
    ):
        return deny("refetch_required")
    if policy.version_mode == "fenced_opaque" and current_fence.lease_generation is None:
        return deny("refetch_required")

    prior_epoch = head is not None and (
        head.fence.connection_epoch != current_fence.connection_epoch
        or head.fence.corpus_epoch != current_fence.corpus_epoch
        or head.fence.capability_digest != current_fence.capability_digest
    )
    # Missing ACL or placement details require a refetch, but cannot erase a
    # known same-epoch version. Check comparable provider deletions here too.
    if (
        head is not None
        and not prior_epoch
        and policy.version_mode == "qualified_monotonic_integer"
        and head.version is not None
        and observation.version is not None
        and (
            (observation.availability == "available" and not observation.omitted)
            or (
                observation.availability == "confirmed_deleted"
                and observation.deletion_basis == "provider_confirmed"
                and observation.proof_id is not None
            )
        )
    ):
        if observation.version < head.version:
            return deny("version_regressed")
        if (
            observation.version == head.version
            and head.content_digest is not None
            and observation.content_digest is not None
            and observation.content_digest != head.content_digest
        ):
            return deny("version_conflict", quarantine=True)

    for availability, basis, code in (
        ("confirmed_deleted", "provider_confirmed", "confirmed_deletion"),
        ("out_of_scope", "local_corpus_policy", "local_removal"),
    ):
        if (
            observation.availability == availability
            and observation.deletion_basis == basis
            and observation.proof_id is not None
        ):
            return CaptureResult(code, "quarantine", "deny", availability, False, basis)
    if observation.omitted or observation.availability == "unobserved":
        return deny("unobserved", availability="unobserved")
    if observation.availability != "available":
        # An unproven confirmed-deletion assertion must not publish that state.
        availability = (
            "unobserved"
            if observation.availability == "confirmed_deleted"
            else observation.availability
        )
        return deny("rights_uncertain", quarantine=True, availability=availability)
    if observation.acl_digest is None or observation.placement_digest is None:
        return deny("rights_uncertain", quarantine=True)
    if observation.content_digest is None or (
        policy.version_mode == "qualified_monotonic_integer" and observation.version is None
    ):
        return deny("refetch_required")
    if observation.deletion_basis != "none":
        # Content and a deletion/removal assertion cannot jointly publish.
        return deny("rights_uncertain", quarantine=True)
    if head is None:
        return CaptureResult("publish", "replace", "refresh", "available", False, "none")

    changed = (
        head.content_digest != observation.content_digest
        or head.acl_digest != observation.acl_digest
        or head.placement_digest != observation.placement_digest
        or head.availability != observation.availability
    )
    needs_baseline = (
        prior_epoch
        or not _complete(head)
        or (policy.version_mode == "qualified_monotonic_integer" and head.version is None)
    )
    needs_refetch = needs_baseline or (policy.version_mode == "fenced_opaque" and changed)
    if needs_refetch and not _refetched(observation, head_sha256):
        return deny("refetch_required")
    if needs_baseline:
        # Cross-epoch observations never establish ordering against a prior epoch.
        return CaptureResult("publish", "replace", "refresh", "available", False, "none")

    content_changed = observation.content_digest != head.content_digest
    rights_changed = (
        observation.acl_digest != head.acl_digest
        or observation.placement_digest != head.placement_digest
        or observation.availability != head.availability
    )
    advanced = (
        policy.version_mode == "qualified_monotonic_integer" and observation.version > head.version
    )
    if content_changed or advanced:
        return CaptureResult(
            "publish",
            "replace" if content_changed else "retain",
            "refresh" if rights_changed else "retain",
            "available",
            False,
            "none",
        )
    if rights_changed:
        return CaptureResult("refresh_acl", "retain", "refresh", "available", False, "none")
    return CaptureResult("unchanged", "retain", "retain", "available", False, "none")
