"""Pure preparation and synthetic readback; no C10/C13/provider qualification."""

import copy
import hashlib
from dataclasses import FrozenInstanceError, replace

import pytest
from tests.unit.test_case_initial_original import Snapshot, original_rows, read
from tests.unit.test_case_jira_qualification import NOW, artifact, facts, refresh, sha

from ai_support.cases.jira_operation import (
    CaseJiraCandidate,
    CaseJiraOperation,
    CaseJiraPreparationInput,
    CaseJiraReplayConflict,
    compare_case_jira_replay,
    match_case_jira_readback,
    prepare_case_jira,
)
from ai_support.cases.jira_qualification import (
    CaseJiraAuthoritySnapshot,
    CaseJiraError,
    CaseJiraQualification,
    CaseJiraQualificationHead,
    SchemaDocument,
)
from ai_support.contracts import ContractRegistry, canonical_json


def original():
    return read(Snapshot([original_rows()]), ContractRegistry())


def supplied(pack):
    return CaseJiraPreparationInput(
        **{
            **pack,
            "qualification": CaseJiraQualification.from_mapping(pack["qualification"]),
            "qualification_head": CaseJiraQualificationHead.from_mapping(
                pack["qualification_head"]
            ),
            "authority": CaseJiraAuthoritySnapshot.from_mapping(pack["authority"]),
            "schemas": {key: SchemaDocument(**value) for key, value in pack["schemas"].items()},
        }
    )


def prepare(pack=None, orig=None):
    return prepare_case_jira(
        original() if orig is None else orig, supplied(facts() if pack is None else pack)
    )


def committed(candidate):
    value = {
        "schema_version": 1,
        "kind": "case_jira_operation",
        "binding": candidate.record["binding"],
        "binding_digest": candidate.record["binding_digest"],
        "committed_at": NOW,
    }
    value["operation_digest"] = sha(value)
    return CaseJiraOperation.from_mapping(value)


@pytest.mark.parametrize(
    ("create_timeout", "integration_deadline", "readback_timeout", "eligible"),
    [(5, 5, 15, False), (5, 15, 15, True), (10, 5, 5, False), (5, 5, 5, True)],
)
def test_integration_deadline_bounds_create_and_readback(
    create_timeout, integration_deadline, readback_timeout, eligible
):
    pack = facts()
    limits = pack["qualification"]["capability"]["limits"]
    limits["create_timeout_seconds"] = create_timeout
    limits["read_entry_timeout_seconds"] = readback_timeout
    pack["deployment_profile"]["spec"]["integration_profiles"][-1]["deadline_seconds"] = (
        integration_deadline
    )
    refresh(pack)
    if eligible:
        assert prepare(pack).record["binding"]["operation_id"]
    else:
        with pytest.raises(CaseJiraError):
            prepare(pack)


def readback(candidate):
    return {
        "items": [
            {
                "id": "ISSUE-1",
                "fields": copy.deepcopy(candidate.record["payload"]["create_arguments"]["fields"]),
            }
        ],
        "total": 1,
        "next": None,
    }


def test_prepare_exact_original_and_acyclic_golden_vector():
    pack = facts()
    initial = original()
    result = prepare(pack, initial)
    value = result.record
    preimage = b'{"application_project_id":"project-original","case_id":"case-original","generation":1,"kind":"case_jira_operation_id","operation":"jira_create","schema_version":1,"tenant_id":"tenant-original","transition_sequence":1,"workflow_binding_id":"binding-original"}'
    operation_id = hashlib.sha256(preimage).hexdigest()
    assert value["binding"]["operation_id"] == operation_id
    assert value["payload"]["create_arguments"]["fields"]["summary"] == "Case case-original"
    assert value["payload"]["create_arguments"]["fields"]["correlation"] == operation_id
    assert value["payload"]["readback_arguments"] == {"query": {"correlation": operation_id}}
    assert value["binding"]["payload_digest"] == sha(value["payload"])
    assert value["binding_digest"] == sha(value["binding"])
    assert value["binding"]["expires_at"] == pack["authority"]["producer_enrollment_expires_at"]
    assert value["binding"]["input_digest"] == initial.input_digest
    assert "2000-" not in str(value) and "Synthetic historical intake" not in str(value)
    assert "committed_at" not in value and not hasattr(result, "authorized")
    assert pack["qualification"]["capability"]["limits"]["reserved_tool_calls"] == 7


