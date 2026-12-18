#!/usr/bin/env python3
"""Reviewed-current local W-01-C16 / PC-01 contract composition.

Modes server, client, components, all freeze tracked plus safe untracked source.
All work runs in that private snapshot with frozen dependency locks. Diagnostics
retain only fixed identifiers, safe source frames, classifications and hashes.
Synthetic profile observations prove a predicate, not authenticated authority,
provider qualification, native dispatch, accounting, or production readiness.
Original frozen inputs remain a separate historical verifier; current execution
requires the exact reviewed postimages and does not replay historical acceptance.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
CANCEL_GRACE_SECONDS = 2.0
CANCEL_ESCALATION_SECONDS = 0.35
GROUP_QUERY_TIMEOUT = 0.2
_CANCEL_REQUESTED = False
_CANCEL_DELIVERED = False
_SUPERVISING_CHILD = False
_OWNED_CLEANUP_UNVERIFIED = False
MAX_REPORT = 2 * 1024 * 1024
MAX_PROBLEMS = 300
CATEGORIES = frozenset(
    {
        "AssertionError",
        "Error",
        "ModuleNotFoundError",
        "ImportError",
        "SyntaxError",
        "ValueError",
        "TypeError",
        "OSError",
        "PermissionError",
        "TimeoutExpired",
        "RuntimeError",
        "KeyError",
        "FileNotFoundError",
        "UsageError",
        "TestTimeoutError",
    }
)

INVENTORY_CATEGORIES = frozenset(
    {
        "inventory-runtime-mismatch",
        "inventory-lock-invalid",
        "inventory-metadata-invalid",
        "inventory-unlocked-distribution",
        "inventory-mandatory-missing",
        "inventory-output-failed",
        "inventory-package-invalid",
        "inventory-package-version-mismatch",
        "inventory-empty",
        "dependency-inventory-failed",
    }
)
INVENTORY_LOCI = frozenset(
    {
        "python-runtime",
        "python-lock-read",
        "python-lock-records",
        "python-distribution-enumeration",
        "python-distribution-metadata",
        "python-distribution-comparison",
        "python-mandatory-packages",
        "node-lock-read",
        "node-lock-records",
        "node-package-read",
        "node-package-comparison",
        "node-nonempty-inventory",
        "inventory-output",
        "inventory-dispatch",
    }
)
INVENTORY_EXCEPTIONS = CATEGORIES | frozenset(
    {
        "Exception",
        "AttributeError",
        "JSONDecodeError",
        "TOMLDecodeError",
        "UnicodeDecodeError",
        "PackageNotFoundError",
    }
)

MISSING_INTERFACES = frozenset(
    {"ai_support.prompt_cache_contracts", "ai_support.prompt_cache_types"}
)
BUILD_DIRECTORIES = frozenset(
    {
        ".venv",
        "node_modules",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "__pycache__",
        "build",
        "dist",
    }
)
REQUIRED = {
    key: frozenset(value)
    for key, value in {
        "backend": [
            "tests/unit/test_foundation_contract.py::test_frozen_backend_entrypoints_exist",
            "tests/unit/test_foundation_contract.py::test_canonical_json_matches_rfc8785_number_and_property_order",
            "tests/unit/test_foundation_contract.py::test_canonical_json_rejects_unsupported_values[nan]",
            "tests/unit/test_foundation_contract.py::test_canonical_json_rejects_unsupported_values[inf]",
            "tests/unit/test_foundation_contract.py::test_canonical_json_rejects_unsupported_values[-inf]",
            "tests/unit/test_foundation_contract.py::test_canonical_json_rejects_unsupported_values[\\ud800]",
            "tests/unit/test_foundation_contract.py::test_contract_registry_enforces_source_schema_without_coercion",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_preserves_policy_and_exact_content_binding",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[missing_dimension]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[duplicate_dimension]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[overallocated]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[boolean]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[unbounded]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[execution_in_knowledge]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[unknown_domain]",
            "tests/unit/test_foundation_contract.py::test_budget_compilation_rejects_invalid_allocations[unknown_field]",
            "tests/unit/test_foundation_contract.py::test_canonical_schema_files_are_the_registry_authority",
            "tests/unit/test_foundation_contract.py::test_role_compiler_computes_required_closure_without_executable_amplification",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[duplicate_skill]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[duplicate_role]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[duplicate_path]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[cycle]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[missing_required]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[unknown_tool_profile]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[escaping_entrypoint]",
            "tests/unit/test_foundation_contract.py::test_role_compiler_rejects_ambiguous_or_expanding_catalogs[executable_amplification]",
            "tests/unit/test_foundation_contract.py::test_missing_optional_skill_does_not_expand_required_closure",
            # Preserve the former RSA binding obligations at their canonical owners.
            # File-consumer seam tests do not substitute for actual native verification.
            "tests/unit/test_foundation_contract.py::test_role_artifact_composes_real_cosign_verification",
            "tests/unit/test_foundation_contract.py::test_role_file_consumer_controls_after_unit_only_verified_seam[valid]",
            "tests/unit/test_foundation_contract.py::test_role_file_consumer_controls_after_unit_only_verified_seam[file_digest]",
            "tests/unit/test_foundation_contract.py::test_role_file_consumer_controls_after_unit_only_verified_seam[path_escape]",
            "tests/unit/test_foundation_contract.py::test_role_file_consumer_controls_after_unit_only_verified_seam[symlink]",
            "tests/unit/test_foundation_contract.py::test_role_file_consumer_controls_after_unit_only_verified_seam[executable_mode]",
            "tests/unit/test_foundation_contract.py::test_role_artifact_requires_canonical_trust_before_file_access[manifest_changed]",
            "tests/unit/test_release_manifest.py::test_real_signature_binds_original_bytes_and_evidence",
            "tests/unit/test_release_manifest.py::test_changed_original_bytes_never_reuse_signature[whitespace]",
            "tests/unit/test_release_manifest.py::test_changed_original_bytes_never_reuse_signature[reserialized]",
            "tests/unit/test_release_manifest.py::test_changed_original_bytes_never_reuse_signature[field]",
            "tests/unit/test_release_manifest.py::test_substituted_signature_with_rebound_digests_fails_actual_crypto",
            "tests/unit/test_release_manifest.py::test_independent_trust_cannot_come_from_artifact_metadata[wrong_key]",
            "tests/unit/test_release_manifest.py::test_independent_trust_cannot_come_from_artifact_metadata[revoked_key]",
            "tests/unit/test_release_manifest.py::test_wrong_key_even_when_trusted_fails_actual_crypto",
            "tests/unit/test_foundation_contract.py::test_tool_compiler_rejects_duplicate_native_names_and_ids",
            "tests/unit/test_package.py::test_distribution",
        ],
        "parity": [
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.option_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.label]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.mode]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.wire_mode]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.ttl]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.missing.billing_basis]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.state]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.capability_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.provider_behavior]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.cache_scope]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.disable_supported]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.max_retention_seconds]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.minimum_prefix_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.qualification_record_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.missing.options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.missing.allowed_option_ids]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.missing.default_option_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.missing.provider_caching_allowed]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.missing.allowed_cache_scopes]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.missing.max_retention_seconds]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.missing.option_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.missing.capability_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.missing.policy_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.state]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.capability_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.policy_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.default_option_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.missing.blocking_code]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.missing.option]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.missing.capability_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.missing.policy_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.missing.selection_source]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.missing.billing_class]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.missing.tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.availability]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.total_input_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.uncached_input_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.cache_read_input_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.cache_write_input_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.cache_write_breakdown]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.output_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.billing_basis]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.pricing_revision]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.provider_receipt_ref]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.missing.billed_cost_microunits]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.tenant_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.principal_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.audience_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.recovery_generation]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.owner_binding_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.admission_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.policy_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.owner]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.authority_domain]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.missing.application_project_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.valid]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.null]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.array]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.binding]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.request_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.reservation_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.model_profile_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.input_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.profile_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.request_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.prepared_request_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.missing.caching]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.mode]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.wire_mode]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.ttl]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.billing_basis]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.option_id]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.invalid.label]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOption.tuple_shape_only]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.uppercase_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.short_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheChoice.nullable_choice_rejected]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.negative_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.boolean_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.fractional_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.unsafe_integer_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.safe_integer_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.unknown_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.qualified_null_evidence]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.qualified_no_options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.nested_option_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.too_many_options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.duplicate_option_shape_only]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.required_unavailable]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.required_with_options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.not_applicable]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheCapabilities.not_applicable_wrong_scope]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.duplicate_allowlist]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.empty_allowlist]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.default_membership_semantic_only]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.negative_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.nullable_retention]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.string_permission]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCachePolicy.unknown_scope]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.ready_without_policy]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.ready_without_default]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.ready_with_blocker]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.unavailable]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.unavailable_missing_blocker]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.unavailable_exposes_options]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.PromptCacheOptionsView.not_applicable]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.nested_option_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ResolvedPromptCache.bad_selection_source]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.negative_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.boolean_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.fractional_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.safe_integer_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.unsafe_integer_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.zero_tokens]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.CacheWriteUsage.unknown_class]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.complete_null_count]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.complete_no_receipt]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.negative_count]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.nested_write_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.too_many_write_classes]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.accounting_semantic_only]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.partial_unknown]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.unavailable]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.unavailable_nonnull_cost]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.unavailable_nonempty_writes]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.nested_owner_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.unknown_domain]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.application_run]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.knowledge_run_denied]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.application_case]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelBinding.unknown_owner]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.null_caching]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.binding_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.nested_option_extra]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ServiceModelCacheAdmission.bad_prepared_digest]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_python_and_typescript_match_each_independent_shape_expectation[shape.ModelUsage.duplicate_write_class_shape_only]",
            "tests/integration/test_prompt_cache_contract_parity.py::test_runtime_schema_closure_matches_canonical_ten_roots_and_foundation",
            "tests/integration/test_prompt_cache_contract_parity.py::test_enclosing_contract_fields_and_model_receipt_usage_remain_canonical",
            "tests/integration/test_prompt_cache_contract_parity.py::test_typescript_enclosing_types_and_receipt_usage_match_canonical_contract",
        ],
        "server": [
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_corpus_has_exact_ten_roots_and_independent_expected_outcomes",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.option_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.label]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.mode]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.wire_mode]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.ttl]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.missing.billing_basis]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.state]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.capability_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.provider_behavior]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.cache_scope]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.disable_supported]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.max_retention_seconds]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.minimum_prefix_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.qualification_record_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.missing.options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.missing.allowed_option_ids]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.missing.default_option_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.missing.provider_caching_allowed]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.missing.allowed_cache_scopes]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.missing.max_retention_seconds]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.missing.option_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.missing.capability_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.missing.policy_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.state]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.capability_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.policy_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.default_option_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.missing.blocking_code]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.missing.option]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.missing.capability_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.missing.policy_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.missing.selection_source]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.missing.billing_class]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.missing.tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.availability]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.total_input_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.uncached_input_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.cache_read_input_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.cache_write_input_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.cache_write_breakdown]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.output_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.billing_basis]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.pricing_revision]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.provider_receipt_ref]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.missing.billed_cost_microunits]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.tenant_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.principal_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.audience_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.recovery_generation]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.owner_binding_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.admission_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.policy_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.owner]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.authority_domain]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.missing.application_project_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.valid]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.null]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.array]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.binding]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.request_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.reservation_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.model_profile_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.input_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.profile_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.request_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.prepared_request_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.missing.caching]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.mode]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.wire_mode]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.ttl]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.billing_basis]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.option_id]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.invalid.label]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOption.tuple_shape_only]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.uppercase_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.short_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheChoice.nullable_choice_rejected]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.negative_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.boolean_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.fractional_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.unsafe_integer_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.safe_integer_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.unknown_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.qualified_null_evidence]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.qualified_no_options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.nested_option_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.too_many_options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.duplicate_option_shape_only]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.required_unavailable]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.required_with_options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.not_applicable]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheCapabilities.not_applicable_wrong_scope]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.duplicate_allowlist]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.empty_allowlist]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.default_membership_semantic_only]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.negative_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.nullable_retention]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.string_permission]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCachePolicy.unknown_scope]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.ready_without_policy]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.ready_without_default]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.ready_with_blocker]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.unavailable]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.unavailable_missing_blocker]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.unavailable_exposes_options]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.PromptCacheOptionsView.not_applicable]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.nested_option_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ResolvedPromptCache.bad_selection_source]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.negative_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.boolean_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.fractional_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.safe_integer_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.unsafe_integer_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.zero_tokens]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.CacheWriteUsage.unknown_class]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.complete_null_count]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.complete_no_receipt]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.negative_count]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.nested_write_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.too_many_write_classes]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.accounting_semantic_only]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.partial_unknown]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.unavailable]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.unavailable_nonnull_cost]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.unavailable_nonempty_writes]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.nested_owner_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.unknown_domain]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.application_run]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.knowledge_run_denied]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.application_case]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelBinding.unknown_owner]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.null_caching]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.binding_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.nested_option_extra]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ServiceModelCacheAdmission.bad_prepared_digest]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_shape_oracle_and_immutable_inputs[shape.ModelUsage.duplicate_write_class_shape_only]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_unrecognized_contract_names_fail_closed[empty-name]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_unrecognized_contract_names_fail_closed[unadmitted-model-profile]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_unrecognized_contract_names_fail_closed[path-like-name]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_unrecognized_contract_names_fail_closed[null-name]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_unrecognized_contract_names_fail_closed[object-name]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_non_json_values_fail[nan]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_non_json_values_fail[positive-infinity]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_non_json_values_fail[negative-infinity]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_non_json_values_fail[bytes]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_non_json_values_fail[set]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[CacheWriteUsage]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[ModelUsage]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[PromptCacheCapabilities]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[PromptCacheChoice]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[PromptCacheOption]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[PromptCacheOptionsView]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[PromptCachePolicy]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[ResolvedPromptCache]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[ServiceModelBinding]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_types_preserve_canonical_structure[ServiceModelCacheAdmission]",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_artifact_check_is_read_only",
            "tests/unit/test_prompt_cache_contracts_oracle.py::test_generated_server_artifact_check_rejects_stale_bytes",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_inventory_is_explicit_and_separate_from_shape_acceptance",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.openai_30m]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.openai_12h]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.openai_bypass]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.provider_default]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.messages_5m]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.messages_1h]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.messages_bypass]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.valid.dedicated_provider_default]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.current_authorized.false]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.current_authorized.integer]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.current_authorized.string]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.current_authorized.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.qualification_verified.false]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.qualification_verified.integer]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.qualification_verified.string]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.qualification_verified.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.current_authorized]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.qualification_verified]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.profile_digest]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.wire_contract_digest]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.serializer_digest]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.qualification_record_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.model_profile_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.provider_revision]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.wire_contract_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.protocol]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.option]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.missing.native_fields]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.extra]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.tampered.profile_digest]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.tampered.wire_contract_digest]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.serializer_digest.malformed]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.serializer_digest.uppercase]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.serializer_digest.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.profile_digest.malformed]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.profile_digest.uppercase]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.profile_digest.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.wire_contract_digest.malformed]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.wire_contract_digest.uppercase]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.invalid.wire_contract_digest.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.mismatch.qualification_record_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.mismatch.model_profile_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.mismatch.provider_revision]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.mismatch.wire_contract_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.mismatch.protocol]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.option_substitution.label]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.option_substitution.billing_basis]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.option_substitution.ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.option_substitution.option_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.observation.option_extra]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.profile.digest_protects.binding_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.profile.digest_protects.model_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.profile.digest_protects.supported_settings]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.profile.digest_protects.cache_capabilities]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.capability.self_digest_invalid]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.capability.duplicate_option]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.option_id.absent]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.option_id.null]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.option_id.boolean]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.option_id.empty]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.capability.required]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.capability.not_applicable]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.disabled_without_bypass_support]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.openai_bad_ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.openai_wrong_mode]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.bypass_wrong_ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.default_wrong_ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.default_disabled]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.openai_on_messages]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.messages_on_responses]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.messages_bad_ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.tuple.messages_bypass_wrong_mode]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.protocol.embeddings]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.protocol.typed_scoring]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.protocol.generateContent]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.wire.mismatch.provider_revision]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.wire.mismatch.wire_contract_id]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.wire.mismatch.protocol]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.wire.request_schema_digest_tamper]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.native_fields.extra]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.native_fields.missing]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.native_fields.wrong_ttl]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.native_fields.wrong_mode]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.native_fields.block_injection]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.profile.unknown_field]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_option_exact_binding_oracle[profile.wire.unknown_field]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[null-profile]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[null-wire]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[null-observation]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[list-profile]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[list-wire]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[list-observation]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[string-profile]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[string-wire]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[string-observation]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[boolean-profile]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[boolean-wire]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[boolean-observation]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[integer-profile]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[integer-wire]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_boundary_rejects_non_record_inputs[integer-observation]",
            "tests/unit/test_prompt_cache_profile_oracle.py::test_profile_does_not_mutate_retained_positive_observations_after_denial",
        ],
    }.items()
}
CLIENT_REQUIRED = {
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-001 freezes the independent shape inventory": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-002 rejects unknown definition names with bounded static errors": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-003 never inserts defaults, strips fields or echoes rejected input": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-004 keeps shape-only semantic countercontrols accepted": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-005 exposes all ten exact generated return types from unknown input": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-006 preserves required nullable fields, literal enums and nested generated records": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.boolean_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.fractional_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.missing.billing_class": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.missing.tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.negative_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.safe_integer_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.unknown_class": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.unsafe_integer_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.CacheWriteUsage.zero_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.accounting_semantic_only": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.complete_no_receipt": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.complete_null_count": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.duplicate_write_class_shape_only": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.availability": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.billed_cost_microunits": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.billing_basis": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.cache_read_input_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.cache_write_breakdown": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.cache_write_input_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.output_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.pricing_revision": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.provider_receipt_ref": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.total_input_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.missing.uncached_input_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.negative_count": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.nested_write_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.partial_unknown": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.too_many_write_classes": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.unavailable": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.unavailable_nonempty_writes": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.unavailable_nonnull_cost": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ModelUsage.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.boolean_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.duplicate_option_shape_only": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.fractional_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.cache_scope": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.capability_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.disable_supported": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.max_retention_seconds": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.minimum_prefix_tokens": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.provider_behavior": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.qualification_record_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.missing.state": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.negative_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.nested_option_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.not_applicable": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.not_applicable_wrong_scope": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.qualified_no_options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.qualified_null_evidence": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.required_unavailable": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.required_with_options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.safe_integer_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.too_many_options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.unknown_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.unsafe_integer_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheCapabilities.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.missing.capability_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.missing.option_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.missing.policy_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.nullable_choice_rejected": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.short_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.uppercase_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheChoice.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.billing_basis": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.label": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.mode": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.option_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.ttl": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.invalid.wire_mode": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.billing_basis": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.label": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.mode": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.option_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.ttl": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.missing.wire_mode": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.tuple_shape_only": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOption.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.blocking_code": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.capability_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.default_option_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.policy_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.missing.state": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.not_applicable": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.ready_with_blocker": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.ready_without_default": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.ready_without_policy": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.unavailable": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.unavailable_exposes_options": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.unavailable_missing_blocker": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCacheOptionsView.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.default_membership_semantic_only": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.duplicate_allowlist": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.empty_allowlist": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.missing.allowed_cache_scopes": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.missing.allowed_option_ids": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.missing.default_option_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.missing.max_retention_seconds": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.missing.provider_caching_allowed": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.negative_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.nullable_retention": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.string_permission": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.unknown_scope": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.PromptCachePolicy.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.bad_selection_source": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.missing.capability_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.missing.option": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.missing.policy_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.missing.selection_source": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.nested_option_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ResolvedPromptCache.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.application_case": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.application_run": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.knowledge_run_denied": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.admission_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.application_project_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.audience_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.authority_domain": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.owner": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.owner_binding_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.policy_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.principal_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.recovery_generation": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.missing.tenant_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.nested_owner_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.unknown_domain": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.unknown_owner": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelBinding.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.array": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.bad_prepared_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.binding_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.binding": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.caching": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.input_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.model_profile_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.prepared_request_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.profile_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.request_digest": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.request_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.missing.reservation_id": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.nested_option_extra": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.null": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.null_caching": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 client contract foundation PC20-CLIENT-SHAPE shape.ServiceModelCacheAdmission.valid": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-001 preserves canonical source identities and pinned generator versions": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-002 emits exactly the cache, foundation and accepted specialist closure": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-003 adds internal component types without inventing OpenAPI routes": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-004 checks clean output twice without changing bytes or metadata": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-MISSING frontend/src/lib/generated/api.ts": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-MISSING frontend/src/lib/generated/identity.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-MISSING frontend/src/lib/generated/runtime.schema.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-SOURCE docs/contracts/openapi.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-SOURCE docs/contracts/schemas/domain.schema.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-SOURCE docs/contracts/human-access.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-STALE frontend/src/lib/generated/api.ts": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-STALE frontend/src/lib/generated/identity.json": 1,
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts::PC20 deterministic client generation PC20-CLIENT-GEN-STALE frontend/src/lib/generated/runtime.schema.json": 1,
    "frontend/src/lib/contract-identity.test.tsx::does not treat ordinary conflict as a release mismatch": 1,
    "frontend/src/lib/contract-identity.test.tsx::offers visible reload without replaying rejected logout": 1,
    "frontend/src/lib/contract-identity.test.tsx::offers visible reload without replaying rejected mutation": 1,
    "frontend/src/lib/contract-identity.test.tsx::requires bootstrap and explicit action after logout mismatch": 1,
    "frontend/src/lib/contract-identity.test.tsx::requires bootstrap and explicit action after mutation mismatch": 1,
    "frontend/src/lib/contract-identity.test.tsx::sends the current identity on logout without an idempotency key": 1,
    "frontend/src/lib/session.body.test.ts::body ownership after headers aborts mutation body on each explicit invalidation": 1,
    "frontend/src/lib/session.body.test.ts::body ownership after headers aborts query body on each explicit invalidation": 1,
    "frontend/src/lib/session.body.test.ts::body ownership after headers cancels unread error bodies": 1,
    "frontend/src/lib/session.body.test.ts::body ownership after headers cancels unread logout bodies": 1,
    "frontend/src/lib/session.body.test.ts::body ownership after headers fences a bootstrap whose body is still pending": 1,
    "frontend/src/test/foundation.test.ts::canonical event validation accepts the exact source shape and scope": 1,
    "frontend/src/test/foundation.test.ts::canonical event validation rejects malformed or foreign-scope events": 8,
    "frontend/src/test/foundation.test.ts::renders current access, requires explicit project scope, and shows a pending receipt": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client aborts and rejects late data after logout changes": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client aborts and rejects late data after principal changes": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client aborts and rejects late data after project changes": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client aborts and rejects late data after revision changes": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client aborts and rejects late data after tenant changes": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client keeps CSRF in memory and binds mutations to contract identity and retry key": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client rejects an older bootstrap response after a newer scope has completed": 1,
    "frontend/src/test/foundation.test.ts::scope-bound session client uses explicit project bootstrap and all four query identity dimensions": 1,
}
ALL_REQUIRED = frozenset().union(*REQUIRED.values(), CLIENT_REQUIRED)
FROZEN_INPUTS = {
    "docs/contracts/openapi.json": "173492c3239c7960e4bd4f5fc65e9a493bd9eb3aa12bb01cfb9922bf34d721b6",
    "docs/contracts/schemas/domain.schema.json": "82fd5dbcea7115a1a70fb6fe623a90c3b772d35b6ede4dbd1cb1c4e4572e8e00",
    "frontend/package-lock.json": "1d10c812973635c9ab44c8345aa4e26aa6936dc07be8c4f9abc3ba6e35c4a01c",
    "frontend/package.json": "61bcacb625153fdad79e4ee886126077f82009a8ebf6fd5e9812931a1507d798",
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts": "24d0c060ff55ba8186bb4ad23bb72671e92d89cfb99a7e678ff8eca3cc1d963a",
    "frontend/src/lib/contract-identity.test.tsx": "3084e6c8edf45a166e473165fee24123a1c32436f3b7ba6fa02133e784bedb3f",
    "frontend/src/lib/session.body.test.ts": "22a0ccca2e980d602a0e48d607b9903f6f90afd30e13fcfbefe7a73ef41ce05b",
    "frontend/src/test/foundation.test.ts": "57b0e5cf3b1327ecbd1d2f19c025c3fd8387f0f05c065f989fb1190341e2872e",
    "frontend/tools/openapi/package-lock.json": "a445d6a1152c02ca5894036fd2d36e998edbfa61c4904066ab7b1244dfb3577a",
    "frontend/tools/openapi/package.json": "8098d42985ea700dcde802cc93a2782f757517c292b741e4ecd86a21b18d3ccf",
    "frontend/tsconfig.app.json": "2d30202fecae679ddd700b5a486fd3f294b03a7603fdda92b78621f18f80444e",
    "frontend/tsconfig.json": "3a11d1d758b82ceae1687b3b3b673d98febb16b81305239be576b6aa30148fed",
    "frontend/tsconfig.node.json": "f5b292bacec7cc7984d3da14ea86f085ab693dc0ae25cddd43c9e9a02fc3def3",
    "frontend/vite.config.ts": "eca485c281977125366d4800553256e419f364984e615f75a2d2bae54f7857fd",
    "frontend/vitest.config.ts": "c54a43905f7b0d6f7163f82bb9da18b46a34c10fd35eb4efdf96c092d9d6c5eb",
    "pyproject.toml": "461ad5289491045fe32e7f3559ecf82ed4c0c161e5393a4b2d86dae8429605ba",
    "src/ai_support/contracts.py": "f9bf26f5e450d79051619dd8c65d22bbc67036eca1530efb1c4039bb01d8f2ee",
    "src/ai_support/data/schemas/domain.schema.json": "82fd5dbcea7115a1a70fb6fe623a90c3b772d35b6ede4dbd1cb1c4e4572e8e00",
    "tests/conftest.py": "e1168f14749a90edb7eea365cd43bf69a9c03e3a6da83ab868ccb510aa940c42",
    "tests/fixtures/prompt_cache_contracts.json": "80650873639d44d187c31746c89fe64a052443337c45b70a738f8b35545bfa8e",
    "tests/integration/test_prompt_cache_contract_parity.py": "c1e112fca28a286cb14cc3261ffeb5a113bfbeca07efdf38d6d3fe0d8a3dbef7",
    "tests/unit/test_foundation_contract.py": "608b07af9123f6c7d0fd3f2301d48da4c8fe1177c484818d650508311bb7b2b8",
    "tests/unit/test_release_manifest.py": "c34f2e153de4b7b6cee098be2a66ab1e05b8f6d205d15b5328e88e0e8b17c9e9",
    "tests/unit/test_package.py": "0baea02cfecbc3c765d69e729133fdf08e0036286085545a5361b8c497108276",
    "tests/unit/test_prompt_cache_contracts_oracle.py": "a36614ee3fb314bf7da71508bf51a39d00360610de7d7d5861a3a48bcecefd19",
    "tests/unit/test_prompt_cache_profile_oracle.py": "6dc1f3049c30a37b04f1a5b9a807c941c49c30cba6b019ee6de455ff948efbc9",
    "tools/foundation-validation/check.py": "969a9f4bee237cc5004bc37c139acd835976ba3bf0d979030f0bdfd54e97f696",
    "uv.lock": "15f1b2fc989cf1bb56e370bf84da9b019ebc79c28576b80172cf9dd19dea007c",
}
# Explicit reviewed changes to the retained original input inventory. The
# current path accepts only these postimages, never either predecessor/current.
CURRENT_POSTIMAGES = {
    "docs/contracts/openapi.json": "1e3dafe518e4f03378074c2722e1ac17bda7ced799bc74e1e02464e215361633",
    "docs/contracts/schemas/domain.schema.json": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
    "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts": "8ad9e85bb6e94e4a20003afd7354ff25ec535deff23e479f83853c9d9cbbba34",
    "frontend/src/lib/contract-identity.test.tsx": "5ca58309a52940fe1a56a90401397e3b89ba78d331a1eee6d731118842533efd",
    "frontend/src/lib/session.body.test.ts": "a65fd451e08688f9ceac6801951c79f1ef3d5779537b771e5836afaa4670bdde",
    "frontend/src/test/foundation.test.ts": "15de936557f4572e79c33e8c9e33210706e6566855eeb4a14a705c5ad8875976",
    "pyproject.toml": "19d6e27b40a27c0ae8b54f950dfb5c48250c99ec41f26a574f5b4a3235fdf1f9",
    "src/ai_support/contracts.py": "cc5286856d6f1cc5f87304bc3256261828434344d91c54ac4d82805c683b6958",
    "src/ai_support/data/schemas/domain.schema.json": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
    "tests/integration/test_prompt_cache_contract_parity.py": "54d82642ee8ab6e0168db527850b5323f79c14d136e8898aa7aaad8762cebbf8",
    "tests/unit/test_foundation_contract.py": "caa8bef4e31b406957b96ffc559f3accedec7063e3f53bd512b4d1b99e5312da",
    "tests/unit/test_package.py": "88a6270a62c0663496355bd0b9921e8a6e153e428e625746647d000d766e6684",
    "tests/unit/test_release_manifest.py": "0931d980c84e76f251b0d73857f7863455fc7a37b2c1647fee8e64500bcd99a0",
    "uv.lock": "f168fb1cd188db2b9e2a6f003d5da505a6af740cc3bd44076c062ccfe68a3231",
}
CURRENT_ADDITIONAL_INPUTS = {
    "docs/contracts/human-access.json": "1c5c59895d27ce20992c69de4edb159ea44dd4f5ccb7c828247177a62f3a193b",
}
INPUT_PROFILE = "reviewed-current-composition"

ENCLOSING_FIELDS = [
    ("ModelProfile", "cache_capabilities", "PromptCacheCapabilities"),
    ("ModelProfile", "service_cache_policy", "PromptCachePolicy"),
    ("ProjectModelSettings", "cache_policy", "PromptCachePolicy"),
    ("ModelSelection", "caching", "PromptCacheChoice"),
    ("ProjectModelConfiguration", "cache_options", "PromptCacheOptionsView"),
    ("ModelCatalogEntry", "cache_capabilities", "PromptCacheCapabilities"),
    ("ResolvedModelSelection", "caching", "ResolvedPromptCache"),
    ("PreparedModelInput", "caching", "ResolvedPromptCache"),
    ("ModelReceipt", "usage", "ModelUsage"),
]
CRITERION_SHA256 = "9f527f319faa115e4dae06ed84e4eed139d4a4f7f3b925db136be88761313c44"
ACCEPTANCE_SHA256 = "9d3fbc960919ae4f0d1170a37be2367cdc4fa0d6874580fd2510cfe38aa907ef"
SERVER_CHECKED = [
    "tools/prompt-cache-validation/check.py",
    "tools/prompt-cache-contracts/generate.py",
    "src/ai_support/prompt_cache_contracts.py",
    "src/ai_support/prompt_cache_types.py",
    "tests/unit/test_prompt_cache_contracts_oracle.py",
    "tests/unit/test_prompt_cache_profile_oracle.py",
    "tests/integration/test_prompt_cache_contract_parity.py",
]


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise StageFailure("driver-import", "module-unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def node_identity(value):
    if isinstance(value, str) and value in ALL_REQUIRED:
        return {"test": value}
    return {"test_sha256": digest(str(value).encode("utf-8", "backslashreplace"))}


def digest(value):
    return hashlib.sha256(value).hexdigest()


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def safe_frames(frames):
    result = []
    for row in frames[-8:]:
        if not isinstance(row, dict):
            continue
        path, line = row.get("file"), row.get("line")
        if (
            isinstance(path, str)
            and len(path) < 256
            and re.fullmatch(
                r"(?:src|tests|tools|frontend)/[A-Za-z0-9_./-]+\.(?:py|ts|tsx|mjs)", path
            )
            and ".." not in Path(path).parts
            and type(line) is int
            and 0 < line < 1_000_000
        ):
            result.append({"file": path, "line": line})
    return result


def safe_problem(row):
    result = node_identity(row["test"]) if "test" in row else {}
    if sha256(row.get("test_sha256")):
        result = {"test_sha256": row["test_sha256"]}
    for key, allowed in (
        ("phase", {"setup", "call", "teardown", "collection", "global"}),
        ("outcome", {"passed", "failed", "skipped"}),
    ):
        if row.get(key) in allowed:
            result[key] = row[key]
    if row.get("error_scope") in {"test", "module", "suite", "run"}:
        result["error_scope"] = row["error_scope"]
    for key in ("module_sha256", "scope_sha256", "error_sha256"):
        if sha256(row.get(key)):
            result[key] = row[key]
    if isinstance(row.get("module"), str) and row["module"] in {
        node.split("::", 1)[0] for node in CLIENT_REQUIRED
    }:
        result["module"] = row["module"]
    if row.get("exception") in CATEGORIES:
        result["exception"] = row["exception"]
    if row.get("error_code") in {
        "ERR_MODULE_NOT_FOUND",
        "MODULE_NOT_FOUND",
        "ERR_LOAD_URL",
        "ENOENT",
    }:
        result["error_code"] = row["error_code"]
    if row.get("missing_interface") in MISSING_INTERFACES:
        result["missing_interface"] = row["missing_interface"]
    if row.get("xfail") is True:
        result["xfail"] = True
    if isinstance(row.get("frames"), list):
        result["frames"] = safe_frames(row["frames"])
    return result


def safe_outcome(row):
    if not isinstance(row, dict):
        return {}
    result = safe_problem(row)
    result = {
        key: value
        for key, value in result.items()
        if key in {"module", "module_sha256", "scope_sha256"}
    }
    if row.get("state") in {"passed", "failed", "pending", "queued", "skipped", "unknown"}:
        result["state"] = row["state"]
    if type(row.get("error_count")) is int and 0 <= row["error_count"] <= 1_000_000:
        result["error_count"] = row["error_count"]
    return result


def safe_result(value):
    if not isinstance(value, dict):
        return {"status": "unstructured-report"}
    result = {}
    if value.get("category") in INVENTORY_CATEGORIES:
        result["category"] = value["category"]
    if value.get("inventory_locus") in INVENTORY_LOCI:
        result["inventory_locus"] = value["inventory_locus"]
    if value.get("exception") in INVENTORY_EXCEPTIONS:
        result["exception"] = value["exception"]
    if isinstance(value.get("frames"), list):
        result["frames"] = safe_frames(value["frames"])
    for key in ("inventory_sha256", "collection_sha256"):
        if sha256(value.get(key)):
            result[key] = value[key]
    if value.get("status") in {"passed", "failed"}:
        result["status"] = value["status"]
    for key in (
        "mandatory",
        "mandatory_collected",
        "collected",
        "passed",
        "problem_count",
        "module_count",
        "module_error_count",
        "suite_count",
        "suite_error_count",
        "unhandled_error_count",
        "call_error_count",
        "numTotalTests",
        "numPassedTests",
        "numFailedTests",
        "numPendingTests",
        "numTodoTests",
    ):
        if type(value.get(key)) is int and 0 <= value[key] <= 1_000_000:
            result[key] = value[key]
    if value.get("run_state") in {"passed", "failed", "interrupted", "unknown"}:
        result["run_state"] = value["run_state"]
    for label in ("module", "suite"):
        if isinstance(value.get(label + "_outcomes"), list):
            result[label + "_outcomes"] = [
                safe_outcome(row) for row in value[label + "_outcomes"][:MAX_PROBLEMS]
            ]
            result[label + "_outcomes_omitted"] = max(
                0, result.get(label + "_count", 0) - len(result[label + "_outcomes"])
            )
    if type(value.get("success")) is bool:
        result["success"] = value["success"]
    problems = []
    for key in ("problems", "diagnostics", "TEN-01-diagnostics", "TEN-02-diagnostics"):
        if isinstance(value.get(key), list):
            problems.extend(row for row in value[key] if isinstance(row, dict))
    result["problems"] = [safe_problem(row) for row in problems[:MAX_PROBLEMS]]
    result["problems_omitted"] = max(len(problems), result.get("problem_count", 0)) - len(
        result["problems"]
    )
    for key in ("missing", "M-19-missing-proof", "TEN-01-missing-proof", "TEN-02-missing-proof"):
        if isinstance(value.get(key), list):
            result[key] = [node_identity(item) for item in value[key][:MAX_PROBLEMS]]
    return result


class StageFailure(Exception):
    def __init__(self, stage, category):
        self.stage, self.category = stage, category
        super().__init__(category)


class Diagnostics:
    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="aep-prompt-cache-diagnostics-"))
        self.directory.chmod(0o700)
        self.console = sys.stdout
        self.identity = None
        self.ordinal = 0
        self.first_failure = None
        self.owned_work = None

    def record(self, stage, code, *, capture=None, result=None, category=None):
        self.ordinal += 1
        row = {
            "schema": "aep/prompt-cache-validation-stage-v1",
            "input_profile": INPUT_PROFILE,
            "snapshot": self.identity,
            "ordinal": self.ordinal,
            "stage": stage,
            "exit_code": code,
        }
        if capture is not None:
            row.update(capture)
        if result is not None:
            row["result"] = safe_result(result)
        if category is not None:
            row["category"] = category
        if code != 0 and self.first_failure is None:
            self.first_failure = {"stage": stage, "ordinal": self.ordinal, "category": category}
        row["first_failure"] = self.first_failure
        path = self.directory / f"stage-{self.ordinal:03d}.json"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(row, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        print(
            json.dumps({"stage": stage, "exit_code": code, "report": str(path)}),
            file=self.console,
            flush=True,
        )


def native_test_environment():
    """Accept an explicit local tool; native tests verify its immutable digest."""
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE", "")
    try:
        path = Path(executable)
        metadata = path.lstat()
        if (
            not path.is_absolute()
            or not stat.S_ISREG(metadata.st_mode)
            or not os.access(path, os.X_OK)
        ):
            raise ValueError
    except (OSError, ValueError):
        raise StageFailure("native-test-prerequisite", "cosign-executable-required") from None
    return {"AEP_COSIGN_EXECUTABLE": str(path)}


def environment(root, work, extra=None):
    # No caller PYTEST/UV/PYTHONPATH/AEP/DOCKER/proxy/TLS configuration enters a trial.
    env = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "LC_ALL", "TZ", "HOME")
        if key in os.environ
    }
    env.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "UV_PROJECT_ENVIRONMENT": str(root / ".venv"),
            "UV_CACHE_DIR": str(work / "uv-cache"),
            "UV_NO_PROGRESS": "1",
            "UV_NO_CONFIG": "1",
            "NPM_CONFIG_CACHE": str(work / "npm-cache"),
            "NPM_CONFIG_USERCONFIG": str(work / "empty-user.npmrc"),
            "NPM_CONFIG_GLOBALCONFIG": str(work / "empty-global.npmrc"),
            "TMPDIR": str(work / "tmp"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(work / "gitconfig"),
        }
    )
    if extra:
        env.update(extra)
    return env


@contextlib.contextmanager
def cancellation_signals():
    """Convert owner cancellation into one cooperative unwind, including _pytest."""
    global _CANCEL_REQUESTED, _CANCEL_DELIVERED
    _CANCEL_REQUESTED = _CANCEL_DELIVERED = False

    def cancel(_signum, _frame):
        global _CANCEL_REQUESTED, _CANCEL_DELIVERED
        _CANCEL_REQUESTED = True
        if not _CANCEL_DELIVERED and not _SUPERVISING_CHILD:
            _CANCEL_DELIVERED = True
            raise KeyboardInterrupt

    previous = {kind: signal.getsignal(kind) for kind in (signal.SIGTERM, signal.SIGINT)}
    try:
        for kind in previous:
            signal.signal(kind, cancel)
        yield
    finally:
        for kind, handler in previous.items():
            signal.signal(kind, handler)


def owned_group_live(pgid):
    """Inspect only our unreaped leader's group; zombie rows cannot execute work.

    Keep the leader unreaped until this check and all possible group signals end,
    so its PID/PGID cannot be recycled into an unrelated process group.
    """
    result = subprocess.run(
        ["/bin/ps", "-o", "pid=,pgid=,stat=", "-g", str(pgid)],
        capture_output=True,
        timeout=GROUP_QUERY_TIMEOUT,
        check=False,
    )
    if result.returncode not in {0, 1} or len(result.stdout) > 65536:
        raise StageFailure("owned-command-cleanup", "cleanup-visibility-unavailable")
    if result.returncode == 1 and result.stdout.strip():
        raise StageFailure("owned-command-cleanup", "cleanup-visibility-unavailable")
    for line in result.stdout.splitlines():
        fields = line.split()
        if (
            len(fields) != 3
            or not fields[0].isdigit()
            or not fields[1].isdigit()
            or int(fields[1]) != pgid
            or not re.fullmatch(rb"[A-Za-z+<>-]+", fields[2])
        ):
            raise StageFailure("owned-command-cleanup", "cleanup-visibility-unavailable")
        if not fields[2].startswith(b"Z"):
            return True
    return False


def capture_process(argv, root, env, *, timeout=None):
    """Drain bounded pipes, and give only cancelled work a teardown deadline."""
    global _SUPERVISING_CHILD, _CANCEL_DELIVERED, _OWNED_CLEANUP_UNVERIFIED
    process = None
    hashes = {key: hashlib.sha256() for key in ("stdout", "stderr")}
    sizes = {"stdout": 0, "stderr": 0}
    kept = bytearray()
    deadline = time.monotonic() + timeout if timeout is not None else None
    exceeded = False
    cancel_code = None
    cancel_phase = 0
    cancel_deadline = None
    escalated = False
    cleanup_verified = False
    completed = False

    def send(kind):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, kind)

    try:
        # Defer asynchronous throws while supervising. The loop consumes the
        # pending request at a safe point, with the exact child owner registered.
        # This also avoids interruption of Popen.wait after it reaps the leader.
        _SUPERVISING_CHILD = True
        process = subprocess.Popen(
            argv,
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        with selectors.DefaultSelector() as selector:
            for key, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ, key)
            while True:
                try:
                    now = time.monotonic()
                    if _CANCEL_REQUESTED and not _CANCEL_DELIVERED:
                        _CANCEL_DELIVERED = True
                        raise KeyboardInterrupt
                    if cancel_code is None and deadline is not None and now >= deadline:
                        raise TimeoutError
                    if cancel_code is not None:
                        if now >= cancel_deadline:
                            if cancel_phase == 0:
                                send(signal.SIGTERM)
                                cancel_phase = 1
                            elif cancel_phase == 1:
                                send(signal.SIGKILL)
                                cancel_phase = 2
                            else:
                                raise StageFailure("owned-command-cleanup", "cleanup-unverified")
                            escalated = True
                            cancel_deadline = now + CANCEL_ESCALATION_SECONDS
                        if not selector.get_map() and not owned_group_live(process.pid):
                            cleanup_verified = not escalated
                            break
                    # No ordinary execution deadline: healthy long work can finish.
                    # A wait interrupted by Python may reap the leader behind
                    # our back. Inspect the group first; keep ownership pinned.
                    if (
                        not selector.get_map()
                        and cancel_code is None
                        and not owned_group_live(process.pid)
                    ):
                        code = process.wait(timeout=CANCEL_ESCALATION_SECONDS)
                        completed = True
                        break
                    for key, _ in selector.select(timeout=0.05):
                        chunk = os.read(key.fileobj.fileno(), 65536)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            key.fileobj.close()
                            continue
                        label = key.data
                        hashes[label].update(chunk)
                        sizes[label] += len(chunk)
                        if label == "stdout":
                            available = max(0, MAX_REPORT - len(kept))
                            kept.extend(chunk[:available])
                            exceeded |= len(chunk) > available
                except (KeyboardInterrupt, TimeoutError, subprocess.TimeoutExpired) as error:
                    if cancel_code is None:
                        cancel_code = 130 if isinstance(error, KeyboardInterrupt) else 124
                        send(signal.SIGINT)
                        cancel_deadline = time.monotonic() + CANCEL_GRACE_SECONDS
                except StageFailure:
                    if cancel_code is None and _CANCEL_REQUESTED:
                        # An owner-group signal may also interrupt the short ps
                        # observer. Cancellation still precedes that loss of view.
                        _CANCEL_DELIVERED = True
                        cancel_code = 130
                        send(signal.SIGINT)
                        cancel_deadline = time.monotonic() + CANCEL_GRACE_SECONDS
                        continue
                    if cancel_code is None:
                        raise
                    # Preserve cancellation as the first failure even when group
                    # quiescence cannot be independently observed. Kill only the
                    # still-unreaped owned group; do not certify fixture cleanup.
                    send(signal.SIGKILL)
                    escalated = True
                    cleanup_verified = False
                    _OWNED_CLEANUP_UNVERIFIED = True
                    break
            if cancel_code is not None:
                # Group is quiescent while its leader remains unreaped; now reap.
                process.wait(timeout=CANCEL_ESCALATION_SECONDS)
                code = cancel_code
                completed = True
    finally:
        if process is not None:
            if not completed:
                _OWNED_CLEANUP_UNVERIFIED = True
                # Unexpected supervisor failure cannot certify fixture teardown.
                # The leader is still unreaped here, preserving exact group identity.
                send(signal.SIGKILL)
                process.wait(timeout=CANCEL_ESCALATION_SECONDS)
            for pipe in (process.stdout, process.stderr):
                if pipe is not None and not pipe.closed:
                    pipe.close()
        _SUPERVISING_CHILD = False
    summary = {f"{key}_bytes": sizes[key] for key in hashes}
    summary.update({f"{key}_sha256": hashes[key].hexdigest() for key in hashes})
    summary["capture_interrupted"] = cancel_code is not None
    if cancel_code is not None:
        summary["cooperative_cleanup_verified"] = cleanup_verified
        summary["cancellation_escalated"] = escalated
    return code, bytes(kept), summary, exceeded


def command(
    root,
    stage,
    argv,
    diagnostics,
    work,
    *,
    json_output=False,
    extra=None,
    report_kind=None,
    stdout_pattern=None,
    mandatory=None,
):
    if _CANCEL_REQUESTED:
        diagnostics.record(stage, 130, category="cleanup-deferred-after-cancellation")
        raise StageFailure(stage, "cleanup-deferred-after-cancellation")
    try:
        code, output, captured, exceeded = capture_process(
            argv, root, environment(root, work, extra)
        )
    except (OSError, subprocess.SubprocessError):
        diagnostics.record(stage, 1, category="process-unavailable")
        raise StageFailure(stage, "process-unavailable") from None
    # Preserve first cancellation before attempting to parse partial reports.
    if code in {124, 130}:
        category = "cancelled" if code == 130 else "process-timeout"
        diagnostics.record(stage, code, capture=captured, category=category)
        raise StageFailure(stage, category)
    value = None
    category = "command-passed" if code == 0 else "command-failed"
    if stdout_pattern is not None and (
        exceeded or re.fullmatch(stdout_pattern.encode(), output) is None
    ):
        code, category = code or 1, "tool-version-mismatch"
    if json_output:
        try:
            if exceeded:
                raise ValueError
            value = json.loads(output)
            valid = isinstance(value, dict) and value.get("status") == "passed"
            if report_kind == "pytest":
                valid = valid and (
                    type(value.get("passed")) is int
                    and value["passed"] >= mandatory
                    and value.get("mandatory") == mandatory
                    and value.get("mandatory_collected") == mandatory
                    and sha256(value.get("collection_sha256"))
                    and value.get("problem_count") == 0
                    and value.get("problems") == []
                    and value.get("missing") == []
                )
            elif report_kind == "generation":
                valid = (
                    value == {"status": "current", "mismatched": []}
                    and captured["stderr_bytes"] == 0
                )
            else:
                valid = (
                    valid
                    and type(value.get("passed")) is int
                    and value["passed"] > 0
                    and sha256(value.get("inventory_sha256"))
                )
            if not valid:
                code, category = code or 1, "oracle-proof-failed"
        except (ValueError, TypeError, RecursionError):
            diagnostics.record(
                stage, code or 1, capture=captured, category="unreadable-bounded-report"
            )
            raise StageFailure(stage, "unreadable-bounded-report") from None
    diagnostics.record(stage, code, capture=captured, result=value, category=category)
    if code:
        raise StageFailure(stage, category)
    return value


def pytest_report(mode):
    import pytest

    required = REQUIRED[mode]
    selected = sorted({node.split("::", 1)[0] for node in required})

    class Report:
        def __init__(self):
            self.passed = set()
            self.collected = {}
            self.problems = []
            self.details = {}
            self.problem_count = 0

        def pytest_collection_finish(self, session):
            for item in session.items:
                self.collected[item.nodeid] = self.collected.get(item.nodeid, 0) + 1

        def exception_details(self, call):
            if call.excinfo is None:
                return {}
            error = call.excinfo.value
            row = {"exception": type(error).__name__, "frames": []}
            seen = set()
            while error is not None and id(error) not in seen and len(seen) < 8:
                seen.add(id(error))
                if isinstance(error, ModuleNotFoundError) and error.name in MISSING_INTERFACES:
                    row["missing_interface"] = error.name
                    row["exception"] = "ModuleNotFoundError"
                for frame, line in traceback.walk_tb(error.__traceback__):
                    try:
                        relative = Path(frame.f_code.co_filename).resolve().relative_to(PROJECT)
                    except ValueError:
                        continue
                    row["frames"].append({"file": relative.as_posix(), "line": line})
                error = error.__cause__ or error.__context__
            return row

        def pytest_runtest_makereport(self, item, call):
            self.details[(item.nodeid, call.when)] = self.exception_details(call)

        def pytest_exception_interact(self, node, call, report):
            # pytest 9.2 collect_one_node calls this before pytest_collectreport.
            if call.when == "collect":
                self.details[(report.nodeid, "collection")] = self.exception_details(call)

        def pytest_runtest_logreport(self, report):
            xfail = hasattr(report, "wasxfail")
            if report.when == "call" and report.outcome == "passed" and not xfail:
                self.passed.add(report.nodeid)
            if report.outcome != "passed" or xfail:
                self.problem_count += 1
                if len(self.problems) < MAX_PROBLEMS:
                    row = {
                        "test": report.nodeid,
                        "phase": report.when,
                        "outcome": report.outcome,
                        "xfail": xfail,
                        **self.details.get((report.nodeid, report.when), {}),
                    }
                    self.problems.append(safe_problem(row))

        def pytest_collectreport(self, report):
            if report.outcome != "passed":
                self.problem_count += 1
                if len(self.problems) < MAX_PROBLEMS:
                    self.problems.append(
                        safe_problem(
                            {
                                "test": report.nodeid,
                                "phase": "collection",
                                "outcome": report.outcome,
                                **self.details.get((report.nodeid, "collection"), {}),
                            }
                        )
                    )

    observer = Report()
    supplementary = PROJECT / "tests/unit/prompt_cache_worker"
    if mode == "server" and supplementary.is_dir():
        selected.append("tests/unit/prompt_cache_worker")
    args = [
        "--rootdir",
        str(PROJECT),
        "--basetemp",
        str(PROJECT.parent / "tmp/pytest-") + mode,
        "-p",
        "no:cacheprovider",
        "--assert=plain",
        "--tb=line",
        *selected,
    ]
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        try:
            status = pytest.main(args, plugins=[observer])
        except KeyboardInterrupt:
            status = 2
    missing = sorted(required - observer.passed)
    mandatory_collected = sum(observer.collected.get(node) == 1 for node in required)
    valid = (
        status == 0
        and not missing
        and observer.problem_count == 0
        and mandatory_collected == len(required)
    )
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "mandatory": len(required),
                "mandatory_collected": mandatory_collected,
                "collected": sum(observer.collected.values()),
                "collection_sha256": digest(
                    json.dumps(sorted(observer.collected.items()), separators=(",", ":")).encode()
                ),
                "passed": len(observer.passed),
                "missing": missing,
                "problem_count": observer.problem_count,
                "problems": observer.problems,
            }
        )
    )
    return 130 if _CANCEL_REQUESTED else 0 if valid else 1


def retain_cancellation_lease(work, diagnostics):
    """Keep exact owned paths privately for controller cleanup; never print them."""
    lease = {
        "schema": "aep/prompt-cache-cancellation-lease-v1",
        "snapshot": diagnostics.identity,
        "snapshot_directory": str(work),
        "cleanup_status": "unverified",
        "required_action": "controller-owned-cleanup",
    }
    content = (json.dumps(lease, sort_keys=True) + "\n").encode()
    path = diagnostics.directory / "cancellation-lease.json"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    diagnostics.record(
        "prompt-cache-snapshot-cleanup",
        130,
        capture={"lease_sha256": digest(content)},
        category="cleanup-deferred-after-cancellation",
    )


def candidate_paths(source, scope, work):
    code, output, _capture, exceeded = capture_process(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(scope)],
        source,
        environment(source, work),
    )
    if code != 0 or exceeded:
        raise StageFailure(
            "candidate-inventory", "cancelled" if code == 130 else "candidate-inventory-unavailable"
        )
    return [Path(os.fsdecode(item)) for item in sorted(set(output.split(b"\0")) - {b""})]


def snapshot(mode, diagnostics):
    reader = None
    work = Path(tempfile.mkdtemp(prefix="aep-prompt-cache-snapshot-"))
    work.chmod(0o700)
    diagnostics.owned_work = work
    root = work / "project"
    root.mkdir(mode=0o700)
    (work / "tmp").mkdir(mode=0o700)
    manifest, listed, source = [], None, None
    metadata = None
    first_error = None

    def unchanged():
        if candidate_paths(source, scope, work) != listed:
            raise StageFailure("candidate-stability", "candidate-inventory-drift")
        for row, relative in zip(manifest, listed, strict=True):
            content, mode_bits = reader.candidate_file(source, relative)
            if digest(content) != row["sha256"] or mode_bits != row["mode"]:
                raise StageFailure("candidate-stability", "candidate-content-drift")

    try:
        native_environment = native_test_environment() if mode == "all" else {}
        composition_inputs(PROJECT)
        reader = load_module(
            PROJECT / "tools/foundation-validation/check.py", "cache_source_reader"
        )
        # Git enumeration is read-only; caller Git environment is not forwarded.
        code, output, captured, exceeded = capture_process(
            ["git", "rev-parse", "--show-toplevel"], PROJECT, environment(PROJECT, work)
        )
        if code != 0 or exceeded:
            diagnostics.record(
                "candidate-root",
                code or 1,
                capture=captured,
                category="cancelled" if code == 130 else "candidate-root-unavailable",
            )
            raise StageFailure("candidate-root", "candidate-root-unavailable")
        source = Path(os.fsdecode(output).strip()).resolve()
        scope = PROJECT.relative_to(source)
        # Reuse foundation's exact tracked/nonignored-untracked and safe nofollow reads.
        listed = candidate_paths(source, scope, work)
        for relative in listed:
            content, mode_bits = reader.candidate_file(source, relative)
            destination = root / relative.relative_to(scope)
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            destination.write_bytes(content)
            destination.chmod(mode_bits)
            manifest.append(
                {
                    "path": relative.as_posix(),
                    "relative": relative.relative_to(scope).as_posix(),
                    "sha256": digest(content),
                    "mode": mode_bits,
                }
            )
        unchanged()
        metadata = tracked_snapshot_state(root, manifest)
        diagnostics.identity = {
            "files": len(manifest),
            "source_manifest_sha256": digest(json.dumps(manifest, sort_keys=True).encode()),
            "python_lock_sha256": digest(stable_file(root / "uv.lock")),
            "frontend_lock_sha256": digest(stable_file(root / "frontend/package-lock.json")),
            "generator_lock_sha256": digest(
                stable_file(root / "frontend/tools/openapi/package-lock.json")
            ),
            "instance_sha256": digest(os.fsencode(work)),
        }
        diagnostics.record("candidate-frozen", 0, category="snapshot-frozen")
        validate(root, mode, manifest, diagnostics, work, native_environment)
    except (Exception, KeyboardInterrupt) as error:
        first_error = error
        stage = error.stage if isinstance(error, StageFailure) else "prompt-cache-driver"
        category = (
            error.category
            if isinstance(error, StageFailure)
            else "cancelled"
            if isinstance(error, KeyboardInterrupt)
            else "driver-failed"
        )
        if diagnostics.first_failure is None:
            diagnostics.record(stage, 130 if _CANCEL_REQUESTED else 1, category=category)
    finally:
        if _CANCEL_REQUESTED or _OWNED_CLEANUP_UNVERIFIED:
            retain_cancellation_lease(work, diagnostics)
        else:
            if metadata is not None:
                for stage, action in (
                    ("candidate-stability", unchanged),
                    ("snapshot-stability", lambda: verify_snapshot(root, manifest, metadata)),
                ):
                    if _CANCEL_REQUESTED or _OWNED_CLEANUP_UNVERIFIED:
                        break
                    try:
                        action()
                    except Exception as error:
                        diagnostics.record(stage, 1, category="source-stability-failed")
                        first_error = first_error or error
                    else:
                        diagnostics.record(stage, 0, category="source-unchanged")
            if _CANCEL_REQUESTED or _OWNED_CLEANUP_UNVERIFIED:
                retain_cancellation_lease(work, diagnostics)
            else:
                try:
                    shutil.rmtree(work)
                    if work.exists():
                        raise OSError
                except OSError as error:
                    diagnostics.record("snapshot-cleanup", 1, category="cleanup-failed")
                    first_error = first_error or error
                else:
                    diagnostics.record("snapshot-cleanup", 0, category="cleanup-passed")
    if first_error is not None:
        raise StageFailure("validation", "validation-failed") from None


def entrypoint():
    with cancellation_signals():
        try:
            result = main()
        except KeyboardInterrupt:
            print(json.dumps({"status": "failed", "category": "cancelled"}))
            result = 130
        return 130 if _CANCEL_REQUESTED else result


def stable_file(path, *, limit=8 * 1024 * 1024):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise StageFailure("source-read", "unsafe-or-oversize-file")
        content = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if (
        len(content) > limit
        or fingerprint(before) != fingerprint(after)
        or fingerprint(after) != fingerprint(path.lstat())
    ):
        raise StageFailure("source-read", "source-drift")
    return content


def fingerprint(info):
    return tuple(
        getattr(info, field)
        for field in (
            "st_dev",
            "st_ino",
            "st_mode",
            "st_nlink",
            "st_size",
            "st_mtime_ns",
            "st_ctime_ns",
        )
    )


def immutable_inputs(root):
    """Verify the unchanged original inventory, not current composition."""
    for relative, expected in FROZEN_INPUTS.items():
        if digest(stable_file(root / relative)) != expected:
            raise StageFailure("frozen-inputs", "frozen-input-drift")


def composition_inputs(root):
    if not CURRENT_POSTIMAGES.keys() <= FROZEN_INPUTS.keys() or set(CURRENT_ADDITIONAL_INPUTS) != {
        "docs/contracts/human-access.json"
    }:
        raise StageFailure("composition-inputs", "unreviewed-composition-input")
    expected = {**FROZEN_INPUTS, **CURRENT_POSTIMAGES, **CURRENT_ADDITIONAL_INPUTS}
    for relative, pin in expected.items():
        if digest(stable_file(root / relative)) != pin:
            raise StageFailure("composition-inputs", "composition-input-drift")


def tracked_snapshot_state(root, manifest):
    return {row["relative"]: fingerprint((root / row["relative"]).lstat()) for row in manifest}


def verify_snapshot(root, manifest, expected_metadata):
    reader = load_module(root / "tools/foundation-validation/check.py", "cache_snapshot_reader")
    expected = {row["relative"] for row in manifest}
    for row in manifest:
        path = root / row["relative"]
        content, mode = reader.candidate_file(root, Path(row["relative"]))
        if (
            digest(content) != row["sha256"]
            or mode != row["mode"]
            or fingerprint(path.lstat()) != expected_metadata[row["relative"]]
        ):
            raise StageFailure("snapshot-stability", "snapshot-content-or-metadata-drift")
    observed = set()
    for directory, children, files in os.walk(root, followlinks=False):
        children[:] = [
            name
            for name in children
            if name not in BUILD_DIRECTORIES and not name.endswith(".egg-info")
        ]
        if any((Path(directory) / name).is_symlink() for name in children):
            raise StageFailure("snapshot-stability", "snapshot-source-symlink-added")
        for name in files:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if relative in expected or not (
                name == "_version.py" or name.endswith((".pyc", ".tsbuildinfo"))
            ):
                observed.add(relative)
    if observed != expected:
        raise StageFailure("snapshot-stability", "snapshot-source-inventory-drift")


class InventoryFailure(Exception):
    def __init__(self, category, locus, cause):
        self.category = category
        self.locus = locus
        self.exception = type(cause).__name__
        if self.exception not in INVENTORY_EXCEPTIONS:
            self.exception = "Exception"
        self.frames = []
        for frame, line in traceback.walk_tb(cause.__traceback__):
            if Path(frame.f_code.co_filename).resolve() == Path(__file__).resolve():
                self.frames.append({"file": "tools/prompt-cache-validation/check.py", "line": line})
        self.frames = safe_frames(self.frames)
        super().__init__(category)


def normalize_distribution_name(name):
    """PyPA names: case-fold ASCII and collapse runs of dash, underscore or dot."""
    return re.sub(r"[-_.]+", "-", name).lower()


def python_source_locks(lock):
    """Bind the two known dynamic-version projects to this frozen source tree."""
    import tomllib

    sources = {
        "agent-execution-platform": {"editable": "."},
        "aep-deployment": {"directory": "deployment"},
    }
    rows = [
        row
        for row in lock["package"]
        if "version" not in row or normalize_distribution_name(row["name"]) in sources
    ]
    if (
        len(rows) != len(sources)
        or {normalize_distribution_name(row["name"]) for row in rows} != sources.keys()
    ):
        raise ValueError("Unexpected local source inventory")
    for row in rows:
        if "version" in row or row["source"] != sources[normalize_distribution_name(row["name"])]:
            raise ValueError("Unexpected local source lock")
    directory = PROJECT / "deployment"
    project = tomllib.loads(stable_file(directory / "pyproject.toml").decode())["project"]
    if (
        normalize_distribution_name(project["name"]) != "aep-deployment"
        or project.get("dynamic") != ["version"]
        or "version" in project
    ):
        raise ValueError("Unexpected local source project")
    return directory


def verify_python_source_distribution(item, directory):
    origin = json.loads(item.read_text("direct_url.json"))
    if (
        not isinstance(origin, dict)
        or set(origin) != {"url", "dir_info"}
        or origin["url"] != directory.as_uri()
        or not isinstance(origin["dir_info"], dict)
        or not origin["dir_info"].keys() <= {"editable"}
        or origin["dir_info"].get("editable", False) is not False
    ):
        raise ValueError("Unbound local source distribution")


def inventory_failure(error):
    if not isinstance(error, InventoryFailure):
        error = InventoryFailure("dependency-inventory-failed", "inventory-dispatch", error)
    return {
        "status": "failed",
        "category": error.category,
        "inventory_locus": error.locus,
        "exception": error.exception,
        "frames": error.frames,
    }


def child_report(kind):
    category, locus = "dependency-inventory-failed", "inventory-dispatch"
    try:
        if kind == "python":
            import importlib.metadata
            import tomllib

            category, locus = "inventory-runtime-mismatch", "python-runtime"
            if sys.version_info[:2] != (3, 12):
                raise ValueError("Unexpected Python runtime")
            category, locus = "inventory-lock-invalid", "python-lock-read"
            lock = tomllib.loads((PROJECT / "uv.lock").read_text())
            locus = "python-lock-records"
            local_directory = python_source_locks(lock)
            expected = {
                (normalize_distribution_name(row["name"]), row["version"])
                for row in lock["package"]
                if "version" in row
            }
            records = []
            local_count = 0
            category, locus = "inventory-metadata-invalid", "python-distribution-enumeration"
            distributions = iter(importlib.metadata.distributions())
            while True:
                category, locus = "inventory-metadata-invalid", "python-distribution-enumeration"
                try:
                    item = next(distributions)
                except StopIteration:
                    break
                locus = "python-distribution-metadata"
                name = normalize_distribution_name(item.metadata["Name"])
                version = item.version
                if name == "aep-deployment":
                    local_count += 1
                    if local_count != 1:
                        raise ValueError("Duplicate local source distribution")
                    verify_python_source_distribution(item, local_directory)
                    records.append((name, version))
                    continue
                category, locus = (
                    "inventory-unlocked-distribution",
                    "python-distribution-comparison",
                )
                if name != "agent-execution-platform" and (name, version) not in expected:
                    raise ValueError("Unfrozen installed package")
                records.append((name, version))
            category, locus = "inventory-mandatory-missing", "python-mandatory-packages"
            if local_count != 1 or not {"agent-execution-platform", "pytest", "ruff", "mypy"} <= {
                row[0] for row in records
            }:
                raise ValueError("Missing mandatory runtime package")
        else:
            directory = PROJECT / ("frontend" if kind == "app" else "frontend/tools/openapi")
            category, locus = "inventory-lock-invalid", "node-lock-read"
            locked = json.loads((directory / "package-lock.json").read_text())
            records = []
            locus = "node-lock-records"
            for relative, row in locked["packages"].items():
                if not relative:
                    continue
                category, locus = "inventory-package-invalid", "node-package-read"
                path = directory / relative / "package.json"
                if not path.is_file() and row.get("optional"):
                    continue
                actual = json.loads(stable_file(path))
                category, locus = "inventory-package-version-mismatch", "node-package-comparison"
                if actual["version"] != row["version"]:
                    raise ValueError("Unfrozen installed Node package")
                records.append((relative, actual["version"]))
            category, locus = "inventory-empty", "node-nonempty-inventory"
            if not records:
                raise ValueError("Empty dependency inventory")
        category, locus = "inventory-output-failed", "inventory-output"
        print(
            json.dumps(
                {
                    "status": "passed",
                    "passed": len(records),
                    "inventory_sha256": digest(json.dumps(sorted(records)).encode()),
                }
            )
        )
        return 0
    except Exception as error:
        raise InventoryFailure(category, locus, error) from None


def safe_vitest_reporter(required):
    """Vitest 5.1.2 outcomes are aggregates; errors() identifies collection errors."""
    return r"""import { createHash } from "node:crypto";
