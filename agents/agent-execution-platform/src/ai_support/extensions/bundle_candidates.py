"""Private selected-component consistency; no effective-bundle or runtime authority."""

from __future__ import annotations

import hashlib
import heapq
from dataclasses import dataclass, field
from threading import Event

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

from .package_validation import _metadata

_LIMIT = 1024 * 1024
_ORIGINS = ("platform", "tenant", "project")


@dataclass(frozen=True, slots=True, repr=False)
class BundleCandidateExpectations:
    """Independent unverified scope declarations, never current-authority proof."""

    tenant_id: str
    application_project_id: str
    tenant_revision: int
    project_revision: int
    policy_revision: int
    project_authorization_revision: int


@dataclass(frozen=True, slots=True, repr=False)
class InspectedBundleCandidate:
    content_sha256: str
    candidate_json: bytes
    selected_declaration_sha256: tuple[tuple[str, str], ...]
    component_order: tuple[str, ...]
    scope: str = field(default="selected-extension-components-structure", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)
    declared_digest_verified: bool = field(default=False, init=False)


class _Cancelled(ValueError):
    pass


def _require(condition):
    if not condition:
        raise ValueError("extension_bundle_candidate")


def _check(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise _Cancelled


def _scope(candidate, expected):
    _require(type(expected) is BundleCandidateExpectations)
    for key in ("tenant_id", "application_project_id"):
        value = getattr(expected, key)
        _require(type(value) is str and 1 <= len(value) <= 512 and "\0" not in value)
        _require(candidate[key] == value)
    for key in (
        "tenant_revision",
        "project_revision",
        "policy_revision",
        "project_authorization_revision",
    ):
        value = getattr(expected, key)
        minimum = 1 if key == "policy_revision" else 0
        _require(type(value) is int and minimum <= value <= 2**53 - 1)
        _require(type(candidate[key]) is int and candidate[key] == value)


def _resolve(selected, all_components, cancel_event):
    ranks = {origin: rank for rank, origin in enumerate(_ORIGINS)}
    dependencies = {}
    for identity, component in all_components.items():
        _check(cancel_event)
        needs = set(component["dependency_ids"])
        _require(identity not in needs and needs <= all_components.keys())
        for dependency in needs:
            _check(cancel_event)
            _require(ranks[all_components[dependency]["origin"]] <= ranks[component["origin"]])
        dependencies[identity] = needs
    order, completed = [], set()
    for origin in _ORIGINS:
        identities = [component["component_id"] for component in selected[origin]]
        if origin == "tenant":
            # The independently supplied mandatory sequence owns its order.
            for identity in identities:
                _check(cancel_event)
                _require(dependencies[identity] <= completed)
                order.append(identity)
                completed.add(identity)
            continue
        layer = set(identities)
        waiting, followers = {}, {identity: [] for identity in identities}
        for identity in identities:
            _check(cancel_event)
            _require(dependencies[identity] - layer <= completed)
            local = dependencies[identity] & layer
            waiting[identity] = len(local)
            for dependency in local:
                followers[dependency].append(identity)
        ready = [identity for identity in identities if waiting[identity] == 0]
        heapq.heapify(ready)
        visited = 0
        while ready:
            _check(cancel_event)
            identity = heapq.heappop(ready)
            order.append(identity)
            completed.add(identity)
            visited += 1
            for follower in followers[identity]:
                _check(cancel_event)
                waiting[follower] -= 1
                if waiting[follower] == 0:
                    heapq.heappush(ready, follower)
        _require(visited == len(identities))
    return tuple(order)


def _inspect(candidate_bytes, declarations, expected, cancel_event):
    _require(cancel_event is None or type(cancel_event) is Event)
    _check(cancel_event)
    inputs = (candidate_bytes, *declarations)
    _require(all(type(value) is bytes and 0 < len(value) <= _LIMIT for value in inputs))
    _require(sum(map(len, inputs)) <= 4 * _LIMIT)
    candidate = strict_json(candidate_bytes, max_bytes=_LIMIT)
    _require(type(candidate) is dict)
    _check(cancel_event)
    registry = ContractRegistry()
    registry.validate("EffectiveExtensionBundle", candidate)
    _check(cancel_event)
    _scope(candidate, expected)
    _metadata(candidate)
    selected = {}
    count = 0
    for origin, raw in zip(_ORIGINS, declarations, strict=True):
        _check(cancel_event)
        components = strict_json(raw, max_bytes=_LIMIT)
        _require(type(components) is list)
        count += len(components)
        _require(count <= 500)
        # Reuse the existing component contract, without inventing a registry
        # schema or treating the copied candidate header as authority.
        registry.validate("EffectiveExtensionBundle", {**candidate, "components": components})
        _check(cancel_event)
        _metadata(components)
        selected[origin] = components
    all_components = {}
    for origin, components in selected.items():
        for component in components:
            _check(cancel_event)
            identity = component["component_id"]
            _require(component["origin"] == origin and identity.split("/", 1)[0] == origin)
            _require(identity not in all_components)
            _require(origin != "tenant" or component["mandatory"])
            all_components[identity] = component
    observed = {}
    for component in candidate["components"]:
        _check(cancel_event)
        identity = component["component_id"]
        _require(identity not in observed and identity in all_components)
        _require(canonical_json(component) == canonical_json(all_components[identity]))
        observed[identity] = component
    _require(observed.keys() == all_components.keys())
    order = _resolve(selected, all_components, cancel_event)
    _require(tuple(observed) == order)
    encoded = canonical_json(candidate)
    fingerprints = tuple(
        (origin, hashlib.sha256(canonical_json(selected[origin])).hexdigest())
        for origin in _ORIGINS
    )
    _check(cancel_event)
    return InspectedBundleCandidate(
        hashlib.sha256(encoded).hexdigest(), encoded, fingerprints, order
    )


def inspect_bundle_candidate(
    candidate_bytes: bytes,
    *,
    platform_components: bytes,
    tenant_components: bytes,
    project_components: bytes,
    expectations: BundleCandidateExpectations,
    cancel_event: Event | None = None,
) -> InspectedBundleCandidate:
    """Compare unverified bytes; never authenticate the declared bundle digest.

    All inputs are bounded and detached; cancellation is cooperative between
    synchronous schema/JSON work. Errors contain no candidate metadata.
    """
    code = "extension_bundle_candidate"
    try:
        return _inspect(
            candidate_bytes,
            (platform_components, tenant_components, project_components),
            expectations,
            cancel_event,
        )
    except _Cancelled:
        code = "extension_bundle_cancelled"
    except (ValueError, TypeError, UnicodeError, RecursionError, KeyError):
        pass
    # Drop schema exceptions whose context can contain untrusted metadata.
    raise ValueError(code)


@dataclass(frozen=True, slots=True, repr=False)
class InspectedToolsViewCandidate:
    """Detached structural observations, never current availability or authority."""

    content_sha256: str
    view_json: bytes
    bundle: InspectedBundleCandidate
    availability_component_ids: tuple[str, ...]
    scope: str = field(default="selected-extension-tools-view-structure", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)
    declared_digest_verified: bool = field(default=False, init=False)


def _inspect_tools_view(view_bytes, declarations, expected, cancel_event):
    _require(cancel_event is None or type(cancel_event) is Event)
    _check(cancel_event)
    inputs = (view_bytes, *declarations)
    _require(all(type(value) is bytes and 0 < len(value) <= _LIMIT for value in inputs))
    _require(sum(map(len, inputs)) <= 4 * _LIMIT)
    view = strict_json(view_bytes, max_bytes=_LIMIT)
    _require(type(view) is dict)
    _check(cancel_event)
    registry = ContractRegistry()
    registry.validate("EffectiveToolsView", view)
    _check(cancel_event)
    _metadata(view)
    _check(cancel_event)
    # Keep original concrete revision types visible before canonical encoding.
    _scope(view["bundle"], expected)
    _check(cancel_event)
    candidate_bytes = canonical_json(view["bundle"])
    _check(cancel_event)
    try:
        bundle = inspect_bundle_candidate(
            candidate_bytes,
            platform_components=declarations[0],
            tenant_components=declarations[1],
            project_components=declarations[2],
            expectations=expected,
            cancel_event=cancel_event,
        )
    except ValueError:
        _check(cancel_event)
        raise
    _check(cancel_event)
    members = set(bundle.component_order)
    availability: list[str] = []
    for row in view["availability"]:
        _check(cancel_event)
        identity = row["component_id"]
        _require(identity in members)
        availability.append(identity)
    _check(cancel_event)
    encoded = canonical_json(view)
    _check(cancel_event)
    return InspectedToolsViewCandidate(
        hashlib.sha256(encoded).hexdigest(), encoded, bundle, tuple(availability)
    )


def inspect_tools_view_candidate(
    view_bytes: bytes,
    *,
    platform_components: bytes,
    tenant_components: bytes,
    project_components: bytes,
    expectations: BundleCandidateExpectations,
    cancel_event: Event | None = None,
) -> InspectedToolsViewCandidate:
    """Check availability membership without authenticating status or provenance.

    Scope is checked on the original decoded bundle before canonicalization.
    Cancellation is cooperative between synchronous JSON, schema and child work.
    """
    code = "extension_tools_view_candidate"
    try:
        return _inspect_tools_view(
            view_bytes,
            (platform_components, tenant_components, project_components),
            expectations,
            cancel_event,
        )
    except _Cancelled:
        code = "extension_tools_view_cancelled"
    except (ValueError, TypeError, UnicodeError, RecursionError, KeyError):
        pass
    # Drop predecessor/schema context that may retain untrusted view metadata.
    raise ValueError(code)