def test_candidate_detached_from_every_input_and_output_mapping():
    pack = facts()
    result = prepare(pack)
    raw = result.canonical_bytes
    pack["authority"]["principal_authorization_revision"] = 10
    pack["registry_bundle"]["policies"].clear()
    result.record["binding"]["authority"].clear()
    assert result.canonical_bytes == raw
    with pytest.raises(FrozenInstanceError):
        result.canonical_bytes = b"{}"


def test_exact_replay_returns_original_and_rejects_candidate_as_commit():
    candidate = prepare()
    saved = committed(candidate)
    assert compare_case_jira_replay(candidate, saved) is saved
    with pytest.raises(CaseJiraError):
        CaseJiraOperation.from_mapping(candidate.record)
    with pytest.raises(CaseJiraError):
        compare_case_jira_replay(candidate, candidate)


@pytest.mark.parametrize(
    "change", ["payload", "policy", "qualification", "authority", "destination", "expiry"]
)
def test_identity_stable_semantic_binding_conflicts(change):
    pack = facts()
    first = prepare(pack)
    if change == "payload":
        pack["qualification"]["capability"]["create_static_arguments"]["fields"]["priority"] = (
            "urgent"
        )
    if change == "policy":
        pack["registry_bundle"]["policies"][0]["digest"] = "9" * 64
        pack["authority"]["policy_digest"] = "9" * 64
    if change == "qualification":
        pack["qualification"]["qualification_generation"] += 1
    if change == "authority":
        pack["authority"]["principal_authorization_revision"] += 1
    if change == "expiry":
        pack["authority"]["producer_enrollment_expires_at"] = "2026-01-01T00:03:00.000000Z"
    if change == "destination":
        for row, key in [
            (pack["qualification"]["destination"], "destination_binding_id"),
            (pack["deployment_profile"]["spec"]["services"][-1], "binding_id"),
            (pack["deployment_profile"]["spec"]["integration_profiles"][0], "binding_id"),
            (pack["connection"], "destination_binding_id"),
        ]:
            row[key] = "new-destination"
        pack["registry_bundle"]["authentication_profiles"][0]["allowed_destination_binding_ids"] = [
            "new-destination"
        ]
    refresh(pack)
    second = prepare(pack)
    assert first.record["binding"]["operation_id"] == second.record["binding"]["operation_id"]
    with pytest.raises(CaseJiraReplayConflict):
        compare_case_jira_replay(second, committed(first))


