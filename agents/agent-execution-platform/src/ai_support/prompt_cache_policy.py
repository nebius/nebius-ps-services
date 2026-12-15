"""Pure cache policy resolution for already authorized profiles.

The configuration owner supplies the current effective policy after enforcing
platform and tenant ceilings, plus authenticated profile and serializer evidence.
These comparisons grant no rights and never prepare a provider request.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any, cast

from ai_support.contracts import canonical_json
from ai_support.prompt_cache_contracts import validate_cache_contract, validate_cache_profile_option
from ai_support.prompt_cache_types import (
    PromptCacheOption,
    PromptCacheOptionsView,
    ResolvedPromptCache,
)


def check_cache_limits(capability: dict[str, Any], policy: dict[str, Any]) -> None:
    """Check a schema-validated policy against the qualified capability inventory."""
    allowed = set(policy["allowed_option_ids"])
    options = {option["option_id"]: option for option in capability["options"]}
    if policy["default_option_id"] not in allowed or not allowed <= options.keys():
        raise ValueError("Cache default and options must be supported")
    modes = {options[key]["mode"] for key in allowed}
    if "disabled" in modes and not capability["disable_supported"]:
        raise ValueError("Cache bypass is not supported")
    if modes == {"disabled"}:
        return
    if not policy["provider_caching_allowed"]:
        raise ValueError("Provider caching prohibited")
    scope = capability["cache_scope"]
    if scope in {"unknown", "none"} or scope not in policy["allowed_cache_scopes"]:
        raise ValueError("Unverified or disallowed cache scope")
    maximum = policy["max_retention_seconds"]
    bound = capability["max_retention_seconds"]
    if maximum is not None and (bound is None or bound > maximum):
        raise ValueError("Cache retention exceeds policy or is unverified")


def qualified_cache_options(
    *,
    profile: object,
    wire: object,
    serializer_digest: str,
    effective_policy: object,
    observations: object,
) -> tuple[dict[str, Any], dict[str, PromptCacheOption]]:
    """Check every permitted option and the default without selecting one."""
    policy = validate_cache_contract("PromptCachePolicy", effective_policy)
    allowed = policy["allowed_option_ids"]
    if (
        type(observations) is not dict
        or any(type(key) is not str for key in observations)
        or observations.keys() != set(allowed)
    ):
        raise ValueError("Expected one observation per allowed cache option")
    if type(profile) is not dict or type(serializer_digest) is not str:
        raise ValueError("Invalid cache profile or serializer identity")

    options = {}
    for identifier in allowed:
        observed = observations[identifier]
        option = validate_cache_profile_option(profile, wire, identifier, observed)
        if observed["serializer_digest"] != serializer_digest:
            raise ValueError("Cache serializer observation is stale")
        options[identifier] = option
    check_cache_limits(profile["cache_capabilities"], policy)
    return policy, options


def resolve_project_cache(
    *,
    profile: object,
    wire: object,
    serializer_digest: str,
    effective_policy: object,
    observations: object,
    choice: object,
) -> tuple[PromptCacheOptionsView, ResolvedPromptCache]:
    """Validate every offered option, then pin the exact choice or inherited default."""
    if type(profile) is not dict:
        raise ValueError("Invalid cache profile or serializer identity")
    policy, options = qualified_cache_options(
        profile=profile,
        wire=wire,
        serializer_digest=serializer_digest,
        effective_policy=effective_policy,
        observations=observations,
    )
    default = policy["default_option_id"]

    # The schema requires at least one allowed option, so the profile has now
    # passed the exact-profile check. Service defaults have a different owner.
    if profile["service_purposes"] or profile["service_cache_policy"] is not None:
        raise ValueError("Service profiles cannot inherit project cache settings")
    bindings = {
        "capability_digest": profile["cache_capabilities"]["capability_digest"],
        "policy_digest": sha256(canonical_json(policy)).hexdigest(),
    }
    selected = default
    if choice is not None:
        explicit = validate_cache_contract("PromptCacheChoice", choice)
        if any(explicit[name] != digest for name, digest in bindings.items()):
            raise ValueError("Cache choice is stale")
        selected = explicit["option_id"]
        if selected not in options:
            raise ValueError("Cache option is not allowed")

    view = validate_cache_contract(
        "PromptCacheOptionsView",
        {
            **bindings,
            "state": "ready",
            "blocking_code": None,
            "default_option_id": default,
            "options": list(options.values()),
        },
    )
    pin = validate_cache_contract(
        "ResolvedPromptCache",
        {
            **bindings,
            "option": options[selected],
            "selection_source": "configuration" if choice is None else "selection",
        },
    )
    return cast(PromptCacheOptionsView, view), cast(ResolvedPromptCache, pin)
