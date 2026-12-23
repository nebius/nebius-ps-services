"""PC-05 service correspondence using synthetic, detached inputs."""

import hashlib
from dataclasses import replace

import pytest
from tests.unit.test_prompt_cache_policy import digest, rebind, trial

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.service_cache_bindings import (
    ServiceCacheInputs,
    recheck_service_cache,
    resolve_service_cache,
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def setup_call(purpose="routing"):
    case = purpose == "routing"
    value = trial("openai_30m", "openai_bypass")
    profile = value["profile"]
    profile.update(service_purposes=[purpose], service_cache_policy=value["effective_policy"])
    rebind(value)
    binding = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "principal_id": "service",
        "audience_id": "readers",
        "recovery_generation": "first",
        "admission_id": "admit",
        "owner_binding_id": "service-owner",
        "policy_digest": "1" * 64,
        "authority_domain": "application" if case else "knowledge",
        "owner": (
            {
                "kind": "case",
                "case_id": "case",
                "run_id": "run",
                "generation": 2,
                "objective_revision": 3,
            }
            if case
            else {"kind": "job", "job_id": "job", "scope_id": "scope"}
        ),
    }
    request = {
        "binding": binding,
        "request_id": "request",
        "reservation_id": "reservation",
        "purpose": purpose,
        "model_profile_id": profile["profile_id"],
        "input_digest": "2" * 64,
        "input_manifest_id": "manifest",
        "payload_artifact_id": "payload",
        "output_limit": {"kind": "generated_tokens", "max_output_tokens": 100},
        "deadline": "2030-04-01T12:00:00Z",
    }
    prepared = b'{ "input": "synthetic" }'
    return request, value, prepared


def inputs(request, value, prepared, *, absence=False):
    rebind(value)
    return ServiceCacheInputs(
        authority_domain=request["binding"]["authority_domain"],
        current_authorized=True,
        approved_request_sha256=digest(request),
        approved_prepared_sha256=sha(prepared),
        profile=canonical_json(value["profile"]),
        wire=canonical_json(value["wire"]),
        serializer_digest=value["serializer_digest"],
        observations=canonical_json(value["observations"]),
        absence_verified=absence,
    )


def admit(request, value, prepared, **options):
    return resolve_service_cache(
        request=canonical_json(request),
        prepared=prepared,
        current=inputs(request, value, prepared, **options),
    )


def replay(request, value, prepared, original, prior, **options):
    return recheck_service_cache(
        request=canonical_json(request),
        prepared=prepared,
        current=inputs(request, value, prepared, **options),
        admitted_profile=prior,
        admission=original,
        admitted_sha256=sha(original),
    )


@pytest.mark.parametrize("purpose", ["routing", "extraction"])
def test_pin_binds_the_whole_request_and_native_bytes(purpose):
    request, value, prepared = setup_call(purpose)
    raw = admit(request, value, prepared)
    data = strict_json(raw)
    ContractRegistry().validate("ServiceModelCacheAdmission", data)
    assert data == {
        **{
            name: request[name]
            for name in (
                "binding",
                "model_profile_id",
                "request_id",
                "reservation_id",
                "input_digest",
            )
        },
        "request_digest": digest(request),
        "profile_digest": digest(value["profile"]),
        "prepared_request_digest": sha(prepared),
        "caching": {
            "selection_source": "service_profile",
            "option": value["observations"]["openai_30m"]["option"],
            "policy_digest": digest(value["effective_policy"]),
            "capability_digest": value["profile"]["cache_capabilities"]["capability_digest"],
        },
    }
    assert replay(request, value, prepared, raw, canonical_json(value["profile"])) == raw


def test_default_change_cannot_rewrite_admitted_work_but_revocation_fences():
    request, value, prepared = setup_call()
    original = admit(request, value, prepared)
    prior = canonical_json(value["profile"])
    value["effective_policy"]["default_option_id"] = "openai_bypass"
    assert replay(request, value, prepared, original, prior) == original
    assert (
        strict_json(admit(request, value, prepared))["caching"]["option"]["option_id"]
        == "openai_bypass"
    )
    value["effective_policy"]["allowed_option_ids"] = ["openai_bypass"]
    del value["observations"]["openai_30m"]
    with pytest.raises(ValueError):
        replay(request, value, prepared, original, prior)


