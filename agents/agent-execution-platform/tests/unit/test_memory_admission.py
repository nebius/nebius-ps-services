"""Semantic fixtures attest owner inputs; no inbox, model or serving authority."""

from __future__ import annotations

import hashlib
import json
from dataclasses import FrozenInstanceError, asdict, fields, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests.unit.test_evidence_lineage_closure import altered_schemas, forbid_io

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    Scope,
)
from ai_support.memory import admission
from ai_support.memory.admission import (
    ExtractionJob,
    MemoryRecord,
    ProducerInputBinding,
    SummaryInput,
    _bind_memory_extraction,
    _validate_extraction_binding,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def digest(value):
    return hashlib.sha256(value.encode() if type(value) is str else value).hexdigest()


def record(definition, value):
    raw = canonical_json(value)
    return MemoryRecord(definition, raw, digest(raw))


def reference(name="source", **changes):
    return replace(
        EvidenceRef(
            "memory-owner",
            "memory",
            "tenant",
            name,
            name + "-revision",
            digest(name),
            "dependency",
            7,
            1,
            "generation",
            "project",
        ),
        **changes,
    )


def node(ref, parents=(), **changes):
    return replace(
        LineageNode(
            ref, parents, digest("manifest"), "complete" if parents else "source_leaf", "eligible"
        ),
        **changes,
    )


@pytest.fixture(scope="module")
def schema_bytes():
    return (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()


@pytest.fixture
def arguments(schema_bytes):
    root = reference()
    submission = record(
        "MemoryCandidateSubmission",
        {
            "kind": "episodic",
            "requested_scope_id": "team",
            "proposal": "Retain exact evidence.",
            "evidence_references": [asdict(root)],
        },
    )
    original_digest = digest("original accepted producer digest; deliberately not redefined")
    manifest = record(
        "MemoryInputManifest",
        {
            "manifest_id": "manifest",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "ingestion_id": "ingestion",
            "input_digest": original_digest,
            "dependencies": [asdict(root)],
            "previous_summary_revision_ids": [],
            "selection_policy_digest": digest("selection"),
            "complete": True,
        },
    )
    receipt = record(
        "MemoryIngestionReceipt",
        {
            "ingestion_id": "ingestion",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "producer_principal_id": "producer",
            "input_digest": original_digest,
            "input_manifest_id": "manifest",
            "admission_status": "accepted",
            "processing_status": "queued",
            "readiness": {name: "pending" for name in ("exact", "lexical", "vector", "graph")},
            "memory_revision_ids": [],
            "received_at": "2025-12-31T23:59:58Z",
            "updated_at": "2025-12-31T23:59:59Z",
        },
    )
    producer = ProducerInputBinding(
        "tenant",
        "project",
        "producer",
        "submit",
        "original-key",
        "ingestion",
        "manifest",
        original_digest,
        submission.sha256,
        manifest.sha256,
        receipt.sha256,
        "committed_event",
        "committed-event",
        "committed-receipt",
        digest("committed-event"),
        None,
        "service",
        "scope-binding",
        "urn:memory:audience",
        ("team",),
        7,
        "generation",
        NOW,
        NOW + timedelta(seconds=30),
        "allowed",
        True,
    )
    payload = b"Original bounded input, including uncited material."
    job = ExtractionJob(
        "job",
        "ingestion",
        "memory",
        digest("profile"),
        digest("model"),
        digest("output-schema"),
        digest("prompt"),
        original_digest,
        digest(payload),
        payload,
        10,
        digest("tokenizer"),
        "measurement-receipt",
        digest("measurement"),
        NOW - timedelta(seconds=1),
        NOW + timedelta(minutes=4),
        100,
        50,
        3,
        1,
        100,
        20,
        10,
        15,
        3,
        1,
        "ready",
        "no_tools",
        "job-receipt",
        digest("job"),
    )
    return dict(
        submission=submission,
        manifest=manifest,
        receipt=receipt,
        producer=producer,
        job=job,
        summaries=(),
        nodes=(node(root),),
        external_checks=(),
        context=Context(
            Scope("tenant", "project"),
            "memory",
            "service",
            "scope-binding",
            "memory_extract",
            "urn:memory:audience",
            "generation",
            7,
            "request",
        ),
        schema_bytes=schema_bytes,
        now=NOW,
    )


def change_record(arguments, name, **changes):
    old = arguments[name]
    value = json.loads(old.body) | changes
    new = record(old.definition, value)
    arguments[name] = new
    arguments["producer"] = replace(arguments["producer"], **{name + "_sha256": new.sha256})
    return new


def denied(arguments, code, lineage=None):
    result = _bind_memory_extraction(**arguments)
    assert result.code == code
    assert result.lineage_code == lineage
    assert result.binding is None
    assert result.qualified_for_runtime is False
    assert len(result.fingerprint) == 64
    return result


def test_committed_input_preserves_complete_bytes_and_original_budget(arguments):
    result = _bind_memory_extraction(**arguments)
    assert result.code == "bound" and result.lineage_code is None
    binding = result.binding
    assert (
        binding is not None
        and not binding.qualified_for_runtime
        and not result.qualified_for_runtime
    )
    assert (
        binding.submission == arguments["submission"] and binding.manifest == arguments["manifest"]
    )
    assert binding.receipt == arguments["receipt"] and binding.job == arguments["job"]
    assert binding.producer == arguments["producer"] and binding.context == arguments["context"]
    assert binding.producer.access_binding is None
    assert binding.job.input_digest != digest(binding.manifest.body)
    assert _validate_extraction_binding(
        binding, expected_digest=binding.input_fingerprint, schema_bytes=arguments["schema_bytes"]
    )
    assert _bind_memory_extraction(**arguments) == result
    with pytest.raises(FrozenInstanceError):
        binding.job.model_calls_consumed = 0
    assert binding.job is not arguments["job"] and binding.context is not arguments["context"]


def test_complete_uncited_transitive_and_previous_summary_closure(arguments):
    root = reference()
    uncited, summary = reference("uncited"), reference("summary")
    change_record(
        arguments,
        "manifest",
        dependencies=[asdict(root), asdict(summary)],
        previous_summary_revision_ids=[summary.revision_id],
    )
    arguments["summaries"] = (SummaryInput(summary.revision_id, summary),)
    arguments["nodes"] = (node(summary), node(root, (uncited,)), node(uncited))
    result = _bind_memory_extraction(**arguments)
    assert result.code == "bound" and set(result.binding.closure_refs) == {root, uncited, summary}
    assert result.binding.summaries == arguments["summaries"]
    arguments["nodes"] = (
        node(summary),
        node(root, (uncited,)),
        node(uncited, current_state="denied"),
    )
    denied(arguments, "lineage_denied", "dependency_denied")
    assert _validate_extraction_binding(
        result.binding,
        expected_digest=result.binding.input_fingerprint,
        schema_bytes=arguments["schema_bytes"],
    )


def external(context, ref, outcome="authorized"):
    body = canonical_json(
        {
            "scope_binding_id": context.scope_binding,
            "purpose": context.purpose,
            "output_audience_id": context.audience,
            "references": [asdict(ref)],
        }
    )
    decision = canonical_json(
        {
            "decision_id": "foreign-decision",
            "issuer_id": ref.issuer_id,
            "domain": ref.domain,
            "tenant_id": ref.tenant_id,
            "application_project_id": ref.application_project_id,
            "principal_id": context.principal,
            "scope_binding_id": context.scope_binding,
            "purpose": context.purpose,
            "output_audience_id": context.audience,
            "request_digest": digest(body),
            "decided_at": "2026-01-01T00:00:00Z",
            "authorization_epoch": ref.authorization_epoch,
            "recovery_generation": ref.recovery_generation,
            "outcome": outcome,
            "dependency_closure_digest": digest("foreign-closure"),
            "reusable": False,
        }
    )
    return ExternalCheck(context.request_id, body, decision)


def test_foreign_owner_counters_and_current_request_are_not_local_counters(arguments):
    foreign = reference(
        "foreign",
        domain="knowledge",
        issuer_id="knowledge-owner",
        authorization_epoch=999,
        recovery_generation="independent-generation",
    )
    change_record(arguments, "manifest", dependencies=[asdict(foreign)])
    change_record(arguments, "submission", evidence_references=[asdict(foreign)])
    arguments["nodes"] = ()
    check = external(arguments["context"], foreign)
    arguments["external_checks"] = (check,)
    assert _bind_memory_extraction(**arguments).code == "bound"
    arguments["external_checks"] = (replace(check, request_id="another-request"),)
    denied(arguments, "lineage_denied", "external_check_mismatch")
    arguments["external_checks"] = (external(arguments["context"], foreign, "denied"),)
    denied(arguments, "lineage_denied", "external_check_denied")


def test_reference_conflict_keeps_imported_ordinary_denial(arguments):
    arguments["nodes"] += (node(replace(reference(), content_digest=digest("changed"))),)
    denied(arguments, "lineage_denied", "reference_conflict")


def test_irrelevant_valid_denial_is_not_reachable_but_is_fingerprinted(arguments):
    base = _bind_memory_extraction(**arguments)
    arguments["nodes"] += (node(reference("unrelated"), current_state="denied"),)
    changed = _bind_memory_extraction(**arguments)
    assert changed.code == "bound"
    assert changed.binding == base.binding
    assert changed.fingerprint != base.fingerprint


def test_graph_permutation_and_inherited_identical_duplicates_are_canonical(arguments):
    a, b = reference("a"), reference("b")
    arguments["nodes"] = (node(reference(), (a, b)), node(a), node(b))
    expected = _bind_memory_extraction(**arguments)
    arguments["nodes"] = (node(b), node(reference(), (b, a, a)), node(a), node(a))
    assert _bind_memory_extraction(**arguments) == expected


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("tenant_id", "foreign", "scope_mismatch"),
        ("producer_principal_id", "another", "binding_mismatch"),
        ("ingestion_id", "another", "binding_mismatch"),
        ("input_manifest_id", "another", "binding_mismatch"),
        ("input_digest", "0" * 64, "binding_mismatch"),
        ("submission_sha256", "0" * 64, "binding_mismatch"),
        ("principal", "another", "binding_mismatch"),
        ("authorization_epoch", 8, "binding_mismatch"),
        ("recovery_generation", "another", "binding_mismatch"),
        ("state", "denied", "authority_denied"),
        ("state", "unavailable", "authority_unavailable"),
        ("expires_at", NOW, "expired"),
        ("permitted_scope_ids", ("private",), "scope_denied"),
        ("complete_inputs", False, "inputs_incomplete"),
    ],
)
def test_ordered_producer_denials(arguments, field, value, code):
    arguments["producer"] = replace(arguments["producer"], **{field: value})
    denied(arguments, code)


