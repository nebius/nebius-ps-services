"""Existing common declaration semantics; no native protocol or authority proof."""

from __future__ import annotations

import copy

import pytest

from ai_support import configuration_references as owner


def declarations(transport="streamable_http", mode="service_api_key"):
    integration = {
        "profile_id": "integration",
        "transport": transport,
        "binding_id": "binding",
        "authentication_profile_id": "authentication",
        "auth_profile": mode,
    }
    binding = {"binding_id": "binding", "kind": "tool"}
    authentication = {
        "profile_id": "authentication",
        "auth_profile": mode,
        "allowed_destination_binding_ids": ["binding"],
        "target": {"kind": "mcp", "definition_id": "server"},
    }
    return {
        "integration": integration,
        "bindings": {"binding": binding},
        "authentication": {"authentication": authentication},
    }


@pytest.mark.parametrize("transport", ["rest", "smtp", "streamable_http", "stdio"])
@pytest.mark.parametrize("mode", ["none", "service_api_key"])
def test_common_success_preserves_inputs_and_returns_same_borrowed_rows(transport, mode):
    arguments = declarations(transport, mode)
    before = copy.deepcopy(arguments)
    binding, authentication = owner._integration_binding_authentication(**arguments)
    assert binding is arguments["bindings"]["binding"]
    assert authentication is arguments["authentication"]["authentication"]
    assert arguments == before


@pytest.mark.parametrize("transport", ["rest", "smtp", "streamable_http", "stdio"])
@pytest.mark.parametrize("mode", ["none", "service_api_key"])
@pytest.mark.parametrize("failure", ["binding", "authentication", "mode", "destination"])
def test_exact_existing_diagnostics_and_input_preservation(transport, mode, failure):
    arguments = declarations(transport, mode)
    if failure == "binding":
        arguments["bindings"].clear()
    elif failure == "authentication":
        arguments["integration"]["authentication_profile_id"] = "unavailable"
    elif failure == "mode":
        arguments["authentication"]["authentication"]["auth_profile"] = "service_oauth"
    else:
        arguments["authentication"]["authentication"]["allowed_destination_binding_ids"] = [
            "other-binding"
        ]
    before = copy.deepcopy(arguments)
    prefix = "integration" if transport in {"rest", "smtp"} else "mcp"
    suffix = "binding" if failure == "binding" else "authentication"
    with pytest.raises(ValueError, match=f"^configuration_references_{prefix}_{suffix}$") as caught:
        owner._integration_binding_authentication(**arguments)
    assert caught.value.__cause__ is None
    assert arguments == before


@pytest.mark.parametrize("transport", ["rest", "smtp", "streamable_http"])
def test_missing_binding_precedes_authentication_checks(transport):
    arguments = declarations(transport)
    arguments["bindings"].clear()
    del arguments["integration"]["authentication_profile_id"]
    prefix = "integration" if transport in {"rest", "smtp"} else "mcp"
    with pytest.raises(ValueError, match=f"^configuration_references_{prefix}_binding$"):
        owner._integration_binding_authentication(**arguments)


@pytest.mark.parametrize("mode", ["none", "service_api_key"])
def test_common_helper_does_not_add_target_or_protocol_policy(mode):
    arguments = declarations("smtp", mode)
    binding = arguments["bindings"]["binding"]
    binding.update(kind="smtp", endpoint=None)
    authentication = arguments["authentication"]["authentication"]
    authentication["target"] = {"kind": "provider_api", "definition_id": "unchecked-target"}
    arguments["integration"].update(
        protocol_revision="unchecked-revision",
        tool_definition_ids=["unchecked-tool"],
    )
    before = copy.deepcopy(arguments)
    assert owner._integration_binding_authentication(**arguments) == (binding, authentication)
    assert arguments == before


def mcp_call_arguments():
    """Minimal declarations for the existing private loop, not schema admission."""
    arguments = declarations()
    integration = arguments["integration"]
    integration.update(
        protocol_revision="revision",
        mcp_server_id="server",
        tool_definition_ids=[],
        allowed_read_tools=[],
    )
    profile = {
        "spec": {
            "integration_profiles": [integration],
            "services": list(arguments["bindings"].values()),
        }
    }
    registry = {
        "authentication_profiles": list(arguments["authentication"].values()),
        "tools": [],
        "mcp_servers": [
            {
                "server_id": "server",
                "transport": "streamable_http",
                "protocol_revision": "revision",
                "auth_profiles": ["none", "service_api_key"],
                "configuration_schema_artifact_id": "schema",
                "configuration_schema_digest": "a" * 64,
                "deployment": "hosted",
            }
        ],
    }
    artifacts = {"schema": {"digest": "a" * 64, "kind": "schema", "digest_kind": "blob"}}
    return profile, registry, artifacts, "registry-carrier"