@pytest.mark.parametrize("mode", ["task_scope", "human_gated", "prohibited"])
def test_every_nonservice_approval_refuses(mode):
    pack = facts()
    pack["registry_bundle"]["actions"][0]["approval_requirement"] = mode
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize("field", ["prohibited_action_ids", "human_gated_action_ids"])
def test_prohibition_and_human_template_ids_win_allowlist(field):
    pack = facts()
    pack["registry_bundle"]["policies"][0][field] = ["template-jira"]
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize(
    "path,value",
    [
        (("authority", "policy_id"), "historical-policy"),
        (("authority", "policy_digest"), "0" * 64),
        (("authority", "principal_id"), "other-person"),
        (("authority", "cancellation_generation"), 1),
        (("authority", "recovery_generation"), "old"),
        (("connection", "tenant_id"), "foreign"),
        (("connection", "application_project_id"), "foreign"),
        (("connection", "environment_id"), "foreign"),
        (("connection", "state"), "revoked"),
        (("connection", "generation"), 2),
        (("connection", "authorization_generation"), 2),
        (("connection", "credential_generation"), 2),
        (("connection", "credential_generation"), None),
        (("connection", "credential_generation"), 1.0),
        (("connection", "target", "definition_id"), "other-server"),
        (("connection", "verified_subject"), "other-subject"),
        (("connection", "verified_provider_tenant"), "other-site"),
        (("connection", "approved_configuration_digest"), "0" * 64),
        (("identity", "verification_state"), "revoked"),
        (("identity", "generation"), 2),
        (("identity", "intent_digest"), "0" * 64),
        (("identity", "tenant_id"), "foreign"),
        (("identity", "application_project_id"), "foreign"),
        (("identity", "approved_resources"), []),
        (("identity", "approved_permissions"), []),
        (("qualification_head", "scope_generation"), 2),
        (("qualification_head", "scope_digest"), "0" * 64),
        (("qualification_head", "capability_generation"), 2),
        (("qualification_head", "capability_digest"), "0" * 64),
        (("qualification_head", "qualification_generation"), 2),
        (("qualification_head", "qualification_id"), "0" * 64),
        (("qualification_head", "qualification_digest"), "0" * 64),
        (("qualification_head", "destination_binding_id"), "foreign"),
        (("qualification_head", "recovery_generation"), "old"),
        (("qualification_head", "updated_at"), "2026-01-01T00:00:02.000000Z"),
    ],
)
def test_current_supplied_association_denials(path, value):
    pack = facts()
    node = pack
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize(
    "owner,field,value",
    [
        ("template", "executor_id", "other"),
        ("template", "effect_class", "publication"),
        ("template", "remote_idempotency", "key"),
        ("template", "compensation_template_id", "compensate"),
        ("template", "max_duration_seconds", 21),
        ("template", "parameter_schema_digest", "0" * 64),
        ("template", "readback_adapter_id", "other"),
        ("create", "effect_class", "active_read"),
        ("create", "kind", "domain"),
        ("create", "authorization_policy_id", "other"),
        ("create", "execution_route_id", "other"),
        ("create", "action_template_id", "other"),
        ("create", "server_id", "other"),
        ("readback", "name", "arbitrary_name"),
        ("readback", "execution_route_id", "other"),
        ("readback", "authorization_policy_id", "other"),
        ("auth", "allowed_destination_binding_ids", []),
        ("auth", "allowed_resource_ids", []),
        ("auth", "scope_ceiling", []),
        ("integration", "writer_route_id", "other"),
        ("integration", "binding_id", "other"),
        ("integration", "tool_schema_digest", "0" * 64),
        ("integration", "mcp_server_id", "other"),
        ("integration", "protocol_revision", "other"),
        ("integration", "connection_id", "other"),
        ("binding", "residency", "other"),
        ("binding", "scope_profile_id", "other"),
        ("binding", "capability_profile_id", "other"),
        ("server", "protocol_revision", "other"),
        ("server", "auth_profiles", ["none"]),
    ],
)
def test_joins_even_after_repinning_records(owner, field, value):
    pack = facts()
    registry, spec = pack["registry_bundle"], pack["deployment_profile"]["spec"]
    rows = {
        "template": registry["actions"][0],
        "create": registry["tools"][0],
        "readback": registry["tools"][1],
        "auth": registry["authentication_profiles"][0],
        "server": registry["mcp_servers"][0],
        "integration": spec["integration_profiles"][0],
        "binding": spec["services"][-1],
    }
    rows[owner][field] = value
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize(
    "collection", ["policies", "actions", "tools", "mcp_servers", "authentication_profiles"]
)
def test_ambiguous_registry_refuses(collection):
    pack = facts()
    pack["registry_bundle"][collection].append(
        copy.deepcopy(pack["registry_bundle"][collection][0])
    )
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize(
    "field",
    ["generation_deadline", "producer", "qualification", "connection", "identity", "source"],
)
def test_expiry_is_minimum_and_never_renewed(field):
    pack = facts()
    earlier = "2026-01-01T00:02:00.000000Z"
    if field == "generation_deadline":
        pack[field] = earlier
    if field == "producer":
        pack["authority"]["producer_enrollment_expires_at"] = earlier
    if field == "qualification":
        pack["qualification"]["expires_at"] = earlier
    if field in {"connection", "identity"}:
        pack[field]["expires_at" if field == "connection" else "review_due_at"] = earlier
        pack["qualification"]["expires_at"] = earlier
    if field == "source":
        # A source expiry cannot turn source-free originals into sourced originals.
        pack["authority"].update(
            source_binding_id="source",
            source_binding_revision=1,
            source_binding_digest="a" * 64,
            principal_grant_digest="b" * 64,
            audience_grant_digest="c" * 64,
            source_expires_at=earlier,
        )
        with pytest.raises(CaseJiraError):
            prepare(pack)
        return
    refresh(pack)
    assert prepare(pack).record["binding"]["expires_at"] == earlier
    pack["now"] = earlier
    with pytest.raises(CaseJiraError):
        prepare(pack)


