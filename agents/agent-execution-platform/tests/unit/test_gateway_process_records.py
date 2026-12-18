"""Inert declaration codecs and closure equality cannot confer authority."""

import hashlib
from dataclasses import FrozenInstanceError, replace

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_gateway import process_records as r
from ai_support.model_gateway.process_code import canonicalize_code_object

HASH = "a" * 64


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def binding(name, kind="module", *, code_id=None, symbol=None, value=None, edges=()):
    return r.BindingRecord(
        binding_id=name,
        kind=kind,
        code_id=code_id,
        native_symbol=symbol,
        value_bytes=value,
        edges=edges,
    )


def prepared(bindings=None, roots=("root",), codes=None, *, native_symbols=()):
    raw = canonicalize_code_object(compile("answer = 7\n", "package/module.py", "exec"))
    if codes is None:
        codes = (
            r.ExpectedCodeRecord(
                code_id="code",
                module_name="package.module",
                member_path="package/module.py",
                source_sha256=HASH,
                canonical_code=raw,
                canonical_code_sha256=sha(raw),
            ),
        )
    if bindings is None:
        bindings = (
            binding("function", "function", code_id="code"),
            binding("root", edges=(("attr:run", "function"),)),
        )
    expected = r.ExpectedClosure(
        application_wheel_sha256=HASH,
        runtime_lock_sha256=HASH,
        code_records=codes,
        bindings=bindings,
        roots=roots,
    )
    profile = r.ProcessProfile(
        gateway_manifest_sha256=HASH,
        application_wheel_sha256=HASH,
        runtime_lock_sha256=HASH,
        collector_member_sha256=HASH,
        expected_closure_sha256=sha(r.encode_expected_closure(expected)),
        trusted_base_sha256=HASH,
        native_symbols=native_symbols,
        runner_artifact_id="image:model-runner",
        runner_manifest_sha256=HASH,
        compatibility_profile_sha256=HASH,
        python_version="3.12.16",
    )
    observed = r.DeclaredObservation(
        profile_sha256=sha(r.encode_process_profile(profile)),
        code_records=tuple(
            r.DeclaredCodeRecord(
                code_id=c.code_id,
                module_name=c.module_name,
                member_path=c.member_path,
                canonical_code=c.canonical_code,
                canonical_code_sha256=c.canonical_code_sha256,
            )
            for c in codes
        ),
        bindings=bindings,
        roots=roots,
    )
    return profile, expected, observed


def test_all_closed_record_round_trips_and_private_representations():
    p, e, o = prepared()
    for value, encode, decode in (
        (p, r.encode_process_profile, r.decode_process_profile),
        (e, r.encode_expected_closure, r.decode_expected_closure),
        (o, r.encode_declared_observation, r.decode_declared_observation),
    ):
        raw = encode(value)
        detached = decode(raw)
        assert detached == value and detached is not value
        assert encode(detached) == raw
        assert "a" * 64 not in repr(detached)
        assert "canonical_code=" not in repr(detached)
        with pytest.raises((FrozenInstanceError, AttributeError)):
            detached.format = "forged"
    result = r.compare_declared_closure(p, e, o)
    assert result.content_equal
    assert (
        result.mismatched_code_ids
        == result.mismatched_binding_ids
        == result.unresolved_slot_ids
        == ()
    )
    assert result.authority_granted is False and result.runtime_qualified is False
    with pytest.raises(TypeError):
        r.ClosureComparison(
            profile_sha256=HASH,
            expected_sha256=HASH,
            observed_sha256=HASH,
            content_equal=True,
            mismatched_code_ids=(),
            mismatched_binding_ids=(),
            unresolved_slot_ids=(),
            authority_granted=True,
        )


def test_changed_code_is_detected_with_matching_declarations_of_disk_hashes():
    p, e, o = prepared()
    raw = canonicalize_code_object(compile("answer = 8\n", "package/module.py", "exec"))
    altered = replace(o.code_records[0], canonical_code=raw, canonical_code_sha256=sha(raw))
    result = r.compare_declared_closure(p, e, replace(o, code_records=(altered,)))
    assert not result.content_equal and result.mismatched_code_ids == ("code",)
    assert not result.authority_granted


