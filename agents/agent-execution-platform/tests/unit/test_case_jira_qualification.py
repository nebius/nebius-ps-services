"""Synthetic supplied facts qualify only the pure record checks in this suite."""

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from tests.unit.test_case_initial_original import SCOPE

from ai_support.cases.jira_qualification import (
    CaseJiraAuthoritySnapshot,
    CaseJiraError,
    CaseJiraQualification,
    CaseJiraQualificationHead,
    SchemaDocument,
    instant,
    json_bytes,
)
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
NOW = "2026-01-01T00:00:01.000000Z"
END = "2026-01-01T00:05:00.000000Z"


def sha(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def fixture(definition):
    return copy.deepcopy(
        next(
            row["value"]
            for row in FIXTURES
            if row["definition"] == definition and row["expected_valid"]
        )
    )


def artifact(name, raw=b"synthetic evidence"):
    return {
        "artifact_id": name,
        **SCOPE,
        "object_version": "v1",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "media_type": "application/json",
        "classification": "internal",
        "lineage_id": "synthetic-lineage",
    }


def object_schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def refresh(pack):
    """Re-pin synthetic facts after deliberate mutations; never signs or publishes."""
    q, registry, profile = (
        pack["qualification"],
        pack["registry_bundle"],
        pack["deployment_profile"],
    )
    d, e = q["destination"], q["execution"]
    for key, value in [
        ("service_binding_digest", profile["spec"]["services"][-1]),
        ("integration_profile_digest", profile["spec"]["integration_profiles"][-1]),
        ("authentication_profile_digest", registry["authentication_profiles"][0]),
    ]:
        d[key] = sha(value)
    for key, value in [
        ("action_template_digest", registry["actions"][0]),
        ("mcp_server_digest", registry["mcp_servers"][0]),
        ("create_tool_digest", registry["tools"][0]),
        ("readback_tool_digest", registry["tools"][1]),
    ]:
        e[key] = sha(value)
    for part in ("scope", "capability"):
        q[part]["digest"] = sha({key: value for key, value in q[part].items() if key != "digest"})
    q["qualification_id"] = sha(
        {
            "schema_version": 1,
            "kind": "case_jira_qualification_id",
            **{
                key: q[key]
                for key in (
                    "tenant_id",
                    "application_project_id",
                    "deployment_id",
                    "environment_id",
                )
            },
            "destination_binding_id": d["destination_binding_id"],
        }
    )
    q["qualification_digest"] = sha(
        {key: value for key, value in q.items() if key != "qualification_digest"}
    )
    registry["digest"] = sha(
        {key: value for key, value in registry.items() if key not in {"digest", "signature_ref"}}
    )
    profile["spec"]["policy_bundle_digest"] = registry["digest"]
    h = pack["qualification_head"]
    for key in (
        "tenant_id",
        "application_project_id",
        "deployment_id",
        "environment_id",
        "recovery_generation",
        "qualification_id",
        "qualification_digest",
        "qualification_generation",
    ):
        h[key] = q[key]
    h["destination_binding_id"] = d["destination_binding_id"]
    for part in ("scope", "capability"):
        h[part + "_generation"] = q[part]["generation"]
        h[part + "_digest"] = q[part]["digest"]


def facts():
    profile, registry = fixture("DeploymentProfile"), fixture("RegistryBundle")
    profile["metadata"]["name"] = "deployment-jira"
    template = fixture("ActionTemplate")
    template.update(
        template_id="template-jira",
        executor_id="route-create",
        remote_idempotency="reconcile_only",
        readback_adapter_id="route-read",
        max_duration_seconds=20,
        compensation_template_id=None,
        effect_class="mutation",
        approval_requirement="service_policy",
    )
    policy = fixture("PolicyProfile")
    policy.update(
        policy_id="policy-current",
        digest="b" * 64,
        allowed_action_template_ids=["template-jira"],
        human_gated_action_ids=[],
        prohibited_action_ids=[],
        data_residency=["region-fixture"],
        max_cost_microunits=100,
        max_entitlement_age_seconds=60,
    )
    registry["policies"], registry["actions"] = [policy], [template]
    server = fixture("MCPServerDefinition")
    server.update(server_id="jira-fixture", auth_profiles=["service_oauth"])
    registry["mcp_servers"] = [server]
    auth = {
        "profile_id": "auth-jira",
        "target": {"kind": "mcp", "definition_id": "jira-fixture"},
        "auth_profile": "service_oauth",
        "credential_scheme": "oauth_client_credentials",
        "identity_verifier_id": "verifier",
        "issuer_binding_id": None,
        "client_registration": "pre_registered",
        "allowed_destination_binding_ids": ["destination-jira"],
        "allowed_resource_ids": ["project-remote"],
        "scope_ceiling": ["read", "write"],
        "refresh_policy": "provider_issued",
        "qualification_evidence_ref": "synthetic-auth-evidence",
    }
    registry["authentication_profiles"] = [auth]
    strings = {
        key: {"type": "string", "minLength": 1, "maxLength": 517}
        for key in ("site", "project", "type", "priority", "summary", "correlation")
    }
    schema_values = {
        "create_input": object_schema({"fields": object_schema(strings)}),
        "create_output": object_schema({"id": {"type": "string", "minLength": 1}}),
        "readback_input": object_schema(
            {
                "query": object_schema(
                    {"correlation": {"type": "string", "pattern": "^[a-f0-9]{64}$"}}
                )
            }
        ),
        "readback_output": object_schema(
            {
                "items": {
                    "type": "array",
                    "items": object_schema(
                        {"id": {"type": "string", "minLength": 1}, "fields": object_schema(strings)}
                    ),
                },
                "total": {"type": "integer", "minimum": 0},
                "next": {"type": ["string", "null"]},
            }
        ),
    }
    documents = {
        key: {
            "artifact": artifact("schema:" + key, canonical_json(value)),
            "raw_bytes": canonical_json(value),
        }
        for key, value in schema_values.items()
    }
    tools = []
    for operation in ("create", "readback"):
        tool = fixture("ToolDefinition")
        tool.update(
            tool_id="jira#" + operation,
            server_id="jira-fixture",
            name=operation,
            authorization_policy_id="policy-current",
            effect_class="effect" if operation == "create" else "passive_read",
            action_template_id="template-jira" if operation == "create" else None,
            execution_route_id="route-create" if operation == "create" else "route-read",
            limits={"deadline_seconds": 20, "max_output_bytes": 262144, "max_concurrency": 4},
        )
        for direction in ("input", "output"):
            doc = documents[operation + "_" + direction]["artifact"]
            tool[direction + "_schema_artifact_id"], tool[direction + "_schema_digest"] = (
                doc["artifact_id"],
                doc["sha256"],
            )
        tools.append(tool)
    registry["tools"] = tools
    template["parameter_schema_digest"] = tools[0]["input_schema_digest"]
    service = {
        "binding_id": "destination-jira",
        "kind": "jira",
        "endpoint": "https://jira.example.invalid",
        "secret_refs": [],
        "scope_profile_id": "scope-jira",
        "capability_profile_id": "capability-jira",
        "residency": "region-fixture",
    }
    profile["spec"]["services"].append(service)
    integration = {
        "profile_id": "integration-jira",
        "binding_id": "destination-jira",
        "transport": "streamable_http",
        "protocol_revision": server["protocol_revision"],
        "auth_profile": "service_oauth",
        "tool_schema_digest": "c" * 64,
        "allowed_read_tools": ["readback"],
        "writer_route_id": "route-create",
        "source_allowlist": [],
        "max_entitlement_age_seconds": 60,
        "max_concurrency": 4,
        "deadline_seconds": 20,
        "mcp_server_id": "jira-fixture",
        "tool_definition_ids": [tool["tool_id"] for tool in tools],
        "connection_id": "connection-jira",
        "authentication_profile_id": "auth-jira",
        "identity_binding": {
            "identity_id": "identity-jira",
            "generation": 1,
            "intent_digest": "d" * 64,
        },
    }
    profile["spec"]["integration_profiles"] = [integration]
    connection = fixture("CredentialConnection")
    connection.update(
        **SCOPE,
        connection_id="connection-jira",
        environment_id="environment-jira",
        integration_profile_id="integration-jira",
        identity_id="identity-jira",
        authentication_profile_id="auth-jira",
        auth_profile="service_oauth",
        destination_binding_id="destination-jira",
        approved_configuration_digest=profile["spec"]["configuration_digest"],
        credential_generation=1,
        credential_ref={
            "namespace_ref": "fixture",
            "secret_name": "fixture",
            "key": "token",
            "consumer_id": "fixture",
        },
        target=auth["target"],
        granted_scopes=["read", "write"],
        verified_subject="fixture-subject",
        verified_provider_tenant="site-remote",
        expires_at="2026-01-01T00:10:00Z",
        last_verified_at="2026-01-01T00:00:00Z",
    )
    identity = fixture("IntegrationIdentity")
    identity.update(
        **SCOPE,
        identity_id="identity-jira",
        environment_id="environment-jira",
        service="jira",
        intent_digest="d" * 64,
        verification_state="verified",
        provider_subject="fixture-subject",
        provider_tenant="site-remote",
        approved_resources=["project-remote"],
        approved_permissions=["read", "write"],
        review_due_at="2026-01-01T00:10:00Z",
    )
    mapping = {
        "create_" + field + "_path": ["fields", key]
        for field, key in [
            ("site", "site"),
            ("project", "project"),
            ("issue_type", "type"),
            ("summary", "summary"),
            ("correlation", "correlation"),
        ]
    }
    mapping.update(
        {
            "item_" + field + "_path": path
            for field, path in [
                ("issue_id", ["id"]),
                ("site", ["fields", "site"]),
                ("project", ["fields", "project"]),
                ("issue_type", ["fields", "type"]),
                ("summary", ["fields", "summary"]),
                ("correlation", ["fields", "correlation"]),
            ]
        }
    )
    mapping.update(
        create_result_issue_id_path=["id"],
        readback_correlation_argument_path=["query", "correlation"],
        readback_items_path=["items"],
        readback_total_count_path=["total"],
        readback_next_cursor_path=["next"],
        reviewed_fields=[
            {"create_path": ["fields", "priority"], "item_path": ["fields", "priority"]}
        ],
    )
    limits = dict(
        create_calls=1,
        read_calls=6,
        reconciliation_entries=3,
        create_timeout_seconds=20,
        read_entry_timeout_seconds=15,
        reconciliation_window_seconds=120,
        payload_bytes=65536,
        observation_bytes=262144,
        active_transports=4,
        active_creates=3,
        unresolved_actions=64,
        submitted_creates_per_window=30,
        submission_window_seconds=60,
        reserved_tool_calls=7,
        reserved_model_calls=0,
        reserved_model_tokens=0,
    )
    q = {
        "schema_version": 1,
        "kind": "case_jira_qualification",
        "qualification_id": "0" * 64,
        "qualification_digest": "0" * 64,
        "qualification_generation": 1,
        **SCOPE,
        "deployment_id": "deployment-jira",
        "environment_id": "environment-jira",
        "configuration_digest": profile["spec"]["configuration_digest"],
        "release_manifest_digest": profile["spec"]["release_manifest_digest"],
        "recovery_generation": "recovery-jira",
        "destination": {
            "destination_binding_id": "destination-jira",
            "service_binding_digest": "0" * 64,
            "integration_profile_id": "integration-jira",
            "integration_profile_digest": "0" * 64,
            "connection_id": "connection-jira",
            "connection_generation": 1,
            "authorization_generation": 1,
            "credential_generation": 1,
            "authentication_profile_id": "auth-jira",
            "authentication_profile_digest": "0" * 64,
            "identity_id": "identity-jira",
            "identity_generation": 1,
            "identity_intent_digest": "d" * 64,
            "scope_profile_id": "scope-jira",
            "capability_profile_id": "capability-jira",
            "residency": "region-fixture",
        },
        "execution": {
            "action_template_id": "template-jira",
            "action_template_digest": "0" * 64,
            "mcp_server_id": "jira-fixture",
            "mcp_server_digest": "0" * 64,
            "protocol_revision": server["protocol_revision"],
            "tool_schema_digest": "c" * 64,
            "create_tool_id": tools[0]["tool_id"],
            "create_tool_digest": "0" * 64,
            "readback_tool_id": tools[1]["tool_id"],
            "readback_tool_digest": "0" * 64,
            **{key + "_schema_digest": doc["artifact"]["sha256"] for key, doc in documents.items()},
            "writer_route_id": "route-create",
            "readback_adapter_id": "route-read",
        },
        "scope": {
            "generation": 1,
            "digest": "0" * 64,
            "site_id": "site-remote",
            "project_id": "project-remote",
            "issue_type_id": "type-remote",
        },
        "capability": {
            "generation": 1,
            "digest": "0" * 64,
            "create_static_arguments": {
                "fields": {
                    "site": "site-remote",
                    "project": "project-remote",
                    "type": "type-remote",
                    "priority": "normal",
                }
            },
            "readback_static_arguments": {"query": {}},
            "mapping": mapping,
            "limits": limits,
            "cost": {
                "kind": "bounded_cost",
                "worst_case_cost_microunits": 7,
                "pricing_artifact": artifact("pricing"),
            },
        },
        "verification_id": "verification-jira",
        "verification_artifact": artifact("verification"),
        "publisher_registration_id": "publisher-jira",
        "publisher_registration_revision": 1,
        "observed_at": "2026-01-01T00:00:00.000000Z",
        "published_at": "2026-01-01T00:00:00.000000Z",
        "expires_at": END,
    }
    head = {
        "schema_version": 1,
        "kind": "case_jira_qualification_head",
        "revision": 1,
        "updated_at": NOW,
    }
    authority = {
        "principal_id": "historical-person",
        "principal_authorization_revision": 0,
        "tenant_authorization_revision": 0,
        "project_authorization_revision": 0,
        "audience_id": "original-audience",
        "audience_digest": "e" * 64,
        **{
            key: None
            for key in (
                "source_binding_id",
                "source_binding_revision",
                "source_binding_digest",
                "principal_grant_digest",
                "audience_grant_digest",
                "source_expires_at",
            )
        },
        "c10_head_digest": "f" * 64,
        "c10_observation_digest": "e" * 64,
        "policy_id": policy["policy_id"],
        "policy_digest": policy["digest"],
        "producer_registration_id": "producer-jira",
        "producer_registration_revision": 1,
        "producer_enrollment_digest": "f" * 64,
        "producer_enrollment_expires_at": "2026-01-01T00:04:00.000000Z",
        "recovery_generation": "recovery-jira",
        "cancellation_generation": 0,
        "effect_admission_generation": 0,
    }
    pack = dict(
        qualification=q,
        qualification_head=head,
        deployment_profile=profile,
        registry_bundle=registry,
        connection=connection,
        identity=identity,
        authority=authority,
        schemas=documents,
        now=NOW,
        generation_deadline="2026-01-01T00:08:00.000000Z",
    )
    refresh(pack)
    return pack


def test_immutable_detached_qualification_and_no_authority():
    pack = facts()
    result = CaseJiraQualification.from_mapping(pack["qualification"])
    raw = result.canonical_bytes
    pack["qualification"]["destination"]["connection_generation"] += 1
    result.record["destination"]["connection_generation"] += 1
    assert result.canonical_bytes == raw
    assert not hasattr(result, "authorized") and not hasattr(result, "qualified_for_runtime")
    with pytest.raises(FrozenInstanceError):
        result.canonical_bytes = b"{}"


@pytest.mark.parametrize("field", list(facts()["qualification"]))
def test_every_qualification_field_required(field):
    value = facts()["qualification"]
    del value[field]
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(value)


@pytest.mark.parametrize(
    "section", ["destination", "execution", "scope", "capability", "mapping", "limits", "cost"]
)
def test_nested_objects_are_closed(section):
    pack = facts()
    value = pack["qualification"]
    target = value[section] if section in value else value["capability"][section]
    target["unexpected"] = True
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(value)


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.0, 2**53, "1", None])
@pytest.mark.parametrize(
    "path",
    [
        ("qualification_generation",),
        ("scope", "generation"),
        ("destination", "credential_generation"),
    ],
)
def test_exact_positive_integer(value, path):
    pack = facts()
    node = pack["qualification"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize("value", ["", "x" * 513, "a\0b", "\ud800"])
def test_identifier_unicode_and_bounds(value):
    pack = facts()
    pack["qualification"]["publisher_registration_id"] = value
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize(
    "value",
    [
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:00:00.000000+00:00",
        "2026-02-30T00:00:00.000000Z",
        "2026-01-01T00:00:60.000000Z",
        NOW,
    ],
)
def test_canonical_time_and_order(value):
    pack = facts()
    pack["qualification"]["observed_at"] = value
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize("field", list(facts()["qualification"]["capability"]["limits"]))
def test_every_limit_refuses_boolean(field):
    pack = facts()
    pack["qualification"]["capability"]["limits"][field] = True
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize(
    "field,maximum",
    [
        ("read_calls", 6),
        ("reconciliation_entries", 3),
        ("create_timeout_seconds", 20),
        ("read_entry_timeout_seconds", 15),
        ("reconciliation_window_seconds", 120),
        ("payload_bytes", 65536),
        ("observation_bytes", 262144),
        ("active_transports", 4),
        ("active_creates", 3),
        ("unresolved_actions", 64),
        ("submitted_creates_per_window", 30),
    ],
)
def test_limit_exact_ceiling_and_overflow(field, maximum):
    pack = facts()
    assert pack["qualification"]["capability"]["limits"][field] == maximum
    CaseJiraQualification.from_mapping(pack["qualification"])
    pack["qualification"]["capability"]["limits"][field] += 1
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize(
    "mode",
    [
        "overwrite",
        "ancestor",
        "same",
        "static_missing",
        "unreviewed",
        "read_parent",
        "item_collision",
        "top_collision",
    ],
)
def test_mapping_collisions_and_complete_static_coverage(mode):
    pack = facts()
    cap = pack["qualification"]["capability"]
    mapping = cap["mapping"]
    if mode == "overwrite":
        cap["create_static_arguments"]["fields"]["summary"] = "hidden"
    if mode == "ancestor":
        mapping["create_summary_path"] = ["fields"]
    if mode == "same":
        mapping["create_summary_path"] = mapping["create_correlation_path"]
    if mode == "static_missing":
        del cap["create_static_arguments"]["fields"]["priority"]
    if mode == "unreviewed":
        cap["create_static_arguments"]["fields"]["secret"] = "unreviewed"
    if mode == "read_parent":
        cap["readback_static_arguments"]["query"] = []
    if mode == "item_collision":
        mapping["item_site_path"] = mapping["item_project_path"]
    if mode == "top_collision":
        mapping["readback_total_count_path"] = mapping["readback_items_path"]
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])


