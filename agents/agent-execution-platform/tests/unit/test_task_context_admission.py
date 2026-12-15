"""Pure complete-custody, retention and exact accounting counterfactuals."""

import hashlib
import json
from copy import deepcopy

import pytest
from tests.fixtures.task_context import (
    RELEASE,
    b64,
    claim,
    documents,
    indexed_members,
    inherited,
    proposal,
    reseal,
    sha,
)

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import binary, bounds, parse_proposal, validate_closure
from ai_support.task_context.records import WorkingStateError, WorkingStateScope
from ai_support.task_context.schema import TABLE_BYTES, lineage
from ai_support.task_context.snapshot import inspect_head
from ai_support.task_context.store import prepare_admission


def prepare(docs=None, value=None, **changes):
    docs = docs or documents()
    arguments = dict(
        scope=WorkingStateScope(**docs.head["scope"]),
        key="key-a",
        proposal=parse_proposal(canonical_json(value or proposal(claim(refs=("source-a",))))),
        snapshot_raw=canonical_json(docs.head),
        input_raw=canonical_json(docs.receipt),
        indexed_members=indexed_members(docs.receipt),
        active_claims={},
        lifetime_ids=set(),
    )
    arguments.update(changes)
    return prepare_admission(**arguments)


def test_complete_uncited_input_and_independent_charge_and_lineage():
    docs = documents()
    raw, envelope, rows = prepare(docs, proposal(claim()))
    assert json.loads(raw)["context_status"] == "blocked_required_state"
    assert len(rows) == 3
    encoded = json.loads(envelope)
    assert [item["relation"] for item in encoded["row_metadata"]] == [name for name, _ in rows]
    total = 0
    for name, row in rows:
        nonbinary = {
            key: value
            for key, value in row.items()
            if type(value) is not bytes and key != "counted_bytes"
        }
        independent = canonical_json(nonbinary)
        assert row["metadata_bytes"] == independent
        charge = sum(len(value) for value in row.values() if type(value) is bytes) + len(
            independent
        )
        assert row["counted_bytes"] == charge
        assert set(key for key, value in row.items() if type(value) is bytes) == set(
            TABLE_BYTES[name]
        )
        total += charge
    expected = {
        "kind": "task-working-state-lineage-v1",
        "p1_snapshot_sha256": sha(canonical_json(docs.head)),
        "input_receipt_sha256": sha(canonical_json(docs.receipt)),
    }
    assert lineage(canonical_json(docs.head), canonical_json(docs.receipt)) == sha(
        canonical_json(expected)
    )
    assert total > sum(len(row["metadata_bytes"]) for _, row in rows) * 2
    # Uncited root/dependency originals remain in the selected full input pin.
    changed = deepcopy(docs.receipt)
    changed["dependencies"][0]["reference"]["object_id"] = "other"
    assert sha(canonical_json(changed)) != expected["input_receipt_sha256"]


@pytest.mark.parametrize(
    "mutation,code",
    [
        (lambda d: d.receipt.update(sealed_revision=1), "input_binding_mismatch"),
        (lambda d: d.receipt.update(producer_execution_id="other"), "input_binding_mismatch"),
        (lambda d: d.receipt.update(launch_sha256="f" * 64), "input_binding_mismatch"),
        (
            lambda d: d.receipt["membership_edges"].append({"from_id": "dep-a", "to_id": "root-a"}),
            "input_closure_unavailable",
        ),
        (lambda d: d.receipt["membership_edges"].clear(), "input_closure_unavailable"),
        (
            lambda d: d.receipt["membership_edges"].append(
                {"from_id": "root-a", "to_id": "missing"}
            ),
            "input_closure_unavailable",
        ),
        (
            lambda d: d.receipt["membership_edges"].append(dict(d.receipt["membership_edges"][0])),
            "input_closure_unavailable",
        ),
        (
            lambda d: d.receipt["citation_bindings"].append(
                dict(d.receipt["citation_bindings"][0])
            ),
            "input_closure_unavailable",
        ),
        (
            lambda d: d.receipt["citation_bindings"][0].update(dependency_id="root-a"),
            "input_closure_unavailable",
        ),
        (
            lambda d: d.receipt["ordered_roots"][0].update(wire_position=1),
            "input_closure_unavailable",
        ),
        (lambda d: d.receipt.update(binding_sha256="a" * 64), "input_closure_unavailable"),
    ],
)
def test_complete_closure_mutations(mutation, code):
    docs = documents()
    mutation(docs)
    with pytest.raises(WorkingStateError, match=code):
        prepare(docs)


