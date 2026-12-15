"""Fixed historical codec vectors; no signature, custody or execution authority."""

import base64
import copy
import json

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_plan_history as history
from ai_support.deployment_control import configuration_verification as current
from ai_support.deployment_control.configuration_inputs import digest

PROFILE = "project-model-anonymous-synthetic-responses-v1"
REQUEST, RESPONSE = b"historical-request", b"historical-response"


def documents():
    """Literal v1 fixture independent of all current plan/template factories."""
    fixture = {
        "schema_version": 1,
        "profile": PROFILE,
        "fixture_manifest_id": "fixture",
        "model_profile_id": "model",
        "target_scope_id": "scope",
        "tenant_id": "tenant",
        "target_binding_id": "binding",
        "application_project_id": "project",
        "provider_profile_id": "provider",
        "authentication_profile_id": "authentication",
        "request_sha256": digest(REQUEST),
        "response_sha256": digest(RESPONSE),
        "expectation_sha256": "a" * 64,
        "implementation_sha256": "b" * 64,
        "executor_sha256": "c" * 64,
        "authentication_profile_sha256": "d" * 64,
        "ca_sha256": "e" * 64,
        "wire_contract_sha256": "f" * 64,
        "endpoint": "https://127.0.0.1:8443/v1/responses",
        "authentication_target": {"kind": "model_provider", "definition_id": "provider"},
    }
    template = {
        "schema_version": 1,
        "profile": PROFILE,
        "fixture_manifest": fixture,
        "grant_expires_at": "2000-01-01T00:01:00.000000Z",
        "budget_deadline": "2000-01-01T00:00:40.000000Z",
        "max_tokens": 10,
        "max_cost_microunits": 0,
        "request_base64": base64.b64encode(REQUEST).decode("ascii"),
        "response_base64": base64.b64encode(RESPONSE).decode("ascii"),
    }
    plan = {
        "schema_version": 1,
        "profile": PROFILE,
        "operation_id": "operation",
        "model_profile_id": "model",
        "target_scope_id": "scope",
        "tenant_id": "tenant",
        "fixture_manifest": copy.deepcopy(fixture),
        "expires_at": template["grant_expires_at"],
        "budget": {
            "max_tokens": 10,
            "max_cost_microunits": 0,
            "deadline": template["budget_deadline"],
        },
    }
    return template, plan


def test_retained_v1_reconstruction_preserves_original_bytes_and_absent_model_calls():
    template, plan = documents()
    raw_template, raw_plan = canonical_json(template), canonical_json(plan)
    # Established against the unchanged original v1 template and plan owners.
    assert (
        digest(raw_template) == "78e73d9b6d6212576ea9a98148119c635731929890c6ff8c1533e8e31244a02f"
    )
    assert digest(raw_plan) == "90bfce461bd823f42a5543caf2006bbdf4bf20c6161a0df4c65ca9dd607f886c"
    before = copy.deepcopy((template, plan))
    decoded, material = history.template_v1(raw_template)
    assert decoded == template and material == (REQUEST, RESPONSE)
    assert history.plan_v1(raw_plan) == plan
    reconstructed = history.reconstruct_plan_v1(raw_template, "operation")
    assert canonical_json(reconstructed) == raw_plan
    assert set(reconstructed["budget"]) == {"max_tokens", "max_cost_microunits", "deadline"}
    assert "model_calls" not in reconstructed and "max_model_calls" not in reconstructed["budget"]
    assert (template, plan) == before


@pytest.mark.parametrize("kind", ["template", "plan"])
@pytest.mark.parametrize("version", [True, 0, 2, "1", None])
def test_only_exact_integer_schema_version_one_is_historical(kind, version):
    template, plan = documents()
    value, parse = (
        (template, history.template_v1) if kind == "template" else (plan, history.plan_v1)
    )
    value["schema_version"] = version
    with pytest.raises(ValueError):
        parse(canonical_json(value))


@pytest.mark.parametrize("kind", ["template", "plan"])
@pytest.mark.parametrize(
    "change", ["unknown", "missing", "profile", "noncanonical", "duplicate", "empty", "oversized"]
)
def test_historical_closed_canonical_and_size_bounds(kind, change):
    template, plan = documents()
    value, parse = (
        (template, history.template_v1) if kind == "template" else (plan, history.plan_v1)
    )
    if change == "unknown":
        value["max_model_calls"] = 1
    elif change == "missing":
        del value["fixture_manifest"]
    elif change == "profile":
        value["profile"] = "other"
    raw = canonical_json(value)
    if change == "noncanonical":
        raw += b" "
    elif change == "duplicate":
        raw = raw[:-1] + b',"schema_version":1}'
    elif change == "empty":
        raw = b""
    elif change == "oversized":
        raw += b" " * (1024**2 if kind == "template" else 65536)
    with pytest.raises(ValueError):
        parse(raw)