@pytest.mark.parametrize(
    "mode",
    [
        "scope_digest",
        "capability_digest",
        "qualification_digest",
        "qualification_id",
        "pricing_scope",
        "zero_cost",
        "unknown_cost",
        "no_read_slot",
    ],
)
def test_pins_cost_and_reserved_reconciliation_slot(mode):
    pack = facts()
    q = pack["qualification"]
    if mode == "pricing_scope":
        q["capability"]["cost"]["pricing_artifact"]["tenant_id"] = "foreign"
    elif mode == "zero_cost":
        q["capability"]["cost"]["kind"] = "zero_cost"
    elif mode == "unknown_cost":
        q["capability"]["cost"]["worst_case_cost_microunits"] = None
    elif mode == "no_read_slot":
        q["capability"]["limits"]["active_transports"] = 3
    refresh(pack)
    if mode in {"scope_digest", "capability_digest"}:
        q[mode.split("_")[0]]["digest"] = "0" * 64
    if mode in {"qualification_digest", "qualification_id"}:
        q[mode] = "0" * 64
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(q)


@pytest.mark.parametrize("field", list(facts()["authority"]))
def test_every_authority_field_required(field):
    value = facts()["authority"]
    del value[field]
    with pytest.raises(CaseJiraError):
        CaseJiraAuthoritySnapshot.from_mapping(value)


