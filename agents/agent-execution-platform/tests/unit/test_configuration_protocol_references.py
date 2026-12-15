"""Pure declaration controls; no signature, provider, credential, or current authority."""

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError, asdict, fields, replace
from pathlib import Path
from threading import Event

import pytest
from tests.fixtures.configuration_protocol_references import native_documents
from tests.unit.test_configuration_references import reseal

from ai_support import configuration_protocol_references as subject
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "configuration_protocol_references_"
ENVIRONMENT = "native-test-environment"


def documents(transport="rest", *, auth_profile=None):
    return native_documents(transport, auth_profile=auth_profile, environment_id=ENVIRONMENT)


@pytest.fixture(scope="module")
def schema():
    # The parent composes the real frozen schema and helpers before any execution.
    return json.loads((ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes())


def sha(value):
    return hashlib.sha256(value).hexdigest()


def snapshot(requests, event=None):
    return subject._snapshot_native_connection_requests(
        raw_native_connection_requests_by_connection_id=requests,
        cancel_event=event if event is not None else Event(),
    )


def arguments(document, schema, event=None):
    return {
        "raw_payload": canonical_json(document.payload),
        "raw_manifest": canonical_json(document.manifest),
        "raw_registry": canonical_json(document.registry),
        "schema": schema,
        "expected_environment_id": ENVIRONMENT,
        "cancel_event": event if event is not None else Event(),
    }


def all_profiles(document, schema, *, requests=None, event=None):
    supplied = document.requests if requests is None else requests
    operation_event = event if event is not None else Event()
    return subject._check_native_protocol_all(
        requests=snapshot(supplied, operation_event),
        **arguments(document, schema, operation_event),
    )


def one_profile(document, schema, **changes):
    supplied = {
        "integration_profile_id": document.profile["profile_id"],
        "connection_id": document.profile["connection_id"],
        "raw_connection_request": document.requests[document.profile["connection_id"]],
        **arguments(document, schema),
    }
    supplied.update(changes)
    return subject._check_native_protocol_one(**supplied)


def reseal_registry(document):
    carrier = next(
        row for row in document.manifest["artifacts"] if row["artifact_id"] == "registry-v2"
    )
    # Preserve the existing fixture owner's sole inner-registry/carrier algorithm.
    reseal(document.payload, document.registry, carrier)


def refresh_request(document):
    document.raw_request = canonical_json(document.request)
    document.requests[document.profile["connection_id"]] = document.raw_request
    document.profile["native_connection_request_sha256"] = sha(document.raw_request)


def selected_tool(document):
    identity = document.profile["tool_definition_ids"][0]
    return next(row for row in document.registry["tools"] if row["tool_id"] == identity)


def selected_binding(document):
    identity = document.profile["tool_definition_ids"][0]
    return next(row for row in document.definition["tool_bindings"] if row["tool_id"] == identity)


def selected_policy(document):
    identity = selected_tool(document)["authorization_policy_id"]
    return next(row for row in document.registry["policies"] if row["policy_id"] == identity)


def selected_action(document):
    identity = selected_tool(document)["action_template_id"]
    return next(row for row in document.registry["actions"] if row["template_id"] == identity)


def sync_tool_pins(document):
    binding = selected_binding(document)
    tool = selected_tool(document)
    binding["tool_definition_sha256"] = sha(canonical_json(tool))
    binding["authorization_policy_sha256"] = sha(canonical_json(selected_policy(document)))
    binding["action_template_sha256"] = (
        sha(canonical_json(selected_action(document)))
        if tool["action_template_id"] is not None
        else None
    )
    reseal_registry(document)


def rest_action(document, tool_effect, action_effect):
    action = copy.deepcopy(selected_action(documents("smtp")))
    action.update(
        template_id="rest-action",
        effect_class=action_effect,
        approval_requirement="task_scope",
        allowed_target_types=["resource-object"],
        executor_id="distinct-action-executor",
    )
    document.registry["actions"].append(action)
    tool = selected_tool(document)
    tool.update(effect_class=tool_effect, action_template_id=action["template_id"])
    policy = selected_policy(document)
    policy.update(
        allowed_action_template_ids=[action["template_id"]],
        human_gated_action_ids=[],
        prohibited_action_ids=[],
    )
    binding = selected_binding(document)
    binding.update(action_target_type="resource-object", executor_id=action["executor_id"])
    document.profile.update(writer_route_id=tool["execution_route_id"], allowed_read_tools=[])
    sync_tool_pins(document)


def service(document):
    return next(
        row
        for row in document.payload["spec"]["services"]
        if row["binding_id"] == document.profile["binding_id"]
    )


def another_profile(document, *, request_bytes=None):
    row = copy.deepcopy(document.profile)
    row["profile_id"] = "second-native-profile"
    row["connection_id"] = "second-native-connection"
    request = copy.deepcopy(document.request)
    request["integration_profile_id"] = row["profile_id"]
    raw = canonical_json(request) if request_bytes is None else request_bytes
    row["native_connection_request_sha256"] = sha(raw)
    document.payload["spec"]["integration_profiles"].append(row)
    document.requests[row["connection_id"]] = raw
    return row


class DictSubclass(dict):
    pass


class StringSubclass(str):
    pass


class BytesSubclass(bytes):
    pass


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_reseal_registry_preserves_the_distinct_metadata_artifact(transport):
    document = documents(transport)
    artifacts = {row["artifact_id"]: row for row in document.manifest["artifacts"]}
    assert artifacts["registry-v2"]["catalog_id"] == artifacts["policy:aep-policy"]["catalog_id"]
    document.definition["protocol_revision"] += "-resealed"
    expected_payload, expected_registry, expected_manifest = copy.deepcopy(
        (document.payload, document.registry, document.manifest)
    )
    expected_registry["digest"] = sha(
        canonical_json(
            {k: v for k, v in expected_registry.items() if k not in {"digest", "signature_ref"}}
        )
    )
    expected_payload["spec"]["policy_bundle_digest"] = expected_registry["digest"]
    expected_carrier = next(
        row for row in expected_manifest["artifacts"] if row["artifact_id"] == "registry-v2"
    )
    expected_carrier["digest"] = sha(canonical_json(expected_registry))
    assert expected_carrier["digest"] != artifacts["registry-v2"]["digest"]
    for evidence in expected_carrier["evidence"]:
        evidence["subject_digest"] = expected_carrier["digest"]

    reseal_registry(document)

    assert document.payload == expected_payload
    assert document.registry == expected_registry
    assert document.manifest == expected_manifest


@pytest.mark.parametrize("value", [None, [], (), DictSubclass(connection=b"{}")])
def test_snapshot_requires_concrete_dictionary(value):
    with pytest.raises(ValueError, match="^" + PREFIX + "request_map$"):
        snapshot(value)


@pytest.mark.parametrize("key", ["", "x" * 513, "a\x00b", "\ud800", 1, True, StringSubclass("id")])
def test_snapshot_key_validation(key):
    with pytest.raises(ValueError, match="^" + PREFIX + "request_key$"):
        snapshot({key: b"{}"})


@pytest.mark.parametrize(
    "raw",
    [b"", "{}", bytearray(b"{}"), memoryview(b"{}"), BytesSubclass(b"{}"), b"x" * (1048576 + 1)],
)
def test_snapshot_only_owns_bounded_concrete_immutable_bytes(raw):
    with pytest.raises(ValueError, match="^" + PREFIX + "request_bytes$"):
        snapshot({"id": raw})


def test_snapshot_detaches_map_but_never_parses_or_authenticates():
    supplied = {"b": b"not JSON", "a": b"another opaque request"}
    captured = snapshot(supplied)
    supplied.clear()
    assert tuple(row.connection_id for row in captured.entries) == ("a", "b")
    assert captured.total_bytes == len(b"not JSON") + len(b"another opaque request")
    assert captured.entries[1].request_sha256 == sha(b"not JSON")
    assert b"not JSON".decode() not in repr(captured)
    assert not hasattr(captured, "__dict__")
    with pytest.raises(FrozenInstanceError):
        captured.total_bytes = 0


def test_snapshot_exact_count_and_total_bounds_charge_reused_bytes():
    assert len(snapshot({str(i): b"x" for i in range(30)}).entries) == 30
    with pytest.raises(ValueError, match="^" + PREFIX + "request_limit$"):
        snapshot({str(i): b"x" for i in range(31)})
    block = b"x" * 1048576
    assert snapshot({str(i): block for i in range(16)}).total_bytes == 16777216
    with pytest.raises(ValueError, match="^" + PREFIX + "request_limit$"):
        snapshot({str(i): block for i in range(17)})


@pytest.mark.parametrize(
    "case", ["tuple", "total_bool", "total_wrong", "entry", "digest", "duplicate"]
)
def test_constructed_snapshot_is_revalidated_before_originals(schema, case):
    document = documents()
    captured = snapshot(document.requests)
    first = captured.entries[0]
    if case == "tuple":
        captured = replace(captured, entries=list(captured.entries))
    elif case == "total_bool":
        captured = replace(captured, total_bytes=True)
    elif case == "total_wrong":
        captured = replace(captured, total_bytes=captured.total_bytes + 1)
    elif case == "entry":
        captured = replace(captured, entries=({"request_bytes": first.request_bytes},))
    elif case == "digest":
        captured = replace(captured, entries=(replace(first, request_sha256="0" * 64),))
    else:
        captured = replace(captured, entries=(first, first), total_bytes=2 * captured.total_bytes)
    with pytest.raises(ValueError, match="^" + PREFIX + "request_map$"):
        subject._check_native_protocol_all(requests=captured, **arguments(document, schema))


@pytest.mark.parametrize("transport", ["rest", "smtp"])
def test_real_unsigned_fixture_all_and_one_share_identical_membership(schema, transport):
    document = documents(transport)
    before = copy.deepcopy(
        (document.payload, document.registry, document.manifest, document.requests, schema)
    )
    all_result = all_profiles(document, schema)
    one_result = one_profile(document, schema)
    assert all_result.selection == "all_native"
    assert one_result.selection == "one_native"
    assert all_result.profiles == one_result.profiles
    assert all_result.artifact_references == one_result.artifact_references
    assert all_result.remaining_native_profile_ids == one_result.remaining_native_profile_ids == ()
    assert all_result.unchecked_current_authority_profile_ids == (document.profile["profile_id"],)
    assert all_result.payload_sha256 == sha(canonical_json(document.payload))
    assert all_result.manifest_sha256 == sha(canonical_json(document.manifest))
    assert all_result.registry_sha256 == sha(canonical_json(document.registry))
    assert all_result.qualified_for_runtime is one_result.qualified_for_runtime is False
    assert before == (
        document.payload,
        document.registry,
        document.manifest,
        document.requests,
        schema,
    )


def test_correspondence_digest_covers_exact_version_and_false_qualification(schema):
    result = all_profiles(documents(), schema)
    expected = sha(canonical_json({"version": 1, **asdict(result)}))
    assert result.correspondence_sha256 == expected
    assert "correspondence_sha256" not in {field.name for field in fields(result)}
    assert not next(field for field in fields(result) if field.name == "qualified_for_runtime").init
    assert not hasattr(result, "__dict__")
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        result.correspondence_sha256 = "0" * 64
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True


def test_results_preserve_each_profile_and_complete_consuming_artifact_edges(schema):
    document = documents()
    second = another_profile(document)
    result = all_profiles(document, schema)
    assert tuple(row.profile_id for row in result.profiles) == tuple(
        sorted([document.profile["profile_id"], second["profile_id"]])
    )
    assert result.profiles[0].tools == result.profiles[1].tools
    tool_id = selected_tool(document)["tool_id"]
    tool_edges = [
        row
        for row in result.artifact_references
        if row.owner_kind == "tool" and row.owner_id == tool_id
    ]
    assert {row.field for row in tool_edges} == {"input_schema", "output_schema", "model_metadata"}
    assert len(tool_edges) == 3
    owner_id = sha(
        canonical_json(
            [
                document.definition["target"]["kind"],
                document.definition["target"]["definition_id"],
                document.definition["transport"],
                document.definition["protocol_revision"],
            ]
        )
    )
    assert any(
        row.owner_kind == "definition" and row.owner_id == owner_id
        for row in result.artifact_references
    )


def test_one_does_not_interpret_other_profile_request_bytes(schema):
    document = documents()
    second = another_profile(document, request_bytes=b"not JSON")
    result = one_profile(document, schema)
    assert result.remaining_native_profile_ids == (second["profile_id"],)
    assert result.unchecked_current_authority_profile_ids == (document.profile["profile_id"],)
    with pytest.raises(ValueError, match="^" + PREFIX + "json$"):
        all_profiles(document, schema)


def test_all_digest_barrier_precedes_every_new_request_parse(schema, monkeypatch):
    document = documents()
    second = another_profile(document)
    native = [
        row
        for row in document.payload["spec"]["integration_profiles"]
        if row["transport"] in {"rest", "smtp"}
    ]
    first = min(native, key=lambda row: row["profile_id"])
    last = max(native, key=lambda row: row["profile_id"])
    malformed = b"malformed selected request"
    document.requests[first["connection_id"]] = malformed
    first["native_connection_request_sha256"] = sha(malformed)
    last["native_connection_request_sha256"] = "0" * 64
    actual = subject.strict_json
    parsed_requests = []

    def observe(raw, **kwargs):
        if raw in document.requests.values():
            parsed_requests.append(raw)
        return actual(raw, **kwargs)

    monkeypatch.setattr(subject, "strict_json", observe)
    with pytest.raises(ValueError, match="^" + PREFIX + "request_digest$"):
        all_profiles(document, schema)
    assert parsed_requests == []
    assert second["profile_id"] != document.profile["profile_id"]


@pytest.mark.parametrize(
    "case", ["missing", "extra", "reused_connection", "wrong_one_id", "wrong_one_connection"]
)
def test_exact_request_key_set_and_unambiguous_association(schema, case):
    document = documents()
    if case == "missing":
        document.requests.clear()
    elif case == "extra":
        document.requests["unselected"] = b"{}"
    elif case == "reused_connection":
        second = another_profile(document)
        second["connection_id"] = document.profile["connection_id"]
    with pytest.raises(ValueError, match="^" + PREFIX + "selection$"):
        if case == "wrong_one_id":
            one_profile(document, schema, integration_profile_id="missing")
        elif case == "wrong_one_connection":
            one_profile(document, schema, connection_id="missing")
        else:
            all_profiles(document, schema)


@pytest.mark.parametrize(
    "field",
    [
        "environment_id",
        "integration_profile_id",
        "destination_binding_id",
        "authentication_profile_id",
        "identity_id",
        "target",
    ],
)
def test_original_request_bindings_reject_after_exact_hash_is_refreshed(schema, field):
    document = documents()
    document.request[field] = (
        {"kind": "provider_api", "definition_id": "substitution"}
        if field == "target"
        else "substitution"
    )
    refresh_request(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "request_binding$"):
        all_profiles(document, schema)


@pytest.mark.parametrize(
    "raw", [b"{", b'{"duplicate":1,"duplicate":2}', b'{"x":NaN}', b'"\xff"', b'"\\ud800"']
)
def test_request_json_failures_are_fixed_only_after_signed_hash_match(schema, raw):
    document = documents()
    document.requests[document.profile["connection_id"]] = raw
    document.profile["native_connection_request_sha256"] = sha(raw)
    with pytest.raises(ValueError, match="^" + PREFIX + "json$") as caught:
        all_profiles(document, schema)
    assert str(caught.value) == PREFIX + "json"


def test_noncanonical_request_refused_after_its_exact_bytes_are_bound(schema):
    document = documents()
    raw = json.dumps(document.request, indent=2).encode()
    document.requests[document.profile["connection_id"]] = raw
    document.profile["native_connection_request_sha256"] = sha(raw)
    with pytest.raises(ValueError, match="^" + PREFIX + "canonical$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("case", ["unknown_field", "nul", "empty_required_id", "float_integer"])
def test_request_schema_and_text_refusals_keep_empty_display_name_distinct(schema, case):
    document = documents("smtp")
    if case == "unknown_field":
        document.request["untrusted"] = True
    elif case == "nul":
        document.request["smtp_profile"]["display_name"] = "hidden\x00content"
    elif case == "empty_required_id":
        document.request["application_project_id"] = ""
    else:
        document.request["smtp_profile"]["revision"] = 1.5
    refresh_request(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "schema$"):
        all_profiles(document, schema)


def test_smtp_empty_display_name_and_distinct_adapter_instance_identity(schema):
    document = documents("smtp")
    document.request["smtp_profile"]["display_name"] = ""
    document.request["smtp_profile"]["profile_id"] = "instance-different-from-release-adapter"
    refresh_request(document)
    result = all_profiles(document, schema).profiles[0]
    assert result.smtp_profile.profile_id == "instance-different-from-release-adapter"
    assert result.smtp_profile.profile_sha256 == sha(
        canonical_json(document.request["smtp_profile"])
    )
    assert result.target_definition_id != result.smtp_profile.profile_id


@pytest.mark.parametrize(
    "mode",
    [
        "smtp_password",
        "smtp_app_password",
        "smtp_expiring_token",
        "service_oauth",
        "delegated_oauth",
    ],
)
def test_smtp_declared_auth_modes_use_real_shared_mapping(schema, mode):
    document = documents("smtp", auth_profile=mode)
    assert all_profiles(document, schema).profiles[0].transport == "smtp"


def test_smtp_oauth_reference_is_unresolved_metadata_not_reserved_connection_id(schema):
    document = documents("smtp", auth_profile="service_oauth")
    document.request["smtp_profile"]["authentication"]["oauth_connection_id"] = (
        "different-oauth-reference"
    )
    refresh_request(document)
    assert (
        all_profiles(document, schema).profiles[0].connection_id
        == document.profile["connection_id"]
    )


def test_smtp_secret_content_stays_out_of_observations_and_repr(schema):
    document = documents("smtp")
    smtp = document.request["smtp_profile"]
    smtp["host"] = "private-mail.example.invalid"
    smtp["header_from"] = smtp["envelope_from"] = "private-sender@example.invalid"
    smtp["authentication"]["username"] = "private-user"
    smtp["authentication"]["secret_ref"]["secret_name"] = "private-secret-ref"
    refresh_request(document)
    result = all_profiles(document, schema)
    encoded = canonical_json(asdict(result)).decode()
    rendered = repr(result) + repr(result.profiles[0]) + repr(result.profiles[0].smtp_profile)
    for secret in (smtp["host"], smtp["header_from"], "private-user", "private-secret-ref"):
        assert secret not in encoded
        assert secret not in rendered


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.invalid:443",
        "https://Case-Preserved.Example:443",
        "https://192.0.2.1:443",
        "https://[2001:db8::1]:443",
        "https://[::ffff:192.0.2.1]:443",
    ],
)
def test_rest_origin_exact_supported_lexical_forms(schema, endpoint):
    document = documents()
    service(document)["endpoint"] = endpoint
    document.definition["protocol_policy"]["allowed_ports"] = [443]
    reseal_registry(document)
    result = all_profiles(document, schema).profiles[0]
    assert result.destination_sha256 == sha(
        canonical_json({"transport": "rest", "endpoint": endpoint})
    )
    assert endpoint not in canonical_json(asdict(result)).decode()


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.invalid",
        "https://example.invalid:0443",
        "https://example.invalid:0",
        "https://example.invalid:65536",
        "https://example.invalid:443/",
        "https://example.invalid:443/path",
        "https://example.invalid:443?query",
        "https://example.invalid:443#fragment",
        "https://exa%6dple.invalid:443",
        "https://example.invalid.:443",
        "https://-bad.example:443",
        "https://bad-.example:443",
        "https://192.00.2.1:443",
        "https://256.0.0.1:443",
        "https://127.1:443",
        "https://192.0.2.1.1:443",
        "https://[fe80::1%25zone]:443",
        "https://[2001:db8:::1]:443",
        "https://2001:db8::1:443",
        "https://example.invalid:443\n",
        "https://example.invalid:443 ",
        "https://é.example:443",
    ],
)
def test_rest_origin_rejects_normalization_and_destination_escapes(schema, endpoint):
    document = documents()
    service(document)["endpoint"] = endpoint
    document.definition["protocol_policy"]["allowed_ports"] = [443]
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "origin$"):
        all_profiles(document, schema)