def test_existing_loop_calls_common_helper_once_per_profile_in_input_order(monkeypatch):
    arguments = mcp_call_arguments()
    profile, registry, _, _ = arguments
    mcp = profile["spec"]["integration_profiles"][0]
    first = {**mcp, "profile_id": "z-native", "transport": "rest"}
    last = {**mcp, "profile_id": "a-native", "transport": "smtp"}
    # Native profiles continue after the common checks without MCP target/tool
    # interpretation. The later native kernel has its separate selected policy.
    first["mcp_server_id"] = last["mcp_server_id"] = "unchecked-native-server"
    first["tool_definition_ids"] = last["tool_definition_ids"] = ["unchecked-native-tool"]
    profile["spec"]["integration_profiles"] = [first, mcp, last]
    before = copy.deepcopy(arguments)
    calls = []
    original = owner._integration_binding_authentication

    def observe(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(owner, "_integration_binding_authentication", observe)
    references, artifacts, unchecked = owner._mcp_references(*arguments)
    assert [row["integration"]["profile_id"] for row in calls] == [
        "z-native",
        "integration",
        "a-native",
    ]
    assert all(row["bindings"] is calls[0]["bindings"] for row in calls)
    assert all(row["authentication"] is calls[0]["authentication"] for row in calls)
    assert calls[0]["authentication"]["authentication"] is registry["authentication_profiles"][0]
    assert references == (
        ("integration", "authentication", "authentication"),
        ("integration", "binding", "binding"),
        ("integration", "server", "server"),
    )
    assert artifacts == (
        ("server", "server", "configuration_schema", "schema", "a" * 64, "schema", "blob"),
    )
    assert unchecked == ("a-native", "z-native")
    assert arguments == before


@pytest.mark.parametrize("transport", ["rest", "smtp", "streamable_http"])
def test_existing_loop_preserves_common_failure_without_later_profiles(monkeypatch, transport):
    arguments = mcp_call_arguments()
    profile = arguments[0]
    first = profile["spec"]["integration_profiles"][0]
    first["transport"] = transport
    first["binding_id"] = "unavailable"
    profile["spec"]["integration_profiles"].append({**first, "profile_id": "later"})
    calls = []
    original = owner._integration_binding_authentication

    def observe(**kwargs):
        calls.append(kwargs["integration"]["profile_id"])
        return original(**kwargs)

    monkeypatch.setattr(owner, "_integration_binding_authentication", observe)
    prefix = "integration" if transport in {"rest", "smtp"} else "mcp"
    before = copy.deepcopy(arguments)
    with pytest.raises(ValueError, match=f"^configuration_references_{prefix}_binding$"):
        owner._mcp_references(*arguments)
    assert calls == ["integration"]
    assert arguments == before


@pytest.mark.parametrize("mode", ["none", "service_api_key"])
def test_mcp_target_check_stays_in_existing_protocol_loop(mode):
    arguments = mcp_call_arguments()
    profile, registry, _, _ = arguments
    profile["spec"]["integration_profiles"][0]["auth_profile"] = mode
    registry["authentication_profiles"][0].update(
        auth_profile=mode,
        target={"kind": "mcp", "definition_id": "wrong-server"},
    )
    before = copy.deepcopy(arguments)
    with pytest.raises(ValueError, match="^configuration_references_mcp_authentication$"):
        owner._mcp_references(*arguments)
    assert arguments == before


def test_existing_server_check_still_precedes_mcp_target_check():
    arguments = mcp_call_arguments()
    arguments[1]["mcp_servers"].clear()
    arguments[1]["authentication_profiles"][0]["target"] = {"kind": "mcp", "definition_id": "wrong"}
    with pytest.raises(ValueError, match="^configuration_references_mcp_server$"):
        owner._mcp_references(*arguments)