@pytest.mark.parametrize("status", ["validating", "indexing", "completed", "quarantined", "failed"])
def test_processing_readiness_does_not_authorize_another_extraction(arguments, status):
    change_record(
        arguments,
        "receipt",
        processing_status=status,
        readiness={name: "ready" for name in ("exact", "lexical", "vector", "graph")},
    )
    denied(arguments, "receipt_state")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("payload_sha256", "0" * 64, "payload_mismatch"),
        ("ingestion_id", "another", "job_mismatch"),
        ("input_digest", "0" * 64, "job_mismatch"),
        ("original_deadline", NOW, "deadline"),
        ("original_started_at", NOW + timedelta(seconds=1), "deadline"),
        ("measured_input_tokens", 101, "token_limit"),
        ("model_calls_consumed", 3, "call_limit"),
        ("attempts_consumed", 3, "attempt_limit"),
        ("proposed_call_cost_microunits", 71, "cost_limit"),
        ("dispatch_state", "unresolved", "dispatch_unresolved"),
        ("dispatch_state", "closed", "job_closed"),
    ],
)
def test_original_job_limits_are_not_reset(arguments, field, value, code):
    arguments["job"] = replace(arguments["job"], **{field: value})
    before = arguments["job"]
    denied(arguments, code)
    assert arguments["job"] == before


