"""Native declaration shapes only; semantic joins and runtime remain separate owners."""

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
HASH = "a" * 64
REST_KINDS = (
    "object_storage",
    "model",
    "embedding",
    "extraction",
    "slack",
    "jira",
    "confluence",
    "github",
    "telemetry",
    "site",
    "mcp",
    "gitlab",
)
REST_AUTH = (
    "none",
    "service_api_key",
    "service_oauth",
    "delegated_oauth",
    "github_app",
    "workload_identity",
    "smtp_password",
    "smtp_app_password",
    "smtp_expiring_token",
)
SMTP_AUTH = (
    "smtp_password",
    "smtp_app_password",
    "smtp_expiring_token",
    "service_oauth",
    "delegated_oauth",
)


@pytest.fixture(scope="module")
def schema():
    return json.loads((ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes())


@pytest.fixture(scope="module")
def fixtures():
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    return {row["name"]: row for row in rows}


def valid(schema, definition, value):
    selected = {"$ref": "#/$defs/" + definition, "$defs": schema["$defs"]}
    return Draft202012Validator(selected, format_checker=FormatChecker()).is_valid(value)


def rest_operation():
    return {
        "operation_id": "read-item",
        "method": "GET",
        "path_segments": [{"literal": "items"}, {"parameter": "item_id"}],
        "query_parameter_names": ["include", "page-size"],
    }


def tool_binding(transport="rest"):
    return {
        "tool_id": "native-domain-tool",
        "tool_definition_sha256": HASH,
        "authorization_policy_sha256": HASH,
        "action_template_sha256": None,
        "action_target_type": None,
        "execution_route_id": "tool-execution-route",
        "executor_id": None,
        "operations": [rest_operation()] if transport == "rest" else ["submit_email"],
    }


def rest_policy():
    return {
        "allowed_ports": [443, 8443],
        "redirects": "deny",
        "credential_destination": "selected_binding_origin",
    }


def smtp_policy():
    return {
        "port_tls_pairs": [
            {"port": 465, "tls_mode": "implicit_tls"},
            {"port": 587, "tls_mode": "starttls_required"},
        ],
        "minimum_tls": "1.2",
        "bdat": False,
    }


def native_definition(transport="rest"):
    smtp = transport == "smtp"
    return {
        "target": {"kind": "smtp" if smtp else "provider_api", "definition_id": "adapter"},
        "transport": transport,
        "protocol_revision": "revision-1",
        "purpose": "email_submission" if smtp else "agent_tools",
        "enabled": True,
        "auth_profiles": ["smtp_password" if smtp else "service_api_key"],
        "service_kinds": ["smtp" if smtp else "github"],
        "implementation": {"artifact_id": "native-adapter-image", "digest": HASH},
        "tool_bindings": [tool_binding(transport)],
        "protocol_policy": smtp_policy() if smtp else rest_policy(),
    }


def native_profile(fixtures, transport):
    profile = copy.deepcopy(fixtures["IntegrationProfile-valid"]["value"])
    profile.update(
        transport=transport,
        mcp_server_id=None,
        native_connection_request_sha256=HASH,
    )
    if transport == "smtp":
        profile["auth_profile"] = "smtp_password"
    return profile


def smtp_service(fixtures):
    service = copy.deepcopy(fixtures["ServiceBinding-valid"]["value"])
    service.update(kind="smtp", endpoint=None, secret_refs=[])
    return service


def test_schema_and_exact_deployment_application_mirrors(schema):
    Draft202012Validator.check_schema(schema)
    original = (ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes()
    for mirror in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (ROOT / mirror).read_bytes() == original


def test_current_registry_v4_explicit_empty_native_catalog(fixtures, schema):
    registry = copy.deepcopy(fixtures["RegistryBundle-valid"]["value"])
    assert registry["schema_version"] == 4
    assert registry["native_protocols"] == []
    assert valid(schema, "RegistryBundle", registry)
    del registry["native_protocols"]
    assert not valid(schema, "RegistryBundle", registry)


@pytest.mark.parametrize("include_native", [False, True])
def test_v3_registry_is_not_current_even_with_native_field(fixtures, schema, include_native):
    registry = copy.deepcopy(fixtures["RegistryBundle-valid"]["value"])
    registry["schema_version"] = 3
    if not include_native:
        del registry["native_protocols"]
    assert not valid(schema, "RegistryBundle", registry)


def test_existing_current_registry_extra_authority_denial_survives(fixtures, schema):
    registry = fixtures["RegistryBundle-extra-field-invalid"]["value"]
    assert registry["schema_version"] == 4
    assert registry["native_protocols"] == []
    assert not valid(schema, "RegistryBundle", registry)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
@pytest.mark.parametrize("enabled", [False, True])
def test_well_shaped_native_catalog_rows_include_disabled(schema, transport, enabled):
    row = native_definition(transport)
    row["enabled"] = enabled
    assert valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("bad", ["definition", "implementation", "target", "binding", "policy"])
def test_registry_checks_unselected_and_disabled_nested_extra_fields(
    fixtures, schema, enabled, bad
):
    registry = copy.deepcopy(fixtures["RegistryBundle-valid"]["value"])
    row = native_definition()
    row["enabled"] = enabled
    targets = {
        "definition": row,
        "implementation": row["implementation"],
        "target": row["target"],
        "binding": row["tool_bindings"][0],
        "policy": row["protocol_policy"],
    }
    targets[bad]["untrusted_extra"] = "not-allowed"
    registry["native_protocols"] = [row]
    assert not valid(schema, "RegistryBundle", registry)


@pytest.mark.parametrize(
    ("definition", "value"),
    [
        ("NativeProtocolDefinition", native_definition()),
        ("NativeToolBinding", tool_binding()),
        ("NativeRestOperation", rest_operation()),
        ("NativeRestProtocolPolicy", rest_policy()),
        ("NativeSmtpProtocolPolicy", smtp_policy()),
        ("NativePortTlsPair", {"port": 465, "tls_mode": "implicit_tls"}),
        ("NativeRestPathSegment", {"literal": "items"}),
        ("NativeRestPathSegment", {"parameter": "item_id"}),
    ],
)
def test_closed_objects_require_every_declared_wire_field(schema, definition, value):
    assert valid(schema, definition, value)
    for field in value:
        missing = copy.deepcopy(value)
        del missing[field]
        assert not valid(schema, definition, missing), field
    extra = dict(value, extra=True)
    assert not valid(schema, definition, extra)


@pytest.mark.parametrize("field", ["action_template_sha256", "action_target_type", "executor_id"])
def test_binding_nullable_fields_are_required_and_accept_actual_values(schema, field):
    binding = tool_binding()
    assert valid(schema, "NativeToolBinding", binding)
    binding[field] = HASH if field.endswith("sha256") else "declared-id"
    assert valid(schema, "NativeToolBinding", binding)
    binding[field] = ""
    assert not valid(schema, "NativeToolBinding", binding)


@pytest.mark.parametrize(
    "field", ["tool_definition_sha256", "authorization_policy_sha256", "action_template_sha256"]
)
@pytest.mark.parametrize("bad", ["A" * 64, "g" * 64, "a" * 63, "a" * 65, HASH + "\n", False])
def test_binding_hashes_are_exact_lowercase_sha256(schema, field, bad):
    binding = tool_binding()
    binding[field] = bad
    assert not valid(schema, "NativeToolBinding", binding)


@pytest.mark.parametrize(
    "field", ["tool_id", "execution_route_id", "action_target_type", "executor_id"]
)
def test_binding_ids_use_existing_nonempty_bounded_form(schema, field):
    binding = tool_binding()
    binding[field] = "x" * 512
    assert valid(schema, "NativeToolBinding", binding)
    for bad in ("", "x" * 513, 1):
        binding[field] = bad
        assert not valid(schema, "NativeToolBinding", binding)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_transport_narrows_operations_and_policy(schema, transport):
    row = native_definition(transport)
    other = "smtp" if transport == "rest" else "rest"
    row["tool_bindings"][0]["operations"] = tool_binding(other)["operations"]
    assert not valid(schema, "NativeProtocolDefinition", row)
    row = native_definition(transport)
    row["protocol_policy"] = native_definition(other)["protocol_policy"]
    assert not valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize(
    "operations",
    [["send_email"], ["submit_email", "submit_email"], [rest_operation(), "submit_email"], {}],
)
def test_binding_operation_union_rejects_unknown_and_mixed_forms(schema, operations):
    binding = tool_binding()
    binding["operations"] = operations
    assert not valid(schema, "NativeToolBinding", binding)


@pytest.mark.parametrize("mode", REST_AUTH)
def test_rest_auth_vocabulary_is_shape_only(schema, mode):
    row = native_definition()
    row["auth_profiles"] = [mode]
    assert valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize("mode", SMTP_AUTH)
def test_smtp_auth_subset(schema, mode):
    row = native_definition("smtp")
    row["auth_profiles"] = [mode]
    assert valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize(
    "mode", ["none", "service_api_key", "github_app", "workload_identity", "ssh_key"]
)
def test_smtp_excludes_other_auth_modes(schema, mode):
    row = native_definition("smtp")
    row["auth_profiles"] = [mode]
    assert not valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize("kind", REST_KINDS)
def test_existing_non_smtp_service_kinds_remain_structural_rest_choices(schema, kind):
    row = native_definition()
    row["service_kinds"] = [kind]
    assert valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize("field", ["auth_profiles", "service_kinds"])
@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_catalog_vocabularies_are_explicit_nonempty_unique_subsets(schema, field, transport):
    row = native_definition(transport)
    original = row[field][0]
    for bad in ([], [original, original], ["unknown"], [1], None):
        row[field] = bad
        assert not valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize(
    ("transport", "field", "bad"),
    [
        ("rest", "purpose", "email_submission"),
        ("smtp", "purpose", "agent_tools"),
        ("smtp", "purpose", "source_acquisition"),
        ("rest", "service_kinds", ["smtp"]),
        ("smtp", "service_kinds", ["smtp", "github"]),
        ("smtp", "service_kinds", ["github"]),
        ("rest", "target", {"kind": "smtp", "definition_id": "adapter"}),
        ("smtp", "target", {"kind": "provider_api", "definition_id": "adapter"}),
        ("rest", "transport", "stdio"),
        ("rest", "enabled", 1),
        ("rest", "protocol_revision", ""),
        ("rest", "protocol_revision", "x" * 513),
    ],
)
def test_native_definition_transport_constraints(schema, transport, field, bad):
    row = native_definition(transport)
    row[field] = bad
    assert not valid(schema, "NativeProtocolDefinition", row)


def test_rest_source_acquisition_and_full_vocabularies(schema):
    row = native_definition()
    row.update(
        purpose="source_acquisition", auth_profiles=list(REST_AUTH), service_kinds=list(REST_KINDS)
    )
    assert valid(schema, "NativeProtocolDefinition", row)


def test_implementation_is_only_a_bounded_artifact_and_digest_pair(schema):
    row = native_definition()
    for bad in (
        {},
        {"artifact_id": "", "digest": HASH},
        {"artifact_id": "x" * 513, "digest": HASH},
        {"artifact_id": "adapter", "digest": HASH + "\n"},
        {"artifact_id": "adapter", "digest": HASH, "qualified": True},
    ):
        row["implementation"] = bad
        assert not valid(schema, "NativeProtocolDefinition", row)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_catalog_binding_bound_does_not_replace_selected_tool_semantics(schema, transport):
    row = native_definition(transport)
    row["tool_bindings"] = [dict(tool_binding(transport), tool_id=f"tool-{i}") for i in range(100)]
    assert valid(schema, "NativeProtocolDefinition", row)
    row["tool_bindings"].append(tool_binding(transport))
    assert not valid(schema, "NativeProtocolDefinition", row)


def test_native_definition_count_bound(fixtures, schema):
    registry = copy.deepcopy(fixtures["RegistryBundle-valid"]["value"])
    registry["native_protocols"] = [
        dict(native_definition(), target={"kind": "provider_api", "definition_id": f"adapter-{i}"})
        for i in range(100)
    ]
    assert valid(schema, "RegistryBundle", registry)
    registry["native_protocols"].append(native_definition())
    assert not valid(schema, "RegistryBundle", registry)


def test_rest_operation_count_bound(schema):
    binding = tool_binding()
    binding["operations"] = [
        dict(rest_operation(), operation_id=f"operation-{i}") for i in range(32)
    ]
    assert valid(schema, "NativeToolBinding", binding)
    binding["operations"].append(rest_operation())
    assert not valid(schema, "NativeToolBinding", binding)


@pytest.mark.parametrize("method", ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_rest_methods_are_explicit_and_root_path_is_valid(schema, method):
    operation = rest_operation()
    operation.update(method=method, path_segments=[], query_parameter_names=[])
    assert valid(schema, "NativeRestOperation", operation)


@pytest.mark.parametrize("method", ["get", "TRACE", "CONNECT", "GET\n", ""])
def test_rest_method_denials(schema, method):
    operation = rest_operation()
    operation["method"] = method
    assert not valid(schema, "NativeRestOperation", operation)


@pytest.mark.parametrize("field", ["path_segments", "query_parameter_names"])
def test_per_operation_list_bounds(schema, field):
    operation = rest_operation()
    operation[field] = (
        [{"literal": f"p{i}"} for i in range(64)]
        if field == "path_segments"
        else [f"q{i}" for i in range(64)]
    )
    assert valid(schema, "NativeRestOperation", operation)
    operation[field].append({"literal": "extra"} if field == "path_segments" else "extra")
    assert not valid(schema, "NativeRestOperation", operation)


@pytest.mark.parametrize("value", ["a", "AZaz09._~-", "x" * 128, "...", "a..b"])
def test_literal_ascii_grammar(schema, value):
    assert valid(schema, "NativeRestPathSegment", {"literal": value})


@pytest.mark.parametrize(
    "value", ["", ".", "..", "a/b", "%2e", "*", "a b", "é", "x" * 129, "a\n", "a\r", "a\x00"]
)
def test_literal_denials_include_final_newline_and_no_decoding(schema, value):
    assert not valid(schema, "NativeRestPathSegment", {"literal": value})


@pytest.mark.parametrize("value", ["_", "a", "A_09", "x" * 64])
def test_parameter_ascii_grammar(schema, value):
    assert valid(schema, "NativeRestPathSegment", {"parameter": value})


@pytest.mark.parametrize(
    "value", ["", "9id", "a-b", "a.b", "a/b", "{id}", "é", "x" * 65, "a\n", "a\x00"]
)
def test_parameter_denials(schema, value):
    assert not valid(schema, "NativeRestPathSegment", {"parameter": value})


@pytest.mark.parametrize(
    "value", [{}, {"literal": "x", "parameter": "x"}, {"regex": ".*"}, "literal", None]
)
def test_path_segment_is_exactly_one_closed_variant(schema, value):
    assert not valid(schema, "NativeRestPathSegment", value)


@pytest.mark.parametrize(
    "values", [["name", "name"], [""], ["a/b"], ["name\n"], ["é"], ["x" * 129], [1]]
)
def test_query_names_are_unique_bounded_ascii(schema, values):
    operation = rest_operation()
    operation["query_parameter_names"] = values
    assert not valid(schema, "NativeRestOperation", operation)


def test_query_dot_names_do_not_inherit_literal_dot_segment_denial(schema):
    operation = rest_operation()
    operation["query_parameter_names"] = [".", "..", "AZaz09._~-", "x" * 128]
    assert valid(schema, "NativeRestOperation", operation)


@pytest.mark.parametrize(
    "ports", [[], [0], [65536], [443, 443], [True], [1.5], ["443"], list(range(1, 18))]
)
def test_rest_port_denials(schema, ports):
    policy = rest_policy()
    policy["allowed_ports"] = ports
    assert not valid(schema, "NativeRestProtocolPolicy", policy)


def test_rest_port_edges_and_maximum_count(schema):
    policy = rest_policy()
    for ports in ([1, 65535], list(range(1, 17))):
        policy["allowed_ports"] = ports
        assert valid(schema, "NativeRestProtocolPolicy", policy)


@pytest.mark.parametrize(
    ("field", "bad"), [("redirects", "follow"), ("credential_destination", "request_origin")]
)
def test_rest_policy_fixed_destination_and_redirect_rule(schema, field, bad):
    policy = rest_policy()
    policy[field] = bad
    assert not valid(schema, "NativeRestProtocolPolicy", policy)


def test_smtp_policy_requires_both_exact_pairs_in_either_order(schema):
    policy = smtp_policy()
    policy["port_tls_pairs"].reverse()
    assert valid(schema, "NativeSmtpProtocolPolicy", policy)
    for pairs in (
        [],
        policy["port_tls_pairs"][:1],
        [policy["port_tls_pairs"][0]] * 2,
        policy["port_tls_pairs"] * 2,
    ):
        assert not valid(schema, "NativeSmtpProtocolPolicy", dict(policy, port_tls_pairs=pairs))


@pytest.mark.parametrize(
    "pair",
    [
        {"port": 25, "tls_mode": "starttls_required"},
        {"port": 465, "tls_mode": "starttls_required"},
        {"port": 587, "tls_mode": "implicit_tls"},
        {"port": 587, "tls_mode": "starttls_optional"},
        {"port": "465", "tls_mode": "implicit_tls"},
        {"port": 465, "tls_mode": "implicit_tls", "fallback": True},
    ],
)
def test_smtp_port_tls_pairs_have_no_fallback(schema, pair):
    assert not valid(schema, "NativePortTlsPair", pair)


@pytest.mark.parametrize(
    ("field", "bad"), [("minimum_tls", "1.3"), ("minimum_tls", 1.2), ("bdat", True), ("bdat", 0)]
)
def test_smtp_policy_fixed_wire_values(schema, field, bad):
    policy = smtp_policy()
    policy[field] = bad
    assert not valid(schema, "NativeSmtpProtocolPolicy", policy)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_native_integration_requires_request_pin(fixtures, schema, transport):
    profile = native_profile(fixtures, transport)
    assert valid(schema, "IntegrationProfile", profile)
    del profile["native_connection_request_sha256"]
    assert not valid(schema, "IntegrationProfile", profile)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
@pytest.mark.parametrize("bad", [None, "A" * 64, "a" * 63, HASH + "\n", False])
def test_native_integration_request_pin_is_exact(fixtures, schema, transport, bad):
    profile = native_profile(fixtures, transport)
    profile["native_connection_request_sha256"] = bad
    assert not valid(schema, "IntegrationProfile", profile)


@pytest.mark.parametrize("transport", ["stdio", "streamable_http"])
@pytest.mark.parametrize("bad", [None, HASH])
def test_mcp_profiles_forbid_native_pin_even_null(fixtures, schema, transport, bad):
    profile = copy.deepcopy(fixtures["IntegrationProfile-valid"]["value"])
    profile["transport"] = transport
    assert valid(schema, "IntegrationProfile", profile)
    profile["native_connection_request_sha256"] = bad
    assert not valid(schema, "IntegrationProfile", profile)


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_native_integration_keeps_mcp_null_requirement(fixtures, schema, transport):
    profile = native_profile(fixtures, transport)
    profile["mcp_server_id"] = "not-native"
    assert not valid(schema, "IntegrationProfile", profile)


@pytest.mark.parametrize(
    ("field", "bad"), [("writer_route_id", None), ("allowed_read_tools", ["read"])]
)
def test_smtp_existing_writer_and_no_read_constraints_survive(fixtures, schema, field, bad):
    profile = native_profile(fixtures, "smtp")
    profile[field] = bad
    assert not valid(schema, "IntegrationProfile", profile)


def test_smtp_service_is_null_endpoint_without_credential_or_wif_fields(fixtures, schema):
    assert valid(schema, "ServiceBinding", smtp_service(fixtures))


@pytest.mark.parametrize("bad", [None, "workload-binding"])
def test_smtp_service_forbids_wif_even_null(fixtures, schema, bad):
    service = smtp_service(fixtures)
    service["workload_identity_binding_id"] = bad
    assert not valid(schema, "ServiceBinding", service)


def test_smtp_service_cannot_carry_endpoint_or_secret_reference(fixtures, schema):
    service = smtp_service(fixtures)
    for endpoint in ("https://mail.example.invalid", "smtp://mail.example.invalid", ""):
        service["endpoint"] = endpoint
        assert not valid(schema, "ServiceBinding", service)
    service = smtp_service(fixtures)
    service["secret_refs"] = [copy.deepcopy(fixtures["SecretRef-valid"]["value"])]
    assert not valid(schema, "ServiceBinding", service)


@pytest.mark.parametrize("kind", REST_KINDS)
def test_existing_binding_kinds_retain_https_endpoint_requirement(fixtures, schema, kind):
    service = copy.deepcopy(fixtures["ServiceBinding-valid"]["value"])
    service["kind"] = kind
    assert valid(schema, "ServiceBinding", service)
    for bad in (None, "http://example.invalid", "https://user@example.invalid"):
        service["endpoint"] = bad
        assert not valid(schema, "ServiceBinding", service)


def test_existing_wif_empty_secret_rule_survives(fixtures, schema):
    service = copy.deepcopy(fixtures["ServiceBinding-valid"]["value"])
    service["workload_identity_binding_id"] = "workload-binding"
    assert valid(schema, "ServiceBinding", service)
    service["secret_refs"] = [copy.deepcopy(fixtures["SecretRef-valid"]["value"])]
    assert not valid(schema, "ServiceBinding", service)


def test_current_smtp_design_fixture_has_request_pin(schema):
    rows = json.loads((ROOT / "docs/contracts/fixtures/design-closure.json").read_bytes())[
        "fixtures"
    ]
    row = next(row for row in rows if row["name"] == "smtp-integration-profile-satisfiable")
    assert row["expected_valid"] is True
    assert row["value"]["native_connection_request_sha256"] == HASH
    assert valid(schema, "IntegrationProfile", row["value"])
