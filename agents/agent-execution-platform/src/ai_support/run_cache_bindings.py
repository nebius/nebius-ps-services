"""Check existing Run model bindings against current project cache evidence.

The admission owner supplies trusted slot eligibility, configuration and
connection authority, verified binding identities and effective policy ceilings.
These comparisons do not establish those facts, issue a grant or dispatch.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from ai_support.agents.specialist_contracts import BindingContext, SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_settings import model_settings_errors
from ai_support.prompt_cache_policy import resolve_project_cache

_REGISTRY = ContractRegistry()
_DIGEST = re.compile("[a-f0-9]{64}")
_SOURCES = {
    "explicit": "run",
    "configured": "agent",
    "purpose_default": "project",
    "parent": "parent",
}
_INVALID = (ValueError, TypeError, KeyError, RecursionError, OverflowError)


@dataclass(frozen=True, slots=True, repr=False)
class BindingCacheInputs:
    """Owner-supplied current evidence for an exact slot in an authorized scope."""

    tenant_id: str
    application_project_id: str
    cloud_workspace_id: str
    environment_id: str
    configuration_id: str
    configuration_revision: int
    approved_binding_sha256: str
    serializer_digest: str
    profile: bytes
    wire: bytes
    effective_policy: bytes
    observations: bytes


def _read(raw: bytes) -> dict[str, Any]:
    if type(raw) is not bytes:
        raise ValueError
    value = strict_json(raw)
    if type(value) is not dict or canonical_json(value) != raw:
        raise ValueError
    return value


def _resolve(
    raw: bytes,
    owner: BindingCacheInputs,
    scope: tuple[str, str, str],
    selection: dict[str, Any] | None,
) -> dict[str, Any]:
    if type(owner) is not BindingCacheInputs or type(scope) is not tuple or len(scope) != 3:
        raise ValueError
    expected = (owner.tenant_id, owner.application_project_id, owner.cloud_workspace_id)
    if (
        any(
            type(name) is not str or not name.strip()
            for name in (*expected, *scope, owner.environment_id, owner.configuration_id)
        )
        or expected != scope
        or type(owner.configuration_revision) is not int
        or type(owner.approved_binding_sha256) is not str
    ):
        raise ValueError
    binding = _read(raw)
    if hashlib.sha256(raw).hexdigest() != owner.approved_binding_sha256:
        raise ValueError
    _REGISTRY.validate("ResolvedModelBinding", binding)
    model = binding["resolved_model"]
    cache = model["caching"]
    if cache is None or cache["selection_source"] == "service_profile":
        raise ValueError
    for digest in (
        binding["binding_digest"],
        model["provider_binding_digest"],
        cache["policy_digest"],
    ):
        if not _DIGEST.fullmatch(digest):
            raise ValueError
    profile = _read(owner.profile)
    if (
        model["environment_id"] != owner.environment_id
        or model["configuration_id"] != owner.configuration_id
        or model["configuration_revision"] != owner.configuration_revision
        or model["model_profile_digest"] != hashlib.sha256(owner.profile).hexdigest()
    ):
        raise ValueError
    view, resolved = resolve_project_cache(
        profile=profile,
        wire=_read(owner.wire),
        serializer_digest=owner.serializer_digest,
        effective_policy=_read(owner.effective_policy),
        observations=_read(owner.observations),
        choice=selection["caching"] if selection is not None else None,
    )
    supported = profile["supported_settings"]
    if (
        model["model_profile_id"] != profile["profile_id"]
        or any(
            model[key] != profile[key]
            for key in ("model_id", "provider_revision", "deployment_mode", "routing_key")
        )
        or model["settings_capability_digest"] != supported["settings_digest"]
    ):
        raise ValueError
    if selection is not None:
        if (
            model["configuration_id"] != selection["configuration_id"]
            or model["settings"] != selection["settings"]
            or model_settings_errors(selection, supported)
            or cache != resolved
        ):
            raise ValueError
    else:
        # The authenticated original was checked at admission. Revalidate its
        # exact option against the current permitted set, without reselecting
        # the current default or changing the saved policy digest.
        if (
            cache["capability_digest"] != view["capability_digest"]
            or cache["option"] not in view["options"]
        ):
            raise ValueError
    return binding


def check_run_caches(
    *,
    requested: list[dict[str, Any]],
    context: BindingContext,
    bindings: dict[str, bytes],
    current: dict[str, BindingCacheInputs],
) -> tuple[bytes, ...]:
    """Check applicable project pins for every declared slot in request order."""
    try:
        choices = SpecialistContracts().choose_bindings(requested, context)
        expected = {choice.slot_id for choice in choices}
        if (
            type(bindings) is not dict
            or type(current) is not dict
            or bindings.keys() != expected
            or current.keys() != expected
        ):
            raise ValueError
        raw = bindings.copy()
        scope = (context.tenant_id, context.application_project_id, context.cloud_workspace_id)
        records = {}
        for row, choice in zip(requested, choices, strict=True):
            key = choice.slot_id
            record = _resolve(raw[key], current[key], scope, choice.selection)
            if (
                any(
                    row[name] != record[name]
                    for name in (
                        "slot_id",
                        "role",
                        "purpose",
                        "agent_definition_id",
                        "agent_revision",
                    )
                )
                or record["resolved_model"]["selection_source"] != _SOURCES[choice.source]
            ):
                raise ValueError
            records[key] = record
        if len({item["binding_id"] for item in records.values()}) != len(records):
            raise ValueError
        for row, choice in zip(requested, choices, strict=True):
            record = records[choice.slot_id]
            parent = records.get(row["parent_slot_id"])
            if record["parent_binding_id"] != (None if parent is None else parent["binding_id"]):
                raise ValueError
            if choice.source == "parent" and (
                parent is None
                or record["resolved_model"]
                != {
                    **parent["resolved_model"],
                    "selection_source": "parent",
                }
            ):
                raise ValueError
        return tuple(raw[choice.slot_id] for choice in choices)
    except _INVALID:
        raise ValueError("Run cache binding rejected") from None


def recheck_prepared_cache(
    *,
    scope: tuple[str, str, str],
    binding: bytes,
    admitted_sha256: str,
    current: BindingCacheInputs,
    task_binding: bytes,
    prepared: bytes,
) -> bytes:
    """Check task, model and cache correspondence before the dispatch owner's gates."""
    try:
        record = _resolve(binding, current, scope, None)
        task = _read(task_binding)
        plan = _read(prepared)
        _REGISTRY.validate("PreparedModelInput", plan)
        model = record["resolved_model"]
        if (
            type(admitted_sha256) is not str
            or current.approved_binding_sha256 != admitted_sha256
            or task["tenant_id"] != scope[0]
            or task["application_project_id"] != scope[1]
            or plan["binding"] != task
            or plan["model_binding"] != {k: record[k] for k in ("binding_id", "binding_digest")}
            or plan["model_profile_id"] != model["model_profile_id"]
            or plan["serializer_digest"] != current.serializer_digest
            or plan["wire_contract_digest"] != hashlib.sha256(current.wire).hexdigest()
            or plan["caching"] != model["caching"]
        ):
            raise ValueError
        return canonical_json(model["caching"])
    except _INVALID:
        raise ValueError("Prepared cache binding rejected") from None