def test_exact_cost_and_token_allocation_boundary_can_bind(arguments):
    arguments["job"] = replace(
        arguments["job"], measured_input_tokens=100, proposed_call_cost_microunits=70
    )
    assert _bind_memory_extraction(**arguments).code == "bound"


def test_unbounded_private_cost_counters_use_decimal_without_process_settings(arguments):
    amount = 10**5000
    arguments["job"] = replace(
        arguments["job"],
        max_cost_microunits=amount,
        cost_consumed_microunits=amount - 25,
        cost_held_microunits=10,
        proposed_call_cost_microunits=15,
    )
    result = _bind_memory_extraction(**arguments)
    assert result.code == "bound" and result.binding.job.max_cost_microunits == amount


def access_record(**changes):
    return record(
        "MemoryAccessBinding",
        {
            "principal_id": "producer",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "audience": "urn:memory:audience",
            "scope_ids": ["team"],
            "capabilities": ["memory:submit"],
            "authorization_epoch": 7,
            "expires_at": "2026-01-01T00:00:20Z",
            "server_id": "support-memory-submit",
        }
        | changes,
    )


def test_external_submission_requires_exact_current_access_binding(arguments):
    arguments["producer"] = replace(arguments["producer"], origin="external_submission")
    denied(arguments, "binding_mismatch")
    arguments["producer"] = replace(arguments["producer"], access_binding=access_record())
    assert _bind_memory_extraction(**arguments).code == "bound"
    arguments["producer"] = replace(
        arguments["producer"], access_binding=access_record(scope_ids=["private"])
    )
    denied(arguments, "scope_denied")
    arguments["producer"] = replace(
        arguments["producer"],
        access_binding=access_record(server_id="support-memory-read", capabilities=["memory:read"]),
    )
    denied(arguments, "binding_mismatch")