def test_approved_body_is_byte_exact():
    request, value, prepared = setup_call()
    with pytest.raises(ValueError):
        resolve_service_cache(
            request=canonical_json(request),
            prepared=prepared + b" ",
            current=inputs(request, value, prepared),
        )


def test_detached_request_cannot_replace_approval():
    request, value, prepared = setup_call()
    current = inputs(request, value, prepared)
    with pytest.raises(ValueError):
        resolve_service_cache(
            request=canonical_json(request),
            prepared=prepared,
            current=replace(current, approved_request_sha256="a" * 64),
        )


def no_cache(purpose):
    request, value, prepared = setup_call(purpose)
    profile = value["profile"]
    profile["service_cache_policy"] = None
    value["observations"] = {}
    cap = profile["cache_capabilities"]
    cap.update(
        state="not_applicable",
        provider_behavior="none",
        cache_scope="none",
        options=[],
        disable_supported=False,
        qualification_record_id=None,
        max_retention_seconds=None,
        minimum_prefix_tokens=None,
    )
    if purpose == "embedding":
        request["output_limit"] = {"kind": "embedding_vectors", "max_vectors": 2, "dimensions": 100}
        value["wire"]["protocol"] = profile["protocol"] = "embeddings"
    if purpose == "scoring":
        request["binding"].update(
            authority_domain="application",
            owner={"kind": "run", "run_id": "run", "objective_revision": 1},
        )
        request["output_limit"] = {
            "kind": "typed_scores",
            "max_questions": 1,
            "max_labels_per_question": 2,
        }
        value["wire"]["protocol"] = profile["protocol"] = "typed_scoring"
    return request, value, prepared


@pytest.mark.parametrize("purpose", ["routing", "embedding", "extraction"])
def test_verified_absence_retains_null_and_requires_current_evidence(purpose):
    request, value, body = no_cache(purpose)
    original = admit(request, value, body, absence=True)
    prior = canonical_json(value["profile"])
    assert strict_json(original)["caching"] is None
    assert original == replay(request, value, body, original, prior, absence=True)
    with pytest.raises(ValueError):
        replay(request, value, body, original, prior, absence=False)


def test_scoring_requires_its_own_run_binding():
    request, value, body = no_cache("scoring")
    with pytest.raises(ValueError):
        admit(request, value, body, absence=True)


@pytest.mark.parametrize(
    "field",
    [
        "principal_id",
        "owner_binding_id",
        "tenant_id",
        "application_project_id",
        "admission_id",
        "recovery_generation",
        "policy_digest",
        "audience_id",
        "authority_domain",
        "owner",
    ],
)
def test_no_owner_or_admission_substitution_even_with_fresh_approvals(field):
    request, value, body = setup_call("extraction")
    original = admit(request, value, body)
    if field == "owner":
        request["binding"][field]["scope_id"] = "replacement"
    elif field == "authority_domain":
        request["binding"][field] = "memory"
    else:
        request["binding"][field] = "a" * 64
    ContractRegistry().validate("ServiceModelRequest", request)
    with pytest.raises(ValueError):
        replay(request, value, body, original, canonical_json(value["profile"]))


@pytest.mark.parametrize(
    "field",
    [
        "input_digest",
        "input_manifest_id",
        "payload_artifact_id",
        "request_id",
        "reservation_id",
        "deadline",
        "output_limit",
    ],
)
def test_no_request_substitution_even_with_fresh_approvals(field):
    request, value, body = setup_call()
    original = admit(request, value, body)
    if field == "deadline":
        request[field] = "2030-04-01T12:00:01Z"
    elif field == "output_limit":
        request[field]["max_output_tokens"] += 1
    else:
        request[field] = "f" * 64
    ContractRegistry().validate("ServiceModelRequest", request)
    with pytest.raises(ValueError):
        replay(request, value, body, original, canonical_json(value["profile"]))


