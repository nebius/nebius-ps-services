"""Generated cache structural types; regenerate with tools/prompt-cache-contracts/generate.py."""

# Source: docs/contracts/schemas/domain.schema.json
# Source SHA256: cce9a8ff01420106aa1c0410a771ce3aaf7988eee244c58a6bee1c88764dacd9

from typing import Literal, TypedDict

CacheWriteUsageBillingClassValue = Literal["30m", "12h", "5m", "1h", "provider_managed"]


class CacheWriteUsage(TypedDict):
    billing_class: CacheWriteUsageBillingClassValue
    tokens: int


ModelUsageAvailabilityValue = Literal["complete", "partial", "unavailable"]

ModelUsageBillingBasisValue = Literal["token", "gpu_hour"]


class ModelUsage(TypedDict):
    availability: ModelUsageAvailabilityValue
    total_input_tokens: int | None
    uncached_input_tokens: int | None
    cache_read_input_tokens: int | None
    cache_write_input_tokens: int | None
    cache_write_breakdown: list[CacheWriteUsage]
    output_tokens: int | None
    billing_basis: ModelUsageBillingBasisValue
    pricing_revision: str | None
    provider_receipt_ref: str | None
    billed_cost_microunits: int | None


PromptCacheCapabilitiesStateValue = Literal["qualified", "required", "not_applicable"]

PromptCacheCapabilitiesProviderBehaviorValue = Literal["automatic", "opt_in", "none", "unknown"]

PromptCacheCapabilitiesCacheScopeValue = Literal[
    "model_shared",
    "customer",
    "organization",
    "workspace",
    "project",
    "none",
    "unknown",
]

PromptCacheOptionModeValue = Literal["automatic", "disabled"]

PromptCacheOptionWireModeValue = Literal[
    "provider_default",
    "openai_implicit",
    "openai_bypass",
    "anthropic_automatic",
    "anthropic_bypass",
]

PromptCacheOptionTtlValue = Literal["provider_managed", "30m", "12h", "5m", "1h", "none"]

PromptCacheOptionBillingBasisValue = Literal["token", "gpu_hour"]


class PromptCacheOption(TypedDict):
    option_id: str
    label: str
    mode: PromptCacheOptionModeValue
    wire_mode: PromptCacheOptionWireModeValue
    ttl: PromptCacheOptionTtlValue
    billing_basis: PromptCacheOptionBillingBasisValue


class PromptCacheCapabilities(TypedDict):
    state: PromptCacheCapabilitiesStateValue
    capability_digest: str
    provider_behavior: PromptCacheCapabilitiesProviderBehaviorValue
    cache_scope: PromptCacheCapabilitiesCacheScopeValue
    disable_supported: bool
    max_retention_seconds: int | None
    minimum_prefix_tokens: int | None
    qualification_record_id: str | None
    options: list[PromptCacheOption]


class PromptCacheChoice(TypedDict):
    option_id: str
    capability_digest: str
    policy_digest: str


PromptCacheOptionsViewStateValue = Literal["ready", "unavailable", "not_applicable"]

PromptCacheOptionsViewBlockingCodeValue = Literal[
    None,
    "cache_option_unsupported",
    "cache_policy_denied",
    "cache_qualification_required",
    "cache_selection_stale",
]


class PromptCacheOptionsView(TypedDict):
    state: PromptCacheOptionsViewStateValue
    capability_digest: str | None
    policy_digest: str | None
    default_option_id: str | None
    options: list[PromptCacheOption]
    blocking_code: PromptCacheOptionsViewBlockingCodeValue


PromptCachePolicyAllowedCacheScopesItemValue = Literal[
    "model_shared",
    "customer",
    "organization",
    "workspace",
    "project",
    "none",
    "unknown",
]


class PromptCachePolicy(TypedDict):
    allowed_option_ids: list[str]
    default_option_id: str
    provider_caching_allowed: bool
    allowed_cache_scopes: list[PromptCachePolicyAllowedCacheScopesItemValue]
    max_retention_seconds: int | None


ResolvedPromptCacheSelectionSourceValue = Literal["selection", "configuration", "service_profile"]


class ResolvedPromptCache(TypedDict):
    option: PromptCacheOption
    capability_digest: str
    policy_digest: str
    selection_source: ResolvedPromptCacheSelectionSourceValue


ServiceModelBindingOwner1KindValue = Literal["case"]


class ServiceModelBindingOwner1(TypedDict):
    kind: ServiceModelBindingOwner1KindValue
    case_id: str
    generation: int
    objective_revision: int
    run_id: str


ServiceModelBindingOwner2KindValue = Literal["job"]


class ServiceModelBindingOwner2(TypedDict):
    kind: ServiceModelBindingOwner2KindValue
    job_id: str
    scope_id: str


ServiceModelBindingOwner3KindValue = Literal["run"]


class ServiceModelBindingOwner3(TypedDict):
    kind: ServiceModelBindingOwner3KindValue
    run_id: str
    objective_revision: int


ServiceModelBindingAuthorityDomainValue = Literal["application", "knowledge", "memory"]


class ServiceModelBinding(TypedDict):
    tenant_id: str
    principal_id: str
    audience_id: str
    recovery_generation: str
    admission_id: str
    policy_digest: str
    owner: ServiceModelBindingOwner1 | ServiceModelBindingOwner2 | ServiceModelBindingOwner3
    owner_binding_id: str
    authority_domain: ServiceModelBindingAuthorityDomainValue
    application_project_id: str


class ServiceModelCacheAdmission(TypedDict):
    binding: ServiceModelBinding
    request_id: str
    reservation_id: str
    model_profile_id: str
    input_digest: str
    profile_digest: str
    request_digest: str
    prepared_request_digest: str
    caching: ResolvedPromptCache | None


__all__ = [
    "CacheWriteUsage",
    "ModelUsage",
    "PromptCacheCapabilities",
    "PromptCacheChoice",
    "PromptCacheOption",
    "PromptCacheOptionsView",
    "PromptCachePolicy",
    "ResolvedPromptCache",
    "ServiceModelBinding",
    "ServiceModelCacheAdmission",
]
