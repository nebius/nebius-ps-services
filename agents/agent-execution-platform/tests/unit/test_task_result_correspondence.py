"""Original-fixture correspondence checks; no result ingress or authority proof."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from threading import Event

import pytest

from ai_support import task_result_correspondence as owner
from ai_support.contracts import canonical_json
from ai_support.task_result_correspondence import (
    BaseResultExpectation,
    ResultEvidenceObservation,
    _inspect_base_task_result,
)

ROOT = Path(__file__).parents[2]
MIB = 1024 * 1024


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def originals():
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    return {row["name"]: row["value"] for row in rows if row["expected_valid"]}


@pytest.fixture(scope="module")
def schema_bytes():
    return (ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes()


@pytest.fixture
def arguments(originals, schema_bytes):
    launch, result = (
        deepcopy(originals["TaskLaunch-valid"]),
        deepcopy(originals["TaskResult-valid"]),
    )
    manifest = {
        "schema_version": 1,
        "manifest_id": "manifest-a",
        "binding": deepcopy(launch["binding"]),
        "context_revision": 3,
        "checkpoint_id": "checkpoint",
        "input_manifest_id": launch["input_manifest_id"],
        "producer_execution_id": "producer",
        "dependencies": [],
        "lineage_complete": True,
        "authorized_dependency_ids": [],
        "authorization_epoch": 999,
        "selection_policy_id": "selection",
        "tokenizer_digest": "b" * 64,
        "brief_tokens": 50,
        "omitted_optional_ids": [],
        "eligible_for_reuse": True,
        "progress_sequence": 17,
    }
    result["findings"] = ["Unverified runner finding"]
    result["missing_coverage"] = ["Runtime verification"]
    result["contradictions"] = ["Unresolved conflicting observation"]
    result["continuity"] = {
        "task_context_manifest_id": "manifest-a",
        "constraints_preserved": ["scope", "limit"],
        "negative_findings": ["not reproduced"],
        "uncertainties": ["unknown"],
    }
    reference = json.loads((ROOT / "docs/contracts/fixtures/context.json").read_bytes())["base"][
        "dependency_reference"
    ]
    reference.update(
        tenant_id=launch["binding"]["tenant_id"],
        application_project_id=launch["binding"]["application_project_id"],
        authorization_epoch=1234,
        recovery_generation="foreign-generation",
    )
    artifact = deepcopy(originals["Artifact-valid"])
    artifact["artifact_id"] = "artifact-a"
    result["evidence_ids"] = ["resolver-alias"]
    result["artifact_refs"] = [artifact]
    raw_launch, raw_manifest, raw_result = map(canonical_json, (launch, manifest, result))
    expected = BaseResultExpectation(
        digest(raw_launch),
        digest(raw_manifest),
        digest(raw_result),
        result["input_digest"],
        ("scope", "limit"),
        ("not reproduced",),
        ("unknown",),
        (ResultEvidenceObservation("resolver-alias", canonical_json(reference)),),
        (canonical_json(artifact),),
    )
    return dict(
        launch_json=raw_launch,
        context_manifest_json=raw_manifest,
        result_json=raw_result,
        expected=expected,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )


def change(arguments, field, mutation):
    value = json.loads(arguments[field])
    mutation(value)
    raw = canonical_json(value)
    arguments[field] = raw
    pin = {
        "launch_json": "launch_sha256",
        "context_manifest_json": "context_manifest_sha256",
        "result_json": "result_sha256",
    }[field]
    arguments["expected"] = replace(arguments["expected"], **{pin: digest(raw)})
    return value


def fails(arguments, message):
    with pytest.raises(ValueError, match="^task_result_" + message + "$") as error:
        _inspect_base_task_result(**arguments)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ or error.value.__context__ is None


def independent_fingerprint(arguments):
    def summary(raw):
        return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}

    expected = arguments["expected"]
    envelope = {
        "kind": "aep-base-task-result-correspondence-v1",
        "version": 1,
        "inputs": {
            "schema_sha256": hashlib.sha256(arguments["schema_bytes"]).hexdigest(),
            "launch_json": summary(arguments["launch_json"]),
            "context_manifest_json": summary(arguments["context_manifest_json"]),
            "result_json": summary(arguments["result_json"]),
            "expected": {
                "launch_sha256": expected.launch_sha256,
                "context_manifest_sha256": expected.context_manifest_sha256,
                "result_sha256": expected.result_sha256,
                "input_digest": expected.input_digest,
                "required_constraints": list(expected.required_constraints),
                "required_negative_findings": list(expected.required_negative_findings),
                "required_uncertainties": list(expected.required_uncertainties),
                "evidence": [
                    {"evidence_id": row.evidence_id, "reference_json": summary(row.reference_json)}
                    for row in expected.evidence
                ],
                "artifacts": [summary(raw) for raw in expected.artifacts],
            },
        },
    }
    return hashlib.sha256(canonical_json(envelope)).hexdigest()


@pytest.mark.parametrize(
    "status", ["completed", "needs_input", "blocked", "interrupted", "unresolved"]
)
@pytest.mark.parametrize("case_bound", [True, False])
def test_all_reported_statuses_preserve_original_claims_and_false_flags(
    arguments, status, case_bound
):
    change(arguments, "result_json", lambda value: value.update(status=status))
    if not case_bound:
        for field in ("launch_json", "context_manifest_json", "result_json"):
            change(
                arguments,
                field,
                lambda value: value["binding"].update(case_id=None, generation=None),
            )
    result = _inspect_base_task_result(**arguments)
    assert result.reported_status == status
    assert result.result_json is arguments["result_json"]
    assert result.task_id == json.loads(arguments["launch_json"])["binding"]["task_id"]
    assert result.referenced_evidence_ids == ("resolver-alias",) and result.artifact_ids == (
        "artifact-a",
    )
    assert result.input_fingerprint == independent_fingerprint(arguments)
    assert result == _inspect_base_task_result(**arguments)
    assert result.independently_verified is False and result.qualified_for_runtime is False
    with pytest.raises(FrozenInstanceError):
        result.result_id = "different"
    for flag in ("independently_verified", "qualified_for_runtime"):
        with pytest.raises(ValueError):
            replace(result, **{flag: True})


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "case_id",
        "generation",
        "task_id",
        "objective_revision",
        "execution_epoch",
        "recovery_generation",
        "principal_id",
        "audience_id",
        "application_project_id",
        "project_authorization_revision",
        "run_id",
    ],
)
def test_every_binding_field_is_compared(arguments, field):
    value = json.loads(arguments["result_json"])["binding"][field]
    changed = value + 1 if type(value) is int else value + "-different"
    change(arguments, "result_json", lambda row: row["binding"].update({field: changed}))
    fails(arguments, "binding")


@pytest.mark.parametrize(
    "kind", ["model-id", "model-digest", "input-manifest", "context-id", "input-digest"]
)
def test_original_whole_record_joins(arguments, kind):
    if kind == "input-manifest":
        change(
            arguments,
            "context_manifest_json",
            lambda value: value.update(input_manifest_id="different"),
        )
    elif kind == "context-id":
        change(
            arguments,
            "result_json",
            lambda value: value["continuity"].update(task_context_manifest_id="different"),
        )
    elif kind == "input-digest":
        arguments["expected"] = replace(arguments["expected"], input_digest="0" * 64)
    else:
        key, value = (
            ("binding_id", "different") if kind == "model-id" else ("binding_digest", "0" * 64)
        )
        change(arguments, "result_json", lambda row: row["model_binding"].update({key: value}))
    fails(arguments, "binding")


def test_input_digest_is_an_independent_owner_value(arguments):
    expected = arguments["expected"]
    assert expected.input_digest not in (
        expected.launch_sha256,
        expected.context_manifest_sha256,
        expected.result_sha256,
    )
    _inspect_base_task_result(**arguments)
    change(arguments, "result_json", lambda row: row.update(input_digest=expected.launch_sha256))
    arguments["expected"] = replace(arguments["expected"], input_digest=expected.launch_sha256)
    assert _inspect_base_task_result(**arguments).input_fingerprint == independent_fingerprint(
        arguments
    )


@pytest.mark.parametrize("kind", ["launch", "diagnostic", "specialist", "review", "repository"])
def test_semantic_profiles_are_excluded_only_after_schema_validation(arguments, originals, kind):
    if kind == "launch":
        value = deepcopy(originals["Diagnostic-launch-valid"])
        arguments["launch_json"] = canonical_json(value)
        arguments["expected"] = replace(
            arguments["expected"], launch_sha256=digest(arguments["launch_json"])
        )
    elif kind == "diagnostic":
        diagnostic = originals["Diagnostic-result-valid"]["diagnostic"]
        change(
            arguments, "result_json", lambda value: value.update(diagnostic=deepcopy(diagnostic))
        )
    elif kind == "review":
        change(
            arguments,
            "result_json",
            lambda value: value.update(
                review_binding={
                    key: "a" * 64 for key in ("base_digest", "head_digest", "integration_digest")
                }
            ),
        )
    else:
        if kind == "specialist":
            assessment = {
                "verdict": "abstain",
                "summary": "Synthetic assessment",
                "criteria": [],
                "alternatives": [],
                "evidence_ids": [],
                "uncertainties": [],
                "next_steps": [],
                "rubric_revision": None,
                "input_digest": "a" * 64,
            }
            change(
                arguments,
                "result_json",
                lambda value: value.update(specialist_assessment=assessment),
            )
        else:
            record = {
                "repository_id": "repository",
                "assignment_digest": "a" * 64,
                "base_commit": "a" * 40,
                "proposed_commit": None,
                "proposed_tree": None,
                "changed_paths": [],
                "artifact_digest": "b" * 64,
                "validation_evidence_ids": ["evidence"],
                "writer_quiescence_receipt_id": "quiescent",
                "outcome": "verified_no_change",
                "checkout_id": "checkout",
            }
            change(
                arguments, "result_json", lambda value: value.update(repository_results=[record])
            )
    fails(arguments, "profile")


@pytest.mark.parametrize("empty_repository", [False, True])
def test_empty_rosters_and_optional_empty_repository_result(arguments, empty_repository):
    change(
        arguments,
        "result_json",
        lambda row: row.update(evidence_ids=[], checks=[], artifact_refs=[]),
    )
    arguments["expected"] = replace(
        arguments["expected"],
        evidence=(),
        artifacts=(),
        required_constraints=(),
        required_negative_findings=(),
        required_uncertainties=(),
    )
    if empty_repository:
        change(arguments, "result_json", lambda row: row.update(repository_results=[]))
    result = _inspect_base_task_result(**arguments)
    assert result.referenced_evidence_ids == result.artifact_ids == ()
    assert result.input_fingerprint == independent_fingerprint(arguments)


@pytest.mark.parametrize(
    "field", ["required_constraints", "required_negative_findings", "required_uncertainties"]
)
def test_continuity_text_is_exact_but_duplicate_expectations_need_no_multiplicity(arguments, field):
    existing = getattr(arguments["expected"], field)
    arguments["expected"] = replace(arguments["expected"], **{field: existing + existing})
    _inspect_base_task_result(**arguments)
    arguments["expected"] = replace(arguments["expected"], **{field: (existing[0] + " ",)})
    fails(arguments, "continuity")


def test_continuity_order_and_extra_claims_do_not_rewrite_original_result(arguments):
    change(
        arguments,
        "result_json",
        lambda row: row["continuity"].update(constraints_preserved=["extra", "limit", "scope"]),
    )
    assert _inspect_base_task_result(**arguments).result_json == arguments["result_json"]


def check(ids):
    return {
        "criterion_id": "criterion",
        "verdict": "inconclusive",
        "evidence_ids": ids,
        "reason": "Unverified",
    }


def test_check_only_evidence_and_first_occurrence_order(arguments):
    original = arguments["expected"].evidence[0].reference_json
    change(
        arguments,
        "result_json",
        lambda row: row.update(
            evidence_ids=["second", "second"],
            checks=[check(["first", "second"]), check(["third", "first"])],
        ),
    )
    arguments["expected"] = replace(
        arguments["expected"],
        evidence=tuple(
            ResultEvidenceObservation(identity, original)
            for identity in ("third", "first", "second")
        ),
    )
    result = _inspect_base_task_result(**arguments)
    assert result.referenced_evidence_ids == ("second", "first", "third")
    assert result.input_fingerprint == independent_fingerprint(arguments)


@pytest.mark.parametrize("kind", ["missing", "unused", "duplicate", "tenant", "project"])
def test_evidence_requires_exact_resolver_union_and_scope(arguments, kind):
    expected = arguments["expected"]
    first = expected.evidence[0]
    if kind == "missing":
        observations = ()
    elif kind == "unused":
        observations = (first, replace(first, evidence_id="unused"))
    elif kind == "duplicate":
        observations = (first, first)
    else:
        ref = json.loads(first.reference_json)
        ref["tenant_id" if kind == "tenant" else "application_project_id"] = "different"
        observations = (replace(first, reference_json=canonical_json(ref)),)
    arguments["expected"] = replace(expected, evidence=observations)
    fails(arguments, "evidence")


@pytest.mark.parametrize(
    "field",
    [
        "artifact_id",
        "tenant_id",
        "object_version",
        "sha256",
        "bytes",
        "media_type",
        "classification",
        "lineage_id",
        "application_project_id",
    ],
)
def test_every_artifact_metadata_field_is_compared(arguments, field):
    def mutate(row):
        artifact = row["artifact_refs"][0]
        artifact[field] = (
            artifact[field] + 1
            if field == "bytes"
            else ("0" * 64 if field == "sha256" else "different")
        )

    change(arguments, "result_json", mutate)
    fails(arguments, "artifact")


@pytest.mark.parametrize(
    "kind", ["missing", "unused", "expected-duplicate", "result-duplicate", "scope"]
)
def test_artifact_identity_rosters_are_exact(arguments, kind):
    expected = arguments["expected"]
    artifact = json.loads(expected.artifacts[0])
    if kind == "missing":
        arguments["expected"] = replace(expected, artifacts=())
    elif kind == "unused":
        artifact["artifact_id"] = "unused"
        arguments["expected"] = replace(
            expected, artifacts=expected.artifacts + (canonical_json(artifact),)
        )
    elif kind == "expected-duplicate":
        arguments["expected"] = replace(expected, artifacts=expected.artifacts * 2)
    elif kind == "result-duplicate":
        change(arguments, "result_json", lambda row: row.update(artifact_refs=[artifact, artifact]))
    else:
        artifact["tenant_id"] = "different"
        arguments["expected"] = replace(expected, artifacts=(canonical_json(artifact),))
        change(arguments, "result_json", lambda row: row.update(artifact_refs=[artifact]))
    fails(arguments, "artifact")


@pytest.mark.parametrize(
    "record,path",
    [
        ("launch_json", ("runtime_digest",)),
        ("launch_json", ("permission_manifest_digest",)),
        ("launch_json", ("model_binding", "binding_digest")),
        ("context_manifest_json", ("tokenizer_digest",)),
        ("result_json", ("input_digest",)),
        ("result_json", ("artifact_refs", 0, "sha256")),
    ],
)
def test_full_match_digests_reject_final_lf_in_originals(arguments, record, path):
    def mutate(row):
        for segment in path[:-1]:
            row = row[segment]
        row[path[-1]] += "\n"

    change(arguments, record, mutate)
    fails(arguments, "schema")


@pytest.mark.parametrize(
    "field", ["launch_sha256", "context_manifest_sha256", "result_sha256", "input_digest"]
)
def test_expectation_digest_shape_precedes_pin_comparison(arguments, field):
    arguments["expected"] = replace(arguments["expected"], **{field: "a" * 64 + "\n"})
    fails(arguments, "input")


@pytest.mark.parametrize(
    "value,error", [(True, "schema"), (1e30, "schema"), (-1, "schema"), (9007199254740992, "json")]
)
def test_exact_public_integer_refinement_and_original_parser_classification(
    arguments, value, error
):
    original = arguments["result_json"]
    raw = original.replace(
        b'"execution_epoch":1',
        b'"execution_epoch":' + json.dumps(value, separators=(",", ":")).encode(),
    )
    arguments["result_json"] = raw
    fails(arguments, error)


def test_const_integer_and_nullable_integer_positions_are_strict(arguments):
    change(arguments, "context_manifest_json", lambda row: row.update(schema_version=True))
    fails(arguments, "schema")


@pytest.mark.parametrize("limit", [None, False, 0, 10_001])
def test_launch_requires_bounded_model_calls_even_with_matching_digest(arguments, limit):
    def modify(launch):
        if limit is None:
            del launch["budget"]["max_model_calls"]
        else:
            launch["budget"]["max_model_calls"] = limit

    change(arguments, "launch_json", modify)
    fails(arguments, "schema")


@pytest.mark.parametrize("limit", [1, 10_000])
def test_launch_accepts_model_call_limits_at_both_bounds(arguments, limit):
    change(arguments, "launch_json", lambda row: row["budget"].update(max_model_calls=limit))
    _inspect_base_task_result(**arguments)


@pytest.mark.parametrize(
    "kind", ["duplicate", "whitespace", "integral-float", "invalid-json", "wrong-schema", "pin"]
)
def test_original_bytes_and_pins_are_not_reconstructed(arguments, kind):
    if kind == "wrong-schema":
        arguments["schema_bytes"] += b" "
        fails(arguments, "schema_bytes")
    elif kind == "pin":
        arguments["expected"] = replace(arguments["expected"], launch_sha256="0" * 64)
        fails(arguments, "pin")
    else:
        if kind == "duplicate":
            arguments["result_json"] = arguments["result_json"][:-1] + b',"status":"completed"}'
        elif kind == "whitespace":
            arguments["result_json"] += b"\n"
        elif kind == "integral-float":
            arguments["result_json"] = arguments["result_json"].replace(
                b'"execution_epoch":1', b'"execution_epoch":1.0'
            )
        else:
            arguments["result_json"] = b'{"PRIVATE-MARKER":'
        fails(arguments, "canonical" if kind in ("whitespace", "integral-float") else "json")


def test_all_later_originals_validate_before_ordinary_joins(arguments):
    arguments["expected"] = replace(
        arguments["expected"], required_constraints=("absent",), artifacts=(b'{"PRIVATE-MARKER":',)
    )
    fails(arguments, "json")
    arguments["expected"] = replace(
        arguments["expected"], evidence=(ResultEvidenceObservation("alias", b"{}"),)
    )
    fails(arguments, "schema")
    arguments["launch_json"] = b"{"
    fails(arguments, "json")


@pytest.mark.parametrize(
    "field,limit",
    [("launch_json", MIB), ("context_manifest_json", 4 * MIB), ("result_json", 4 * MIB)],
)
def test_original_byte_cap_boundary_reaches_parser_then_rejects_one_over(arguments, field, limit):
    arguments[field] = b" " * limit
    fails(arguments, "json")
    arguments[field] += b" "
    fails(arguments, "bounds")


@pytest.mark.parametrize("field", ["evidence", "artifacts"])
def test_observation_wire_cap_boundary_reaches_parser(arguments, field):
    for length, error in ((16 * 1024, "json"), (16 * 1024 + 1, "bounds")):
        raw = b" " * length
        values = (ResultEvidenceObservation("alias", raw),) if field == "evidence" else (raw,)
        arguments["expected"] = replace(arguments["expected"], **{field: values})
        fails(arguments, error)


@pytest.mark.parametrize(
    "field,result_field",
    [
        ("required_constraints", "constraints_preserved"),
        ("required_negative_findings", "negative_findings"),
        ("required_uncertainties", "uncertainties"),
    ],
)
def test_continuity_private_count_and_codepoint_caps(arguments, field, result_field):
    text = "😀" * 2000
    change(arguments, "result_json", lambda row: row["continuity"].update({result_field: [text]}))
    arguments["expected"] = replace(arguments["expected"], **{field: (text,) * 50})
    _inspect_base_task_result(**arguments)
    arguments["expected"] = replace(arguments["expected"], **{field: (text,) * 51})
    fails(arguments, "bounds")
    arguments["expected"] = replace(arguments["expected"], **{field: (text + "x",)})
    fails(arguments, "bounds")
    arguments["expected"] = replace(arguments["expected"], **{field: ("",)})
    fails(arguments, "input")


def test_evidence_counts_and_distinct_result_union_caps(arguments):
    raw = arguments["expected"].evidence[0].reference_json
    ids = ["evidence-" + str(index) for index in range(100)]
    change(arguments, "result_json", lambda row: row.update(evidence_ids=ids))
    observations = tuple(ResultEvidenceObservation(identity, raw) for identity in ids)
    arguments["expected"] = replace(arguments["expected"], evidence=observations)
    assert len(_inspect_base_task_result(**arguments).referenced_evidence_ids) == 100
    arguments["expected"] = replace(
        arguments["expected"], evidence=observations + (observations[0],)
    )
    fails(arguments, "bounds")
    arguments["expected"] = replace(arguments["expected"], evidence=observations)
    change(arguments, "result_json", lambda row: row.update(checks=[check(["one-over"])]))
    fails(arguments, "bounds")


def test_artifact_cap_and_order_preservation(arguments):
    base = json.loads(arguments["expected"].artifacts[0])
    records = [base | {"artifact_id": "artifact-" + str(index)} for index in range(50)]
    change(arguments, "result_json", lambda row: row.update(artifact_refs=list(reversed(records))))
    raw = tuple(canonical_json(record) for record in records)
    arguments["expected"] = replace(arguments["expected"], artifacts=raw)
    result = _inspect_base_task_result(**arguments)
    assert result.artifact_ids == tuple(record["artifact_id"] for record in reversed(records))
    arguments["expected"] = replace(arguments["expected"], artifacts=raw + (raw[0],))
    fails(arguments, "bounds")


def test_aggregate_accounting_is_occurrence_based_and_defensive_ceiling_is_helper_only(arguments):
    expected = replace(
        arguments["expected"],
        required_constraints=("é", "é"),
        evidence=arguments["expected"].evidence * 2,
        artifacts=arguments["expected"].artifacts * 2,
    )
    literal = (
        len(arguments["launch_json"])
        + len(arguments["context_manifest_json"])
        + len(arguments["result_json"])
        + 4 * 64
        + 4
        + len(b"not reproduced")
        + len(b"unknown")
        + 2 * (len(b"resolver-alias") + len(expected.evidence[0].reference_json))
        + 2 * len(expected.artifacts[0])
    )
    actual = owner._inputs(
        arguments["launch_json"],
        arguments["context_manifest_json"],
        arguments["result_json"],
        expected,
        arguments["schema_bytes"],
        arguments["cancel_event"],
    )
    assert actual == literal
    maximum = 9 * MIB + 150 * 16 * 1024 + 3 * 50 * 2000 * 4 + 100 * 512 * 4 + 4 * 64
    assert maximum == 13_299_840 < 16 * MIB
    assert owner._add_size(16 * MIB - 1, 1) == 16 * MIB
    with pytest.raises(ValueError, match="^task_result_bounds$"):
        owner._add_size(16 * MIB, 1)


@pytest.mark.parametrize("kind", ["depth", "nodes"])
def test_original_json_structure_limit_diagnostics(arguments, kind):
    if kind == "depth":
        value = None
        for _ in range(32):
            value = [value]
        at_limit, over_limit = canonical_json(value), canonical_json([value])
    else:
        at_limit, over_limit = canonical_json([None] * 99999), canonical_json([None] * 100000)
    arguments["launch_json"] = at_limit
    fails(arguments, "schema")
    arguments["launch_json"] = over_limit
    fails(arguments, "json")


def test_cancellation_entry_loop_final_and_instance_dispatch(arguments, monkeypatch):
    event = arguments["cancel_event"]
    event.set()
    with pytest.raises(RuntimeError, match="^task_result_cancelled$"):
        _inspect_base_task_result(**arguments)
    event.clear()
    calls = []
    event.is_set = lambda: calls.append("instance dispatch")
    _inspect_base_task_result(**arguments)
    assert calls == []
    original = owner.canonical_json

    def cancel_final(value):
        raw = original(value)
        if type(value) is dict and value.get("kind") == "aep-base-task-result-correspondence-v1":
            event.set()
        return raw

    with monkeypatch.context() as patch:
        patch.setattr(owner, "canonical_json", cancel_final)
        with pytest.raises(RuntimeError, match="^task_result_cancelled$"):
            _inspect_base_task_result(**arguments)
    event.clear()
    count = 0

    def cancel_loop(_event):
        nonlocal count
        count += 1
        return count == 5

    with monkeypatch.context() as patch:
        patch.setattr(Event, "is_set", cancel_loop)
        with pytest.raises(RuntimeError, match="^task_result_cancelled$"):
            _inspect_base_task_result(**arguments)
    assert count == 5


@pytest.mark.parametrize(
    "surface",
    ["expected", "launch_json", "cancel_event", "tuple", "evidence", "string", "event-state"],
)
def test_foreign_types_reject_without_callbacks(arguments, surface):
    calls = []

    class Hostile(type):
        def __eq__(cls, other):
            calls.append("class equality")
            return False

        def __hash__(cls):
            calls.append("class hash")
            return 1

    class Foreign(metaclass=Hostile):
        def __getattribute__(self, name):
            calls.append("attribute")
            raise AssertionError("foreign attribute")

        def __bool__(self):
            calls.append("truthiness")
            return False

        def __iter__(self):
            calls.append("iteration")
            return iter(())

        def __len__(self):
            calls.append("length")
            return 0

        def __hash__(self):
            calls.append("hash")
            return 1

        def __eq__(self, other):
            calls.append("equality")
            return False

        def __repr__(self):
            calls.append("display")
            return "foreign"

    value = Foreign()
    if surface == "tuple":
        arguments["expected"] = replace(arguments["expected"], required_constraints=value)
    elif surface == "evidence":
        arguments["expected"] = replace(arguments["expected"], evidence=(value,))
    elif surface == "string":
        arguments["expected"] = replace(arguments["expected"], required_constraints=(value,))
    elif surface == "event-state":
        arguments["cancel_event"]._flag = value
    else:
        arguments[surface] = value
    fails(arguments, "input")
    assert calls == []


def test_invalid_standalone_unicode_and_event_subclass(arguments):
    arguments["expected"] = replace(arguments["expected"], required_uncertainties=("\ud800",))
    fails(arguments, "input")

    class Child(Event):
        pass

    arguments["cancel_event"] = Child()
    fails(arguments, "input")


@pytest.mark.parametrize(
    "mutation",
    [
        "launch",
        "manifest",
        "result",
        "digest",
        "constraints",
        "negative",
        "uncertainty",
        "evidence-id",
        "evidence-bytes",
        "evidence-order",
        "artifact-bytes",
        "artifact-order",
    ],
)
def test_independent_complete_fingerprint_tracks_coordinated_accepted_inputs(arguments, mutation):
    before = _inspect_base_task_result(**arguments)
    if mutation == "launch":
        change(arguments, "launch_json", lambda row: row.update(objective="changed objective"))
    elif mutation == "manifest":
        change(arguments, "context_manifest_json", lambda row: row.update(progress_sequence=18))
    elif mutation == "result":
        change(
            arguments, "result_json", lambda row: row.update(findings=["changed unverified claim"])
        )
    elif mutation == "digest":
        change(arguments, "result_json", lambda row: row.update(input_digest="0" * 64))
        arguments["expected"] = replace(arguments["expected"], input_digest="0" * 64)
    elif mutation in ("constraints", "negative", "uncertainty"):
        field = {
            "constraints": "required_constraints",
            "negative": "required_negative_findings",
            "uncertainty": "required_uncertainties",
        }[mutation]
        values = getattr(arguments["expected"], field)
        arguments["expected"] = replace(
            arguments["expected"], **{field: tuple(reversed(values + values))}
        )
    elif mutation.startswith("evidence"):
        first = arguments["expected"].evidence[0]
        if mutation == "evidence-id":
            first = replace(first, evidence_id="different resolver alias")
            change(
                arguments, "result_json", lambda row: row.update(evidence_ids=[first.evidence_id])
            )
            values = (first,)
        elif mutation == "evidence-bytes":
            ref = json.loads(first.reference_json) | {"authorization_epoch": 5000}
            values = (replace(first, reference_json=canonical_json(ref)),)
        else:
            second = replace(first, evidence_id="second")
            change(
                arguments,
                "result_json",
                lambda row: row.update(evidence_ids=[first.evidence_id, second.evidence_id]),
            )
            arguments["expected"] = replace(arguments["expected"], evidence=(first, second))
            before = _inspect_base_task_result(**arguments)
            values = (second, first)
        arguments["expected"] = replace(arguments["expected"], evidence=values)
    else:
        first = json.loads(arguments["expected"].artifacts[0])
        if mutation == "artifact-bytes":
            first["object_version"] = "new original version"
            change(arguments, "result_json", lambda row: row.update(artifact_refs=[first]))
            values = (canonical_json(first),)
        else:
            second = first | {"artifact_id": "second"}
            change(arguments, "result_json", lambda row: row.update(artifact_refs=[first, second]))
            arguments["expected"] = replace(
                arguments["expected"], artifacts=(canonical_json(first), canonical_json(second))
            )
            before = _inspect_base_task_result(**arguments)
            values = (canonical_json(second), canonical_json(first))
        arguments["expected"] = replace(arguments["expected"], artifacts=values)
    after = _inspect_base_task_result(**arguments)
    assert after.input_fingerprint == independent_fingerprint(arguments) != before.input_fingerprint
    arguments["cancel_event"] = Event()
    assert _inspect_base_task_result(**arguments).input_fingerprint == after.input_fingerprint


def test_exact_safe_integer_boundary_and_tighter_public_limit(arguments):
    for field in ("launch_json", "context_manifest_json", "result_json"):
        change(
            arguments, field, lambda row: row["binding"].update(execution_epoch=9007199254740991)
        )
    assert _inspect_base_task_result(**arguments).input_fingerprint == independent_fingerprint(
        arguments
    )
    change(arguments, "context_manifest_json", lambda row: row.update(brief_tokens=3000))
    _inspect_base_task_result(**arguments)
    change(arguments, "context_manifest_json", lambda row: row.update(brief_tokens=3001))
    fails(arguments, "schema")


def test_nullable_integer_is_not_a_bool_and_no_integer_rule_is_added_to_number_fields(
    arguments, originals
):
    for field in ("launch_json", "context_manifest_json", "result_json"):
        change(arguments, field, lambda row: row["binding"].update(generation=True))
    fails(arguments, "schema")
    for field in ("launch_json", "context_manifest_json", "result_json"):
        change(arguments, field, lambda row: row["binding"].update(generation=1))
    diagnostic = deepcopy(originals["Diagnostic-result-valid"]["diagnostic"])
    diagnostic["observations"][0]["value"] = 0.25
    change(arguments, "result_json", lambda row: row.update(diagnostic=diagnostic))
    fails(arguments, "profile")


def test_original_evidence_id_codepoint_limit_and_encoding(arguments):
    first = arguments["expected"].evidence[0]
    identity = "😀" * 512
    change(arguments, "result_json", lambda row: row.update(evidence_ids=[identity]))
    arguments["expected"] = replace(
        arguments["expected"], evidence=(replace(first, evidence_id=identity),)
    )
    assert _inspect_base_task_result(**arguments).referenced_evidence_ids == (identity,)
    for invalid in (identity + "x", "", "\ud800"):
        arguments["expected"] = replace(
            arguments["expected"], evidence=(replace(first, evidence_id=invalid),)
        )
        fails(arguments, "input")


@pytest.mark.parametrize("field", ["launch_sha256", "context_manifest_sha256", "result_sha256"])
def test_each_complete_original_pin_is_required(arguments, field):
    arguments["expected"] = replace(arguments["expected"], **{field: "0" * 64})
    fails(arguments, "pin")


@pytest.mark.parametrize("field", ["evidence", "artifacts"])
def test_observation_digest_refinement_precedes_prior_missing_continuity(arguments, field):
    expected = arguments["expected"]
    if field == "evidence":
        first = expected.evidence[0]
        value = json.loads(first.reference_json)
        value["content_digest"] += "\n"
        values = (replace(first, reference_json=canonical_json(value)),)
    else:
        value = json.loads(expected.artifacts[0])
        value["sha256"] += "\n"
        values = (canonical_json(value),)
    arguments["expected"] = replace(expected, required_constraints=("absent",), **{field: values})
    fails(arguments, "schema")


def test_schema_pin_and_input_shape_diagnostics_precede_original_parser(arguments):
    arguments["launch_json"] = b"{"
    arguments["schema_bytes"] = arguments["schema_bytes"][:-1] + b" "
    fails(arguments, "schema_bytes")
    arguments["expected"] = replace(arguments["expected"], required_constraints=[])
    fails(arguments, "input")