@pytest.mark.parametrize(
    "bad",
    [
        "caller_cache",
        "profile",
        "serializer",
        "wire",
        "active",
        "qualified",
        "native",
        "output",
        "retention",
        "authority",
        "empty",
        "oversize",
        "not_service",
        "binding",
        "model",
        "purpose",
        "missing_policy",
        "private_request",
        "missing_option",
        "changed_option",
        "forged_absence",
    ],
)
def test_unqualified_or_unbound_service_request_fails(bad):
    request, value, body = setup_call()
    profile = value["profile"]
    observed = value["observations"]["openai_30m"]
    if bad == "caller_cache":
        request["caching"] = None
    if bad == "profile":
        profile["profile_id"] = "foreign"
    if bad == "serializer":
        value["serializer_digest"] = "d" * 64
    if bad == "wire":
        value["wire"]["wire_contract_id"] = "different"
    if bad == "active":
        observed["current_authorized"] = False
    if bad == "qualified":
        observed["qualification_verified"] = False
    if bad == "native":
        observed["native_fields"] = {"foreign": True}
    if bad == "output":
        request["output_limit"]["max_output_tokens"] = profile["max_output_tokens"] + 1
    if bad == "retention":
        profile["service_cache_policy"]["max_retention_seconds"] = 1
    if bad == "authority":
        request["binding"]["authority_domain"] = "knowledge"
    if bad == "empty":
        body = b""
    if bad == "oversize":
        body = b"a" * (value["wire"]["max_request_bytes"] + 1)
    if bad == "not_service":
        profile.update(service_purposes=[], service_cache_policy=None)
    if bad == "binding":
        request["binding"]["policy_digest"] += "\n"
    if bad == "model":
        request["model_profile_id"] = "another"
    if bad == "purpose":
        request["purpose"] = "extraction"
    if bad == "missing_policy":
        profile["service_cache_policy"] = None
    if bad == "private_request":
        request["binding"]["task_id"] = "task"
    if bad == "missing_option":
        del value["observations"]["openai_bypass"]
    if bad == "changed_option":
        observed["option"]["label"] = "changed"
    with pytest.raises(ValueError, match="^Service cache binding rejected$"):
        admit(request, value, body, absence=bad == "forged_absence")


@pytest.mark.parametrize(
    "bad",
    ["wrong_type", "raw", "request", "list", "body", "approval", "observations", "wire", "missing"],
)
def test_only_canonical_owner_records(bad):
    request, value, body = setup_call()
    owner = inputs(request, value, body)
    raw = canonical_json(request)
    if bad == "wrong_type":
        owner = None
    if bad == "raw":
        raw = bytearray(raw)
    if bad == "request":
        raw += b" "
    if bad == "list":
        raw = b"[]"
    if bad == "body":
        body = bytearray(body)
    if bad == "approval":
        owner = replace(owner, approved_prepared_sha256="d" * 64)
    if bad == "observations":
        owner = replace(owner, observations=b'{"key":1,"key":2}')
    if bad == "wire":
        owner = replace(owner, wire=b"null")
    if bad == "missing":
        owner = replace(owner, profile=b"{}")
    with pytest.raises(ValueError, match="^Service cache binding rejected$"):
        resolve_service_cache(request=raw, prepared=body, current=owner)


@pytest.mark.parametrize(
    "bad",
    ["record", "original", "profile", "approval", "replaced", "changed_provider", "body", "stale"],
)
def test_recheck_retains_original_record_and_model_identity(bad):
    request, value, body = setup_call()
    raw = admit(request, value, body)
    prior = canonical_json(value["profile"])
    approved = sha(raw)
    if bad == "record":
        raw = bytearray(raw)
    if bad == "original":
        prior = b"{}"
    if bad == "profile":
        prior += b" "
    if bad == "approval":
        approved = "0" * 64
    if bad == "replaced":
        record = strict_json(raw)
        record["caching"]["selection_source"] = "configuration"
        raw = canonical_json(record)
        approved = sha(raw)
    if bad == "changed_provider":
        value["profile"]["model_id"] = "another"
    if bad == "body":
        body += b" "
    if bad == "stale":
        value["effective_policy"]["max_retention_seconds"] = 0
    with pytest.raises(ValueError, match="^Service cache binding rejected$"):
        recheck_service_cache(
            request=canonical_json(request),
            prepared=body,
            admitted_profile=prior,
            current=inputs(request, value, body),
            admission=raw,
            admitted_sha256=approved,
        )