def test_rest_port_is_selected_by_signed_policy(schema):
    document = documents()
    service(document)["endpoint"] = "https://example.invalid:8443"
    document.definition["protocol_policy"]["allowed_ports"] = [443]
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "origin$"):
        all_profiles(document, schema)
    document.definition["protocol_policy"]["allowed_ports"].append(8443)
    reseal_registry(document)
    assert all_profiles(document, schema).profiles[0].transport == "rest"


@pytest.mark.parametrize("kind", ["jira", "confluence"])
def test_atlassian_agent_rest_is_denied_but_source_declaration_is_distinct(schema, kind):
    document = documents()
    service(document)["kind"] = kind
    document.definition["service_kinds"] = [kind]
    document.definition["purpose"] = "agent_tools"
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "definition$"):
        all_profiles(document, schema)
    document.definition["purpose"] = "source_acquisition"
    reseal_registry(document)
    result = all_profiles(document, schema)
    assert result.profiles[0].purpose == "source_acquisition"
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("case", ["definition", "binding", "operation", "parameter"])
def test_disabled_unselected_catalog_duplicate_checks_are_global(schema, enabled, case):
    document = documents()
    unused = copy.deepcopy(document.definition)
    unused["target"]["definition_id"] = "unselected-adapter"
    unused["enabled"] = enabled
    if case == "definition":
        document.registry["native_protocols"].extend([unused, copy.deepcopy(unused)])
    else:
        binding = unused["tool_bindings"][0]
        if case == "binding":
            unused["tool_bindings"].append(copy.deepcopy(binding))
        elif case == "operation":
            binding["operations"].append(copy.deepcopy(binding["operations"][0]))
        else:
            binding["operations"][0]["path_segments"] = [
                {"parameter": "same"},
                {"parameter": "same"},
            ]
        document.registry["native_protocols"].append(unused)
    reseal_registry(document)
    suffix = "operation" if case == "parameter" else "duplicate"
    with pytest.raises(ValueError, match="^" + PREFIX + suffix + "$"):
        one_profile(document, schema)