import { isAbsolute, relative } from "node:path";
const expected = EXPECTED;
const allowed = new Set(Object.keys(expected));
const modulesAllowed = new Set([...allowed].map(value => value.split("::", 1)[0]));
const states = new Set(["passed", "failed", "pending", "queued", "skipped"]);
const hash = value => createHash("sha256").update(value).digest("hex");
const identity = value => allowed.has(value) ? {test:value} : {test_sha256:hash(value)};
const moduleIdentity = value => modulesAllowed.has(value) ? {module:value} : {module_sha256:hash(value)};
const state = value => states.has(value) ? value : "unknown";
const count = new Map();
const collected = new Map();
const problems = [];
let problemCount = 0;
function problem(value) { problemCount++; if(problems.length < 300) problems.push(value); }
function name(test) {
  const names = [test.name];
  for(let parent=test.parent; parent && parent.type !== "module"; parent=parent.parent) names.unshift(parent.name);
  return "frontend/" + test.module.relativeModuleId + "::" + names.join(" ");
}
function frames(error, fallback) {
  const result = [];
  const add = row => {
    if(!row || typeof row.file !== "string" || !Number.isInteger(row.line) || row.line <= 0 || row.line >= 1000000) return;
    let file = isAbsolute(row.file) ? relative(process.cwd(), row.file) : row.file;
    if(!file.startsWith("frontend/")) file = "frontend/" + file;
    if(file.length < 256 && /^frontend\/(?:src|tools)\/[A-Za-z0-9_./-]+\.(?:ts|tsx|mjs)$/.test(file) && !file.split("/").includes("..")) result.push({file,line:row.line});
  };
  if(Array.isArray(error?.stacks)) for(const row of error.stacks.slice(-8)) add(row);
  if(!result.length) add(fallback);
  return result.slice(-8);
}
function errorAttributes(error, fallback) {
  const fields = [error?.name,error?.code,error?.message].map(value => typeof value === "string" ? value.slice(0,4096) : "");
  const result = {error_sha256:hash(JSON.stringify(fields)),frames:frames(error,fallback)};
  if(["Error","AssertionError","TypeError","SyntaxError","TestTimeoutError"].includes(error?.name)) result.exception=error.name;
  if(["ERR_MODULE_NOT_FOUND","MODULE_NOT_FOUND","ERR_LOAD_URL","ENOENT"].includes(error?.code)) result.error_code=error.code;
  return result;
}
export default class SafeReporter {
  onUserConsoleLog() {}
  onTestRunEnd(modules, unhandledErrors, reason) {
    const moduleOutcomes = [], suiteOutcomes = [];
    let moduleErrorCount=0, suiteErrorCount=0, suiteCount=0, callErrorCount=0;
    let modulesPassed=true, suitesPassed=true;
    for(const error of unhandledErrors) problem({phase:"global",error_scope:"run",outcome:"failed",...errorAttributes(error)});
    for(const module of modules) {
      const file="frontend/"+module.relativeModuleId;
      const moduleState=module.state(), moduleErrors=module.errors();
      modulesPassed &&= moduleState === "passed";
      moduleErrorCount += moduleErrors.length;
      if(moduleOutcomes.length < 300) moduleOutcomes.push({...moduleIdentity(file),state:state(moduleState),error_count:moduleErrors.length});
      for(const error of moduleErrors) problem({...moduleIdentity(file),phase:"collection",error_scope:"module",outcome:"failed",...errorAttributes(error)});
      for(const suite of module.children.allSuites()) {
        const suiteState=suite.state(), suiteErrors=suite.errors();
        const scope={...moduleIdentity(file),scope_sha256:hash(file+"::"+suite.fullName)};
        suiteCount++;
        suitesPassed &&= suiteState === "passed";
        suiteErrorCount += suiteErrors.length;
        if(suiteOutcomes.length < 300) suiteOutcomes.push({...scope,state:state(suiteState),error_count:suiteErrors.length});
        for(const error of suiteErrors) problem({...scope,phase:"collection",error_scope:"suite",outcome:"failed",...errorAttributes(error,{file,line:suite.location?.line})});
      }
      for(const test of module.children.allTests()) {
        const id=name(test), result=test.result(), errors=result.errors||[];
        collected.set(id,(collected.get(id)||0)+1);
        callErrorCount += errors.length;
        const valid=result.state === "passed" && !test.options.fails
          && test.options.mode === "run" && !errors.length
          && test.attempts().length === 1 && test.attempts().every(row=>row.state === "passed");
        if(valid) count.set(id,(count.get(id)||0)+1);
        else {
          const base={...identity(id),phase:"call",error_scope:"test",outcome:result.state === "skipped" ? "skipped" : "failed"};
          const fallback={file,line:test.location?.line};
          if(errors.length) for(const error of errors) problem({...base,...errorAttributes(error,fallback)});
          else problem({...base,frames:frames(undefined,fallback)});
        }
      }
    }
    const missing=Object.entries(expected).filter(([id,number])=>count.get(id)!==number).map(([id])=>id);
    const passed=[...count.values()].reduce((sum,value)=>sum+value,0);
    const mandatory=Object.values(expected).reduce((a,b)=>a+b,0);
    const mandatory_collected=Object.entries(expected).reduce((sum,[id,n])=>sum+(collected.get(id)===n?n:0),0);
    const collection=[...collected.entries()].sort(([a],[b])=>a<b?-1:a>b?1:0);
    const valid=reason === "passed" && modules.length > 0 && modulesPassed && suitesPassed
      && !unhandledErrors.length && !moduleErrorCount && !suiteErrorCount
      && passed > 0 && !problemCount && !missing.length && mandatory_collected === mandatory;
    process.stdout.write(JSON.stringify({status:valid?"passed":"failed",mandatory,mandatory_collected,
      collected:[...collected.values()].reduce((a,b)=>a+b,0),collection_sha256:hash(JSON.stringify(collection)),passed,
      run_state:["passed","failed","interrupted"].includes(reason)?reason:"unknown",
      module_count:modules.length,module_error_count:moduleErrorCount,module_outcomes:moduleOutcomes,
      suite_count:suiteCount,suite_error_count:suiteErrorCount,suite_outcomes:suiteOutcomes,
      unhandled_error_count:unhandledErrors.length,call_error_count:callErrorCount,
      missing,problem_count:problemCount,problems})+"\n");
    if(!valid) process.exitCode=1;
  }
}
""".replace("EXPECTED", json.dumps(required, sort_keys=True))


def run_pytest(root, lane, diagnostics, work, native_environment):
    command(
        root,
        lane + "-oracle",
        [
            str(root / ".venv/bin/python"),
            "-B",
            str(root / "tools/prompt-cache-validation/check.py"),
            "_pytest",
            lane,
        ],
        diagnostics,
        work,
        json_output=True,
        extra=native_environment if lane == "backend" else None,
        report_kind="pytest",
        mandatory=len(REQUIRED[lane]),
    )


def run_client(root, diagnostics, work):
    web = root / "frontend"
    reporter = work / "client-reporter.mjs"
    reporter.write_text(safe_vitest_reporter(CLIENT_REQUIRED))
    reporter.chmod(0o600)
    files = sorted({value.split("::", 1)[0].removeprefix("frontend/") for value in CLIENT_REQUIRED})
    supplementary = web / "src/lib/__tests__/prompt_cache_worker"
    if supplementary.is_dir():
        files.append("src/lib/__tests__/prompt_cache_worker")
    command(
        web,
        "client-oracle",
        ["node", "node_modules/vitest/vitest.mjs", "run", *files, "--reporter", str(reporter)],
        diagnostics,
        work,
        json_output=True,
        report_kind="pytest",
        mandatory=sum(CLIENT_REQUIRED.values()),
    )


def document_closure(root):
    composition_inputs(root)
    schema = json.loads(stable_file(root / "docs/contracts/schemas/domain.schema.json"))
    definitions = schema["$defs"]
    for owner, field, expected in ENCLOSING_FIELDS:
        node = definitions[owner]["properties"][field]
        if "#/$defs/" + expected not in json.dumps(node):
            raise StageFailure("source-obligation-closure", "enclosing-reference-mismatch")
    if "usage_tokens" in definitions["ModelReceipt"]["properties"]:
        raise StageFailure("source-obligation-closure", "removed-alias-returned")
    if any("cach" in key.lower() for key in definitions["ServiceModelRequest"]["properties"]):
        raise StageFailure("source-obligation-closure", "caller-cache-parameters-exposed")

    def records(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from records(child)
        elif isinstance(value, list):
            for child in value:
                yield from records(child)

    implementation = list(
        records(json.loads(stable_file(root / "docs/contracts/implementation.json")))
    )
    acceptance = list(records(json.loads(stable_file(root / "docs/contracts/acceptance.json"))))
    criterion = [row for row in implementation if row.get("id") == "W-01-C16"]
    obligation = [row for row in acceptance if row.get("id") == "PC-01"]
    if len(criterion) != 1 or len(obligation) != 1:
        raise StageFailure("source-obligation-closure", "missing-source-obligation")
    if (
        digest(json.dumps(criterion[0], sort_keys=True).encode()) != CRITERION_SHA256
        or digest(json.dumps(obligation[0], sort_keys=True).encode()) != ACCEPTANCE_SHA256
    ):
        raise StageFailure("source-obligation-closure", "source-obligation-drift")
    guide_path = root / "docs/development/prompt-cache-contracts.md"
    guide = stable_file(guide_path).decode()
    readme = stable_file(root / "README.md").decode()
    changelog = stable_file(root / "CHANGELOG.md").decode()
    if "docs/development/prompt-cache-contracts.md" not in readme:
        raise StageFailure("documentation", "missing-guide-link")
    if "[Unreleased]" not in changelog:
        raise StageFailure("documentation", "missing-unreleased-section")
    unreleased = changelog.split("[Unreleased]", 1)[1].split("\n## ", 1)[0].lower()
    if not all(word in unreleased for word in ("prompt", "cache")):
        raise StageFailure("documentation", "missing-unreleased-entry")
    required = (
        "--check",
        "server",
        "client",
        "components",
        "all",
        "synthetic",
        "authority",
        "provider",
        "W-02",
        "W-04",
        "W-06",
        "W-08",
        "PC-02",
        "PC-12",
        "Q-PROMPT-CACHE",
        "I-21",
    )
    if any(word.lower() not in guide.lower() for word in required):
        raise StageFailure("documentation", "missing-scope-or-deferred-obligation")
    for target in re.findall(r"\]\(([^)]+)\)", guide):
        if ":" in target or target.startswith("#"):
            continue
        candidate = (guide_path.parent / target.split("#", 1)[0]).resolve()
        if not candidate.is_relative_to(root.resolve()) or not candidate.exists():
            raise StageFailure("documentation", "broken-relative-link")


def validate(root, mode, manifest, diagnostics, work, native_environment):
    composition_inputs(root)
    metadata = tracked_snapshot_state(root, manifest)
    driver = root / "tools/prompt-cache-validation/check.py"
    needs_python = mode in {"server", "components", "all"}
    needs_client = mode in {"client", "components", "all"}
    if needs_python:
        command(
            root,
            "uv-tool-version",
            ["uv", "--version"],
            diagnostics,
            work,
            stdout_pattern=r"uv 0\.13\.10(?:[^\r\n]*)\n?",
        )
        command(
            root,
            "python-locked-dependencies",
            [
                "uv",
                "sync",
                "--frozen",
                "--python",
                "3.12",
                "--group",
                "dev",
                "--no-install-project",
            ],
            diagnostics,
            work,
        )
        command(
            root,
            "python-locked-project",
            [
                "uv",
                "sync",
                "--frozen",
                "--python",
                "3.12",
                "--group",
                "dev",
                "--no-build-isolation",
            ],
            diagnostics,
            work,
        )
        command(
            root,
            "python-lock-inventory",
            [str(root / ".venv/bin/python"), "-B", str(driver), "_inventory", "python"],
            diagnostics,
            work,
            json_output=True,
        )
        verify_snapshot(root, manifest, metadata)
    if needs_client:
        command(
            root,
            "node-tool-version",
            ["node", "--version"],
            diagnostics,
            work,
            stdout_pattern=r"v26\.[0-9]+\.[0-9]+\n?",
        )
        command(
            root,
            "npm-tool-version",
            ["npm", "--version"],
            diagnostics,
            work,
            stdout_pattern=r"11\.20\.0\n?",
        )
        for component, directory in (
            ("app", root / "frontend"),
            ("generator", root / "frontend/tools/openapi"),
        ):
            command(
                directory,
                component + "-lock-install",
                ["npm", "ci", "--no-audit", "--no-fund"],
                diagnostics,
                work,
            )
            command(
                root,
                component + "-lock-inventory",
                [sys.executable, "-B", str(driver), "_inventory", component],
                diagnostics,
                work,
                json_output=True,
            )
        verify_snapshot(root, manifest, metadata)
    if needs_python:
        run_pytest(root, "server", diagnostics, work, native_environment)
        for name, arguments in (("lint", ["check"]), ("format", ["format", "--check"])):
            command(
                root,
                "server-" + name,
                [str(root / ".venv/bin/ruff"), *arguments, "--no-cache", *SERVER_CHECKED],
                diagnostics,
                work,
            )
        command(
            root,
            "server-types",
            [
                str(root / ".venv/bin/mypy"),
                "--follow-imports=silent",
                "--cache-dir",
                str(work / "mypy-cache"),
                "src/ai_support/prompt_cache_contracts.py",
                "src/ai_support/prompt_cache_types.py",
            ],
            diagnostics,
            work,
        )
        command(
            root,
            "server-generation-check",
            [
                str(root / ".venv/bin/python"),
                "-B",
                "tools/prompt-cache-contracts/generate.py",
                "--check",
            ],
            diagnostics,
            work,
        )
        verify_snapshot(root, manifest, metadata)
    if needs_client:
        run_client(root, diagnostics, work)
        for operation in ("lint", "format", "typecheck"):
            command(
                root / "frontend",
                "client-" + operation,
                ["npm", "run", operation],
                diagnostics,
                work,
            )
        command(
            root / "frontend",
            "client-generation-check",
            [
                "node",
                "--permission",
                "--allow-fs-read=" + str(root.resolve()),
                "tools/openapi/generate.mjs",
                "--check",
            ],
            diagnostics,
            work,
            json_output=True,
            report_kind="generation",
        )
        verify_snapshot(root, manifest, metadata)
    if mode in {"components", "all"}:
        run_pytest(root, "parity", diagnostics, work, native_environment)
        verify_snapshot(root, manifest, metadata)
    if mode == "all":
        run_pytest(root, "backend", diagnostics, work, native_environment)
        command(
            root,
            "backend-types",
            [str(root / ".venv/bin/mypy"), "--cache-dir", str(work / "mypy-cache"), "src"],
            diagnostics,
            work,
        )
        document_closure(root)
        diagnostics.record(
            "documentation-and-source-obligation-closure",
            0,
            category="scoped-contract-closure-passed",
        )
        verify_snapshot(root, manifest, metadata)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "_pytest" and sys.argv[2] in REQUIRED:
        return pytest_report(sys.argv[2])
    if (
        len(sys.argv) == 3
        and sys.argv[1] == "_inventory"
        and sys.argv[2] in {"python", "app", "generator"}
    ):
        try:
            return child_report(sys.argv[2])
        except Exception as error:
            print(json.dumps(inventory_failure(error)))
            return 1
    if len(sys.argv) != 2 or sys.argv[1] not in {"server", "client", "components", "all"}:
        print("usage: check.py {server|client|components|all}")
        return 2
    diagnostics = Diagnostics()
    status = 0
    try:
        snapshot(sys.argv[1], diagnostics)
    except (Exception, KeyboardInterrupt):
        status = 130 if _CANCEL_REQUESTED else 1
        if diagnostics.first_failure is None:
            diagnostics.record(
                "prompt-cache-driver",
                status,
                category="cancelled" if _CANCEL_REQUESTED else "driver-failed",
            )
        if (
            _CANCEL_REQUESTED
            and diagnostics.owned_work is not None
            and not (diagnostics.directory / "cancellation-lease.json").exists()
        ):
            retain_cancellation_lease(diagnostics.owned_work, diagnostics)
    print(
        json.dumps(
            {
                "status": "passed" if status == 0 else "failed",
                "input_profile": INPUT_PROFILE,
                "mode": sys.argv[1],
                "snapshot": diagnostics.identity,
                "first_failure": diagnostics.first_failure,
                "diagnostics": str(diagnostics.directory),
                "qualification": "local-contract-and-synthetic-profile-predicate-only",
            }
        )
    )
    return status


if __name__ == "__main__":
    raise SystemExit(entrypoint())
