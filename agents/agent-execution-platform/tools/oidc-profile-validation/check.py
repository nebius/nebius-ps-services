#!/usr/bin/env python3
"""Frozen local OIDC-02 conformance; no external-provider/production qualification.

Each public mode freezes exact tracked and untracked nonignored source first.
All commands execute in that disposable snapshot with frozen dependency locks.
Only fixed identifiers, source frames, counts and hashes survive diagnostics.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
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
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
BASE_IMAGE = "python@sha256:5f0cc9bc924d72614831d2b1575de5d7c4114609a0d42ca60dfc2f0abca10dd6"
UV_VERSION = "0.13.10"
UV_WHEEL = "uv-0.13.10-py3-none-manylinux_2_28_aarch64.whl"
UV_WHEEL_SHA256 = "ee3bca6523ed93c3ae0d1a90c2733be307f5f7cc5287c746214e93a3bae0da13"
UV_WHEEL_SIZE = 17_024_640
UV_WHEEL_URL = (
    "https://files.pythonhosted.org/packages/0d/d1/"
    "1e65e39e182ee7053bd9c7fdb3661660a28c77e2672073e63334a5ef608e/" + UV_WHEEL
)
CERTIFI_PATH = "/opt/aep-dev/.venv/lib/python3.12/site-packages/certifi/cacert.pem"
LOCAL_DOCKER_ENDPOINT = None
CANCEL_GRACE_SECONDS = 2.0
CANCEL_ESCALATION_SECONDS = 0.35
GROUP_QUERY_TIMEOUT = 0.2
_CANCEL_REQUESTED = False
_CANCEL_DELIVERED = False
_SUPERVISING_CHILD = False
MAX_REPORT = 2 * 1024 * 1024
MAX_PROBLEMS = 200
CATEGORIES = frozenset(
    {
        "AssertionError",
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
        "OIDCSetupError",
        "OIDCCleanupError",
        "UsageError",
        "SocketBlockedError",
    }
)
MISSING_INTERFACES = frozenset({"ai_support.oidc_profile", "ai_support.oidc_jwks"})
REQUIRED = {
    "profile": frozenset(
        (
            "tests/unit/test_oidc_profile.py::test_profile_uses_complete_canonical_schema_and_digest",
            "tests/unit/test_oidc_profile.py::test_profile_is_deeply_immutable_and_detached_from_input",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[profile_id]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[client_auth_method]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[id_token_algorithms]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[authorization_response_iss_supported]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[pkce_s256]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[auth_time_max_age]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[metadata_digest]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_each_missing_required_field[client_assertion_algorithm]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[extra-property]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[empty-id]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[long-id]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[uppercase-digest]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[short-digest]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[numeric-digest]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[scalar-algorithms]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[empty-algorithms]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[duplicate-algorithms]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[unsigned-token]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[no-pkce]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[coerced-pkce]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[no-auth-time]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[coerced-auth-time]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_malformed_schema_without_coercion[coerced-issuer-response]",
            "tests/unit/test_oidc_profile.py::test_profile_requires_mapping[null]",
            "tests/unit/test_oidc_profile.py::test_profile_requires_mapping[array]",
            "tests/unit/test_oidc_profile.py::test_profile_requires_mapping[string]",
            "tests/unit/test_oidc_profile.py::test_profile_requires_mapping[number]",
            "tests/unit/test_oidc_profile.py::test_profile_requires_mapping[boolean]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[secret-post]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[outbound-rs256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[outbound-ps256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[outbound-es256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[inbound-ps256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[inbound-es256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[mixed-inbound-ps256]",
            "tests/unit/test_oidc_profile.py::test_schema_valid_but_unqualified_capabilities_remain_disabled[mixed-inbound-es256]",
            "tests/unit/test_oidc_profile.py::test_secret_profile_never_infers_outbound_support_from_inbound_rs256[RS256]",
            "tests/unit/test_oidc_profile.py::test_secret_profile_never_infers_outbound_support_from_inbound_rs256[PS256]",
            "tests/unit/test_oidc_profile.py::test_secret_profile_never_infers_outbound_support_from_inbound_rs256[ES256]",
            "tests/unit/test_oidc_profile.py::test_unqualified_distinct_callback_mixup_fallback_is_disabled",
            "tests/unit/test_oidc_profile.py::test_discovery_uses_existing_exact_issuer_well_known_rule[without-trailing-slash]",
            "tests/unit/test_oidc_profile.py::test_discovery_uses_existing_exact_issuer_well_known_rule[with-trailing-slash]",
            "tests/unit/test_oidc_profile.py::test_endpoint_accepts_only_exact_approved_purpose_url[discovery]",
            "tests/unit/test_oidc_profile.py::test_endpoint_accepts_only_exact_approved_purpose_url[authorization]",
            "tests/unit/test_oidc_profile.py::test_endpoint_accepts_only_exact_approved_purpose_url[token]",
            "tests/unit/test_oidc_profile.py::test_endpoint_accepts_only_exact_approved_purpose_url[jwks]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[empty]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[metadata]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[userinfo]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[uppercase-jwks]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[uppercase-token]",
            "tests/unit/test_oidc_profile.py::test_unknown_endpoint_purposes_fail_closed[null]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[scheme]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[host]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[host-case]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[explicit-default-port]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[port]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[slash]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[path]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[path-encoding]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[query]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[empty-query]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[userinfo]",
            "tests/unit/test_oidc_profile.py::test_endpoint_substitution_is_rejected_without_normalization[fragment]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[http-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[http-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[http-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[http-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[userinfo-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[userinfo-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[userinfo-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[userinfo-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[fragment-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[fragment-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[fragment-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[fragment-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[loopback-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[loopback-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[loopback-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[loopback-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[private-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[private-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[private-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[private-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[linklocal-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[linklocal-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[linklocal-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[linklocal-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-loopback-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-loopback-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-loopback-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-loopback-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-private-issuer]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-private-authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-private-token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_profile_rejects_invalid_or_literal_private_endpoints[ipv6-private-jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_metadata_accepts_exact_digest_independent_of_mapping_order",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[extra]",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[issuer]",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[token]",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[jwks]",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[authorization]",
            "tests/unit/test_oidc_profile.py::test_any_metadata_byte_semantics_drift_rejects_pinned_digest[capability]",
            "tests/unit/test_oidc_profile.py::test_matching_metadata_digest_does_not_override_pinned_relationships[issuer]",
            "tests/unit/test_oidc_profile.py::test_matching_metadata_digest_does_not_override_pinned_relationships[authorization_endpoint]",
            "tests/unit/test_oidc_profile.py::test_matching_metadata_digest_does_not_override_pinned_relationships[token_endpoint]",
            "tests/unit/test_oidc_profile.py::test_matching_metadata_digest_does_not_override_pinned_relationships[jwks_uri]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-code]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-query]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-code-grant]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-basic]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-rs256]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-s256]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-mixup]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[coerced-mixup]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[no-auth-time]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-code]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-query]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-code-grant]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-basic]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-rs256]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-s256]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_qualify_unsupported_metadata[scalar-auth-time]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[response_types_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[response_modes_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[grant_types_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[token_endpoint_auth_methods_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[id_token_signing_alg_values_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[code_challenge_methods_supported]",
            "tests/unit/test_oidc_profile.py::test_matching_digest_cannot_hide_missing_required_metadata_capability[authorization_response_iss_parameter_supported]",
            "tests/unit/test_oidc_profile.py::test_optional_claims_catalog_does_not_invent_max_age_discovery_flag",
            "tests/unit/test_oidc_profile.py::test_metadata_requires_object[null]",
            "tests/unit/test_oidc_profile.py::test_metadata_requires_object[array]",
            "tests/unit/test_oidc_profile.py::test_metadata_requires_object[string]",
            "tests/unit/test_oidc_profile.py::test_metadata_requires_object[number]",
        )
    ),
    "cache": frozenset(
        (
            "tests/unit/test_oidc_jwks.py::test_cache_is_independent_of_authentication_transport_and_profile_modules",
            "tests/unit/test_oidc_jwks.py::test_known_key_is_cached_without_another_callback",
            "tests/unit/test_oidc_jwks.py::test_valid_key_count_boundaries[one]",
            "tests/unit/test_oidc_jwks.py::test_valid_key_count_boundaries[maximum-32]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[null-document]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[array-document]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[string-document]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[missing-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[null-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[object-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[string-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[empty-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[null-key]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[string-key]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[number-key]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[33-keys]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[duplicate-selected-kid]",
            "tests/unit/test_oidc_jwks.py::test_malformed_or_ambiguous_documents_fail_closed[duplicate-kid-different-key-type]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[null]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[number]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[boolean]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[array]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[empty]",
            "tests/unit/test_oidc_jwks.py::test_invalid_requested_kid_rejects_before_fetch[513-characters]",
            "tests/unit/test_oidc_jwks.py::test_valid_requested_kid_is_exact_opaque_identity[512-ascii]",
            "tests/unit/test_oidc_jwks.py::test_valid_requested_kid_is_exact_opaque_identity[512-unicode-characters]",
            "tests/unit/test_oidc_jwks.py::test_valid_requested_kid_is_exact_opaque_identity[spaces-opaque]",
            "tests/unit/test_oidc_jwks.py::test_valid_requested_kid_is_exact_opaque_identity[case-opaque]",
            "tests/unit/test_oidc_jwks.py::test_profile_and_exact_endpoint_both_participate_in_identity",
            "tests/unit/test_oidc_jwks.py::test_singleflight_coalesces_concurrent_same_identity",
            "tests/unit/test_oidc_jwks.py::test_cancelled_waiter_does_not_cancel_fetch_or_allow_second_owner",
            "tests/unit/test_oidc_jwks.py::test_unknown_key_burst_is_bounded_and_rotation_works_after_cooldown",
            "tests/unit/test_oidc_jwks.py::test_cold_unknown_key_burst_retains_one_negative_cooldown_record",
            "tests/unit/test_oidc_jwks.py::test_unknown_key_after_cooldown_still_refreshes_only_once_for_concurrent_burst",
            "tests/unit/test_oidc_jwks.py::test_expiry_at_300_seconds_refreshes_known_key_without_stale_return",
            "tests/unit/test_oidc_jwks.py::test_failed_refresh_cannot_return_stale_evidence_and_preserves_cooldown[unknown-refresh]",
            "tests/unit/test_oidc_jwks.py::test_failed_refresh_cannot_return_stale_evidence_and_preserves_cooldown[ttl-refresh]",
            "tests/unit/test_oidc_jwks.py::test_64_pending_entries_saturate_and_cancelled_waiter_keeps_its_slot",
            "tests/unit/test_oidc_jwks.py::test_identity_churn_cannot_evict_64_unexpired_cooldowns[retained-success]",
            "tests/unit/test_oidc_jwks.py::test_identity_churn_cannot_evict_64_unexpired_cooldowns[negative-cooldown]",
            "tests/unit/test_oidc_jwks.py::test_mixed_pending_failed_and_retained_entries_share_one_64_entry_bound",
            "tests/unit/test_oidc_jwks.py::test_safe_eviction_admits_new_identity_without_resetting_live_cooldown",
            "tests/unit/test_oidc_jwks.py::test_close_reconciles_owned_fetch_even_if_callback_defers_cancellation",
        )
    ),
    "runtime": frozenset(
        (
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[approved-login]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[public-pinning]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[dns-rebinding]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[fresh-private-dns]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[private-address]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[link-local-address]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[reserved-address]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[wrong-tls-identity]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[redirect-discovery]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[redirect-token]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[redirect-jwks]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[whole-deadline]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[response-256k]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[response-over-256k]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[jwks-32]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[jwks-33]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[unknown-key-burst]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[approved-rotation]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[path-substitution]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[port-substitution]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[query-substitution]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[purpose-substitution]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[metadata-digest-drift]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[metadata-capability-drift]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[metadata-endpoint-drift]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[inbound-algorithm-none]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[inbound-algorithm-hs256]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[inbound-algorithm-ps256]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[outbound-private-key-jwt]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[outbound-client-secret-post]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[outbound-assertion-algorithm]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[private-idp-profile]",
            "tests/integration/test_oidc_profile_oracle.py::test_oidc_profile_runtime[cache-close-before-teardown]",
        )
    ),
}
ALL_REQUIRED = frozenset().union(*REQUIRED.values())


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise StageFailure("driver-import", "module-unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(value):
    return hashlib.sha256(value).hexdigest()


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def node_identity(node):
    if node in ALL_REQUIRED:
        return {"test": node}
    return {"test_sha256": digest(str(node).encode())}


def safe_frames(frames):
    result = []
    for row in frames[-8:]:
        if not isinstance(row, dict):
            continue
        path, line = row.get("file"), row.get("line")
        if (
            isinstance(path, str)
            and len(path) < 256
            and re.fullmatch(r"(?:src|tests|tools|deployment)/[A-Za-z0-9_./-]+\.py", path)
            and ".." not in Path(path).parts
            and type(line) is int
            and 0 < line < 1_000_000
        ):
            result.append({"file": path, "line": line})
    return result


def safe_problem(row):
    result = node_identity(row.get("test", ""))
    if sha256(row.get("test_sha256")):
        result = {"test_sha256": row["test_sha256"]}
    for key, allowed in (
        ("phase", {"setup", "call", "teardown", "collection"}),
        ("outcome", {"passed", "failed", "skipped"}),
    ):
        if row.get(key) in allowed:
            result[key] = row[key]
    if row.get("exception") in CATEGORIES:
        result["exception"] = row["exception"]
    if row.get("missing_interface") in MISSING_INTERFACES:
        result["missing_interface"] = row["missing_interface"]
    if row.get("xfail") is True:
        result["xfail"] = True
    if isinstance(row.get("frames"), list):
        result["frames"] = safe_frames(row["frames"])
    return result


def safe_result(value):
    if not isinstance(value, dict):
        return {"status": "unstructured-report"}
    result = {}
    if value.get("status") in {"passed", "failed"}:
        result["status"] = value["status"]
    for key in (
        "mandatory",
        "passed",
        "problem_count",
        "numTotalTests",
        "numPassedTests",
        "numFailedTests",
        "numPendingTests",
        "numTodoTests",
    ):
        if type(value.get(key)) is int and 0 <= value[key] <= 1_000_000:
            result[key] = value[key]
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
        self.directory = Path(tempfile.mkdtemp(prefix="aep-oidc-diagnostics-"))
        self.directory.chmod(0o700)
        self.console = sys.stdout
        self.identity = None
        self.ordinal = 0
        self.first_failure = None

    def record(self, stage, code, *, capture=None, result=None, category=None):
        self.ordinal += 1
        row = {
            "schema": "aep/oidc-validation-stage-v1",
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
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(work / "gitconfig"),
        }
    )
    if LOCAL_DOCKER_ENDPOINT is not None:
        env["DOCKER_HOST"] = LOCAL_DOCKER_ENDPOINT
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
    global _SUPERVISING_CHILD, _CANCEL_DELIVERED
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
                    break
            if cancel_code is not None:
                # Group is quiescent while its leader remains unreaped; now reap.
                process.wait(timeout=CANCEL_ESCALATION_SECONDS)
                code = cancel_code
                completed = True
    finally:
        if process is not None:
            if not completed:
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
    json_report=None,
    extra=None,
    report_kind=None,
    timeout=None,
    json_lines=False,
):
    if _CANCEL_REQUESTED:
        # The outer owner has a five-second cancellation window. Do not start a
        # new detached command while unwinding; external cleanup belongs to the
        # controller once the cancelled fixture can no longer perform it.
        diagnostics.record(stage, 130, category="cleanup-deferred-after-cancellation")
        raise StageFailure(stage, "cleanup-deferred-after-cancellation")
    if json_report is not None and os.path.lexists(json_report):
        diagnostics.record(stage, 1, category="stale-report")
        raise StageFailure(stage, "stale-report")
    try:
        code, output, captured, exceeded = capture_process(
            argv, root, environment(root, work, extra), timeout=timeout
        )
    except (OSError, TimeoutError, subprocess.SubprocessError):
        diagnostics.record(stage, 1, category="process-unavailable-or-timeout")
        raise StageFailure(stage, "process-unavailable-or-timeout") from None
    # Cancellation owns the first failure even if teardown emitted partial JSON.
    if code in {124, 130}:
        category = "cancelled" if code == 130 else "process-timeout"
        diagnostics.record(stage, code, capture=captured, category=category)
        raise StageFailure(stage, category)
    value = None
    category = (
        "command-passed"
        if code == 0
        else "process-timeout"
        if code == 124
        else "cancelled"
        if code == 130
        else "command-failed"
    )
    if json_output:
        try:
            if exceeded:
                raise ValueError
            if json_report is not None:
                reader = load_module(
                    root.parent / "tools/foundation-validation/check.py", "oidc_web_report"
                )
                value = reader.read_web_report(json_report)
            else:
                value = (
                    [json.loads(line) for line in output.splitlines()]
                    if json_lines
                    else json.loads(output)
                )
            if report_kind == "pytest":
                if (
                    not isinstance(value, dict)
                    or value.get("status") != "passed"
                    or type(value.get("passed")) is not int
                    or value["passed"] < 1
                    or value.get("problems")
                    or value.get("missing")
                    or any(
                        value.get(key)
                        for key in (
                            "M-19-missing-proof",
                            "TEN-01-missing-proof",
                            "TEN-02-missing-proof",
                        )
                    )
                ):
                    code = code or 1
                    category = "oracle-proof-failed"
            elif report_kind == "web" and (
                not value.get("success")
                or value.get("numTotalTests", 0) < 1
                or value.get("numPassedTests") != value.get("numTotalTests")
                or any(
                    value.get(key) for key in ("numFailedTests", "numPendingTests", "numTodoTests")
                )
            ):
                code = code or 1
                category = "oracle-proof-failed"
        except (OSError, ValueError, TypeError, RecursionError):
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
            self.problems = []
            self.details = {}
            self.problem_count = 0

        def pytest_runtest_makereport(self, item, call):
            if call.excinfo is None:
                return
            error = call.excinfo.value
            row = {"exception": type(error).__name__, "frames": []}
            if isinstance(error, ModuleNotFoundError) and error.name in MISSING_INTERFACES:
                row["missing_interface"] = error.name
            for entry in call.excinfo.traceback:
                try:
                    relative = Path(str(entry.path)).resolve().relative_to(PROJECT)
                except ValueError:
                    continue
                row["frames"].append({"file": relative.as_posix(), "line": entry.lineno + 1})
            self.details[(item.nodeid, call.when)] = row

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
                            }
                        )
                    )

    observer = Report()
    args = ["-p", "no:cacheprovider", *selected]
    if mode == "cache":
        args += ["--allow-unix-socket"]
    if mode == "runtime":
        args += ["-m", "external", "--run-external"]
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        status = pytest.main(args, plugins=[observer])
    missing = sorted(required - observer.passed)
    valid = status == 0 and not missing and observer.problem_count == 0
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "mandatory": len(required),
                "passed": len(observer.passed),
                "missing": missing,
                "problem_count": observer.problem_count,
                "problems": observer.problems,
            }
        )
    )
    return 0 if valid else 1


def native_test_environment():
    """Transport one explicit local prerequisite; native consumers verify its pin."""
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


def inherited(root, diagnostics, work):
    """Compose the inherited validators without main() or a second Git snapshot."""
    native_environment = native_test_environment()
    access = load_module(root / "tools/project-access-validation/check.py", "oidc_access_gate")
    foundation = access.foundation
    original_run = foundation.run
    original_web_inventory = foundation.web_inventory

    def run(directory, name, argv, **kwargs):
        if name == "backend-independent-oracle":
            argv = [
                str(root / "tools/project-access-validation/check.py")
                if value == str(root / "tools/foundation-validation/check.py")
                else value
                for value in argv
            ]
            # Asyncio's local wakeup socket is required; network denial remains.
            argv += ["--allow-unix-socket"]
            # Capture before the enclosing environment is sanitized, and pass
            # only to the command whose native tests require this pinned tool.
            kwargs["extra"] = {**kwargs.get("extra", {}), **native_environment}
        kind = "pytest" if name.endswith("independent-oracle") else None
        if name == "web-independent-oracle":
            kind = "web"
        return command(
            directory, "inherited-" + name, argv, diagnostics, work, report_kind=kind, **kwargs
        )

    def web_inventory(directory):
        # Preserve the complete inherited inventory validation, emit only a hash.
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            original_web_inventory(directory)
        output = captured.getvalue().encode()
        diagnostics.record(
            "inherited-web-runtime-inventory",
            0,
            capture={"stdout_bytes": len(output), "stdout_sha256": digest(output)},
            category="inventory-passed",
        )

    foundation.run, foundation.web_inventory = run, web_inventory
    original_environment = dict(os.environ)
    isolated_environment = environment(root, work)
    os.environ.clear()
    os.environ.update(isolated_environment)
    try:
        with (
            open(os.devnull, "w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            foundation.validate(root, "all")
        python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
        for gate in ("domain", "tenancy", "project-access"):
            for name, args in (
                ("lint", ["ruff", "check"]),
                ("format", ["ruff", "format", "--check"]),
            ):
                run(
                    root,
                    gate + "-driver-" + name,
                    [*python, *args, "tools/" + gate + "-validation"],
                )
    finally:
        foundation.run, foundation.web_inventory = original_run, original_web_inventory
        os.environ.clear()
        os.environ.update(original_environment)


def download_uv(context, diagnostics):
    path = context / UV_WHEEL
    checksum = hashlib.sha256()
    size = 0
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(UV_WHEEL_URL, timeout=60) as response, path.open("xb") as stream:
            path.chmod(0o600)
            if response.geturl() != UV_WHEEL_URL:
                raise ValueError
            while chunk := response.read(65536):
                size += len(chunk)
                if size > UV_WHEEL_SIZE:
                    raise ValueError
                stream.write(chunk)
                checksum.update(chunk)
        if size != UV_WHEEL_SIZE or checksum.hexdigest() != UV_WHEEL_SHA256:
            raise ValueError
    except (OSError, ValueError):
        diagnostics.record("runtime-uv-bootstrap", 1, category="artifact-verification-failed")
        raise StageFailure("runtime-uv-bootstrap", "artifact-verification-failed") from None
    diagnostics.record(
        "runtime-uv-bootstrap",
        0,
        capture={"artifact_bytes": size, "artifact_sha256": checksum.hexdigest()},
        category="artifact-verified",
    )


def local_docker(root, diagnostics, work):
    global LOCAL_DOCKER_ENDPOINT
    contexts = command(
        root,
        "runtime-local-daemon-preflight",
        ["docker", "context", "inspect"],
        diagnostics,
        work,
        json_output=True,
        timeout=60,
    )
    if not isinstance(contexts, list) or len(contexts) != 1 or not isinstance(contexts[0], dict):
        raise StageFailure("runtime-local-daemon-preflight", "local-daemon-unverified")
    endpoint = contexts[0].get("Endpoints", {}).get("docker", {}).get("Host")
    if not isinstance(endpoint, str):
        raise StageFailure("runtime-local-daemon-preflight", "local-daemon-unverified")
    parsed = urllib.parse.urlsplit(endpoint)
    if (
        parsed.scheme != "unix"
        or parsed.netloc
        or parsed.query
        or parsed.fragment
        or not Path(parsed.path).is_absolute()
        or not stat.S_ISSOCK(os.stat(parsed.path).st_mode)
    ):
        raise StageFailure("runtime-local-daemon-preflight", "local-daemon-unverified")
    LOCAL_DOCKER_ENDPOINT = endpoint
    diagnostics.record(
        "runtime-local-daemon-bound",
        0,
        capture={"endpoint_sha256": digest(endpoint.encode()), "local_unix": True},
        category="local-daemon-verified",
    )


def inspect_image(root, ref, diagnostics, work, stage):
    value = command(
        root,
        stage,
        ["docker", "image", "inspect", ref],
        diagnostics,
        work,
        json_output=True,
        timeout=60,
    )
    if (
        not isinstance(value, list)
        or len(value) != 1
        or not isinstance(value[0], dict)
        or value[0].get("Architecture") != "arm64"
        or value[0].get("Os") != "linux"
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", value[0].get("Id", ""))
    ):
        raise StageFailure(stage, "image-identity-unverified")
    return value[0]


def build_runtime(root, context, manifest, diagnostics, work):
    base = inspect_image(root, BASE_IMAGE, diagnostics, work, "runtime-base-image")
    if BASE_IMAGE not in base.get("RepoDigests", []):
        raise StageFailure("runtime-base-image", "pinned-base-not-installed")
    project = context / "project"
    project.mkdir(mode=0o700)
    for row in manifest:
        relative = Path(row["relative"])
        destination = project / relative
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        content = (root / relative).read_bytes()
        if digest(content) != row["sha256"]:
            raise StageFailure("runtime-build-context", "source-drift")
        destination.write_bytes(content)
        destination.chmod(row["mode"])
    download_uv(context, diagnostics)
    labels = {
        "aep.oidc.source-manifest-sha256": diagnostics.identity["source_manifest_sha256"],
        "aep.oidc.application-lock-sha256": diagnostics.identity["application_lock_sha256"],
        "aep.oidc.deployment-lock-sha256": diagnostics.identity["deployment_lock_sha256"],
        "aep.oidc.certifi-path": CERTIFI_PATH,
        "aep.oidc.owner-sha256": diagnostics.identity["instance_sha256"],
        "aep.oidc.uv-artifact-sha256": UV_WHEEL_SHA256,
    }
    preflight = context / "verify-runtime.py"
    preflight.write_text("""import importlib.metadata