@pytest.mark.parametrize("kind", ["negative_finding", "contradiction", "next_work"])
def test_protected_claim_never_clears(kind):
    docs = documents()
    docs.head["active_claim_ids"] = ["protected"]
    active = {"protected": claim("protected", kind=kind)}
    with pytest.raises(WorkingStateError, match="protected_claim_unresolved"):
        prepare(docs, proposal(supersedes=("protected",)), active_claims=active)


def test_ordinary_supersession_keeps_original_and_lifetime_identity():
    docs = documents()
    docs.head["active_claim_ids"] = ["old"]
    active = {"old": claim("old", kind="question")}
    before = deepcopy(active)
    _, _, rows = prepare(
        docs,
        proposal(claim("replacement"), supersedes=("old",)),
        active_claims=active,
        lifetime_ids={"old"},
    )
    assert active == before
    assert rows[0][1]["payload"]["supersedes_claim_ids"] == ["old"]
    assert rows[-1][1]["payload"]["active_claims"][0]["claim_id"] == "replacement"
    with pytest.raises(WorkingStateError, match="claim_identity_conflict"):
        prepare(
            docs,
            proposal(claim("old"), supersedes=("old",)),
            active_claims=active,
            lifetime_ids={"old"},
        )
    with pytest.raises(WorkingStateError, match="supersession_unavailable"):
        prepare(docs, proposal(supersedes=("missing",)), active_claims=active)


@pytest.mark.parametrize("kind", ["missing", "extra", "changed-original", "wrong-scope"])
def test_exact_index_correspondence(kind):
    docs = documents()
    indexed = indexed_members(docs.receipt)
    key = next(iter(indexed))
    if kind == "missing":
        indexed.pop(key)
    elif kind == "extra":
        indexed["a" * 64] = indexed[key]
    elif kind == "changed-original":
        indexed[key] = (indexed[key][0], b"{}")
    else:
        indexed[key][0]["source_scope"]["run_id"] = "wrong"
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(docs, indexed_members=indexed)


def test_parent_namespace_originals_and_shared_foreign_reference():
    child = documents()
    parent = documents(scope={"tenant_id": "foreign", "run_id": "parent-run"})
    parent.receipt["receipt_id"] = "parent-input"
    parent.receipt["dependencies"][0]["producer_manifest_id"] = "parent-producer"
    parent.receipt["dependencies"][0]["reference"]["object_id"] = "parent-object"
    inherited(child.receipt, parent.receipt, alias=True)
    _, _, rows = prepare(child, proposal(claim(refs=("parent-source",))))
    assert (
        len(indexed_members(child.receipt)) == 6
    )  # 2 original + parent node + alias + 2 parent nodes
    assert rows[0][1]["payload"]["input_receipt_sha256"] == sha(canonical_json(child.receipt))
    child.receipt["dependencies"][-1]["producer_manifest_id"] = "wrong"
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(child)


def test_inherited_original_hash_and_same_scope_identity_ambiguity():
    child = documents()
    parent = documents()
    parent.receipt["receipt_id"] = "parent"
    inherited(child.receipt, parent.receipt)
    child.receipt["inherited_receipts"][0]["original_bytes_sha256"] = "a" * 64
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(child)


@pytest.mark.parametrize("key", list(RELEASE))
def test_bounds_map_is_closed_exact_positive_and_not_an_implicit_default(key):
    for invalid in (0, True, 1.0, RELEASE[key] + 1):
        data = RELEASE | {key: invalid}
        with pytest.raises(WorkingStateError, match="shape_rejected"):
            bounds(json.dumps(data).encode())
    data = dict(RELEASE)
    data.pop(key)
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        bounds(canonical_json(data))


