"""Independent source controls for bounded, unverified working-state inputs."""

import json
from dataclasses import FrozenInstanceError, replace

import pytest
from tests.fixtures.task_context import RELEASE, claim, documents, proposal

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import (
    LIMITS,
    MIB,
    decode,
    measured,
    parse_proposal,
    receipt,
    scope_values,
)
from ai_support.task_context.records import (
    WorkingStateAdmission,
    WorkingStateError,
    WorkingStateScope,
)
from ai_support.task_context.snapshot import BLOCKED_BYTES


def rejects(value, code="shape_rejected"):
    with pytest.raises(WorkingStateError, match="^task_context:" + code + "$"):
        parse_proposal(value)


def test_literal_selected_bounds_and_immutable_originals():
    assert LIMITS == RELEASE
    raw = json.dumps(proposal(claim()), indent=2).encode()
    parsed = parse_proposal(raw)
    assert parsed.original_bytes is raw
    assert parsed.canonical_bytes == canonical_json(proposal(claim())) != raw
    assert parse_proposal(b" \n" + raw).canonical_bytes == parsed.canonical_bytes
    with pytest.raises(FrozenInstanceError):
        parsed.expected_revision = 5
    with pytest.raises(FrozenInstanceError):
        parsed.claims[0].text = "mutated"
    detached = json.loads(parsed.canonical_bytes)
    detached["claims"][0]["text"] = "mutated"
    assert parsed.claims[0].text == "Synthetic unverified finding"


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("schema_version", 1.0),
        ("schema_version", 2),
        ("expected_revision", True),
        ("expected_revision", 1.0),
        ("expected_revision", -1),
        ("expected_revision", 9007199254740992),
        ("expected_revision", 1e21),
        ("expected_revision", "1"),
        ("expected_revision", None),
        ("claims", None),
        ("supersedes_claim_ids", {}),
        ("authority", "approved"),
        ("scope", {}),
    ],
)
def test_public_shape_and_native_revision(field, value):
    record = proposal()
    record[field] = value
    rejects(json.dumps(record).encode())


@pytest.mark.parametrize(
    "raw",
    [
        b'{"schema_version":1,"schema_version":1}',
        b"null",
        b"[]",
        b"NaN",
        b"{}\xff",
        b'{"x":',
        b'{"x":"\\ud800"}',
    ],
)
def test_original_json_diagnostics(raw):
    rejects(raw)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["claims"].append(dict(p["claims"][0])),
        lambda p: p["claims"][0].update(evidence_refs=["a", "a"]),
        lambda p: p.update(supersedes_claim_ids=["a", "a"]),
        lambda p: p["claims"][0].update(claim_id="bad\n"),
        lambda p: p["claims"][0].update(text="\x00"),
        lambda p: p["claims"][0].update(text=""),
        lambda p: p["claims"][0].update(assessment="verified"),
        lambda p: p["claims"][0].update(kind="command"),
        lambda p: p["claims"][0].update(authority=True),
        lambda p: p["claims"][0].update(evidence_refs=["bad\n"]),
    ],
)
def test_closed_claims_and_unique_ids(mutation):
    record = proposal(claim())
    mutation(record)
    rejects(json.dumps(record).encode())


@pytest.mark.parametrize(
    "kind",
    ["observation", "hypothesis", "negative_finding", "contradiction", "question", "next_work"],
)
def test_six_unverified_kinds_and_empty_proposal(kind):
    parsed = parse_proposal(canonical_json(proposal(claim(kind=kind))))
    assert parsed.claims[0].kind == kind
    assert parse_proposal(canonical_json(proposal())).claims == ()


def test_original_byte_boundary_and_canonical_bound_evidence():
    raw = canonical_json(proposal())
    assert len(parse_proposal(raw + b" " * (MIB - len(raw))).original_bytes) == MIB
    rejects(raw + b" " * (MIB - len(raw) + 1), "bounded_profile_exceeded")
    # A conservative independent public-shape bound; no schema-valid 1MiB
    # canonical proposal is claimed when lower field caps already prevent it.
    canonical_upper_bound = 40 * (2000 * 6 + 20 * (128 + 3) + 128 + 256) + 40 * 131 + 256
    assert canonical_upper_bound < MIB