import sys
import tomllib
from pathlib import Path
from packaging.requirements import Requirement
sys.path[:0] = ["/project/src", "/project/deployment/src"]
from aep_deployment.domain_storage import provision_domain_databases
from aep_deployment.foundation import seed_identity_fixture
import ai_support.auth
import ai_support.security
project = tomllib.loads(Path("/project/deployment/pyproject.toml").read_text())
locked = tomllib.loads(Path("/project/deployment/uv.lock").read_text())
versions = {row["name"]: row["version"] for row in locked["package"] if "version" in row}
for text in project["project"]["dependencies"]:
    dependency = Requirement(text)
    assert importlib.metadata.version(dependency.name) == versions[dependency.name]
""")
    preflight.chmod(0o600)
    dockerfile = context / "Dockerfile"
    dockerfile.write_text(f"""FROM {BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 UV_NO_PROGRESS=1 UV_PYTHON_DOWNLOADS=never
ENV PATH="/opt/aep-dev/.venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin"
COPY {UV_WHEEL} /tmp/{UV_WHEEL}
RUN python -m pip install --no-index --no-deps /tmp/{UV_WHEEL} && rm /tmp/{UV_WHEEL}
COPY project /project
WORKDIR /project
RUN UV_PROJECT_ENVIRONMENT=/opt/aep-dev/.venv uv sync --frozen --python /usr/local/bin/python --group dev --no-install-project
RUN UV_PROJECT_ENVIRONMENT=/opt/aep-dev/.venv uv sync --frozen --python /usr/local/bin/python --group dev --no-build-isolation
WORKDIR /project/deployment
RUN UV_PROJECT_ENVIRONMENT=/opt/aep-deployment/.venv uv sync --frozen --python /usr/local/bin/python --group dev --no-install-project
RUN UV_PROJECT_ENVIRONMENT=/opt/aep-deployment/.venv uv sync --frozen --python /usr/local/bin/python --group dev --no-build-isolation
WORKDIR /project
COPY verify-runtime.py /tmp/verify-runtime.py
RUN /opt/aep-dev/.venv/bin/python /tmp/verify-runtime.py && rm /tmp/verify-runtime.py
RUN /opt/aep-dev/.venv/bin/python -c 'import certifi; assert certifi.where() == "{CERTIFI_PATH}"'
""")
    dockerfile.chmod(0o600)
    iidfile = context / "image-id"
    argv = ["docker", "build", "--pull=false", "--platform=linux/arm64", "--iidfile", str(iidfile)]
    for name, value in labels.items():
        argv.extend(["--label", name + "=" + value])
    argv.append(str(context))
    command(root, "runtime-image-build", argv, diagnostics, work)
    image_id = iidfile.read_text().strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise StageFailure("runtime-image-build", "immutable-image-id-missing")
    inspected = inspect_image(root, image_id, diagnostics, work, "runtime-image-attestation")
    actual = inspected.get("Config", {}).get("Labels", {})
    if inspected["Id"] != image_id or any(
        actual.get(name) != value for name, value in labels.items()
    ):
        raise StageFailure("runtime-image-attestation", "image-label-mismatch")
    diagnostics.identity["runtime_image_id"] = image_id
    diagnostics.record("runtime-image-frozen", 0, category="image-identity-verified")
    return image_id


def cleanup_image(root, image_id, diagnostics, work):
    inspected = inspect_image(root, image_id, diagnostics, work, "runtime-image-cleanup-owner")
    if (
        inspected.get("Config", {}).get("Labels", {}).get("aep.oidc.owner-sha256")
        != diagnostics.identity["instance_sha256"]
    ):
        raise StageFailure("runtime-image-cleanup-owner", "cleanup-ownership-unverified")
    command(
        root,
        "runtime-image-remove",
        ["docker", "image", "rm", image_id],
        diagnostics,
        work,
        timeout=60,
    )
    value = command(
        root,
        "runtime-image-cleanup-verify",
        [
            "docker",
            "image",
            "ls",
            "--all",
            "--no-trunc",
            "--filter",
            "label=aep.oidc.owner-sha256=" + diagnostics.identity["instance_sha256"],
            "--format",
            "{{json .ID}}",
        ],
        diagnostics,
        work,
        timeout=60,
        json_output=True,
        json_lines=True,
    )
    if (
        not isinstance(value, list)
        or any(
            not isinstance(item, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", item)
            for item in value
        )
        or image_id in value
    ):
        raise StageFailure("runtime-image-cleanup-verify", "cleanup-failed")
    diagnostics.record("runtime-image-cleanup", 0, category="owned-image-removed")


def verify_snapshot(root, manifest):
    reader = load_module(root / "tools/foundation-validation/check.py", "oidc_snapshot_reader")
    for row in manifest:
        content, mode = reader.candidate_file(root, Path(row["relative"]))
        if digest(content) != row["sha256"] or mode != row["mode"]:
            raise StageFailure("snapshot-stability", "snapshot-content-drift")


def validate(root, mode, manifest, diagnostics, work):
    python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    command(
        root,
        "frozen-python-environment",
        ["uv", "sync", "--frozen", "--python", "3.12", "--group", "dev"],
        diagnostics,
        work,
    )
    focused = ("profile", "cache") if mode in {"components", "all"} else (mode,)
    for component in focused:
        command(
            root,
            component + "-independent-oracle",
            [
                *python,
                "python",
                "-B",
                str(root / "tools/oidc-profile-validation/check.py"),
                "_pytest",
                component,
            ],
            diagnostics,
            work,
            json_output=True,
            report_kind="pytest",
        )
        product = "src/ai_support/oidc_" + ("profile" if component == "profile" else "jwks") + ".py"
        test = "tests/unit/test_oidc_" + ("profile" if component == "profile" else "jwks") + ".py"
        checked = [product, test, "tools/oidc-profile-validation/check.py"]
        for stage, args in (
            ("lint", ["ruff", "check", "--no-cache"]),
            ("format", ["ruff", "format", "--check", "--no-cache"]),
        ):
            command(root, component + "-" + stage, [*python, *args, *checked], diagnostics, work)
        command(
            root,
            component + "-types",
            [*python, "mypy", "--follow-imports=silent", product],
            diagnostics,
            work,
        )
    if mode != "all":
        return
    local_docker(root, diagnostics, work)
    inherited(root, diagnostics, work)
    image_id = None
    context = work / "build-context"
    try:
        context.mkdir(mode=0o700)
        image_id = build_runtime(root, context, manifest, diagnostics, work)
        verify_snapshot(root, manifest)
        command(
            root,
            "oidc-real-network-oracle",
            [
                *python,
                "python",
                "-B",
                str(root / "tools/oidc-profile-validation/check.py"),
                "_pytest",
                "runtime",
            ],
            diagnostics,
            work,
            json_output=True,
            report_kind="pytest",
            extra={
                "AEP_OIDC_RUNTIME_IMAGE": image_id,
                "AEP_OIDC_SOURCE_MANIFEST_SHA256": diagnostics.identity["source_manifest_sha256"],
                "AEP_OIDC_DIAGNOSTICS_DIR": str(diagnostics.directory),
            },
        )
        verify_snapshot(root, manifest)
    except StageFailure as error:
        diagnostics.record(error.stage, 1, category=error.category)
        raise
    finally:
        active_error = sys.exc_info()[0] is not None
        try:
            if image_id is None and (context / "image-id").is_file():
                recorded = (context / "image-id").read_text().strip()
                if re.fullmatch(r"sha256:[0-9a-f]{64}", recorded):
                    image_id = recorded
            if image_id is None and context.exists():
                owned = command(
                    root,
                    "runtime-image-cleanup-discover",
                    [
                        "docker",
                        "image",
                        "ls",
                        "--all",
                        "--no-trunc",
                        "--filter",
                        "label=aep.oidc.owner-sha256=" + diagnostics.identity["instance_sha256"],
                        "--format",
                        "{{json .ID}}",
                    ],
                    diagnostics,
                    work,
                    timeout=60,
                    json_output=True,
                    json_lines=True,
                )
                if (
                    not isinstance(owned, list)
                    or len(owned) > 1
                    or any(
                        not isinstance(item, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", item)
                        for item in owned
                    )
                ):
                    raise StageFailure(
                        "runtime-image-cleanup-discover", "cleanup-ownership-unverified"
                    )
                image_id = owned[0] if owned else None
            if image_id is not None:
                cleanup_image(root, image_id, diagnostics, work)
        except (StageFailure, OSError):
            diagnostics.record("runtime-image-cleanup", 1, category="cleanup-failed")
            if not active_error:
                raise StageFailure("runtime-image-cleanup", "cleanup-failed") from None


def retain_cancellation_lease(work, diagnostics):
    """Keep exact owned paths privately for controller cleanup; never print them."""
    lease = {
        "schema": "aep/oidc-cancellation-lease-v1",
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
        "oidc-snapshot-cleanup",
        130,
        capture={"lease_sha256": digest(content)},
        category="cleanup-deferred-after-cancellation",
    )


def snapshot(mode, diagnostics):
    reader = load_module(PROJECT / "tools/foundation-validation/check.py", "oidc_source_reader")
    common = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=PROJECT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()
    source = Path(common).resolve()
    scope = PROJECT.relative_to(source)
    listed = reader.candidate_files(source, scope)
    work = Path(tempfile.mkdtemp(prefix="aep-oidc-snapshot-"))
    work.chmod(0o700)
    root = work / "project"
    root.mkdir(mode=0o700)
    manifest = []
    try:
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

        def unchanged():
            if reader.candidate_files(source, scope) != listed:
                raise StageFailure("candidate-stability", "candidate-inventory-drift")
            for row, relative in zip(manifest, listed, strict=True):
                content, mode_bits = reader.candidate_file(source, relative)
                if digest(content) != row["sha256"] or mode_bits != row["mode"]:
                    raise StageFailure("candidate-stability", "candidate-content-drift")

        unchanged()
        diagnostics.identity = {
            "files": len(manifest),
            "source_manifest_sha256": digest(json.dumps(manifest, sort_keys=True).encode()),
            "application_lock_sha256": digest((root / "uv.lock").read_bytes()),
            "deployment_lock_sha256": digest((root / "deployment/uv.lock").read_bytes()),
            "instance_sha256": digest(os.fsencode(work)),
        }
        diagnostics.record("oidc-candidate-frozen", 0, category="snapshot-frozen")
        validate(root, mode, manifest, diagnostics, work)
        unchanged()
        diagnostics.record("candidate-stability", 0, category="candidate-unchanged")
    except StageFailure as error:
        diagnostics.record(error.stage, 1, category=error.category)
        raise
    except (Exception, KeyboardInterrupt) as error:
        diagnostics.record(
            "oidc-driver",
            1,
            category="cancelled" if isinstance(error, KeyboardInterrupt) else "driver-failed",
        )
        raise
    finally:
        active_error = sys.exc_info()[0] is not None
        if _CANCEL_REQUESTED:
            # Detached daemon resources may still bind this tree. Preserve it and
            # its image/source identity until the controller reconciles ownership.
            retain_cancellation_lease(work, diagnostics)
        else:
            try:
                shutil.rmtree(work)
                if work.exists():
                    raise OSError
            except OSError:
                diagnostics.record("oidc-snapshot-cleanup", 1, category="cleanup-failed")
                if not active_error:
                    raise StageFailure("oidc-snapshot-cleanup", "cleanup-failed") from None
            else:
                diagnostics.record("oidc-snapshot-cleanup", 0, category="cleanup-passed")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "_pytest" and sys.argv[2] in REQUIRED:
        try:
            return pytest_report(sys.argv[2])
        except (Exception, KeyboardInterrupt):
            print(
                json.dumps(
                    {
                        "status": "failed",
                        "category": "cancelled" if _CANCEL_REQUESTED else "driver-failed",
                        "passed": 0,
                        "problem_count": 1,
                        "problems": [{"phase": "collection", "outcome": "failed"}],
                    }
                )
            )
            return 1
    if len(sys.argv) != 2 or sys.argv[1] not in {"profile", "cache", "components", "all"}:
        print("usage: check.py profile|cache|components|all", file=sys.stderr)
        return 2
    os.umask(0o077)
    diagnostics = Diagnostics()
    try:
        snapshot(sys.argv[1], diagnostics)
    except StageFailure as error:
        diagnostics.record(error.stage, 1, category=error.category)
        return 1
    except (Exception, KeyboardInterrupt) as error:
        category = "cancelled" if isinstance(error, KeyboardInterrupt) else "driver-failed"
        diagnostics.record("oidc-driver", 1, category=category)
        return 1
    diagnostics.record("oidc-" + sys.argv[1] + "-conformance", 0, category="conformance-passed")
    return 0


def entrypoint():
    with cancellation_signals():
        try:
            result = main()
        except KeyboardInterrupt:
            print(json.dumps({"status": "failed", "category": "cancelled"}))
            result = 130
        return 130 if _CANCEL_REQUESTED else result


if __name__ == "__main__":
    raise SystemExit(entrypoint())
