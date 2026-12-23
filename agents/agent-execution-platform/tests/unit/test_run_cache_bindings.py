"""Project model binding checks using supplied specialist and profile fixtures."""

import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from tests.unit.test_prompt_cache_policy import choose, digest, rebind, trial
from tests.unit.test_specialist_binding_types import scenario

from ai_support.agents.specialist_contracts import (
    BindingContext,
    SpecialistContracts,
    TrustedBindingSlot,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.prompt_cache_policy import resolve_project_cache
from ai_support.run_cache_bindings import (
    BindingCacheInputs,
    check_run_caches,
    recheck_prepared_cache,
)

PLATFORM = json.loads(
    (Path(__file__).parents[2] / "docs/contracts/fixtures/platform.json").read_bytes()
)
MODEL = next(
    row["value"]
    for row in PLATFORM["schemas"]
    if row["definition"] == "ResolvedModelSelection" and row["valid"]
)


def context(case):
    return BindingContext(
        **case["scope"],
        slots=tuple(TrustedBindingSlot(**slot) for slot in case["slots"]),
        purpose_defaults=case["defaults"],
        eligible_selections=tuple(case["eligible"]),
    )


def mixed(root_source="explicit"):
    case = scenario()
    if root_source != "explicit":
        root = next(row for row in case["requested"] if row["slot_id"] == "root")
        slot = next(row for row in case["slots"] if row["slot_id"] == "root")
        selected = root["selection"]
        root["selection"] = None
        slot["definition"]["settings"]["model_selection"] = (
            selected if root_source == "configured" else None
        )
        case["defaults"]["general"] = selected if root_source == "purpose_default" else None
    base = trial("openai_30m", "openai_bypass")
    other = deepcopy(base)
    other["profile"]["model_id"] = "another-model"
    other["profile"]["profile_id"] = "another-profile"
    for evidence in other["observations"].values():
        evidence["model_profile_id"] = "another-profile"
    rebind(other)
    choose(other, "openai_bypass")
    reviewer = next(slot for slot in case["requested"] if slot["slot_id"] == "reviewer")
    selection = deepcopy(case["models"]["parent"])
    selection.update(configuration_id="review-model", caching=deepcopy(other["choice"]))
    reviewer["selection"] = selection
    case["eligible"].append(("review", deepcopy(selection)))
    current = context(case)
    requested = case["requested"]
    choices = SpecialistContracts().choose_bindings(requested, current)
    bindings = {}
    sources = {}
    for row, choice in zip(requested, choices, strict=True):
        slot = row["slot_id"]
        selected = choice.selection
        state = deepcopy(other if slot == "reviewer" else base)
        profile = state["profile"]
        _, cache = resolve_project_cache(**state)
        resolved = {
            **deepcopy(MODEL),
            "selection_source": {
                "explicit": "run",
                "parent": "parent",
                "configured": "agent",
                "purpose_default": "project",
            }[choice.source],
            "configuration_id": selected["configuration_id"],
            "model_profile_id": profile["profile_id"],
            "model_profile_digest": digest(profile),
            "model_id": profile["model_id"],
            "routing_key": profile["routing_key"],
            "provider_revision": profile["provider_revision"],
            "deployment_mode": profile["deployment_mode"],
            "caching": cache,
            "settings": selected["settings"],
            "settings_capability_digest": profile["supported_settings"]["settings_digest"],
        }
        binding = {
            k: row[k]
            for k in ["slot_id", "role", "purpose", "agent_definition_id", "agent_revision"]
        }
        binding.update(
            binding_id="binding-" + slot,
            parent_binding_id=("binding-" + row["parent_slot_id"])
            if row["parent_slot_id"]
            else None,
            resolved_model=resolved,
        )
        binding["binding_digest"] = digest(binding)
        bindings[slot] = canonical_json(binding)
        state.pop("choice")
        sources[slot] = BindingCacheInputs(
            tenant_id=current.tenant_id,
            application_project_id=current.application_project_id,
            cloud_workspace_id=current.cloud_workspace_id,
            environment_id=resolved["environment_id"],
            configuration_id=resolved["configuration_id"],
            configuration_revision=resolved["configuration_revision"],
            approved_binding_sha256=digest(binding),
            serializer_digest=state.pop("serializer_digest"),
            **{k: canonical_json(v) for k, v in state.items()},
        )
    return dict(context=current, requested=requested, bindings=bindings, current=sources)


def rewrite(args, slot, update):
    saved = strict_json(args["bindings"][slot])
    saved["resolved_model"].update(update)
    saved.pop("binding_digest")
    saved["binding_digest"] = digest(saved)
    args["bindings"][slot] = canonical_json(saved)
    args["current"][slot] = replace(args["current"][slot], approved_binding_sha256=digest(saved))


def test_each_slot_uses_its_own_model_and_qualified_cache_even_in_unordered_request():
    args = mixed()
    args["requested"].reverse()
    checked = check_run_caches(**args)
    assert checked == tuple(args["bindings"][row["slot_id"]] for row in args["requested"])
    choices = {
        row["slot_id"]: row["resolved_model"]["caching"]["option"]["mode"]
        for row in map(strict_json, checked)
    }
    assert choices == {
        "root": "automatic",
        "reviewer": "disabled",
        "helper-1": "automatic",
        "verifier": "automatic",
    }


@pytest.mark.parametrize("slot", ["root", "helper-1", "reviewer", "verifier"])
def test_stale_or_cross_slot_cache_binding_never_falls_through(slot):
    args = mixed()
    model = strict_json(args["bindings"]["reviewer" if slot != "reviewer" else "root"])[
        "resolved_model"
    ]
    rewrite(args, slot, {"caching": model["caching"]})
    with pytest.raises(ValueError):
        check_run_caches(**args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("configuration_id", "other"),
        ("configuration_revision", 2),
        ("configuration_revision", True),
        ("environment_id", "other"),
        ("approved_binding_sha256", "1" * 64),
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("cloud_workspace_id", "other"),
        ("serializer_digest", "7" * 64),
    ],
)
def test_pinned_owner_scope_and_configuration_are_exact(field, value):
    args = mixed()
    args["current"]["root"] = replace(args["current"]["root"], **{field: value})
    with pytest.raises(ValueError):
        check_run_caches(**args)