def test_external_expiry_preserves_submicrosecond_public_precision(arguments):
    arguments["producer"] = replace(
        arguments["producer"],
        origin="external_submission",
        access_binding=access_record(expires_at="2026-01-01T00:00:00.0000001Z"),
    )
    assert _bind_memory_extraction(**arguments).code == "bound"
    arguments["producer"] = replace(
        arguments["producer"], evaluated_at=NOW + timedelta(microseconds=1)
    )
    arguments["now"] = NOW + timedelta(microseconds=1)
    denied(arguments, "expired")


def test_committed_origin_rejects_an_extra_access_authority_path(arguments):
    arguments["producer"] = replace(arguments["producer"], access_binding=access_record())
    denied(arguments, "binding_mismatch")


@pytest.mark.parametrize(
    "kind", ["missing", "extra", "wrong-domain", "ambiguous", "duplicate-public"]
)
def test_summary_mapping_must_be_exact_and_unambiguous(arguments, kind):
    summary = reference("summary")
    change_record(
        arguments,
        "manifest",
        dependencies=[asdict(reference()), asdict(summary)],
        previous_summary_revision_ids=[summary.revision_id],
    )
    arguments["nodes"] += (node(summary),)
    if kind == "missing":
        arguments["summaries"] = ()
    elif kind == "extra":
        arguments["summaries"] = (SummaryInput("other", summary),)
    elif kind == "wrong-domain":
        arguments["summaries"] = (
            SummaryInput(summary.revision_id, replace(summary, domain="knowledge")),
        )
    elif kind == "ambiguous":
        arguments["summaries"] = (
            SummaryInput(summary.revision_id, summary),
            SummaryInput(summary.revision_id, replace(summary, issuer_id="other")),
        )
    else:
        arguments["summaries"] = (SummaryInput(summary.revision_id, summary),)
        change_record(
            arguments,
            "manifest",
            dependencies=[asdict(reference()), asdict(summary)],
            previous_summary_revision_ids=[summary.revision_id, summary.revision_id],
        )
    denied(arguments, "summary_mismatch")