@pytest.mark.parametrize(
    "field",
    [
        "source_binding_id",
        "source_binding_revision",
        "source_binding_digest",
        "principal_grant_digest",
        "audience_grant_digest",
        "source_expires_at",
    ],
)
def test_source_fields_all_or_none(field):
    value = facts()["authority"]
    value[field] = (
        NOW if field.endswith("expires_at") else 1 if field.endswith("revision") else "a" * 64
    )
    with pytest.raises(CaseJiraError):
        CaseJiraAuthoritySnapshot.from_mapping(value)


def test_invalidated_head_is_parseable_but_has_no_qualification():
    value = facts()["qualification_head"]
    value.update(qualification_id=None, qualification_digest=None)
    assert CaseJiraQualificationHead.from_mapping(value).record["qualification_id"] is None
    value["qualification_digest"] = "a" * 64
    with pytest.raises(CaseJiraError):
        CaseJiraQualificationHead.from_mapping(value)


@pytest.mark.parametrize(
    "mode",
    [
        "digest",
        "size",
        "oversized",
        "duplicate",
        "external",
        "missing_local",
        "invalid_regex",
        "float_bytes",
    ],
)
def test_schema_documents_are_exact_and_local(mode):
    raw = b'{"type":"object"}'
    if mode == "oversized":
        raw = b" " * 262145
    if mode == "duplicate":
        raw = b'{"type":"object","type":"string"}'
    if mode == "external":
        raw = b'{"$ref":"https://example.invalid/schema"}'
    if mode == "missing_local":
        raw = b'{"$ref":"#/$defs/missing"}'
    if mode == "invalid_regex":
        raw = b'{"type":"string","pattern":"["}'
    art = artifact("schema", raw)
    if mode == "digest":
        art["sha256"] = "0" * 64
    if mode == "size":
        art["bytes"] += 1
    if mode == "float_bytes":
        art["bytes"] = float(art["bytes"])
    with pytest.raises(CaseJiraError):
        SchemaDocument(artifact=art, raw_bytes=raw)