def replay(args, slot="root"):
    raw = args["bindings"][slot]
    context = args["context"]
    record = strict_json(raw)
    model = record["resolved_model"]
    owner = args["current"][slot]
    task = dict(
        tenant_id=context.tenant_id,
        application_project_id=context.application_project_id,
        case_id=None,
        generation=None,
        task_id="task-" + slot,
        objective_revision=1,
        execution_epoch=1,
        recovery_generation="generation",
        principal_id="actor",
        audience_id="audience",
        project_authorization_revision=1,
        run_id="run",
    )
    prepared = dict(
        preparation_id="preparation",
        binding=task,
        session_id="session",
        model_step_id="step",
        context_revision=1,
        progress_sequence=1,
        checkpoint_id="checkpoint",
        task_context_manifest_id="context",
        model_profile_id=model["model_profile_id"],
        routing_generation="route",
        release_digest="1" * 64,
        serializer_digest=owner.serializer_digest,
        wire_contract_digest=sha256(owner.wire).hexdigest(),
        execution_policy_digest="2" * 64,
        tool_manifest_digest="3" * 64,
        input_manifest_artifact_id="input",
        input_manifest_sha256="4" * 64,
        input_tokens=21,
        reserved_output_tokens=64,
        reservation_id="reserve",
        authorization_epoch=1,
        expires_at="2030-01-01T00:00:00Z",
        request_id="request",
        plan_artifact_id="plan",
        plan_sha256="5" * 64,
        planned_request_bytes=512,
        coordinator=dict(
            instance_id="example", incarnation_id="active", lease_id="lease", lease_revision=1
        ),
        caching=model["caching"],
        model_binding={k: record[k] for k in ("binding_id", "binding_digest")},
    )
    return dict(
        scope=(context.tenant_id, context.application_project_id, context.cloud_workspace_id),
        binding=raw,
        admitted_sha256=sha256(raw).hexdigest(),
        current=owner,
        task_binding=canonical_json(task),
        prepared=canonical_json(prepared),
    )


def test_new_default_does_not_reselect_the_admitted_option_on_resume():
    args = mixed()
    check_run_caches(**args)
    request = replay(args)
    owner = request["current"]
    policy = strict_json(owner.effective_policy)
    policy["default_option_id"] = "openai_bypass"
    changed = replace(owner, effective_policy=canonical_json(policy))
    request["current"] = changed
    assert recheck_prepared_cache(**request) == canonical_json(
        strict_json(request["prepared"])["caching"]
    )
    args["current"]["root"] = changed
    with pytest.raises(ValueError):
        check_run_caches(**args)