@pytest.mark.parametrize(
    "restriction",
    [
        {"provider_caching_allowed": False},
        {"allowed_cache_scopes": ["customer"]},
        {"max_retention_seconds": 1},
        {"allowed_option_ids": ["openai_30m", "unknown"]},
    ],
)
def test_more_permissive_current_policy_cannot_repair_invalid_original(restriction):
    request, value, body = setup_call()
    record = strict_json(admit(request, value, body))
    prior = strict_json(canonical_json(value["profile"]))
    prior["service_cache_policy"].update(restriction)
    ContractRegistry().validate("ModelProfile", prior)
    record["profile_digest"] = digest(prior)
    record["caching"]["policy_digest"] = digest(prior["service_cache_policy"])
    with pytest.raises(ValueError):
        replay(request, value, body, canonical_json(record), canonical_json(prior))


def test_valid_narrowing_can_drop_an_unused_option():
    request, value, body = setup_call()
    record = admit(request, value, body)
    prior = canonical_json(value["profile"])
    value["effective_policy"]["allowed_option_ids"] = ["openai_30m"]
    del value["observations"]["openai_bypass"]
    assert replay(request, value, body, record, prior) == record


def test_recheck_cannot_use_historical_bypass_if_capability_precluded_it():
    request, value, body = setup_call()
    profile = value["profile"]
    profile["cache_capabilities"]["disable_supported"] = False
    value["effective_policy"]["allowed_option_ids"] = ["openai_30m"]
    del value["observations"]["openai_bypass"]
    record = strict_json(admit(request, value, body))
    prior = strict_json(canonical_json(profile))
    prior["service_cache_policy"]["allowed_option_ids"].append("openai_bypass")
    record["profile_digest"] = digest(prior)
    record["caching"]["policy_digest"] = digest(prior["service_cache_policy"])
    with pytest.raises(ValueError):
        replay(request, value, body, canonical_json(record), canonical_json(prior))


def test_memory_job_uses_explicitly_supported_bypass_without_a_run():
    request, value, body = setup_call("extraction")
    request["binding"]["authority_domain"] = "memory"
    value["effective_policy"].update(
        allowed_option_ids=["openai_bypass"],
        default_option_id="openai_bypass",
        provider_caching_allowed=False,
    )
    del value["observations"]["openai_30m"]
    raw = admit(request, value, body)
    record = strict_json(raw)
    assert record["caching"]["option"]["mode"] == "disabled"
    assert record["binding"]["owner"] == {"kind": "job", "job_id": "job", "scope_id": "scope"}
    assert record["binding"]["authority_domain"] == "memory"
    assert replay(request, value, body, raw, canonical_json(value["profile"])) == raw


@pytest.mark.parametrize("bad", ["extra", "required", "digest", "marker"])
def test_absence_needs_an_exact_observation_and_profile(bad):
    request, value, body = no_cache("embedding")
    if bad == "extra":
        value["observations"] = trial("openai_30m")["observations"]
    if bad == "required":
        value["profile"]["cache_capabilities"]["state"] = "required"
    current = inputs(request, value, body, absence=True)
    if bad == "digest":
        profile = strict_json(current.profile)
        profile["cache_capabilities"]["capability_digest"] = "0" * 64
        current = replace(current, profile=canonical_json(profile))
    if bad == "marker":
        current = replace(current, absence_verified=1)
    with pytest.raises(ValueError):
        resolve_service_cache(request=canonical_json(request), prepared=body, current=current)


@pytest.mark.parametrize("purpose", ["extraction", "embedding"])
@pytest.mark.parametrize(
    "change",
    [{"current_authorized": False}, {"current_authorized": 1}, {"authority_domain": "memory"}],
)
def test_domain_and_permission_are_checked_independently_of_the_request(purpose, change):
    request, value, body = no_cache(purpose) if purpose == "embedding" else setup_call(purpose)
    current = inputs(request, value, body, absence=purpose == "embedding")
    raw = canonical_json(request)
    saved = resolve_service_cache(request=raw, prepared=body, current=current)
    other = replace(current, **change)
    with pytest.raises(ValueError):
        resolve_service_cache(request=raw, prepared=body, current=other)
    with pytest.raises(ValueError):
        recheck_service_cache(
            request=raw,
            prepared=body,
            current=other,
            admitted_profile=current.profile,
            admission=saved,
            admitted_sha256=sha(saved),
        )