def test_new_wrapper_duplicate_identities_are_malformed(arguments):
    summary = SummaryInput(reference().revision_id, reference())
    arguments["summaries"] = (summary, summary)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)
    arguments["summaries"] = ()
    arguments["producer"] = replace(arguments["producer"], permitted_scope_ids=("team", "team"))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("measured_input_tokens", True),
        ("max_input_tokens", 1.0),
        ("max_output_tokens", 1_000_001),
        ("max_model_calls", 1001),
        ("model_calls_consumed", 4),
        ("attempts_consumed", 4),
        ("cost_consumed_microunits", 101),
        ("cost_held_microunits", 101),
        ("proposed_call_cost_microunits", 0),
        ("payload_bytes", bytearray(b"input")),
        ("authority_domain", "knowledge"),
        ("tool_policy", "tools"),
        ("profile_digest", "a" * 64 + "\n"),
        ("original_deadline", NOW + timedelta(minutes=6)),
        ("original_started_at", NOW.replace(tzinfo=None)),
        ("original_started_at", NOW.replace(tzinfo=timezone(timedelta(hours=1)))),
        ("original_started_at", NOW.replace(fold=1)),
    ],
)
def test_all_fields_validate_before_ordinary_denial(arguments, field, value):
    arguments["producer"] = replace(arguments["producer"], state="denied")
    arguments["job"] = replace(arguments["job"], **{field: value})
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


def test_malformed_unreachable_node_and_check_do_not_hide_behind_denial(arguments):
    invalid = reference("unreachable")
    object.__setattr__(invalid, "authorization_epoch", True)
    bad_node = object.__new__(LineageNode)
    for key, value in {
        "ref": invalid,
        "parents": (),
        "manifest_digest": digest("x"),
        "manifest_state": "source_leaf",
        "current_state": "eligible",
    }.items():
        object.__setattr__(bad_node, key, value)
    arguments["producer"] = replace(arguments["producer"], state="denied")
    arguments["nodes"] += (bad_node,)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)
    arguments["nodes"] = (node(reference()),)
    arguments["external_checks"] = (ExternalCheck("request", b"{}", b"{}"),)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


@pytest.mark.parametrize("what", ["nodes", "external_checks", "summaries"])
def test_representation_cardinality_is_checked_before_member_traversal(arguments, what):
    arguments[what] = (object(),) * (101 if what == "summaries" else 4097)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate-member",
        "noncanonical",
        "unknown",
        "const-int",
        "digest-newline",
        "float-epoch",
        "wrong-sha",
        "schema-pin",
    ],
)
def test_complete_original_public_bytes_are_not_reconstructed(arguments, kind):
    if kind == "wrong-sha":
        arguments["manifest"] = replace(arguments["manifest"], sha256="0" * 64)
        denied(arguments, "binding_mismatch")
        return
    if kind == "schema-pin":
        arguments["schema_bytes"] += b" "
    else:
        name = "manifest"
        value = json.loads(arguments[name].body)
        if kind == "duplicate-member":
            raw = arguments[name].body[:-1] + b',"complete":true}'
        elif kind == "noncanonical":
            raw = json.dumps(value, indent=2).encode()
        else:
            if kind == "unknown":
                value["extra"] = True
            elif kind == "const-int":
                value["complete"] = 1
            elif kind == "digest-newline":
                value["selection_policy_digest"] += "\n"
            else:
                value["dependencies"][0]["authorization_epoch"] = 1e21
            raw = canonical_json(value)
        arguments[name] = MemoryRecord("MemoryInputManifest", raw, digest(raw))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


def test_binding_mismatch_precedes_authority_denial_and_lineage_denial(arguments):
    change_record(arguments, "submission", evidence_references=[asdict(reference("other"))])
    arguments["producer"] = replace(arguments["producer"], state="denied")
    arguments["nodes"] = (node(reference(), current_state="denied"),)
    denied(arguments, "binding_mismatch")