def test_unselected_bindings_keep_global_shape_but_do_not_require_semantic_artifacts(schema):
    document = documents()
    binding = copy.deepcopy(selected_binding(document))
    binding["tool_id"] = "unselected-nonexistent-tool"
    document.definition["tool_bindings"].append(binding)
    reseal_registry(document)
    result = all_profiles(document, schema)
    assert binding["tool_id"] not in {row.tool_id for row in result.profiles[0].tools}
    binding["extra"] = "not-admitted"
    reseal_registry(document)
    with pytest.raises(ValueError, match="^configuration_references_registry$"):
        one_profile(document, schema)


@pytest.mark.parametrize("case", ["disabled", "revision", "auth_mode", "service_kind", "target"])
def test_selected_definition_eligibility(schema, case):
    document = documents()
    if case == "disabled":
        document.definition["enabled"] = False
    elif case == "revision":
        document.definition["protocol_revision"] = "another-revision"
    elif case == "auth_mode":
        document.definition["auth_profiles"] = ["none"]
    elif case == "service_kind":
        document.definition["service_kinds"] = [
            "site" if service(document)["kind"] != "site" else "github"
        ]
    else:
        document.definition["target"]["definition_id"] = "another-adapter"
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "definition$"):
        all_profiles(document, schema)


@pytest.mark.parametrize(
    ("field", "suffix"),
    [
        ("tool_definition_sha256", "tool"),
        ("authorization_policy_sha256", "policy"),
        ("action_template_sha256", "action"),
    ],
)
def test_complete_row_hash_substitution_rejects(schema, field, suffix):
    document = documents("smtp")
    selected_binding(document)[field] = "0" * 64
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + suffix + "$"):
        all_profiles(document, schema)