def test_local_reference_noncanonical_raw_bytes_and_detachment():
    raw = b'{ "$defs": {"s":{"type":"string"}}, "$ref":"#/$defs/s" }'
    art = artifact("schema", raw)
    document = SchemaDocument(artifact=art, raw_bytes=raw)
    art["sha256"] = "0" * 64
    document.validate("valid")
    with pytest.raises(CaseJiraError):
        document.validate(1)


def test_canonical_year_one_is_not_rejected_by_platform_strftime():
    assert instant("0001-01-01T00:00:00.000000Z").year == 1


_NESTED = facts()["qualification"]
_OBJECTS = {name: _NESTED[name] for name in ("destination", "execution", "scope", "capability")}
_OBJECTS.update({name: _NESTED["capability"][name] for name in ("mapping", "limits", "cost")})


@pytest.mark.parametrize(
    "section,field", [(name, key) for name, value in _OBJECTS.items() for key in value]
)
def test_every_nested_required_field(section, field):
    value = facts()["qualification"]
    target = value[section] if section in value else value["capability"][section]
    del target[field]
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(value)


@pytest.mark.parametrize("field", list(facts()["qualification_head"]))
def test_every_head_required_field(field):
    value = facts()["qualification_head"]
    del value[field]
    with pytest.raises(CaseJiraError):
        CaseJiraQualificationHead.from_mapping(value)