@pytest.mark.parametrize(
    "edge", ["default:0", "kwdefault:arg", "cell:0:arg", "global:arg", "builtin:arg"]
)
def test_identical_code_with_changed_function_binding_is_detected(edge):
    b = (
        binding("function", "function", code_id="code", edges=((edge, "value"),)),
        binding("root", edges=(("attr:run", "function"),)),
        binding("value", "value", value=canonical_json({"tag": "int", "value": "1"})),
    )
    p, e, o = prepared(b)
    altered = replace(b[2], value_bytes=canonical_json({"tag": "int", "value": "2"}))
    result = r.compare_declared_closure(p, e, replace(o, bindings=(*b[:2], altered)))
    assert not result.content_equal and result.mismatched_binding_ids == ("value",)


def test_explicit_cycles_are_bounded_and_root_changes_are_visible():
    b = (binding("a", edges=(("attr:b", "b"),)), binding("b", edges=(("attr:a", "a"),)))
    p, e, o = prepared(b, roots=("a",), codes=())
    assert r.compare_declared_closure(p, e, o).content_equal
    result = r.compare_declared_closure(p, e, replace(o, roots=("b",)))
    assert not result.content_equal and result.mismatched_binding_ids == ("a", "b")


@pytest.mark.parametrize("slot_type", ["dict", "list", "set", "bytearray"])
def test_equal_runtime_slots_always_remain_unresolved(slot_type):
    b = (
        binding("root", edges=(("attr:state", "slot"),)),
        binding(
            "slot", "runtime_slot", value=canonical_json({"tag": "runtime_slot", "type": slot_type})
        ),
    )
    p, e, o = prepared(b, codes=())
    result = r.compare_declared_closure(p, e, o)
    assert not result.content_equal and result.unresolved_slot_ids == ("slot",)
    assert not result.authority_granted and not result.runtime_qualified


@pytest.mark.parametrize("kind", ["staticmethod", "classmethod", "property"])
def test_descriptor_graphs_require_actual_function_target_kind(kind):
    label = "get" if kind == "property" else "function"
    b = (
        binding("descriptor", kind, edges=((label, "function"),)),
        binding("function", "function", code_id="code"),
        binding("root", "class", edges=(("attr:run", "descriptor"),)),
    )
    p, e, o = prepared(b)
    assert r.compare_declared_closure(p, e, o).content_equal
    bad = replace(b[1], kind="module", code_id=None)
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, bindings=(b[0], bad, b[2])))


def test_native_symbols_need_explicit_profile_membership():
    b = (
        binding("native", "native", symbol="builtins.len"),
        binding("root", edges=(("attr:len", "native"),)),
    )
    p, e, o = prepared(b, codes=())
    with pytest.raises(ValueError):
        r.compare_declared_closure(p, e, o)
    p, e, o = prepared(b, codes=(), native_symbols=("builtins.len",))
    assert r.compare_declared_closure(p, e, o).content_equal


@pytest.mark.parametrize(
    "change",
    [
        {"python_version": "3.12.016"},
        {"python_version": "3.13.1"},
        {"platform": "linux/arm64"},
        {"startup_mode": "isolated"},
        {"gateway_artifact_id": "image:model-runner"},
        {"gateway_manifest_sha256": "A" * 64},
        {"native_symbols": ("b", "a")},
        {"native_symbols": ("a", "a")},
        {"native_symbols": ["a"]},
        {"runner_artifact_id": "\ud800"},
    ],
)
def test_closed_profile_rejects_wrong_types_and_changed_fixed_profile(change):
    p, _, _ = prepared()
    with pytest.raises(ValueError, match="^gateway_process_input$"):
        r.encode_process_profile(replace(p, **change))


@pytest.mark.parametrize("field", ["profile", "expected", "observed"])
def test_each_hash_join_refuses_substitution(field):
    p, e, o = prepared()
    if field == "profile":
        p = replace(p, expected_closure_sha256="b" * 64)
        o = replace(o, profile_sha256=sha(r.encode_process_profile(p)))
    elif field == "expected":
        e = replace(e, runtime_lock_sha256="b" * 64)
        p = replace(p, expected_closure_sha256=sha(r.encode_expected_closure(e)))
        o = replace(o, profile_sha256=sha(r.encode_process_profile(p)))
    else:
        o = replace(o, profile_sha256="b" * 64)
    with pytest.raises(ValueError):
        r.compare_declared_closure(p, e, o)


