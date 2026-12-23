"""Source-level regressions for trusted-snapshot lineage, not authorization proof."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import urllib.request
from dataclasses import FrozenInstanceError, asdict, replace
from itertools import permutations
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    Scope,
    _validate_lineage_closure,
)

_DIGEST = "a" * 64
_OTHER_DIGEST = "b" * 64


@pytest.fixture(scope="module")
def schema_bytes():
    return (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()


@pytest.fixture
def context():
    return Context(
        Scope("tenant", "project"),
        "knowledge",
        "principal",
        "binding",
        "purpose",
        "audience",
        "local-generation",
        7,
        "request",
    )


def ref(name, **changes):
    return replace(
        EvidenceRef(
            "knowledge-owner",
            "knowledge",
            "tenant",
            name,
            "revision",
            _DIGEST,
            "dependency",
            7,
            1,
            "local-generation",
            "project",
        ),
        **changes,
    )


def node(reference, parents=(), **changes):
    return replace(
        LineageNode(
            reference, parents, _DIGEST, "complete" if parents else "source_leaf", "eligible"
        ),
        **changes,
    )


def foreign(name="foreign", **changes):
    return ref(
        name,
        domain="memory",
        issuer_id="memory-owner",
        authorization_epoch=29,
        recovery_generation="foreign-generation",
        **changes,
    )


def external(context, refs, *, request_changes=None, decision_changes=None, request_id=None):
    request = {
        "scope_binding_id": context.scope_binding,
        "purpose": context.purpose,
        "output_audience_id": context.audience,
        "references": [asdict(item) for item in refs],
    }
    request.update(request_changes or {})
    raw = canonical_json(request)
    first = refs[0]
    decision = {
        "decision_id": "separate-decision-id",
        "issuer_id": first.issuer_id,
        "domain": first.domain,
        "tenant_id": first.tenant_id,
        "principal_id": context.principal,
        "scope_binding_id": context.scope_binding,
        "purpose": context.purpose,
        "output_audience_id": context.audience,
        "request_digest": hashlib.sha256(raw).hexdigest(),
        "decided_at": "2026-01-01T00:00:00Z",
        "authorization_epoch": first.authorization_epoch,
        "recovery_generation": first.recovery_generation,
        "outcome": "authorized",
        "dependency_closure_digest": _OTHER_DIGEST,
        "reusable": False,
        "application_project_id": first.application_project_id,
    }
    decision.update(decision_changes or {})
    return ExternalCheck(request_id or context.request_id, raw, canonical_json(decision))


def validate(schema_bytes, context, roots=(), nodes=(), checks=()):
    return _validate_lineage_closure(roots, nodes, checks, context, schema_bytes=schema_bytes)


def denied(result, code):
    assert result.code == code
    assert result.digest is None
    assert result.refs == ()
    assert result.node_count == result.edge_count == 0
    assert result.qualified_for_runtime is False


def test_branching_diamond_includes_uncited_context_and_prior_summary(schema_bytes, context):
    source, uncited, prior, root = (ref(name) for name in ("source", "uncited", "prior", "root"))
    nodes = (
        node(root, (source, prior)),
        node(prior, (source, uncited)),
        node(source),
        node(uncited),
    )
    result = validate(schema_bytes, context, (root,), nodes)
    assert result.code == "complete"
    assert set(result.refs) == {root, prior, source, uncited}
    assert result.node_count == 4
    assert result.edge_count == 4
    assert len(result.digest) == 64
    assert result.qualified_for_runtime is False
    revoked = tuple(
        replace(item, current_state="denied") if item.ref == uncited else item for item in nodes
    )
    denied(validate(schema_bytes, context, (root,), revoked), "dependency_denied")


def test_permutations_and_identical_duplicates_have_one_digest(schema_bytes, context):
    a, b, c = ref("a"), ref("b"), ref("c")
    expected = validate(schema_bytes, context, (a, b), (node(a, (b, c)), node(b), node(c)))
    for order in permutations((node(a, (c, b)), node(b), node(c))):
        actual = validate(schema_bytes, context, (b, a, a), (*order, node(b)))
        assert actual == expected


@pytest.mark.parametrize("change", ["edge", "manifest", "root", "principal", "purpose", "request"])
def test_digest_binds_meaning_beyond_flat_reference_set(schema_bytes, context, change):
    a, b, c = ref("a"), ref("b"), ref("c")
    nodes = (node(a, (b, c)), node(b), node(c))
    original = validate(schema_bytes, context, (a,), nodes)
    roots = (a,)
    if change == "edge":
        nodes = (node(a, (b,)), node(b, (c,)), node(c))
    elif change == "manifest":
        nodes = (replace(nodes[0], manifest_digest=_OTHER_DIGEST), *nodes[1:])
    elif change == "root":
        roots = (a, b)
    elif change == "principal":
        context = replace(context, principal="another-principal")
    elif change == "purpose":
        context = replace(context, purpose="another-purpose")
    else:
        context = replace(context, request_id="another-request")
    actual = validate(schema_bytes, context, roots, nodes)
    assert actual.code == "complete"
    assert set(actual.refs) == set(original.refs)
    assert actual.digest != original.digest


def test_digest_has_independent_explicit_private_envelope(schema_bytes, context):
    leaf = ref("leaf")
    projection = asdict(leaf)
    projection["authorization_epoch"] = "7"
    projection["recorded_from_seq"] = "1"
    context_projection = asdict(context)
    context_projection["authorization_epoch"] = "7"
    expected = {
        "version": 1,
        "kind": "evidence-closure-v1",
        "value": {
            "context": context_projection,
            "roots": [projection],
            "refs": [projection],
            "nodes": [
                {
                    "ref": projection,
                    "parents": [],
                    "manifest_digest": _DIGEST,
                    "manifest_state": "source_leaf",
                    "current_state": "eligible",
                }
            ],
            "external_checks": [],
        },
    }
    result = validate(schema_bytes, context, (leaf,), (node(leaf),))
    assert result.digest == hashlib.sha256(canonical_json(expected)).hexdigest()


def test_utf8_identity_order_and_no_unicode_normalization(schema_bytes, context):
    refs = tuple(ref(name) for name in ("é", "e\u0301", "z", "𐀀", "\ue000"))
    result = validate(schema_bytes, context, refs, tuple(node(item) for item in refs))
    assert result.code == "complete"
    assert tuple(item.object_id for item in result.refs) == tuple(
        sorted((item.object_id for item in refs), key=lambda value: value.encode("utf-8"))
    )
    assert result.node_count == 5


@pytest.mark.parametrize("state", ["denied", "deleted", "unavailable"])
def test_every_local_state_denies_the_whole_derivative(schema_bytes, context, state):
    root, parent = ref("root"), ref("parent")
    denied(
        validate(
            schema_bytes,
            context,
            (root,),
            (node(root, (parent,)), node(parent, current_state=state)),
        ),
        "dependency_" + state,
    )


def test_missing_and_unavailable_manifest_are_distinct(schema_bytes, context):
    root, parent = ref("root"), ref("parent")
    denied(validate(schema_bytes, context, (root,), (node(root, (parent,)),)), "missing_node")
    denied(
        validate(
            schema_bytes,
            context,
            (root,),
            (node(root, (parent,), manifest_state="unavailable"), node(parent)),
        ),
        "manifest_unavailable",
    )


@pytest.mark.parametrize("self_cycle", [True, False])
def test_cycle_detection_is_not_a_depth_limit(schema_bytes, context, self_cycle):
    a, b = ref("a"), ref("b")
    nodes = (node(a, (a,)),) if self_cycle else (node(a, (b,)), node(b, (a,)))
    denied(validate(schema_bytes, context, (a,), nodes), "cycle")


@pytest.mark.parametrize(
    "field,value",
    [
        ("content_digest", _OTHER_DIGEST),
        ("authorization_dependency_id", "other"),
        ("authorization_epoch", 8),
        ("recorded_from_seq", 2),
        ("recovery_generation", "other"),
    ],
)
def test_conflicting_immutable_reference_pins_are_not_merged(schema_bytes, context, field, value):
    original = ref("same")
    conflicting = replace(original, **{field: value})
    denied(validate(schema_bytes, context, (original,), (node(conflicting),)), "reference_conflict")


@pytest.mark.parametrize(
    "change", ["parents", "manifest_digest", "manifest_state", "current_state"]
)
def test_duplicate_node_snapshots_must_agree(schema_bytes, context, change):
    a, b = ref("a"), ref("b")
    first = node(a, (b,))
    values = {
        "parents": (),
        "manifest_digest": _OTHER_DIGEST,
        "manifest_state": "unavailable",
        "current_state": "denied",
    }
    denied(
        validate(
            schema_bytes,
            context,
            (a,),
            (first, replace(first, **{change: values[change]}), node(b)),
        ),
        "reference_conflict",
    )


@pytest.mark.parametrize("change", [{"tenant_id": "other"}, {"application_project_id": "other"}])
def test_scope_collision_is_never_an_identity_alias(schema_bytes, context, change):
    a = ref("same")
    other = replace(a, **change)
    result = validate(schema_bytes, context, (a,), (node(a), node(other, current_state="deleted")))
    assert result.code == "complete"
    assert result.refs == (a,)
    denied(validate(schema_bytes, context, (other,), (node(other),)), "scope_mismatch")


def test_recovery_and_epoch_fences_are_current_context_requirements(schema_bytes, context):
    stale = ref("stale", recovery_generation="prior-recovery")
    denied(validate(schema_bytes, context, (stale,), (node(stale),)), "recovery_changed")
    old_epoch = ref("old", authorization_epoch=6)
    denied(
        validate(schema_bytes, context, (old_epoch,), (node(old_epoch),)), "dependency_unavailable"
    )


def test_foreign_owner_is_a_terminal_authority_boundary(schema_bytes, context):
    root, parent, foreign_child = ref("root"), foreign(), ref("not-locally-traversed")
    check = external(context, (parent,))
    result = validate(
        schema_bytes,
        context,
        (root,),
        (node(root, (parent,)), node(parent, (foreign_child,), current_state="denied")),
        (check,),
    )
    assert result.code == "complete"
    assert set(result.refs) == {root, parent}
    assert result.edge_count == 1
    assert parent.authorization_epoch != context.authorization_epoch
    assert parent.recovery_generation != context.recovery_generation


def test_external_missing_unavailable_and_denied(schema_bytes, context):
    item = foreign()
    denied(validate(schema_bytes, context, (item,)), "external_check_missing")
    for outcome in ("denied", "unavailable"):
        check = external(context, (item,), decision_changes={"outcome": outcome})
        denied(
            validate(schema_bytes, context, (item,), checks=(check,)), "external_check_" + outcome
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("issuer_id", "other"),
        ("domain", "application"),
        ("tenant_id", "other"),
        ("principal_id", "other"),
        ("scope_binding_id", "other"),
        ("purpose", "other"),
        ("output_audience_id", "other"),
        ("request_digest", _DIGEST),
        ("authorization_epoch", 30),
        ("application_project_id", "other"),
    ],
)
def test_external_decision_exact_bindings(schema_bytes, context, field, value):
    item = foreign()
    check = external(context, (item,), decision_changes={field: value})
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "external_check_mismatch")


@pytest.mark.parametrize("field", ["scope_binding_id", "purpose", "output_audience_id"])
def test_external_request_exact_context_bindings(schema_bytes, context, field):
    item = foreign()
    check = external(context, (item,), request_changes={field: "other"})
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "external_check_mismatch")


def test_external_recovery_and_request_correlation_are_independent(schema_bytes, context):
    item = foreign()
    check = external(context, (item,), decision_changes={"recovery_generation": "old"})
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "recovery_changed")
    check = external(context, (item,), request_id="old-request")
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "external_check_mismatch")
    assert (
        validate(schema_bytes, context, (item,), checks=(external(context, (item,)),)).code
        == "complete"
    )


def test_external_exact_reference_and_whole_batch_fences(schema_bytes, context):
    item = foreign()
    changed = replace(item, content_digest=_OTHER_DIGEST)
    check = external(context, (changed,))
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "reference_conflict")
    mixed = replace(item, object_id="second", issuer_id="another-owner")
    check = external(context, (item, mixed))
    denied(validate(schema_bytes, context, (item,), checks=(check,)), "external_check_mismatch")


def test_external_batch_and_check_order_are_deterministic(schema_bytes, context):
    a, b, c = foreign("a"), foreign("b"), foreign("c")
    first, second = external(context, (a, b)), external(context, (c,))
    result = validate(schema_bytes, context, (a, b, c), checks=(first, second))
    assert result.code == "complete"
    assert result.node_count == 3 and result.edge_count == 0
    assert validate(schema_bytes, context, (c, b, a), checks=(second, first, first)) == result
    conflict = external(context, (a, b), decision_changes={"decision_id": "another-decision"})
    denied(
        validate(schema_bytes, context, (a,), checks=(first, conflict)), "external_check_mismatch"
    )


@pytest.mark.parametrize("location", ["same_batch", "other_batch", "node"])
def test_external_reference_conflicts_join_all_supplied_pins(schema_bytes, context, location):
    item = foreign()
    changed = replace(item, content_digest=_OTHER_DIGEST)
    if location == "same_batch":
        checks = (external(context, (item, changed)),)
        nodes = ()
    elif location == "other_batch":
        checks = (external(context, (item,)), external(context, (changed,)))
        nodes = ()
    else:
        checks = (external(context, (item,)),)
        nodes = (node(changed),)
    denied(validate(schema_bytes, context, (item,), nodes, checks), "reference_conflict")


def test_external_identical_reference_duplicates_are_not_conflicts(schema_bytes, context):
    item = foreign()
    check = external(context, (item, item))
    result = validate(schema_bytes, context, (item,), checks=(check, check))
    assert result.code == "complete"
    assert result.node_count == 1


@pytest.mark.parametrize("change", ["closure", "decision", "observation", "reference_order"])
def test_complete_foreign_evidence_is_bound_into_digest(schema_bytes, context, change):
    a, b = foreign("a"), foreign("b")
    first = external(context, (a, b))
    original = validate(schema_bytes, context, (a, b), checks=(first,))
    changes = {
        "closure": {"dependency_closure_digest": "c" * 64},
        "decision": {"decision_id": "other-decision"},
        "observation": {"decided_at": "2000-01-01T00:00:00Z"},
    }
    second = external(
        context,
        (b, a) if change == "reference_order" else (a, b),
        decision_changes=changes.get(change),
    )
    actual = validate(schema_bytes, context, (a, b), checks=(second,))
    assert actual.code == "complete"
    assert actual.digest != original.digest
    # A timestamp is bound evidence, never an implicit freshness authorization.


def test_all_supplied_wire_shapes_are_checked_before_ordinary_denial(schema_bytes, context):
    missing = ref("missing")
    malformed = ExternalCheck("request", b"{}", b"{}")
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        validate(schema_bytes, context, (missing,), checks=(malformed,))


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "noncanonical",
        "extra",
        "missing",
        "bool_epoch",
        "float_epoch",
        "reusable_true",
        "reusable_zero",
        "digest_newline",
        "bad_date",
        "overlong_id",
        "overlong_reference_id",
        "request_extra",
        "too_many_refs",
        "empty_refs",
        "nonfinite",
        "oversize",
        "invalid_utf8",
    ],
)
def test_external_schema_and_canonical_byte_refusals(schema_bytes, context, mutation):
    item = foreign()
    check = external(context, (item,))
    decision, request = json.loads(check.decision_bytes), json.loads(check.request_bytes)
    if mutation == "duplicate":
        check = replace(
            check, decision_bytes=check.decision_bytes[:-1] + b',"outcome":"authorized"}'
        )
    elif mutation == "noncanonical":
        check = replace(check, decision_bytes=b" " + check.decision_bytes)
    elif mutation == "extra":
        decision["request_id"] = "invented"
    elif mutation == "missing":
        del decision["dependency_closure_digest"]
    elif mutation in ("bool_epoch", "float_epoch"):
        decision["authorization_epoch"] = True if mutation == "bool_epoch" else 1.5
    elif mutation in ("reusable_true", "reusable_zero"):
        decision["reusable"] = mutation == "reusable_true" or 0
    elif mutation == "bad_date":
        decision["decided_at"] = "not-a-timestamp"
    elif mutation == "digest_newline":
        decision["dependency_closure_digest"] = _DIGEST + "\n"
    elif mutation == "overlong_id":
        decision["decision_id"] = "x" * 513
    elif mutation == "overlong_reference_id":
        request["references"][0]["object_id"] = "x" * 513
    elif mutation == "request_extra":
        request["request_id"] = "invented"
    elif mutation == "too_many_refs":
        request["references"] *= 101
    elif mutation == "empty_refs":
        request["references"] = []
    elif mutation == "nonfinite":
        check = replace(check, decision_bytes=b'{"authorization_epoch":NaN}')
    elif mutation == "oversize":
        check = replace(check, request_bytes=b" " * (1024 * 1024 + 1))
    else:
        check = replace(check, request_bytes=b"\xff")
    if mutation not in ("duplicate", "noncanonical", "nonfinite", "oversize", "invalid_utf8"):
        check = replace(
            check, request_bytes=canonical_json(request), decision_bytes=canonical_json(decision)
        )
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        validate(schema_bytes, context, (item,), checks=(check,))


@pytest.mark.parametrize(
    "field,value",
    [
        ("object_id", ""),
        ("object_id", "x" * 513),
        ("object_id", "\ud800"),
        ("domain", "other"),
        ("content_digest", "A" * 64),
        ("authorization_epoch", True),
        ("authorization_epoch", -1),
        ("authorization_epoch", 1.0),
        ("recorded_from_seq", False),
        ("recorded_from_seq", 0),
        ("recorded_from_seq", "1"),
    ],
)
def test_exact_reference_shapes(field, value):
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        ref("valid", **{field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", ("tenant", "project")),
        ("domain", "application"),
        ("principal", ""),
        ("scope_binding", []),
        ("purpose", None),
        ("audience", 1),
        ("recovery_generation", ""),
        ("authorization_epoch", True),
        ("request_id", ""),
    ],
)
def test_exact_context_shapes(context, field, value):
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        replace(context, **{field: value})


def test_mutable_inputs_subclasses_and_false_source_leaf_are_rejected(schema_bytes, context):
    a, b = ref("a"), ref("b")

    class RefSubclass(EvidenceRef):
        pass

    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        RefSubclass(**asdict(a))
    for args in (
        (a, [b], _DIGEST, "complete", "eligible"),
        (a, (b,), _DIGEST, "source_leaf", "eligible"),
    ):
        with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
            LineageNode(*args)
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        ExternalCheck("request", bytearray(b"{}"), b"{}")
    for roots, nodes, checks in (([a], (), ()), ((), [], ()), ((), (), [])):
        with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
            validate(schema_bytes, context, roots, nodes, checks)


def test_frozen_slotted_opaque_records_and_result(schema_bytes, context):
    a = ref("sensitive-input")
    result = validate(schema_bytes, context, (a,), (node(a),))
    for value in (context.scope, context, a, node(a), external(context, (foreign(),)), result):
        assert not hasattr(value, "__dict__")
        assert "sensitive-input" not in repr(value)
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            value.unknown = "change"
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True


def test_unbounded_private_counters_do_not_use_public_numeric_adapter(schema_bytes, context):
    huge = 10**5000
    context = replace(context, authorization_epoch=huge)
    a = ref("a", authorization_epoch=huge, recorded_from_seq=huge + 1)
    result = validate(schema_bytes, context, (a,), (node(a),))
    assert result.code == "complete"
    assert result.refs == (a,)


def test_direct_manifest_cap_and_no_truncation(schema_bytes, context):
    root = ref("root")
    parents = tuple(ref(f"p{index}") for index in range(100))
    nodes = (node(root, parents), *(node(item) for item in parents))
    result = validate(schema_bytes, context, (root,), nodes)
    assert result.code == "complete" and result.edge_count == 100
    denied(
        validate(schema_bytes, context, (root,), (node(root, (*parents, ref("p100"))),)),
        "budget_exceeded",
    )


def test_full_external_batch_at_public_cap(schema_bytes, context):
    refs = tuple(foreign(f"foreign-{index:03}") for index in range(100))
    result = validate(schema_bytes, context, refs, checks=(external(context, refs),))
    assert result.code == "complete"
    assert result.node_count == 100


def test_boundary_revalidates_forged_snapshot_before_denial(schema_bytes, context):
    invalid = node(ref("unreachable"))
    # A deserializer bypassing a dataclass constructor still receives no trust.
    object.__setattr__(invalid, "current_state", "invented-state")
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        validate(schema_bytes, context, (ref("missing"),), (invalid,))


def test_foreign_terminal_still_counts_toward_total_node_budget(schema_bytes, context):
    refs = tuple(ref(f"n{index:04}") for index in range(4096))
    terminal = foreign()
    nodes = tuple(
        node(item, (refs[index + 1],) if index + 1 < len(refs) else (terminal,))
        for index, item in enumerate(refs)
    )
    denied(
        validate(schema_bytes, context, (refs[0],), nodes, (external(context, (terminal,)),)),
        "budget_exceeded",
    )


def test_kernel_does_not_load_contracts_from_files(schema_bytes, context, monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("kernel attempted filesystem access")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr("builtins.open", forbidden)
    item = foreign()
    assert (
        validate(schema_bytes, context, (item,), checks=(external(context, (item,)),)).code
        == "complete"
    )


def test_deep_chain_is_iterative_and_exact_node_limit(schema_bytes, context):
    refs = tuple(ref(f"n{index:04}") for index in range(4096))
    nodes = tuple(
        node(item, (refs[index + 1],) if index + 1 < len(refs) else ())
        for index, item in enumerate(refs)
    )
    result = validate(schema_bytes, context, (refs[0],), nodes)
    assert result.code == "complete"
    assert result.node_count == 4096 and result.edge_count == 4095
    denied(
        validate(schema_bytes, context, (refs[0],), (*nodes, node(ref("extra")))), "budget_exceeded"
    )


def test_edge_budget_is_not_silently_truncated(schema_bytes, context):
    parents = tuple(ref(f"leaf{index:03}") for index in range(100))
    roots = tuple(ref(f"root{index:03}") for index in range(164))
    nodes = tuple(
        node(item, parents if index < 163 else parents[:84]) for index, item in enumerate(roots)
    ) + tuple(node(item) for item in parents)
    result = validate(schema_bytes, context, roots, nodes)
    assert result.code == "complete" and result.edge_count == 16384
    excessive = (*nodes[:163], node(roots[-1], parents[:85]), *nodes[164:])
    denied(validate(schema_bytes, context, roots, excessive), "budget_exceeded")


@pytest.mark.parametrize("mutation", ["empty", "same_size", "extra_byte", "mutable"])
def test_schema_must_be_the_exact_frozen_bytes(schema_bytes, context, mutation):
    variants = {
        "empty": b"",
        "same_size": b"x" + schema_bytes[1:],
        "extra_byte": schema_bytes + b" ",
        "mutable": bytearray(schema_bytes),
    }
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        validate(variants[mutation], context)


def test_known_schema_larger_than_default_data_limit_is_accepted(schema_bytes, context):
    assert len(schema_bytes) == 1_493_392 > 1024 * 1024
    assert hashlib.sha256(schema_bytes).hexdigest() == (
        "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
    )
    result = validate(schema_bytes, context)
    assert result.code == "complete" and result.refs == () and result.node_count == 0


@pytest.mark.parametrize("wire", ["request_bytes", "decision_bytes"])
def test_external_integer_valued_float_wire_is_rejected(schema_bytes, context, wire):
    item = foreign()
    check = external(context, (item,))
    original = getattr(check, wire)
    token = f'"authorization_epoch":{item.authorization_epoch}'.encode("ascii")
    assert original.count(token) == 1
    changed = original.replace(token, token + b".0")
    check = replace(check, **{wire: changed})
    with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
        validate(schema_bytes, context, (item,), checks=(check,))


def altered_schemas(schema_bytes):
    """Pinned predecessor and distinct valid-JSON identity mutations, never files."""
    document = json.loads(schema_bytes)
    for definition in (
        "CorpusGrantAdmissionObservation",
        "CorpusGrantAdmissionOriginal",
        "CorpusGrantAuthorizationDelivery",
        "CorpusGrantDecisionOriginal",
        "CorpusGrantTailPage",
        "CorpusGrantCommand",
        "CorpusGrantProducerMetadata",
        "CorpusGrantRevision",
        "CorpusGrantHead",
        "CorpusGrantReceipt",
    ):
        del document["$defs"][definition]
    del document["$defs"]["TenantBudgetPolicy"]["properties"]["project_partitions"]
    del document["$defs"]["ProjectPartitionPolicy"]
    immediate = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()
    assert len(immediate) == 1_440_166
    assert (
        hashlib.sha256(immediate).hexdigest()
        == "2673e44df11cbf554ac0df0c2be0f4d4df45185d836af6529c870a26a090524b"
    )
    del document["$defs"]["DeploymentProfile"]["properties"]["spec"]["properties"][
        "asa_execution_selections"
    ]
    binding = document["$defs"]["ApplicationServiceDatabaseBinding"]
    for suffix in ("role", "secret_ref", "database_access", "pool_limit"):
        field = "case_command_control_" + suffix
        del binding["properties"][field]
        binding["required"].remove(field)
    predecessor = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()
    assert len(predecessor) == 1_439_044
    assert hashlib.sha256(predecessor).hexdigest() == (
        "45be2b992aa83c0fa382fe60c1cee0701698389ebfa551760cf63f95504330f3"
    )
    whitespace = schema_bytes.replace(b"\n  ", b"\n\t ", 1)
    assert whitespace != schema_bytes and len(whitespace) == len(schema_bytes)
    assert json.loads(whitespace) == json.loads(schema_bytes)
    constraint = json.loads(schema_bytes)
    constraint["$defs"]["ExternalEvidenceReference"]["properties"]["object_id"]["maxLength"] = 511
    remote = json.loads(schema_bytes)
    remote["$defs"]["ExternalEvidenceReference"]["properties"]["object_id"] = {
        "$ref": "https://schema.invalid/external.json"
    }
    return {
        "predecessor": predecessor,
        "immediate_predecessor": immediate,
        "same-length-whitespace": whitespace,
        "reachable-constraint": (
            json.dumps(constraint, indent=2, ensure_ascii=False) + "\n"
        ).encode(),
        "remote-ref": (json.dumps(remote, indent=2, ensure_ascii=False) + "\n").encode(),
        "truncated": schema_bytes[:-1],
        "appended": schema_bytes + b" ",
    }


def forbid_io(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Pure schema validation attempted filesystem, process or network I/O")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)


@pytest.mark.parametrize(
    "mutation",
    [
        "predecessor",
        "immediate_predecessor",
        "same-length-whitespace",
        "reachable-constraint",
        "remote-ref",
        "truncated",
        "appended",
    ],
)
def test_predecessor_and_schema_mutations_refuse_without_io(
    schema_bytes, context, monkeypatch, mutation
):
    changed = altered_schemas(schema_bytes)[mutation]
    item = foreign()
    check = external(context, (item,))
    with monkeypatch.context() as guard:
        forbid_io(guard)
        assert validate(schema_bytes, context, (item,), checks=(check,)).code == "complete"
        with pytest.raises(ValueError, match="^Invalid evidence lineage input$"):
            validate(changed, context, (item,), checks=(check,))


def test_lineage_digest_binds_evidence_envelope_without_schema_identity(schema_bytes, context):
    item = ref("root")
    result = validate(schema_bytes, context, (item,), (node(item),))
    projected_ref = asdict(item) | {"authorization_epoch": "7", "recorded_from_seq": "1"}
    envelope = {
        "version": 1,
        "kind": "evidence-closure-v1",
        "value": {
            "context": asdict(context) | {"authorization_epoch": "7"},
            "roots": [projected_ref],
            "refs": [projected_ref],
            "nodes": [
                {
                    "ref": projected_ref,
                    "parents": [],
                    "manifest_digest": _DIGEST,
                    "manifest_state": "source_leaf",
                    "current_state": "eligible",
                }
            ],
            "external_checks": [],
        },
    }
    assert result.code == "complete" and result.qualified_for_runtime is False
    assert result.digest == hashlib.sha256(canonical_json(envelope)).hexdigest()