@pytest.mark.parametrize(
    "key",
    [
        "claims_per_proposal",
        "claim_characters",
        "evidence_refs_per_claim",
        "closure_dependencies",
        "closure_edges",
        "closure_members",
        "citation_bindings",
        "json_nodes",
        "json_depth",
        "proposal_original_bytes",
        "proposal_canonical_bytes",
        "head_byte_field_bytes",
        "receipt_bytes",
        "immutable_metadata_bytes_lifetime",
        "idempotency_key_max_characters",
    ],
)
def test_lower_current_limits_constrain_only_new_work(key):
    docs = documents()
    reseal(docs.head, "current_bounds", RELEASE | {key: 1})
    # Retained originals remain readable even after current bounds tighten.
    inspect_head(canonical_json(docs.head))
    if key in ("claims_per_proposal", "closure_dependencies", "closure_edges", "citation_bindings"):
        docs.receipt["dependencies"].append(
            dict(docs.receipt["dependencies"][0], dependency_id="dep-b")
        )
        docs.receipt["membership_edges"].append({"from_id": "root-a", "to_id": "dep-b"})
        docs.receipt["citation_bindings"].append(
            {"evidence_ref": "source-b", "dependency_id": "dep-b"}
        )
    value = proposal(
        claim("a", refs=("source-a", "source-b"))
        if key == "evidence_refs_per_claim"
        else claim("a"),
        claim("b"),
    )
    if key == "evidence_refs_per_claim":
        docs.receipt["citation_bindings"].append(
            {"evidence_ref": "source-b", "dependency_id": "dep-a"}
        )
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, value)


def test_lifetime_active_caps_and_empty_admission():
    docs = documents()
    docs.head["accepted_admissions"] = 1024
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, proposal())
    docs = documents()
    docs.head["active_claim_ids"] = ["c" + str(i).zfill(2) for i in range(40)]
    active = {key: claim(key) for key in docs.head["active_claim_ids"]}
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, active_claims=active)
    docs = documents()
    raw, _, rows = prepare(docs, proposal())
    assert json.loads(raw)["revision"] == 1 and len(rows) == 2
    assert rows[-1][1]["payload"]["progress_sequence"] == 0


def test_exact_lineage_projection_and_member_prefix_are_not_alias_digests():
    docs = documents()
    head, limits = inspect_head(canonical_json(docs.head))
    _, members = validate_closure(canonical_json(docs.receipt), head=head, limits=limits)
    assert {metadata["member_id"]: (metadata, raw) for metadata, raw in members} == indexed_members(
        docs.receipt
    )
    before = lineage(canonical_json(head), canonical_json(docs.receipt))
    head["authorization_epoch"] += 1
    assert lineage(canonical_json(head), canonical_json(docs.receipt)) != before
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        binary(b64(b"x") + "=")
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        binary("AB")  # nonzero pad bits
    assert hashlib.sha256(canonical_json(docs.receipt)).hexdigest() != before


def test_cumulative_parent_identity_conflict_and_current_depth_cap():
    child = documents()
    first = documents()
    second = documents()
    first.receipt["receipt_id"] = "parent-one"
    second.receipt["receipt_id"] = "parent-two"
    grandparent = documents()
    grandparent.receipt["receipt_id"] = "shared"
    inherited(first.receipt, grandparent.receipt)
    grandparent.receipt["collector_profile_sha256"] = "f" * 64
    inherited(second.receipt, grandparent.receipt)
    inherited(child.receipt, first.receipt)
    inherited(child.receipt, second.receipt)
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(child)
    child = documents()
    parent = documents()
    parent.receipt["receipt_id"] = "parent"
    inherited(child.receipt, parent.receipt)
    reseal(child.head, "current_bounds", RELEASE | {"inherited_levels": 1})
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(child)


def test_original_binding_case_coherence_and_full_scope():
    docs = documents()
    original = json.loads(binary(docs.head["current_binding_bytes"]))
    original["case_id"] = None
    reseal(docs.head, "current_binding", original)
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        inspect_head(canonical_json(docs.head))
    original["generation"] = None
    reseal(docs.head, "current_binding", original)
    inspect_head(canonical_json(docs.head))
    original["audience_id"] = "different"
    reseal(docs.receipt, "binding", original)
    reseal(
        docs.receipt,
        "input_manifest",
        {
            "schema_version": 1,
            "input_manifest_id": docs.receipt["input_manifest_id"],
            "producer_execution_id": docs.receipt["producer_execution_id"],
            "binding_sha256": docs.receipt["binding_sha256"],
            "ordered_inputs": docs.receipt["ordered_roots"],
        },
    )
    with pytest.raises(WorkingStateError, match="input_binding_mismatch"):
        prepare(docs)


def test_ordinary_supersession_current_cap_and_revision_cas():
    docs = documents()
    docs.head["active_claim_ids"] = ["one", "two"]
    active = {key: claim(key) for key in docs.head["active_claim_ids"]}
    reseal(docs.head, "current_bounds", RELEASE | {"supersessions_per_proposal": 1})
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, proposal(supersedes=("one", "two")), active_claims=active)
    with pytest.raises(WorkingStateError, match="revision_conflict"):
        prepare(docs, proposal(revision=1), active_claims=active)