def test_programming_errors_are_not_normalized_as_bad_input(arguments, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("dependency bug")

    monkeypatch.setattr(admission, "_validate_lineage_closure", broken)
    with pytest.raises(RuntimeError, match="dependency bug"):
        _bind_memory_extraction(**arguments)


def test_historical_binding_validation_never_renews_a_job(arguments):
    original = _bind_memory_extraction(**arguments).binding
    accepted = original.input_fingerprint
    arguments["now"] += timedelta(days=1)
    arguments["producer"] = replace(
        arguments["producer"],
        evaluated_at=arguments["now"],
        expires_at=arguments["now"] + timedelta(seconds=30),
    )
    denied(arguments, "deadline")
    assert _validate_extraction_binding(
        original, expected_digest=accepted, schema_bytes=arguments["schema_bytes"]
    )
    assert original.job.original_deadline == NOW + timedelta(minutes=4)


def test_protected_original_digest_rejects_forged_fields_and_candidate_selected_pin(arguments):
    original = _bind_memory_extraction(**arguments).binding
    accepted_by_owner = {"ingestion": original.input_fingerprint}
    arguments["producer"] = replace(arguments["producer"], operation="another-operation")
    candidate = _bind_memory_extraction(**arguments).binding
    assert candidate.input_fingerprint != original.input_fingerprint
    assert not _validate_extraction_binding(
        candidate,
        expected_digest=accepted_by_owner["ingestion"],
        schema_bytes=arguments["schema_bytes"],
    )
    assert not _validate_extraction_binding(
        replace(original, closure_digest="0" * 64),
        expected_digest=accepted_by_owner["ingestion"],
        schema_bytes=arguments["schema_bytes"],
    )
    forged = replace(original)
    object.__setattr__(forged, "qualified_for_runtime", True)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _validate_extraction_binding(
            forged,
            expected_digest=accepted_by_owner["ingestion"],
            schema_bytes=arguments["schema_bytes"],
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("operation", "changed-operation"),
        ("idempotency_key", "changed-key"),
        ("origin_id", "changed-event"),
        ("origin_evidence_ref", "changed-evidence"),
        ("origin_evidence_sha256", "0" * 64),
    ],
)
def test_original_owner_fields_remain_in_full_fingerprints(arguments, field, value):
    old = _bind_memory_extraction(**arguments)
    arguments["producer"] = replace(arguments["producer"], **{field: value})
    new = _bind_memory_extraction(**arguments)
    assert new.code == "bound" and new.binding.input_fingerprint != old.binding.input_fingerprint
    assert new.fingerprint != old.fingerprint


def test_result_does_not_retain_caller_record_aliases(arguments):
    result = _bind_memory_extraction(**arguments)
    object.__setattr__(arguments["producer"], "origin_id", "mutated-after-call")
    object.__setattr__(arguments["context"].scope, "tenant_id", "mutated-after-call")
    assert result.binding.producer.origin_id == "committed-event"
    assert result.binding.context.scope.tenant_id == "tenant"


def test_inherited_edge_limit_remains_an_ordinary_denial(arguments):
    leaves = tuple(reference("leaf-" + str(index)) for index in range(100))
    branches = tuple(reference("branch-" + str(index)) for index in range(163))
    shared = tuple(node(ref, leaves) for ref in branches) + tuple(node(ref) for ref in leaves)
    arguments["nodes"] = (node(reference(), branches[:84]), *shared)
    assert _bind_memory_extraction(**arguments).code == "bound"
    arguments["nodes"] = (node(reference(), branches[:85]), *shared)
    denied(arguments, "lineage_denied", "budget_exceeded")
    arguments["producer"] = replace(arguments["producer"], state="denied")
    denied(arguments, "authority_denied")