def test_revoked_choice_preparation_and_model_substitution_fail_closed():
    args = mixed()
    request = replay(args)
    other = replay(args, "reviewer")
    owner = request["current"]
    observations = strict_json(owner.observations)
    observations["openai_30m"]["current_authorized"] = False
    policy = strict_json(owner.effective_policy)
    policy.update(
        default_option_id="openai_bypass",
        allowed_option_ids=["openai_bypass"],
        provider_caching_allowed=False,
    )
    for update in (
        {"current": replace(owner, observations=canonical_json(observations))},
        {
            "current": replace(
                owner,
                effective_policy=canonical_json(policy),
                observations=canonical_json({"openai_bypass": observations["openai_bypass"]}),
            )
        },
        {"current": other["current"]},
        {"prepared": other["prepared"]},
        {"admitted_sha256": "f" * 64},
        {"binding": other["binding"]},
    ):
        with pytest.raises(ValueError):
            recheck_prepared_cache(**{**request, **update})


@pytest.mark.parametrize(
    "field",
    [
        "binding",
        "model_binding",
        "model_profile_id",
        "serializer_digest",
        "wire_contract_digest",
        "caching",
    ],
)
def test_complete_preparation_must_correspond_to_the_exact_slot_and_task(field):
    args = mixed()
    root = replay(args)
    prepared = strict_json(root["prepared"])
    helper = strict_json(replay(args, "helper-1")["prepared"])
    assert helper["caching"] == prepared["caching"]
    assert recheck_prepared_cache(**root) == canonical_json(prepared["caching"])
    if field in ("binding", "model_binding"):
        prepared[field] = helper[field]
    elif field == "caching":
        prepared[field] = strict_json(replay(args, "reviewer")["prepared"])[field]
    else:
        prepared[field] = "0" * 64
    with pytest.raises(ValueError, match="^Prepared cache binding rejected$"):
        recheck_prepared_cache(**{**root, "prepared": canonical_json(prepared)})


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "extra",
        "wrong_parent",
        "id",
        "role",
        "identical",
        "credential",
        "source",
        "protocol",
        "service",
        "null",
        "opaque",
        "unbound",
    ],
)
def test_graph_and_profile_substitutions_are_rejected(change):
    args = mixed()
    key = "helper-1"
    saved = strict_json(args["bindings"][key])
    model = saved["resolved_model"]
    if change == "missing":
        del args["current"][key]
    elif change == "extra":
        args["bindings"]["not-required"] = args["bindings"][key]
    elif change == "opaque":
        args["bindings"][key] += b" "
    elif change == "unbound":
        args["bindings"][key] = b"{}"
    else:
        if change == "wrong_parent":
            saved["parent_binding_id"] = "binding-reviewer"
        elif change == "id":
            saved["agent_definition_id"] = "another"
        elif change == "role":
            saved["role"] = "root"
        elif change == "identical":
            saved["binding_id"] = "binding-root"
        elif change == "credential":
            model["credential_generation"] += 1
        elif change == "source":
            model["selection_source"] = "agent"
        elif change == "protocol":
            model["model_id"] = "other"
        elif change == "service":
            model["caching"]["selection_source"] = "service_profile"
        else:
            model["caching"] = None
        args["bindings"][key] = canonical_json(saved)
        args["current"][key] = replace(args["current"][key], approved_binding_sha256=digest(saved))
    with pytest.raises(ValueError, match="^Run cache binding rejected$"):
        check_run_caches(**args)


@pytest.mark.parametrize(
    "root_source,source", [("configured", "agent"), ("purpose_default", "project")]
)
def test_authorized_whole_pair_fallback_is_pinned_before_child_inheritance(root_source, source):
    args = mixed(root_source)
    checked = check_run_caches(**args)
    resolved = {strict_json(x)["slot_id"]: strict_json(x)["resolved_model"] for x in checked}
    assert resolved["root"]["selection_source"] == source
    assert resolved["helper-1"] == {**resolved["root"], "selection_source": "parent"}


@pytest.mark.parametrize(
    "field,value", [("binding", None), ("scope", None), ("current", None), ("prepared", b"{}")]
)
def test_recheck_requires_trusted_records(field, value):
    args = replay(mixed())
    with pytest.raises(ValueError):
        recheck_prepared_cache(**{**args, field: value})


def test_matching_full_authorization_does_not_validate_bad_nested_digest():
    args = mixed()
    raw = strict_json(args["bindings"]["verifier"])
    raw["binding_digest"] += "\n"
    args["bindings"]["verifier"] = canonical_json(raw)
    args["current"]["verifier"] = replace(
        args["current"]["verifier"], approved_binding_sha256=digest(raw)
    )
    with pytest.raises(ValueError):
        check_run_caches(**args)