def test_context_revision_overflow_is_new_work_bound_not_integer_coercion():
    docs = documents()
    docs.head["context_revision"] = 9007199254740991
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, proposal(revision=9007199254740991))


def test_exact_head_byte_ceiling_and_one_over_preserve_opaque_original():
    docs = documents()
    exact = b"x" * 1048576
    docs.head["permission_receipt_bytes"] = b64(exact)
    docs.head["permission_receipt_sha256"] = sha(exact)
    observed, _ = inspect_head(canonical_json(docs.head))
    assert binary(observed["permission_receipt_bytes"]) == exact
    docs.head["permission_receipt_bytes"] = b64(exact + b"x")
    docs.head["permission_receipt_sha256"] = sha(exact + b"x")
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        inspect_head(canonical_json(docs.head))


def test_last_lifetime_slot_and_full_active_cache_allow_empty_proposal():
    # Pure retained-head observations, not a claim of 1,023 SQL transactions.
    docs = documents()
    docs.head["accepted_admissions"] = 1023
    docs.head["active_claim_ids"] = ["c" + str(i).zfill(2) for i in range(40)]
    active = {key: claim(key) for key in docs.head["active_claim_ids"]}
    raw, _, rows = prepare(docs, proposal(), active_claims=active)
    assert json.loads(raw)["revision"] == 1
    assert len(rows[-1][1]["payload"]["active_claims"]) == 40
    docs.head["accepted_admissions"] = 1024
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        prepare(docs, proposal(), active_claims=active)


@pytest.mark.parametrize("location", ["local", "inherited"])
def test_cf20_original_input_log_requires_exact_integer_correspondence(location):
    child = documents()
    selected = child
    if location == "inherited":
        selected = documents(scope={"run_id": "parent-run", "task_id": "parent-task"})
        selected.receipt["receipt_id"] = "parent-receipt"
    log = json.loads(binary(selected.receipt["input_manifest_bytes"]))
    assert type(log["ordered_inputs"][0]["wire_position"]) is int
    log["ordered_inputs"][0]["wire_position"] = False
    reseal(selected.receipt, "input_manifest", log)
    if location == "inherited":
        inherited(child.receipt, selected.receipt)
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(child)


def test_cf20_indexed_scope_boolean_cannot_equal_original_integer():
    docs = documents(scope={"execution_epoch": 1})
    index = deepcopy(indexed_members(docs.receipt))
    for metadata, _ in index.values():
        metadata["source_scope"]["execution_epoch"] = True
    assert type(docs.receipt["scope"]["execution_epoch"]) is int
    with pytest.raises(WorkingStateError, match="input_closure_unavailable"):
        prepare(docs, indexed_members=index)


@pytest.mark.parametrize("location", ["local", "inherited"])
@pytest.mark.parametrize("producer", ["bad producer", "producer\n", "prod/one", "é"])
def test_cf20_producer_identifier_has_original_ascii_grammar(location, producer):
    child = documents()
    selected = child
    if location == "inherited":
        selected = documents(scope={"run_id": "parent-run", "task_id": "parent-task"})
        selected.receipt["receipt_id"] = "parent-receipt"
    selected.head["producer_execution_id"] = producer
    selected.receipt["producer_execution_id"] = producer
    log = json.loads(binary(selected.receipt["input_manifest_bytes"]))
    log["producer_execution_id"] = producer
    reseal(selected.receipt, "input_manifest", log)
    if location == "inherited":
        inherited(child.receipt, selected.receipt)
    with pytest.raises(WorkingStateError, match="shape_rejected"):
        prepare(child)


def test_cf20_fixture_head_projection_retains_complete_counter_without_database():
    from psycopg.types.json import Jsonb
    from tests.fixtures.task_context import seed

    class CapturedFirstInsert(Exception):
        pass

    captured = []

    class Capture:
        def execute(self, _statement, parameters):
            captured.extend(value.obj for value in parameters if type(value) is Jsonb)
            raise CapturedFirstInsert

    docs = documents()
    with pytest.raises(CapturedFirstInsert):
        seed(Capture(), docs)
    # Observe the actual fixture's first INSERT values without a DB connection.
    assert len(captured) == 1
    expected = deepcopy(docs.head)
    for field in (
        "original_launch_bytes",
        "current_binding_bytes",
        "permission_receipt_bytes",
        "original_bounds_bytes",
        "current_bounds_bytes",
    ):
        del expected[field]
    assert type(captured[0].get("retained_metadata_bytes")) is int
    assert canonical_json(captured[0]) == canonical_json(expected)