def test_new_head_revision_is_not_an_authority_grant():
    pack = facts()
    before = prepare(pack)
    pack["qualification_head"]["revision"] += 1
    after = prepare(pack)
    assert after.canonical_bytes == before.canonical_bytes
    assert not hasattr(after, "current") and not hasattr(after, "authorized")


@pytest.mark.parametrize(
    "mode",
    [
        "zero",
        "multiple",
        "total",
        "cursor",
        "missing",
        "foreign",
        "reviewed",
        "summary",
        "correlation",
        "create_id",
        "malformed",
        "duplicate",
        "oversized",
        "float_total",
    ],
)
def test_readback_ambiguity_and_disagreement_stay_unresolved(mode):
    inputs = supplied(facts())
    candidate = prepare_case_jira(original(), inputs)
    response = readback(candidate)
    if mode == "zero":
        response.update(items=[], total=0)
    if mode == "multiple":
        response.update(items=response["items"] * 2, total=2)
    if mode == "total":
        response["total"] = 2
    if mode == "cursor":
        response["next"] = "more"
    if mode == "missing":
        del response["items"][0]["fields"]["priority"]
    if mode == "foreign":
        response["items"][0]["fields"]["site"] = "foreign"
    if mode == "reviewed":
        response["items"][0]["fields"]["priority"] = "urgent"
    if mode == "summary":
        response["items"][0]["fields"]["summary"] = "different"
    if mode == "correlation":
        response["items"][0]["fields"]["correlation"] = "0" * 64
    if mode == "float_total":
        response["total"] = 1.0
    raw = canonical_json(response)
    if mode == "float_total":
        raw = raw.replace(b'"total":1', b'"total":1.0')
    if mode == "malformed":
        raw = b"not-json"
    if mode == "duplicate":
        raw = b'{"items":[],"items":[]}'
    if mode == "oversized":
        raw = b" " * 262145
    assert (
        match_case_jira_readback(
            candidate,
            inputs.qualification,
            inputs.schemas,
            raw,
            create_response_bytes=b'{"id":"OTHER"}' if mode == "create_id" else None,
        )
        is None
    )


def test_exact_readback_and_unusable_create_response():
    inputs = supplied(facts())
    candidate = prepare_case_jira(original(), inputs)
    response = canonical_json(readback(candidate))
    for created in (None, b'{"id":"ISSUE-1"}', b"malformed"):
        assert (
            match_case_jira_readback(
                candidate,
                inputs.qualification,
                inputs.schemas,
                response,
                create_response_bytes=created,
            )
            == "ISSUE-1"
        )


def test_rehashed_candidate_cannot_replace_qualified_static_fields():
    inputs = supplied(facts())
    candidate = prepare_case_jira(original(), inputs)
    changed = candidate.record
    changed["payload"]["create_arguments"]["fields"]["priority"] = "unreviewed"
    changed["binding"]["payload_digest"] = sha(changed["payload"])
    changed["binding_digest"] = sha(changed["binding"])
    forged = CaseJiraCandidate.from_mapping(changed)
    with pytest.raises(CaseJiraError):
        match_case_jira_readback(
            forged, inputs.qualification, inputs.schemas, canonical_json(readback(forged))
        )


@pytest.mark.parametrize("kind", ["binding", "candidate", "operation"])
def test_every_binding_field_is_required_and_candidate_commit_are_distinct(kind):
    candidate = prepare()
    raw = candidate.record if kind != "operation" else committed(candidate).record
    target = raw["binding"] if kind == "binding" else raw
    for field in list(target):
        changed = copy.deepcopy(raw)
        del (changed["binding"] if kind == "binding" else changed)[field]
        with pytest.raises(CaseJiraError):
            (CaseJiraOperation if kind == "operation" else CaseJiraCandidate).from_mapping(changed)


@pytest.mark.parametrize("generation", [True, 1.0, 0, 2])
def test_task_run_reopened_or_coerced_original_refuses(generation):
    with pytest.raises(CaseJiraError):
        prepare(orig=replace(original(), generation=generation))


def test_schema_raw_digest_changes_refuse_before_preparation():
    pack = facts()
    pack["schemas"]["create_input"]["raw_bytes"] += b" "
    with pytest.raises(CaseJiraError):
        prepare(pack)


