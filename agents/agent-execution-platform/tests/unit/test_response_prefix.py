"""Synthetic grouped Responses input. No provider or hit-rate evidence."""

from dataclasses import replace
from hashlib import sha256

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.response_prefix import (
    ResponseGroup,
    ResponseSequence,
    compile_response_input,
    prefix_preserved,
)


def group(*rows, dependencies=()):
    raw = canonical_json(list(rows))
    return ResponseGroup(
        items=raw, approved_sha256=sha256(raw).hexdigest(), dependency_ids=dependencies
    )


def user(text):
    return {"role": "user", "content": text}


def call(identity):
    return {"type": "function_call", "call_id": identity, "name": "inspect", "arguments": "{}"}


def output(identity):
    return {"type": "function_call_output", "call_id": identity, "output": "unchanged"}


def sequence():
    return ResponseSequence(
        instructions=(group({"role": "developer", "content": "Initial trusted rules."}),),
        references=(group(user("Reference\n  keep spacing  "), dependencies=("source",)),),
        history=(group(user("Earlier question")),),
        turn=(
            group(
                {"type": "reasoning", "id": "opaque"},
                call("a"),
                call("b"),
                output("b"),
                output("a"),
            ),
        ),
    )


def compile_one(groups, **changes):
    return compile_response_input(
        **{
            "sequence": groups,
            "dependencies": {"source": "d" * 64},
            "settings_sha256": "a" * 64,
            "maximum_bytes": 65536,
            "maximum_dependencies": 10000,
            **changes,
        }
    )


def test_append_retains_exact_order_while_protecting_opaque_groups_and_text():
    first = sequence()
    raw, identity = compile_one(first)
    items = strict_json(raw)
    assert items[:3] == [
        {"role": "developer", "content": "Initial trusted rules."},
        user("Reference\n  keep spacing  "),
        user("Earlier question"),
    ]
    assert items[3:] == strict_json(first.turn[0].items)
    second = replace(
        first, history=first.history + first.turn, turn=(group(user("Next question")),)
    )
    appended, current = compile_one(second)
    assert strict_json(appended) == items + [user("Next question")]
    assert prefix_preserved(identity, current)
    assert not prefix_preserved(current, identity)
    assert "Earlier question" not in repr(first) and "Earlier question" not in repr(identity)


@pytest.mark.parametrize(
    "change", ["source", "model", "order", "content", "reconstructed", "boundary"]
)
def test_changes_reset_reuse_without_rewriting_input(change):
    first = sequence()
    _, prior = compile_one(first)
    options = {}
    if change == "source":
        options["dependencies"] = {"source": "b" * 64}
    if change == "model":
        options["settings_sha256"] = "c" * 64
    if change == "order":
        first = replace(first, turn=(group(call("a"), call("b"), output("a"), output("b")),))
    if change == "content":
        first = replace(first, history=(group(user("Earlier question ")),))
    if change == "reconstructed":
        first = replace(first, history=())
    if change == "boundary":
        first = replace(
            first,
            history=(group(user("Earlier question"), *strict_json(first.turn[0].items)),),
            turn=(),
        )
    assert not prefix_preserved(prior, compile_one(first, **options)[1])


@pytest.mark.parametrize(
    "items",
    [
        (call("a"),),
        (output("a"),),
        (output("a"), call("a")),
        (call("a"), call("a"), output("a")),
        (call("a"), output("b")),
        (call("a"), output("a"), output("a")),
        (call("a"), user("interrupt"), output("a")),
        ({"type": "additional_tools", "tools": []},),
        ({"type": "configuration_update"},),
        ({"role": "developer", "content": "foreign"},),
        ({"role": "system", "content": "foreign"},),
        ({"type": "function_call", "call_id": ""},),
        ({"type": "message", "role": "tool"},),
        ({"type": "unknown"},),
        ("string",),
        (),
    ],
)
def test_no_partial_groups_or_privileged_history(items):
    with pytest.raises(ValueError):
        compile_one(replace(sequence(), turn=(group(*items),)))


def test_separate_groups_cannot_reuse_call_identity():
    part = group(call("a"), output("a"))
    with pytest.raises(ValueError):
        compile_one(replace(sequence(), turn=(part, part)))


@pytest.mark.parametrize(
    "change",
    ["corrupt", "detached", "foreign", "reference", "policy", "oversize", "raw", "missing"],
)
def test_invalid_approval_or_lineage_never_reaches_reuse(change):
    first = sequence()
    if change == "corrupt":
        first = replace(
            first, history=(replace(first.history[0], items=canonical_json([user("other")])),)
        )
    if change == "detached":
        first = replace(first, references=(group(user("unbound")),))
    if change == "foreign":
        first = replace(first, references=(group(user("other"), dependencies=("other",)),))
    if change == "reference":
        first = replace(
            first,
            references=(group({"role": "developer", "content": "data"}, dependencies=("source",)),),
        )
    if change == "policy":
        first = replace(first, instructions=(group(user("promoted")),))
    if change == "raw":
        first = replace(first, history=(None,))
    if change == "missing":
        first = None
    with pytest.raises(ValueError):
        compile_one(first, maximum_bytes=20 if change == "oversize" else 65536)


@pytest.mark.parametrize("bad", [None, "a" * 63, "b" * 64 + "\n"])
def test_invalid_identity_cannot_claim_reuse(bad):
    _, good = compile_one(sequence())
    assert not prefix_preserved(replace(good, settings_sha256=bad), good)
    assert not prefix_preserved(good, replace(good, groups=(bad,)))


@pytest.mark.parametrize("bad", ["privileged", "mutable", "invalid", "duplicate", "empty"])
def test_incomplete_or_ambiguous_group_evidence_is_rejected(bad):
    first = sequence()
    dependencies = {"source": "d" * 64, "another": "e" * 64}
    if bad == "privileged":
        first = replace(first, instructions=(group(call("x"), output("x")),))
    if bad == "mutable":
        first = replace(first, turn=list(first.turn))
    if bad == "invalid":
        dependencies["source"] += "\n"
    if bad == "duplicate":
        first = replace(first, references=(group(user("data"), dependencies=("source", "source")),))
    if bad == "empty":
        first = ResponseSequence((), (), (), ())
    with pytest.raises(ValueError, match="^Responses input rejected$"):
        compile_one(first, dependencies=dependencies)


def test_group_lineage_expansion_obeys_the_total_context_bound():
    from ai_support.task_context.inputs import LIMITS

    dependencies = {str(index): "f" * 64 for index in range(100)}
    evidence = group(user("bounded"), dependencies=tuple(dependencies))
    valid = (evidence,) * (LIMITS["closure_dependencies"] // len(dependencies))
    compile_one(ResponseSequence((), valid, (), ()), dependencies=dependencies)
    with pytest.raises(ValueError, match="^Responses input rejected$"):
        compile_one(ResponseSequence((), valid + (evidence,), (), ()), dependencies=dependencies)