@pytest.mark.parametrize(
    "field",
    [
        "principal_authorization_revision",
        "tenant_authorization_revision",
        "project_authorization_revision",
        "cancellation_generation",
        "effect_admission_generation",
    ],
)
@pytest.mark.parametrize("invalid", [True, 0.0, -1, 2**53])
def test_zero_revision_valid_but_coerced_or_unbounded_is_not(field, invalid):
    value = facts()["authority"]
    CaseJiraAuthoritySnapshot.from_mapping(value)
    value[field] = invalid
    with pytest.raises(CaseJiraError):
        CaseJiraAuthoritySnapshot.from_mapping(value)


def test_qualification_byte_boundary_and_structural_limits():
    pack = facts()
    q = pack["qualification"]
    field = q["capability"]["create_static_arguments"]["fields"]
    field["priority"] = ""
    refresh(pack)
    field["priority"] = "x" * (262144 - len(canonical_json(q)))
    refresh(pack)
    assert len(CaseJiraQualification.from_mapping(q).canonical_bytes) == 262144
    field["priority"] += "x"
    refresh(pack)
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(q)
    deep = None
    for _ in range(33):
        deep = [deep]
    with pytest.raises(CaseJiraError):
        json_bytes(deep)
    with pytest.raises(CaseJiraError):
        json_bytes([None] * 100000)


def test_zero_cost_requires_retained_pricing_evidence():
    pack = facts()
    pack["qualification"]["capability"]["cost"].update(
        kind="zero_cost", worst_case_cost_microunits=0
    )
    refresh(pack)
    CaseJiraQualification.from_mapping(pack["qualification"])
    del pack["qualification"]["capability"]["cost"]["pricing_artifact"]
    with pytest.raises(CaseJiraError):
        CaseJiraQualification.from_mapping(pack["qualification"])