def test_aggregate_wire_limit_is_checked_before_dependency_evaluation(arguments, monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Dependency must not receive an oversized wire batch")

    monkeypatch.setattr(admission, "_validate_lineage_closure", forbidden)
    check = ExternalCheck("request", b"x" * (1024 * 1024), b"{}")
    arguments["external_checks"] = (check,) * 16
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


@pytest.mark.parametrize("field", ["submission", "manifest", "receipt"])
def test_direct_record_wire_limit_is_checked_before_schema_evaluation(arguments, field):
    original = arguments[field]
    arguments[field] = replace(original, body=b" " * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("profile_digest", "0" * 64),
        ("model_binding_digest", "0" * 64),
        ("output_schema_digest", "0" * 64),
        ("prompt_digest", "0" * 64),
        ("tokenizer_digest", "0" * 64),
        ("measurement_evidence_ref", "another-measurement"),
        ("measurement_evidence_sha256", "0" * 64),
        ("job_evidence_ref", "another-job-receipt"),
        ("job_evidence_sha256", "0" * 64),
    ],
)
def test_measurement_and_compiler_owner_pins_bind_the_full_result(arguments, field, value):
    old = _bind_memory_extraction(**arguments)
    arguments["job"] = replace(arguments["job"], **{field: value})
    new = _bind_memory_extraction(**arguments)
    assert new.code == "bound"
    assert new.binding.input_fingerprint != old.binding.input_fingerprint
    assert new.fingerprint != old.fingerprint


def test_equivalent_scope_and_summary_order_has_one_fingerprint(arguments):
    a, b = reference("summary-a"), reference("summary-b")
    change_record(
        arguments,
        "manifest",
        dependencies=[asdict(reference()), asdict(a), asdict(b)],
        previous_summary_revision_ids=[a.revision_id, b.revision_id],
    )
    arguments["nodes"] += (node(a), node(b))
    arguments["summaries"] = (SummaryInput(a.revision_id, a), SummaryInput(b.revision_id, b))
    arguments["producer"] = replace(arguments["producer"], permitted_scope_ids=("team", "another"))
    expected = _bind_memory_extraction(**arguments)
    arguments["summaries"] = tuple(reversed(arguments["summaries"]))
    arguments["producer"] = replace(arguments["producer"], permitted_scope_ids=("another", "team"))
    assert _bind_memory_extraction(**arguments) == expected


def test_exact_private_types_reject_subclasses_without_invoking_callbacks(arguments):
    class Hostile(type):
        def __eq__(self, _other):
            pytest.fail("A foreign metaclass must not be compared")

        def __hash__(self):
            pytest.fail("A foreign metaclass must not be hashed")

    class Foreign(metaclass=Hostile):
        def __getattribute__(self, _name):
            pytest.fail("A foreign object must not be inspected")

    arguments["producer"] = Foreign()
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)


def test_malformed_binding_field_is_not_hidden_by_an_untrusted_expected_digest(arguments):
    binding = _bind_memory_extraction(**arguments).binding
    malformed = replace(binding, job=replace(binding.job, attempts_consumed=True))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _validate_extraction_binding(
            malformed, expected_digest="0" * 64, schema_bytes=arguments["schema_bytes"]
        )


@pytest.mark.parametrize("location", ["manifest-dependency", "external-access"])
def test_raw_integer_valued_float_epoch_is_rejected_with_recomputed_pins(arguments, location):
    root = reference(authorization_epoch=1)
    change_record(arguments, "submission", evidence_references=[asdict(root)])
    change_record(arguments, "manifest", dependencies=[asdict(root)])
    arguments["nodes"] = (node(root),)
    arguments["context"] = replace(arguments["context"], authorization_epoch=1)
    arguments["producer"] = replace(arguments["producer"], authorization_epoch=1)
    if location == "external-access":
        arguments["producer"] = replace(
            arguments["producer"],
            origin="external_submission",
            access_binding=access_record(authorization_epoch=1),
        )
        original = arguments["producer"].access_binding
    else:
        original = arguments["manifest"]
    assert _bind_memory_extraction(**arguments).code == "bound"
    assert original.body.count(b'"authorization_epoch":1') == 1
    raw = original.body.replace(b'"authorization_epoch":1', b'"authorization_epoch":1.0')
    parsed = json.loads(raw)
    epoch = (
        parsed["authorization_epoch"]
        if location == "external-access"
        else parsed["dependencies"][0]["authorization_epoch"]
    )
    assert type(epoch) is float and epoch == 1.0
    assert canonical_json(parsed) == original.body != raw
    malformed = MemoryRecord(original.definition, raw, digest(raw))
    if location == "external-access":
        arguments["producer"] = replace(arguments["producer"], access_binding=malformed)
    else:
        arguments["manifest"] = malformed
        arguments["producer"] = replace(arguments["producer"], manifest_sha256=malformed.sha256)
        assert arguments["producer"].manifest_sha256 == digest(raw)
    assert malformed.sha256 == digest(malformed.body)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**arguments)
    assert malformed.body == raw


