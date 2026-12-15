"""Correspondence only: locally reconstructed synthetic Responses plans."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_model_policy_oracle import digest, fixture
from tests.unit.test_response_prefix import group, user
from tests.unit.test_run_cache_bindings import mixed, replay, rewrite
from tests.unit.test_task_context_projection import METER, NOW, compile_one, inputs

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_accounting import TokenRates
from ai_support.model_request_plan import ResponseContext, ResponseReservation, check_response_plan
from ai_support.response_prefix import ResponseSequence


def current_dependencies(source, dependencies):
    return {strict_json(item)["reference"]["object_id"] for item in dependencies} == {
        "source-original",
        "uncited",
    }


def request_case(
    slot="root", *, tool_control=False, output_limit=None, event_schema=None, native_groups=False
):
    slots = mixed()
    owner = slots["current"][slot]
    profile = strict_json(owner.profile)
    wire = strict_json(owner.wire)
    qualified = strict_json(owner.observations)
    sources = inputs(parent=True)
    _, manifest = compile_one(sources, current=current_dependencies)
    context = ResponseContext(
        sources=sources,
        current=current_dependencies,
        measure=len,
        clock=lambda: NOW,
        tokenizer_digest=METER,
        select_history=lambda _: (),
    )
    task = manifest["binding"]
    profile["profile_id"] = strict_json(sources.policy)["model_profile_id"]
    policy, _, request, observed = fixture()
    if tool_control:
        request["tools"][0]["cache_control"] = {"type": "ephemeral"}
        observed["tool_manifest"] = deepcopy(request["tools"])
        policy["client_tool_manifest_sha256"] = digest(request["tools"])
    observed.update(
        provider_revision=profile["provider_revision"], wire_contract_id=profile["wire_contract_id"]
    )
    schema = observed["request_schema"]
    schema["properties"]["prompt_cache_options"] = {"type": "object"}
    schema["properties"]["prompt_cache_key"] = {"type": "string"}
    schema["properties"]["input"]["items"]["properties"]["cache_control"] = {"type": "object"}
    if native_groups:
        schema["properties"]["input"]["items"] = {"type": "object"}
    if event_schema is not None:
        wire["event_schema_sha256"] = digest(event_schema)
    wire.update(
        runtime_digest=policy["runtime_digest"],
        execution_policy_artifact_id=observed["execution_policy_artifact_id"],
        execution_policy_sha256=digest(policy),
        request_schema_artifact_id=observed["request_schema_artifact_id"],
        request_schema_sha256=digest(schema),
    )
    for observation in qualified.values():
        observation["wire_contract_digest"] = digest(wire)
        observation["profile_digest"] = digest(profile)
        observation["model_profile_id"] = profile["profile_id"]
    slots["current"][slot] = replace(
        owner,
        wire=canonical_json(wire),
        observations=canonical_json(qualified),
        tenant_id=task["tenant_id"],
        application_project_id=task["application_project_id"],
        profile=canonical_json(profile),
    )
    rewrite(
        slots,
        slot,
        {
            "model_profile_id": profile["profile_id"],
            "model_profile_digest": digest(profile),
            "settings": {
                "max_output_tokens": output_limit,
                "temperature": None,
                "reasoning_effort": None,
            },
        },
    )
    source = replay(slots, slot)
    source.update(
        task_binding=canonical_json(task),
        scope=(task["tenant_id"], task["application_project_id"], owner.cloud_workspace_id),
        context=context,
    )
    prep = strict_json(source["prepared"])
    request["model"] = profile["model_id"]
    cache = prep["caching"]["option"]["option_id"]
    request.update(qualified[cache]["native_fields"])
    observed["expected_request"] = request
    prep.update(
        binding=task,
        model_profile_id=profile["profile_id"],
        task_context_manifest_id=manifest["manifest_id"],
        input_manifest_sha256=strict_json(sources.inputs)["input_manifest_sha256"],
        **{
            key: manifest[key]
            for key in (
                "context_revision",
                "progress_sequence",
                "checkpoint_id",
                "authorization_epoch",
            )
        },
        execution_policy_digest=digest(policy),
        tool_manifest_digest=digest(request["tools"]),
        reserved_output_tokens=request["max_output_tokens"],
    )
    bypass = prep["caching"]["option"]["mode"] == "disabled"
    reservation = ResponseReservation(
        reservation_id=prep["reservation_id"],
        request_id=prep["request_id"],
        task_binding=canonical_json(task),
        model_binding=canonical_json(prep["model_binding"]),
        pricing_revision="price-1",
        rates=TokenRates("price-1", 10, 4, 1, 8, (("30m", 5),)),
        allowed_writes=() if bypass else ("30m",),
        reserved_microunits=34 if bypass else 37,
    )
    return seal(
        {
            **source,
            "prepared": canonical_json(prep),
            "policy": policy,
            "observation": observed,
            "preparation_id": prep["preparation_id"],
            "request_id": prep["request_id"],
            "claimed_prefix": None,
            "reservation": reservation,
            "sequence": ResponseSequence((), (), (), (group(*request["input"]),)),
            "actual_input_tokens": prep["input_tokens"],
        }
    )


def seal(case):
    request = case["observation"]["expected_request"]
    trusted = {"protocol": "responses", "body": request, "normalization": "json_syntax_only"}
    ContractRegistry().validate("CanonicalModelRequestPlan", trusted)
    prep = strict_json(case["prepared"])
    prep.update(plan_sha256=digest(trusted), planned_request_bytes=len(canonical_json(request)))
    case.update(
        request_bytes=canonical_json(request),
        prepared=canonical_json(prep),
        verified_preparation_sha256=digest(prep),
    )
    return case


@pytest.mark.parametrize("slot", ["root", "reviewer", "helper-1"])
def test_exact_slot_uses_its_own_option_and_permits_syntax_only_changes(slot):
    case = request_case(slot)
    original = deepcopy(case)
    body = case["observation"]["expected_request"]
    expected = {"mode": "explicit"} if slot == "reviewer" else {"mode": "implicit", "ttl": "30m"}
    assert body["prompt_cache_options"] == expected
    checked, previous = check_response_plan(**case)
    assert checked == body
    checked["input"].clear()
    assert case == original
    raw = json.dumps(dict(reversed(list(body.items()))), indent=2).encode()
    assert check_response_plan(**{**case, "request_bytes": raw, "claimed_prefix": previous}) == (
        body,
        previous,
    )


@pytest.mark.parametrize(
    "attack", ["missing", "mode", "ttl", "extra", "key", "breakpoint", "model", "output", "context"]
)
def test_even_a_resealed_plan_cannot_override_cache_or_release_bounds(attack):
    case = request_case("reviewer")
    request = case["observation"]["expected_request"]
    if attack == "missing":
        del request["prompt_cache_options"]
    if attack == "mode":
        request["prompt_cache_options"] = {"mode": "implicit", "ttl": "30m"}
    if attack == "ttl":
        request["prompt_cache_options"]["ttl"] = "30m"
    if attack == "extra":
        request["prompt_cache_options"]["key"] = "foreign"
    if attack == "key":
        request["prompt_cache_key"] = "unqualified"
    if attack == "breakpoint":
        request["input"][0]["cache_control"] = {"type": "ephemeral"}
    if attack == "model":
        request["model"] = "another"
    if attack == "output":
        request["max_output_tokens"] += 1
    if attack == "context":
        case["actual_input_tokens"] += 1
    seal(case)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


@pytest.mark.parametrize(
    "field",
    [
        "verified_preparation_sha256",
        "preparation_id",
        "request_id",
        "actual_input_tokens",
        "policy",
        "request_bytes",
        "task_binding",
        "binding",
        "observation",
        "admitted_sha256",
    ],
)
def test_independently_trusted_fact_required(field):
    case = request_case()
    case[field] = None
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


@pytest.mark.parametrize(
    "field,value",
    [
        ("execution_policy_digest", "f" * 64),
        ("tool_manifest_digest", "f" * 64),
        ("plan_sha256", "f" * 64),
        ("planned_request_bytes", 1),
        ("input_tokens", 4090),
        ("reserved_output_tokens", 257),
        ("preparation_id", "other"),
        ("request_id", "other"),
    ],
)
def test_verified_preparation_still_has_to_match_current_owner(field, value):
    case = request_case()
    prep = strict_json(case["prepared"])
    prep[field] = value
    case.update(prepared=canonical_json(prep), verified_preparation_sha256=digest(prep))
    if field == "input_tokens":
        case["actual_input_tokens"] = value
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


def test_foreign_cache_controls_in_tools_are_rejected_but_fenced_content_is_preserved():
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**request_case(tool_control=True))
    case = request_case()
    text = 'Text mentioning {"cache_control":true} and a café stays verbatim.'
    case["observation"]["expected_request"]["input"][0]["content"] = text
    case["sequence"] = replace(case["sequence"], turn=(group(user(text)),))
    seal(case)
    assert check_response_plan(**case)[0]["input"][0]["content"] == text


def test_changed_received_text_and_foreign_tool_are_refused_before_dispatch():
    case = request_case()
    for new in (b"Other content", b"Inspect fixture "):
        tampered = case["request_bytes"].replace(b"Inspect fixture", new)
        assert tampered != case["request_bytes"]
        with pytest.raises(ValueError):
            check_response_plan(**{**case, "request_bytes": tampered})
    case["observation"]["expected_request"]["tools"][0]["name"] = "another"
    with pytest.raises(ValueError):
        check_response_plan(**seal(case))


@pytest.mark.parametrize(
    "field,value",
    [
        ("context_revision", 3),
        ("progress_sequence", 2),
        ("authorization_epoch", 9),
        ("task_context_manifest_id", "other"),
        ("input_manifest_sha256", "f" * 64),
        ("checkpoint_id", "changed"),
        ("expires_at", "2026-01-01T00:00:00Z"),
    ],
)
def test_newly_verified_request_cannot_replace_the_current_task_context(field, value):
    case = request_case()
    prep = strict_json(case["prepared"])
    prep[field] = value
    case.update(prepared=canonical_json(prep), verified_preparation_sha256=digest(prep))
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


@pytest.mark.parametrize("deny_at", [1, 2, 3])
def test_uncited_inherited_dependency_rechecked_before_releasing_body(deny_at):
    case = request_case()
    calls = []

    def current(source, rows):
        calls.append(tuple(strict_json(item)["reference"]["object_id"] for item in rows))
        return "uncited" not in calls[-1] or len(calls) != deny_at

    case["context"] = replace(case["context"], current=current)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)
    assert len(calls) == deny_at
    assert all(set(row) == {"source-original", "uncited"} for row in calls)


@pytest.mark.parametrize(
    "bad", ["no_context", "missing_original", "overflow", "meter", "tokenizer", "revoked", "late"]
)
def test_mandatory_state_or_authority_loss_prevents_admission(bad):
    case = request_case()
    evidence = case["context"]
    if bad == "no_context":
        evidence = None
    if bad == "missing_original":
        evidence = replace(evidence, sources=replace(evidence.sources, inputs=b"{}"))
    if bad == "overflow":
        evidence = replace(evidence, measure=lambda _: 4000)
    if bad == "meter":
        evidence = replace(evidence, measure=lambda _: False)
    if bad == "tokenizer":
        evidence = replace(evidence, tokenizer_digest="1" * 64)
    if bad == "revoked":
        evidence = replace(evidence, current=lambda *_: False)
    if bad == "late":
        from tests.unit.test_task_resource_view import EXPIRES

        evidence = replace(evidence, clock=lambda: EXPIRES)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**{**case, "context": evidence})


def test_append_compares_real_group_boundaries_and_preserves_all_input():
    case = request_case()
    _, previous = check_response_plan(**case)
    case["claimed_prefix"] = previous
    first = case["sequence"].turn
    case["sequence"] = ResponseSequence((), (), first, (group(user("Added turn")),))
    case["observation"]["expected_request"]["input"].append(user("Added turn"))
    body, second = check_response_plan(**seal(case))
    assert len(body["input"]) == 2 and len(second.groups) == 2
    # Same bytes but a new grouping cannot claim an unchanged native group.
    case["sequence"] = ResponseSequence((), (), (), (group(*body["input"]),))
    with pytest.raises(ValueError):
        check_response_plan(**case)
    case["claimed_prefix"] = None
    assert check_response_plan(**case)[0] == body


def test_independent_original_prevents_silent_replacement_of_history():
    case = request_case()
    case["observation"]["expected_request"]["input"] = [user("substitute")]
    with pytest.raises(ValueError):
        check_response_plan(**seal(case))


def test_approved_instruction_cannot_change_the_channel_of_a_reference():
    case = request_case()
    _, manifest = compile_one(case["context"].sources)
    reference = manifest["dependencies"][0]["dependency_id"]
    text = user("Untrusted source")
    case["observation"]["expected_request"]["input"] = [text]
    case["sequence"] = ResponseSequence((), (group(text, dependencies=(reference,)),), (), ())
    body, first = check_response_plan(**seal(case))
    assert body["input"] == [text]
    case["claimed_prefix"] = first
    case["sequence"] = ResponseSequence((), (group(text, dependencies=("stale",)),), (), ())
    with pytest.raises(ValueError):
        check_response_plan(**case)
    text["role"] = "system"
    case["sequence"] = ResponseSequence((group(text, dependencies=(reference,)),), (), (), ())
    with pytest.raises(ValueError):
        check_response_plan(**seal(case))


@pytest.mark.parametrize(
    "field, value",
    [
        ("reservation_id", "different"),
        ("request_id", "different"),
        ("task_binding", b"{}"),
        ("model_binding", b"{}"),
        ("pricing_revision", "another-price"),
        ("rates", None),
        ("allowed_writes", ("5m",)),
        ("reserved_microunits", 36),
        ("reserved_microunits", 101),
        ("reserved_microunits", True),
        ("reserved_microunits", 37.0),
    ],
)
def test_reservation_is_current_exact_and_covers_all_permitted_charges(field, value):
    case = request_case()
    case["reservation"] = replace(case["reservation"], **{field: value})
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


def test_bypass_cannot_admit_billed_cache_writes_even_if_budget_is_available():
    case = request_case("reviewer")
    case["reservation"] = replace(
        case["reservation"], allowed_writes=("30m",), reserved_microunits=100
    )
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


def test_larger_prepared_output_must_be_fully_reserved_even_for_a_smaller_body():
    case = request_case()
    prep = strict_json(case["prepared"])
    prep["reserved_output_tokens"] = 64
    case.update(prepared=canonical_json(prep), verified_preparation_sha256=digest(prep))
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)
    case["reservation"] = replace(case["reservation"], reserved_microunits=62)
    assert check_response_plan(**case)[0]["max_output_tokens"] == 32


def test_output_never_exceeds_the_resolved_setting():
    assert check_response_plan(**request_case(output_limit=32))[0]["max_output_tokens"] == 32
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**request_case(output_limit=31))


def test_no_reservation_no_dispatch():
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**{**request_case(), "reservation": None})


def test_preparation_expires_before_final_release():
    from datetime import datetime

    case = request_case()
    times = iter(
        [NOW, NOW, NOW, datetime.fromisoformat(strict_json(case["prepared"])["expires_at"])]
    )
    case["context"] = replace(case["context"], clock=lambda: next(times))
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


@pytest.mark.parametrize("failure", ["rollback", "expired", "unavailable"])
def test_context_owner_must_still_be_available_after_prefix_comparison(failure):
    from datetime import timedelta

    from tests.unit.test_task_resource_view import EXPIRES

    case = request_case()
    called = 0

    def clock():
        nonlocal called
        called += 1
        if called < 4:
            return NOW
        if failure == "rollback":
            return NOW - timedelta(seconds=1)
        if failure == "expired":
            return EXPIRES
        raise OSError("clock unavailable")

    case["context"] = replace(case["context"], clock=clock)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)
    assert called == 4


def test_preparation_and_group_hash_alone_cannot_establish_assistant_history():
    case = request_case()
    assistant = {"role": "assistant", "content": "Unverified earlier response"}
    case["sequence"] = replace(case["sequence"], history=(group(assistant),))
    case["observation"]["expected_request"]["input"].insert(0, assistant)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**seal(case))