def test_case_summary_schema_length_refuses_without_truncating():
    pack = facts()
    schema = {
        "type": "object",
        "properties": {
            "fields": {
                "type": "object",
                "properties": {"summary": {"type": "string", "maxLength": 3}},
            }
        },
    }
    raw = canonical_json(schema)
    pack["schemas"]["create_input"] = {
        "artifact": artifact("schema:create_input", raw),
        "raw_bytes": raw,
    }
    pin = hashlib.sha256(raw).hexdigest()
    pack["registry_bundle"]["tools"][0]["input_schema_digest"] = pin
    pack["registry_bundle"]["actions"][0]["parameter_schema_digest"] = pin
    pack["qualification"]["execution"]["create_input_schema_digest"] = pin
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, MemoryError, OSError])
def test_unrelated_errors_and_cancellation_propagate(monkeypatch, error):
    import ai_support.cases.jira_operation as module

    def fail(*args, **kwargs):
        raise error("sentinel")

    inputs, orig = supplied(facts()), original()
    monkeypatch.setattr(module, "supplied_eligibility", fail)
    with pytest.raises(error, match="sentinel"):
        prepare_case_jira(orig, inputs)


def test_pure_calls_do_not_fetch_or_open_files(monkeypatch):
    import builtins
    import socket
    from pathlib import Path

    inputs, orig = supplied(facts()), original()

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected I/O")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    candidate = prepare_case_jira(orig, inputs)
    assert (
        match_case_jira_readback(
            candidate, inputs.qualification, inputs.schemas, canonical_json(readback(candidate))
        )
        == "ISSUE-1"
    )


@pytest.mark.parametrize(
    "kind",
    [
        "policy_cost",
        "payload",
        "invalidated_head",
        "missing_allowlist",
        "unlisted_tool",
        "second_jira",
        "second_integration",
        "old_verification",
    ],
)
def test_narrowed_limits_and_ambiguous_destination(kind):
    pack = facts()
    if kind == "policy_cost":
        pack["registry_bundle"]["policies"][0]["max_cost_microunits"] = 6
    if kind == "payload":
        pack["qualification"]["capability"]["limits"]["payload_bytes"] = 1
    if kind == "missing_allowlist":
        pack["registry_bundle"]["policies"][0]["allowed_action_template_ids"] = []
    if kind == "unlisted_tool":
        pack["deployment_profile"]["spec"]["integration_profiles"][0]["tool_definition_ids"] = [
            "jira#create"
        ]
    if kind == "second_jira":
        other = copy.deepcopy(pack["deployment_profile"]["spec"]["services"][-1])
        other["binding_id"] = "second-jira"
        pack["deployment_profile"]["spec"]["services"].insert(0, other)
    if kind == "second_integration":
        other = copy.deepcopy(pack["deployment_profile"]["spec"]["integration_profiles"][0])
        other["profile_id"] = "second-integration"
        pack["deployment_profile"]["spec"]["integration_profiles"].insert(0, other)
    if kind == "old_verification":
        pack["connection"]["last_verified_at"] = "2025-01-01T00:00:00Z"
    refresh(pack)
    if kind == "invalidated_head":
        pack["qualification_head"].update(qualification_id=None, qualification_digest=None)
    with pytest.raises(CaseJiraError):
        prepare(pack)


def test_different_tool_ids_cannot_alias_one_mcp_name():
    pack = facts()
    other = copy.deepcopy(pack["registry_bundle"]["tools"][0])
    other["tool_id"] = "alias-create"
    pack["registry_bundle"]["tools"].append(other)
    refresh(pack)
    with pytest.raises(CaseJiraError):
        prepare(pack)


def test_readback_schema_artifacts_keep_full_scope():
    inputs = supplied(facts())
    candidate = prepare_case_jira(original(), inputs)
    schemas = dict(inputs.schemas)
    document = schemas["readback_output"]
    foreign = document.artifact
    foreign["tenant_id"] = "foreign"
    schemas["readback_output"] = SchemaDocument(artifact=foreign, raw_bytes=document.raw_bytes)
    with pytest.raises(CaseJiraError):
        match_case_jira_readback(
            candidate, inputs.qualification, schemas, canonical_json(readback(candidate))
        )