def test_expected_and_observed_records_cannot_be_interchanged():
    _, e, o = prepared()
    for value, encode in ((e, r.encode_declared_observation), (o, r.encode_expected_closure)):
        with pytest.raises(ValueError):
            encode(value)
    with pytest.raises(ValueError):
        r.decode_declared_observation(r.encode_expected_closure(e))
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, code_records=o.code_records))


@pytest.mark.parametrize(
    "bindings,roots",
    [
        ((binding("root", edges=(("attr:missing", "missing"),)),), ("root",)),
        ((binding("orphan"), binding("root")), ("root",)),
        ((binding("root"), binding("root")), ("root",)),
        ((binding("z"), binding("a")), ("a", "z")),
        ((binding("root"),), ("root", "root")),
        ((binding("root", "unknown"),), ("root",)),
        ((binding("root", "function", code_id="absent"),), ("root",)),
        ((binding("root", "module", code_id="code"),), ("root",)),
        ((binding("root", "property", edges=()),), ("root",)),
        ((binding("root", edges=(("global:x", "root"),)),), ("root",)),
    ],
)
def test_malformed_binding_graphs_refuse(bindings, roots):
    _, e, _ = prepared()
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, bindings=bindings, roots=roots))


@pytest.mark.parametrize(
    "label", ["default:1", "default:00", "cell:1:x", "cell:0:", "base:0", "global:", "unknown:x"]
)
def test_function_edges_require_closed_labels_and_contiguous_indices(label):
    _, e, _ = prepared()
    b = (
        binding("function", "function", code_id="code", edges=((label, "root"),)),
        binding("root", edges=(("attr:run", "function"),)),
    )
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, bindings=b))


@pytest.mark.parametrize(
    "path", ["/module.py", "../module.py", "a//b.py", "a/./b.py", "a\\b.py", "a/\0.py"]
)
def test_member_paths_cannot_escape_wheel(path):
    _, e, _ = prepared()
    with pytest.raises(ValueError):
        r.encode_expected_closure(
            replace(e, code_records=(replace(e.code_records[0], member_path=path),))
        )


def test_hostile_subclasses_reject_before_any_hook():
    calls = []

    class Hostile(str):
        def __eq__(self, other):
            calls.append("eq")
            raise AssertionError

        def __hash__(self):
            calls.append("hash")
            raise AssertionError

        def encode(self, *args, **kwargs):
            calls.append("encode")
            raise AssertionError

    class Profile(r.ProcessProfile):
        def __getattribute__(self, name):
            calls.append("get")
            raise AssertionError

    p, e, _ = prepared()
    for value in (
        replace(p, platform=Hostile("linux/amd64")),
        replace(p, native_symbols=(Hostile("a"),)),
        object.__new__(Profile),
    ):
        with pytest.raises(ValueError):
            r.encode_process_profile(value)
        assert calls == []
    bad = replace(e.bindings[0], edges=((Hostile("global:x"), "root"),))
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, bindings=(bad, e.bindings[1])))
    assert calls == []


def test_wire_rejects_duplicate_unknown_float_and_noncanonical_bytes():
    p, e, _ = prepared()
    raw = r.encode_process_profile(p)
    for bad in (
        b" " + raw,
        raw[:-1] + b',"format":"other"}',
        raw[:-1] + b',"unexpected":false}',
        raw.replace(b'"3.12.16"', b"3.12"),
    ):
        with pytest.raises(ValueError):
            r.decode_process_profile(bad)
    wire = strict_json(r.encode_expected_closure(e))
    wire["code_records"][0]["canonical_code"]["sha256"] = "f" * 64
    with pytest.raises(ValueError):
        r.decode_expected_closure(canonical_json(wire))


def test_structural_counts_and_aggregate_expansion_are_bounded():
    p, e, _ = prepared()
    for value in (replace(p, native_symbols=tuple(f"n{i:05}" for i in range(1025))),):
        with pytest.raises(ValueError):
            r.encode_process_profile(value)
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, code_records=e.code_records * 4097))
    with pytest.raises(ValueError):
        r.decode_expected_closure(b" " * (r.CLOSURE_LIMIT + 1))
    big = canonicalize_code_object(compile("payload = " + repr("x" * 250000), "module.py", "exec"))
    row = replace(e.code_records[0], canonical_code=big, canonical_code_sha256=sha(big))
    many = tuple(replace(row, code_id=f"c{i:04}") for i in range(100))
    with pytest.raises(ValueError):
        r.encode_expected_closure(replace(e, code_records=many))