@pytest.mark.parametrize(
    ("tool_effect", "action_effect"),
    [
        ("active_read", "sensitive_read"),
        ("active_read", "active_read"),
        ("active_read", "active_diagnostic"),
        ("effect", "mutation"),
        ("effect", "access_change"),
        ("effect", "destructive"),
        ("effect", "publication"),
    ],
)
def test_exact_effect_compatibility_and_distinct_action_target_type(
    schema, tool_effect, action_effect
):
    document = documents()
    rest_action(document, tool_effect, action_effect)
    result = all_profiles(document, schema).profiles[0].tools[0]
    assert result.tool_effect_class == tool_effect
    assert result.action_effect_class == action_effect
    assert result.action_target_type == "resource-object"
    assert result.execution_route_id != result.executor_id


@pytest.mark.parametrize(
    ("tool_effect", "action_effect"), [("active_read", "mutation"), ("effect", "active_read")]
)
def test_cross_effect_templates_are_not_equivalent(schema, tool_effect, action_effect):
    document = documents()
    rest_action(document, tool_effect, action_effect)
    with pytest.raises(ValueError, match="^" + PREFIX + "action$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("case", ["runtime", "mcp", "control", "local_execution"])
def test_native_selection_admits_only_domain_noncontrol_tools(schema, case):
    document = documents()
    tool = selected_tool(document)
    if case in {"runtime", "mcp"}:
        tool["kind"] = case
        tool["server_id"] = "another-server" if case == "mcp" else None
    else:
        tool["effect_class"] = case
    sync_tool_pins(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "tool$"):
        all_profiles(document, schema)


def test_template_may_be_stricter_than_policy(schema):
    document = documents()
    rest_action(document, "effect", "mutation")
    selected_action(document)["approval_requirement"] = "human_gated"
    sync_tool_pins(document)
    result = all_profiles(document, schema).profiles[0].tools[0]
    assert result.approval_requirement == "human_gated"


@pytest.mark.parametrize("field", ["action_template_sha256", "action_target_type", "executor_id"])
def test_passive_tool_rejects_injected_action_metadata(schema, field):
    document = documents()
    selected_binding(document)[field] = "0" * 64 if field.endswith("sha256") else "injected"
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "action$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("row_name", ["tool", "policy", "action"])
def test_existing_inner_or_metadata_fields_are_included_in_complete_hash(schema, row_name):
    document = documents("smtp")
    if row_name == "tool":
        selected_tool(document)["metadata"]["owner"] = "different-owner"
    elif row_name == "policy":
        selected_policy(document)["digest"] = "0" * 64
    else:
        selected_action(document)["permission_contract_digest"] = "0" * 64
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + row_name + "$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("field", ["execution_route_id", "executor_id", "action_target_type"])
def test_route_executor_and_target_are_distinct_exact_identities(schema, field):
    document = documents("smtp")
    selected_binding(document)[field] = "substitution"
    reseal_registry(document)
    suffix = "route" if field == "execution_route_id" else "action"
    with pytest.raises(ValueError, match="^" + PREFIX + suffix + "$"):
        all_profiles(document, schema)


@pytest.mark.parametrize(
    "case",
    [
        "not_allowed",
        "prohibited",
        "human_gate",
        "template_prohibited",
        "wrong_effect",
        "wrong_writer",
    ],
)
def test_policy_action_and_writer_semantics(schema, case):
    document = documents("smtp")
    policy, action = selected_policy(document), selected_action(document)
    if case == "not_allowed":
        policy["allowed_action_template_ids"] = []
    elif case == "prohibited":
        policy["prohibited_action_ids"] = [action["template_id"]]
    elif case == "human_gate":
        policy["human_gated_action_ids"] = [action["template_id"]]
        action["approval_requirement"] = "task_scope"
    elif case == "template_prohibited":
        action["approval_requirement"] = "prohibited"
    elif case == "wrong_effect":
        action["effect_class"] = "passive_read"
    else:
        document.profile["writer_route_id"] = "another-route"
    sync_tool_pins(document)
    suffix = (
        "route"
        if case == "wrong_writer"
        else "action"
        if case in {"template_prohibited", "wrong_effect"}
        else "policy"
    )
    with pytest.raises(ValueError, match="^" + PREFIX + suffix + "$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("case", ["remote_retry", "ordinary_task_scope", "wrong_template_id"])
def test_smtp_requires_ordinary_human_gated_reconcile_only_send(schema, case):
    document = documents("smtp")
    action = selected_action(document)
    policy = selected_policy(document)
    if case == "remote_retry":
        action["remote_idempotency"] = "key"
    elif case == "ordinary_task_scope":
        action["approval_requirement"] = "task_scope"
        policy["human_gated_action_ids"] = []
    else:
        old = action["template_id"]
        action["template_id"] = "not-native-smtp-send"
        selected_tool(document)["action_template_id"] = action["template_id"]
        for field in (
            "allowed_action_template_ids",
            "human_gated_action_ids",
            "prohibited_action_ids",
        ):
            policy[field] = [
                action["template_id"] if item == old else item for item in policy[field]
            ]
    sync_tool_pins(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "smtp$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("case", ["missing", "digest", "origin", "kind"])
def test_definition_implementation_is_exact_first_party_oci_image(schema, case):
    document = documents()
    implementation = document.definition["implementation"]
    artifact = next(
        row
        for row in document.manifest["artifacts"]
        if row["artifact_id"] == implementation["artifact_id"]
    )
    if case == "missing":
        implementation["artifact_id"] = "missing-image"
    elif case == "digest":
        implementation["digest"] = "0" * 64
    elif case == "origin":
        artifact["origin"] = "upstream_vendor"
    else:
        artifact["kind"] = "tool"
        artifact["platforms"] = []
    reseal_registry(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "artifact$"):
        all_profiles(document, schema)


def test_registry_carrier_cannot_be_selected_model_metadata(schema):
    document = documents()
    tool = selected_tool(document)
    carrier = next(
        row for row in document.manifest["artifacts"] if row["artifact_id"] == "registry-v2"
    )
    tool["model_metadata_artifact_id"] = carrier["artifact_id"]
    # A self-content hash cannot be made into an executable/metadata dependency.
    tool["model_metadata_digest"] = carrier["digest"]
    sync_tool_pins(document)
    with pytest.raises(ValueError, match="^" + PREFIX + "artifact$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("case", ["binding", "authentication"])
def test_common_owner_errors_are_not_reimplemented_or_renamed(schema, case):
    document = documents()
    field = "binding_id" if case == "binding" else "authentication_profile_id"
    document.profile[field] = "missing"
    with pytest.raises(ValueError, match="^configuration_references_integration_" + case + "$"):
        all_profiles(document, schema)


def test_original_registry_error_ownership_is_preserved(schema):
    document = documents()
    supplied = arguments(document, schema)
    supplied["raw_registry"] = b"not JSON"
    with pytest.raises(ValueError, match="^configuration_references_registry$"):
        subject._check_native_protocol_all(requests=snapshot(document.requests), **supplied)


@pytest.mark.parametrize("case", ["bindings", "tools", "operations"])
def test_global_catalog_limits_include_disabled_unselected_rows(schema, case):
    document = documents()
    template = copy.deepcopy(selected_binding(document))
    operation = copy.deepcopy(template["operations"][0])
    # The selected fixture contributes one binding/tool/operation to these totals.
    assert len(document.definition["tool_bindings"]) == 1
    assert len(template["operations"]) == 1
    definition_count = 10 if case == "bindings" else 5 if case == "tools" else 1
    final_binding = None
    for index in range(definition_count):
        unused = copy.deepcopy(document.definition)
        unused["target"]["definition_id"] = f"unused-limit-{index}"
        unused["enabled"] = False
        count = (99 if index == definition_count - 1 else 100) if case != "operations" else 63
        unused["tool_bindings"] = []
        for number in range(count):
            binding = copy.deepcopy(template)
            binding["tool_id"] = (
                f"unused-tool-{index * 100 + number}"
                if case == "tools"
                else f"unused-tool-{number}"
            )
            if case == "operations":
                size = 15 if number == 62 else 32
                binding["operations"] = [
                    dict(operation, operation_id=f"operation-{i}") for i in range(size)
                ]
            unused["tool_bindings"].append(binding)
            final_binding = binding
        document.registry["native_protocols"].append(unused)
    reseal_registry(document)
    assert len(canonical_json(document.registry)) <= 1048576
    assert len(all_profiles(document, schema).profiles) == 1
    if case == "operations":
        final_binding["operations"].append(dict(operation, operation_id="over-limit"))
    else:
        extra = copy.deepcopy(template)
        extra["tool_id"] = "one-extra-unused-tool"
        document.registry["native_protocols"][-1]["tool_bindings"].append(extra)
    reseal_registry(document)
    assert len(canonical_json(document.registry)) <= 1048576
    with pytest.raises(ValueError, match="^" + PREFIX + "limit$"):
        one_profile(document, schema)


def test_no_native_profiles_needs_explicit_empty_request_map(schema):
    document = documents()
    document.payload["spec"]["integration_profiles"] = [
        row
        for row in document.payload["spec"]["integration_profiles"]
        if row["transport"] not in {"rest", "smtp"}
    ]
    result = all_profiles(document, schema, requests={})
    assert result.profiles == result.artifact_references == ()
    assert (
        result.remaining_native_profile_ids == result.unchecked_current_authority_profile_ids == ()
    )
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("field", ["raw_payload", "raw_manifest"])
@pytest.mark.parametrize("raw", [b"", b"x" * (1048576 + 1), b"{", bytearray(b"{}")])
def test_original_document_byte_and_parser_bounds(schema, field, raw):
    document = documents()
    supplied = arguments(document, schema)
    supplied[field] = raw
    with pytest.raises(ValueError, match="^" + PREFIX + "json$"):
        subject._check_native_protocol_all(requests=snapshot(document.requests), **supplied)


@pytest.mark.parametrize(
    "raw", [b"[" * 33 + b"0" + b"]" * 33, b"[" + b",".join([b"0"] * 100000) + b"]"]
)
def test_request_depth_and_value_node_bounds(schema, raw):
    document = documents()
    document.requests[document.profile["connection_id"]] = raw
    document.profile["native_connection_request_sha256"] = sha(raw)
    with pytest.raises(ValueError, match="^" + PREFIX + "json$"):
        all_profiles(document, schema)


@pytest.mark.parametrize("entry", ["snapshot", "all", "one"])
def test_same_cancel_event_propagates_without_success(schema, entry):
    event = Event()
    event.set()
    document = documents()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if entry == "snapshot":
            snapshot(document.requests, event)
        elif entry == "all":
            all_profiles(document, schema, event=event)
        else:
            one_profile(document, schema, cancel_event=event)


def test_cancellation_after_parse_and_before_interpretation(schema, monkeypatch):
    document = documents()
    event = Event()
    actual = subject.strict_json

    def cancel_after_parse(raw, **kwargs):
        result = actual(raw, **kwargs)
        event.set()
        return result

    monkeypatch.setattr(subject, "strict_json", cancel_after_parse)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        all_profiles(document, schema, event=event)


def test_failing_validation_preserves_all_caller_inputs(schema):
    document = documents()
    selected_binding(document)["tool_definition_sha256"] = "0" * 64
    reseal_registry(document)
    before = copy.deepcopy(
        (document.payload, document.registry, document.manifest, document.requests, schema)
    )
    with pytest.raises(ValueError, match="^" + PREFIX + "tool$"):
        all_profiles(document, schema)
    assert before == (
        document.payload,
        document.registry,
        document.manifest,
        document.requests,
        schema,
    )