@pytest.mark.parametrize("kind", ["template", "plan"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("max_tokens", 0),
        ("max_tokens", True),
        ("max_tokens", 2**53),
        ("max_cost_microunits", -1),
        ("max_cost_microunits", True),
    ],
)
def test_historical_budget_numeric_bounds(kind, field, value):
    template, plan = documents()
    if kind == "template":
        template[field] = value
        parse, document = history.template_v1, template
    else:
        plan["budget"][field] = value
        parse, document = history.plan_v1, plan
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError):
        parse(raw)


@pytest.mark.parametrize("kind", ["template", "plan"])
def test_historical_deadline_must_not_exceed_original_expiry(kind):
    template, plan = documents()
    if kind == "template":
        template["budget_deadline"] = "2000-01-01T00:01:01.000000Z"
        parse, value = history.template_v1, template
    else:
        plan["budget"]["deadline"] = "2000-01-01T00:01:01.000000Z"
        parse, value = history.plan_v1, plan
    with pytest.raises(ValueError):
        parse(canonical_json(value))


@pytest.mark.parametrize("field", ["request_base64", "response_base64"])
@pytest.mark.parametrize("value", ["", "!", 1, "eA=="])
def test_template_material_is_nonempty_bounded_and_matches_original_digest(field, value):
    template, _ = documents()
    template[field] = value
    with pytest.raises(ValueError):
        history.template_v1(canonical_json(template))


@pytest.mark.parametrize("size,allowed", [(65536, True), (65537, False)])
def test_template_request_limit_applies_even_with_matching_digest(size, allowed):
    template, _ = documents()
    material = b"r" * size
    template["request_base64"] = base64.b64encode(material).decode("ascii")
    template["fixture_manifest"]["request_sha256"] = digest(material)
    raw = canonical_json(template)
    if allowed:
        assert history.template_v1(raw)[1][0] == material
    else:
        with pytest.raises(ValueError):
            history.template_v1(raw)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://localhost:8443/v1/responses",
        "http://127.0.0.1:8443/v1/responses",
        "https://127.0.0.1/v1/responses",
        "https://127.0.0.1:0/v1/responses",
        "https://127.0.0.1:65536/v1/responses",
        "https://127.0.0.1:8443/v1/responses?extra=1",
    ],
)
def test_template_retains_exact_historical_fixture_endpoint(endpoint):
    template, _ = documents()
    template["fixture_manifest"]["endpoint"] = endpoint
    with pytest.raises(ValueError):
        history.template_v1(canonical_json(template))


@pytest.mark.parametrize("kind", ["template", "plan"])
@pytest.mark.parametrize("change", ["unknown", "missing", "version", "identity", "hash", "target"])
def test_historical_fixture_fields_remain_closed_and_checked(kind, change):
    template, plan = documents()
    value, parse = (
        (template, history.template_v1) if kind == "template" else (plan, history.plan_v1)
    )
    fixture = value["fixture_manifest"]
    if change == "unknown":
        fixture["authorized"] = True
    elif change == "missing":
        del fixture["executor_sha256"]
    elif change == "version":
        fixture["schema_version"] = True
    elif change == "identity":
        fixture["application_project_id"] = ""
    elif change == "hash":
        fixture["executor_sha256"] = "A" * 64
    else:
        fixture["authentication_target"]["kind"] = "other"
    with pytest.raises(ValueError):
        parse(canonical_json(value))


@pytest.mark.parametrize("field", ["model_profile_id", "target_scope_id", "tenant_id"])
def test_plan_fixture_identity_must_match_outer_record(field):
    _, plan = documents()
    plan[field] = "foreign"
    with pytest.raises(ValueError):
        history.plan_v1(canonical_json(plan))


def test_historical_plan_cannot_be_used_as_current_reservation_authority():
    template, _ = documents()
    value = history.reconstruct_plan_v1(canonical_json(template), "operation")
    with pytest.raises(ValueError):
        current._claimable(value, None, None, "attempt")
    with pytest.raises(ValueError, match="configuration_current_policy_unavailable"):
        current._require_current_policy()


def test_historical_budget_cannot_synthesize_or_accept_new_model_call_ceilings():
    _, plan = documents()
    for value in (None, 0, 1):
        candidate = copy.deepcopy(plan)
        candidate["budget"]["max_model_calls"] = value
        with pytest.raises(ValueError):
            history.plan_v1(canonical_json(candidate))