@pytest.mark.parametrize(
    "mutation",
    [
        "predecessor",
        "same-length-whitespace",
        "reachable-constraint",
        "remote-ref",
        "truncated",
        "appended",
    ],
)
def test_current_and_historical_binding_validation_reject_other_schema_bytes_without_io(
    arguments, monkeypatch, mutation
):
    changed = altered_schemas(arguments["schema_bytes"])[mutation]
    with monkeypatch.context() as guard:
        forbid_io(guard)
        original = _bind_memory_extraction(**arguments)
        assert original.code == "bound"
        binding = original.binding
        assert _validate_extraction_binding(
            binding,
            expected_digest=binding.input_fingerprint,
            schema_bytes=arguments["schema_bytes"],
        )
        with pytest.raises(ValueError, match="^memory_admission_input$"):
            _bind_memory_extraction(**(arguments | {"schema_bytes": changed}))
        with pytest.raises(ValueError, match="^memory_admission_input$"):
            _validate_extraction_binding(
                binding, expected_digest=binding.input_fingerprint, schema_bytes=changed
            )


def test_decision_fingerprint_independently_binds_current_whole_schema(arguments):
    result = _bind_memory_extraction(**arguments)
    assert result.code == "bound" and result.qualified_for_runtime is False

    # Independently encode this fixed single-node fixture, without production
    # projection/fingerprint helpers. Existing tests cover order and large counters.
    def project(value):
        if value is None or type(value) in (str, bool):
            return value
        if type(value) is int:
            return str(value)
        if type(value) is bytes:
            return {"sha256": digest(value), "length": str(len(value))}
        if type(value) is datetime:
            delta = value - datetime(1970, 1, 1, tzinfo=UTC)
            return str((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds)
        if type(value) is tuple:
            return [project(item) for item in value]
        return {field.name: project(getattr(value, field.name)) for field in fields(value)}

    binding_value = project(result.binding)
    del binding_value["input_fingerprint"]
    binding_digest = digest(
        canonical_json(
            {
                "version": 1,
                "kind": "memory-extraction-input-v1",
                "value": binding_value,
            }
        )
    )
    assert binding_digest == result.binding.input_fingerprint
    request = {name: project(value) for name, value in arguments.items()}
    assert request["schema_bytes"] == {
        "sha256": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
        "length": "1493392",
    }
    envelope = {
        "version": 1,
        "kind": "memory-extraction-decision-v1",
        "value": {
            "request": request,
            "code": "bound",
            "lineage_code": None,
            "binding_digest": binding_digest,
            "qualified_for_runtime": False,
        },
    }
    assert result.fingerprint == digest(canonical_json(envelope))
    # The fixed Resource component has its own schema. Neither that file nor
    # a previous domain schema may stand in for the admitted whole document.
    for sha256, length in (
        ("2673e44df11cbf554ac0df0c2be0f4d4df45185d836af6529c870a26a090524b", "1440166"),
        ("baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa", "1415756"),
        ("8d4a4f5f95e3f74f53183356c0e29b531f63c3334255b6dc73d5c3d67b8f0afc", "1414885"),
    ):
        request["schema_bytes"] = {"sha256": sha256, "length": length}
        assert result.fingerprint != digest(canonical_json(envelope))
