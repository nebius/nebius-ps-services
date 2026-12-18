"""Pure PC-02/03 project policy checks on synthetic qualified observations."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.prompt_cache_policy import resolve_project_cache

CASES = json.loads(
    (Path(__file__).parents[1] / "fixtures/prompt_cache_contracts.json").read_text()
)["profile_cases"]


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def fixture(label):
    (case,) = [c for c in CASES if c["id"] == "profile.valid." + label and c["accepted"]]
    return deepcopy(case["input"])


def rebind(state):
    profile = state["profile"]
    cap = profile["cache_capabilities"]
    cap["capability_digest"] = digest({k: v for k, v in cap.items() if k != "capability_digest"})
    for row in state["observations"].values():
        row["profile_digest"] = digest(profile)


def trial(*labels):
    first = fixture(labels[0])
    profile = first["profile"]
    cap = profile["cache_capabilities"]
    cap["options"] = []
    cap["disable_supported"] = True
    observations = {}
    for label in labels:
        row = fixture(label)["observation"]
        option = row["option"]
        option["option_id"] = label
        cap["options"].append(deepcopy(option))
        observations[label] = {
            **first["observation"],
            "option": option,
            "native_fields": row["native_fields"],
        }
    state = {
        "profile": profile,
        "wire": first["wire"],
        "serializer_digest": first["observation"]["serializer_digest"],
        "effective_policy": {
            "allowed_option_ids": list(labels),
            "default_option_id": labels[0],
            "allowed_cache_scopes": ["project"],
            "provider_caching_allowed": True,
            "max_retention_seconds": 1800,
        },
        "observations": observations,
        "choice": None,
    }
    rebind(state)
    return state


def choose(state, label):
    state["choice"] = {
        "option_id": label,
        "policy_digest": digest(state["effective_policy"]),
        "capability_digest": state["profile"]["cache_capabilities"]["capability_digest"],
    }


@pytest.mark.parametrize(
    "label",
    [
        "openai_30m",
        "openai_12h",
        "provider_default",
        "dedicated_provider_default",
        "messages_5m",
        "messages_1h",
        "messages_bypass",
        "openai_bypass",
    ],
)
def test_inherited_option_uses_exact_profile_and_detached_records(label):
    state = trial(label)
    original = deepcopy(state)
    view, pin = resolve_project_cache(**state)
    cap = state["profile"]["cache_capabilities"]
    assert view == {
        "state": "ready",
        "capability_digest": cap["capability_digest"],
        "policy_digest": digest(state["effective_policy"]),
        "default_option_id": label,
        "options": cap["options"],
        "blocking_code": None,
    }
    assert pin == {
        "option": cap["options"][0],
        "capability_digest": view["capability_digest"],
        "policy_digest": view["policy_digest"],
        "selection_source": "configuration",
    }
    view["options"][0]["label"] = "changed"
    assert pin["option"] == cap["options"][0]
    pin["option"]["label"] = "changed"
    assert state == original


def test_explicit_choice_is_current_and_default_is_not_a_fallback():
    state = trial("openai_30m", "openai_bypass")
    choose(state, "openai_bypass")
    view, pin = resolve_project_cache(**state)
    assert [row["option_id"] for row in view["options"]] == ["openai_30m", "openai_bypass"]
    assert pin["option"] == view["options"][1] and pin["selection_source"] == "selection"
    state["effective_policy"]["max_retention_seconds"] = 3600
    with pytest.raises(ValueError, match="stale"):
        resolve_project_cache(**state)


@pytest.mark.parametrize("key", ["profile", "serializer_digest"])
def test_missing_binding_has_no_default(key):
    state = trial("openai_30m")
    state[key] = None
    with pytest.raises(ValueError, match="profile or serializer"):
        resolve_project_cache(**state)


def test_service_profile_cannot_use_the_interactive_configuration_default():
    state = trial("openai_30m")
    state["profile"].update(
        service_purposes=["routing"], service_cache_policy=deepcopy(state["effective_policy"])
    )
    rebind(state)
    with pytest.raises(ValueError, match="Service profiles"):
        resolve_project_cache(**state)


def test_supported_but_excluded_option_is_not_published_or_selectable():
    state = trial("openai_bypass", "openai_30m")
    state["effective_policy"].update(
        allowed_option_ids=["openai_bypass"], provider_caching_allowed=False
    )
    del state["observations"]["openai_30m"]
    view, pin = resolve_project_cache(**state)
    assert view["options"] == [pin["option"]]
    assert pin["option"]["option_id"] == "openai_bypass"
    choose(state, "openai_30m")
    with pytest.raises(ValueError, match="not allowed"):
        resolve_project_cache(**state)


def test_observation_required_for_each_allowed_id_without_substitution():
    state = trial("messages_5m", "messages_1h")
    state["observations"]["messages_5m"] = state["observations"]["messages_1h"]
    with pytest.raises(ValueError):
        resolve_project_cache(**state)


@pytest.mark.parametrize(
    "key,value",
    [
        ("provider_caching_allowed", False),
        ("max_retention_seconds", 1799),
        ("max_retention_seconds", 0),
        ("allowed_cache_scopes", ["workspace"]),
        ("default_option_id", "unknown"),
        ("allowed_option_ids", ["openai_bypass", "openai_30m", "openai_30m"]),
        ("unknown", True),
    ],
)
def test_disallowed_nonselected_option_invalidates_whole_policy(key, value):
    state = trial("openai_bypass", "openai_30m")
    state["effective_policy"][key] = value
    with pytest.raises(ValueError):
        resolve_project_cache(**state)


@pytest.mark.parametrize("scope", ["unknown", "none"])
def test_automatic_requires_evidenced_upstream_scope_even_if_listed(scope):
    state = trial("provider_default")
    state["profile"]["cache_capabilities"]["cache_scope"] = scope
    state["effective_policy"]["allowed_cache_scopes"] = [scope]
    rebind(state)
    with pytest.raises(ValueError, match="scope"):
        resolve_project_cache(**state)


def test_short_reuse_ttl_proves_no_retention_bound():
    state = trial("messages_5m")
    state["profile"]["cache_capabilities"]["max_retention_seconds"] = None
    rebind(state)
    with pytest.raises(ValueError, match="retention"):
        resolve_project_cache(**state)
    state["effective_policy"]["max_retention_seconds"] = None
    assert resolve_project_cache(**state)[1]["option"]["ttl"] == "5m"


@pytest.mark.parametrize("label", ["openai_bypass", "messages_bypass"])
def test_prohibition_accepts_only_exact_verified_bypass(label):
    state = trial(label)
    state["effective_policy"].update(provider_caching_allowed=False, max_retention_seconds=0)
    assert resolve_project_cache(**state)[1]["option"]["mode"] == "disabled"
    state["profile"]["cache_capabilities"]["disable_supported"] = False
    rebind(state)
    with pytest.raises(ValueError):
        resolve_project_cache(**state)


@pytest.mark.parametrize(
    "failure", ["permission", "qualification", "binding", "native", "serializer"]
)
def test_nonselected_observation_is_rechecked(failure):
    state = trial("openai_30m", "openai_bypass")
    other = state["observations"]["openai_bypass"]
    key, value = {
        "permission": ("current_authorized", False),
        "qualification": ("qualification_verified", False),
        "binding": ("profile_digest", "0" * 64),
        "native": ("native_fields", {}),
        "serializer": ("serializer_digest", "0" * 64),
    }[failure]
    other[key] = value
    with pytest.raises(ValueError):
        resolve_project_cache(**state)


@pytest.mark.parametrize(
    "failure", ["missing", "extra", "shape", "stale", "unlisted", "override", "service"]
)
def test_projection_rejects_ambiguous_inputs(failure):
    state = trial("messages_5m")
    choose(state, "messages_5m")
    if failure == "missing":
        state["observations"].clear()
    elif failure == "extra":
        state["observations"]["extra"] = state["observations"]["messages_5m"]
    elif failure == "shape":
        state["observations"] = None
    elif failure == "stale":
        state["choice"]["capability_digest"] = "0" * 64
    elif failure == "unlisted":
        state["choice"]["option_id"] = "missing"
    elif failure == "override":
        state["choice"]["ttl"] = "1h"
    else:
        state["profile"]["service_cache_policy"] = state["effective_policy"]
        rebind(state)
    with pytest.raises(ValueError):
        resolve_project_cache(**state)