def test_claim_character_reference_and_collection_boundaries():
    rows = []
    for i in range(40):
        row = claim(str(i), refs=tuple("ref" + str(j) for j in range(20)))
        row["text"] = "😀" * 2000
        rows.append(row)
    parsed = parse_proposal(
        canonical_json(proposal(*rows, supersedes=tuple("old" + str(i) for i in range(40))))
    )
    assert len(parsed.claims) == len(parsed.supersedes_claim_ids) == 40
    assert len(parsed.claims[0].text) == 2000
    rejects(canonical_json(proposal(*rows, claim("extra"))))
    rows[0]["text"] += "x"
    rejects(canonical_json(proposal(*rows)))
    rows[0]["text"] = "ok"
    rows[0]["evidence_refs"].append("extra")
    rejects(canonical_json(proposal(*rows)))


def test_depth_and_node_limits_are_parser_controls_not_public_proposals():
    assert measured([0] * 99999) == 100000
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        measured([0] * 100000)
    assert decode(b"[" * 32 + b"0" + b"]" * 32) is not None
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        decode(b"[" * 33 + b"0" + b"]" * 33)


def test_hostile_types_do_not_run_protocols():
    called = []

    class Meta(type):
        def __hash__(cls):
            called.append("hash")
            raise AssertionError

        def __eq__(cls, other):
            called.append("equal")
            raise AssertionError

    class Hostile(metaclass=Meta):
        def __len__(self):
            called.append("len")
            raise AssertionError

        def __bytes__(self):
            called.append("bytes")
            raise AssertionError

        def __iter__(self):
            called.append("iter")
            raise AssertionError

        def __repr__(self):
            called.append("repr")
            raise AssertionError

    class Bytes(bytes):
        def __len__(self):
            called.append("bytes len")
            raise AssertionError

    for value in (Hostile(), Bytes(b"{}"), memoryview(b"{}"), "{}", bytearray(b"{}")):
        rejects(value)
    assert called == []


def test_receipt_literal_independent_framing_and_all_fields():
    import hashlib

    scope = WorkingStateScope(**documents().head["scope"])
    parsed = parse_proposal(canonical_json(proposal()))
    fields = [
        "working_state_append",
        scope.tenant_id,
        scope.application_project_id,
        scope.run_id,
        scope.task_id,
        scope.principal_id,
        str(scope.execution_epoch),
        scope.recovery_generation,
        "same-key",
        hashlib.sha256(parsed.canonical_bytes).hexdigest(),
    ]
    material = b"aep.task-working-state-receipt.v1" + b"".join(
        len(field.encode()).to_bytes(8, "big") + field.encode() for field in fields
    )
    expected = {
        "task_id": scope.task_id,
        "receipt_id": hashlib.sha256(material).hexdigest(),
        "revision": 1,
        "outcome": "accepted",
        "brief_id": None,
        "context_manifest_id": None,
        "context_status": "blocked_required_state",
    }
    assert receipt(scope, "same-key", parsed, 1) == canonical_json(expected)
    assert json.loads(BLOCKED_BYTES) == {
        "outcome": "blocked_required_state",
        "brief": None,
        "manifest": None,
        "reason_code": "context_compiler_unavailable",
        "resource_view": None,
    }
    result = WorkingStateAdmission(b"original", "a" * 64, "b" * 64, 1)
    with pytest.raises(FrozenInstanceError):
        result.revision = 2
    with pytest.raises(TypeError):
        replace(result, qualified_for_runtime=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("execution_epoch", True),
        ("execution_epoch", 0),
        ("execution_epoch", 1.0),
        ("recovery_generation", 1),
        ("task_id", "\x00"),
        ("principal_id", ""),
        ("run_id", "x" * 513),
    ],
)
def test_exact_scope_native_types(field, value):
    scope = WorkingStateScope(**(documents().head["scope"] | {field: value}))
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        scope_values(scope)
