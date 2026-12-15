"""Join a prepared Run binding to the actual incoming Responses request.

The gateway supplies authenticated current records and a verified preparation.
This comparison neither verifies signatures nor claims a dispatch slot.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_accounting import TokenRates, reservation_cost
from ai_support.model_policy import _walk_json, admit_response
from ai_support.response_history import ContinuationSource, bind_history
from ai_support.response_prefix import (
    PrefixIdentity,
    ResponseSequence,
    compile_response_input,
    prefix_preserved,
)
from ai_support.run_cache_bindings import BindingCacheInputs, recheck_prepared_cache
from ai_support.task_context.inputs import MIB, binary, decode
from ai_support.task_context.projection import ContextSources, prepare_context
from ai_support.task_context.resource_view import project_resource
from ai_support.task_context.snapshot import inspect_head


@dataclass(frozen=True, slots=True, repr=False)
class ResponseContext:
    """Current task-owner inputs and checks, never received from the model."""

    sources: ContextSources
    current: Callable[[ContextSources, tuple[bytes, ...]], bool]
    clock: Callable[[], datetime]
    measure: Callable[[bytes], int]
    tokenizer_digest: str
    select_history: Callable[[ContextSources], tuple[ContinuationSource, ...]]


@dataclass(frozen=True, slots=True, repr=False)
class ResponseReservation:
    """Active token hold and current prices from the accounting owner.

    The owner supplies the complete permitted write classes for this binding.
    A reuse TTL alone provides no evidence of the billable classes.
    """

    reservation_id: str
    request_id: str
    task_binding: bytes
    model_binding: bytes
    pricing_revision: str
    rates: TokenRates
    allowed_writes: tuple[str, ...]
    reserved_microunits: int


def _check_reservation(
    record: dict[str, Any], profile: dict[str, Any], hold: ResponseReservation
) -> None:
    option = record["caching"]["option"]
    if (
        type(hold) is not ResponseReservation
        or profile["deployment_mode"] != "serverless"
        or option["billing_basis"] != "token"
        or type(hold.reservation_id) is not str
        or hold.reservation_id != record["reservation_id"]
        or type(hold.request_id) is not str
        or hold.request_id != record["request_id"]
        or type(hold.task_binding) is not bytes
        or hold.task_binding != canonical_json(record["binding"])
        or type(hold.model_binding) is not bytes
        or hold.model_binding != canonical_json(record["model_binding"])
        or type(hold.rates) is not TokenRates
        or type(hold.pricing_revision) is not str
        or hold.pricing_revision != hold.rates.revision
        or (option["mode"] == "disabled" and hold.allowed_writes != ())
        or type(hold.reserved_microunits) is not int
        or hold.reserved_microunits > profile["max_cost_microunits"]
    ):
        raise ValueError
    required = reservation_cost(
        rates=hold.rates,
        input_tokens=record["input_tokens"],
        output_limit=record["reserved_output_tokens"],
        allowed_writes=hold.allowed_writes,
    )
    if hold.reserved_microunits < required:
        raise ValueError


def _check_context(
    record: dict[str, Any], context: ResponseContext
) -> tuple[dict[str, str], dict[str, int], Callable[[], None]]:
    if type(context) is not ResponseContext:
        raise ValueError
    expires = datetime.fromisoformat(record["expires_at"])
    last: datetime | None = None

    def clock() -> datetime:
        nonlocal last
        now = context.clock()
        if (
            type(now) is not datetime
            or now.tzinfo is not UTC
            or now.fold
            or now >= expires
            or (last is not None and now < last)
        ):
            raise ValueError
        last = now
        return now

    clock()
    # Reassemble under the context owner's bounds. This checks the complete
    # transitive closure, including uncited dependencies, at entry and release.
    result = prepare_context(
        context.sources,
        current=context.current,
        clock=clock,
        measure=context.measure,
        tokenizer_digest=context.tokenizer_digest,
    )
    if result.manifest is None:
        raise ValueError
    manifest = decode(result.manifest, 16 * MIB)
    resource = decode(result.envelope)["resource_view"]
    if (
        "model" not in resource["allowed_work_classes"]
        or record["task_context_manifest_id"] != manifest["manifest_id"]
        or any(
            record[key] != manifest[key]
            for key in (
                "binding",
                "context_revision",
                "checkpoint_id",
                "progress_sequence",
                "authorization_epoch",
            )
        )
        or record["model_profile_id"] != decode(context.sources.policy)["model_profile_id"]
        or record["input_manifest_sha256"]
        != decode(context.sources.inputs, 16 * MIB)["input_manifest_sha256"]
    ):
        raise ValueError
    head, limits = inspect_head(context.sources.snapshot)
    launch = decode(binary(head["original_launch_bytes"]))
    originals = tuple(canonical_json(item) for item in manifest["dependencies"])
    pins = {
        item["dependency_id"]: sha256(raw).hexdigest()
        for item, raw in zip(manifest["dependencies"], originals, strict=True)
    }

    def release() -> None:
        if (
            context.current(context.sources, originals) is not True
            or project_resource(context.sources.resource, launch, clock()) != resource
        ):
            raise ValueError

    return pins, limits, release


def _cache_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in item.items() if "cache" in name.casefold()}


def _check_projection(
    body: dict[str, Any], cache: dict[str, Any], current: BindingCacheInputs
) -> None:
    # The Run checker verified these observations against the exact option,
    # policy, native wire profile and serializer. No fields may be added.
    option = cache["option"]["option_id"]
    native = strict_json(current.observations)[option]["native_fields"]
    if canonical_json(_cache_fields(body)) != canonical_json(native):
        raise ValueError
    # Inspect actual control fields, never prompt text or tool parameter schemas.
    for part in _walk_json(body["input"]):
        if type(part) is dict and (
            _cache_fields(part) or part.get("type") in ("cache_control", "cache_breakpoint")
        ):
            raise ValueError
    if any(_cache_fields(tool) for tool in body["tools"]):
        raise ValueError


def check_response_plan(
    *,
    scope: tuple[str, str, str],
    binding: bytes,
    admitted_sha256: str,
    current: BindingCacheInputs,
    task_binding: bytes,
    prepared: bytes,
    verified_preparation_sha256: str,
    preparation_id: str,
    request_id: str,
    actual_input_tokens: int,
    reservation: ResponseReservation,
    context: ResponseContext,
    sequence: ResponseSequence,
    claimed_prefix: PrefixIdentity | None,
    policy: dict[str, Any],
    observation: dict[str, Any],
    request_bytes: bytes,
) -> tuple[dict[str, Any], PrefixIdentity]:
    """Return the detached body and a protected prefix identity after comparison.

    The full input count comes from the qualified tokenizer. The caller ensures
    the authorization, lease, lineage and token hold remain live in its transaction.
    Dedicated capacity requires its own billing owner.
    """
    try:
        if (
            type(prepared) is not bytes
            or type(verified_preparation_sha256) is not str
            or sha256(prepared).hexdigest() != verified_preparation_sha256
            or type(preparation_id) is not str
            or type(request_id) is not str
            or type(actual_input_tokens) is not int
        ):
            raise ValueError
        cache = strict_json(
            recheck_prepared_cache(
                scope=scope,
                binding=binding,
                admitted_sha256=admitted_sha256,
                current=current,
                task_binding=task_binding,
                prepared=prepared,
            )
        )
        record = strict_json(prepared)
        profile = strict_json(current.profile)
        wire = strict_json(current.wire)
        output_limit = strict_json(binding)["resolved_model"]["settings"]["max_output_tokens"]
        if (
            record["preparation_id"] != preparation_id
            or record["request_id"] != request_id
            or record["execution_policy_digest"] != wire["execution_policy_sha256"]
            or record["tool_manifest_digest"] != policy["client_tool_manifest_sha256"]
            or actual_input_tokens != record["input_tokens"]
            or record["reserved_output_tokens"] > profile["max_output_tokens"]
            or (output_limit is not None and record["reserved_output_tokens"] > output_limit)
            or actual_input_tokens + record["reserved_output_tokens"]
            > profile["max_context_tokens"]
        ):
            raise ValueError
        _check_reservation(record, profile, reservation)
        body = admit_response(policy, wire, request_bytes, observation)
        plan = {"protocol": "responses", "body": body, "normalization": "json_syntax_only"}
        if (
            sha256(canonical_json(plan)).hexdigest() != record["plan_sha256"]
            or len(canonical_json(body)) != record["planned_request_bytes"]
            or body["model"] != profile["model_id"]
            or type(body["max_output_tokens"]) is not int
            or not 0 < body["max_output_tokens"] <= record["reserved_output_tokens"]
        ):
            raise ValueError
        _check_projection(body, cache, current)
        dependencies, limits, release = _check_context(record, context)
        # Group boundaries and source versions remain part of the internal
        # comparison even though the native request contains one flat array.
        settings = canonical_json(
            [
                record["binding"],
                record["session_id"],
                admitted_sha256,
                record["release_digest"],
                record["serializer_digest"],
                record["wire_contract_digest"],
                record["routing_generation"],
                {key: value for key, value in body.items() if key != "input"},
            ]
        )
        items, prefix = compile_response_input(
            sequence=sequence,
            dependencies=dependencies,
            settings_sha256=sha256(settings).hexdigest(),
            maximum_bytes=wire["max_request_bytes"],
            maximum_dependencies=limits["closure_dependencies"],
        )
        if canonical_json(body["input"]) != items:
            raise ValueError
        selected = context.select_history(context.sources)
        prefix = bind_history(
            sequence=sequence,
            prefix=prefix,
            binding=task_binding,
            inputs=context.sources.inputs,
            profile_digest=sha256(current.profile).hexdigest(),
            selected=selected,
            limits=limits,
        )
        if claimed_prefix is not None and not prefix_preserved(claimed_prefix, prefix):
            raise ValueError
        latest = context.select_history(context.sources)
        if (
            type(latest) is not tuple
            or len(latest) != len(selected)
            or any(type(item) is not ContinuationSource for item in latest)
            or latest != selected
        ):
            raise ValueError
        release()
        return body, prefix
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
        raise ValueError("Responses plan rejected") from None
