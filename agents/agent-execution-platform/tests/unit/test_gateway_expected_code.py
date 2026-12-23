"""Nonexecuting compilation, exact originals and honest compiler provenance."""

import dataclasses
import platform
import sys
import sysconfig
import threading
from types import SimpleNamespace

import pytest
from tests.unit.test_gateway_expected_sources import make_wheel, originals, plan, sha

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_gateway import expected_code as c
from ai_support.model_gateway import expected_sources as s
from ai_support.model_gateway.process_code import canonicalize_code_object


def sources(**changes):
    raw = make_wheel(**changes)
    # Deliberately forged content: this tests the pure compiler, never authentication.
    return s._capture_content(originals(raw)["raw_manifest"], raw, threading.Event())


def compile_sources(value):
    return c.compile_expected_codes(value, cancel_event=threading.Event())


def test_exact_code_ids_use_constant_paths_and_preserve_selected_filename():
    value = sources(source=b"first = lambda: 1\nsecond = lambda: 2\n")
    result = compile_sources(value)
    assert len(result.code_records) == 3
    expected = {
        "code:"
        + sha(canonical_json({"module_name": "ai_support.selected", "const_index_path": path}))
        for path in ([], [0], [1])
    }
    assert {row.code_id for row in result.code_records} == expected
    assert [row.code_id for row in result.code_records] == sorted(expected)
    for row in result.code_records:
        assert row.canonical_code_sha256 == sha(row.canonical_code)
        assert row.source_sha256 == value.modules[0].source_sha256
        assert (
            strict_json(row.canonical_code)["filename"]
            == "/opt/aep/gateway/python/ai_support/selected.py"
        )
    assert result == compile_sources(value)


def test_compilation_never_executes_modules_decorators_defaults_or_imports(tmp_path):
    sentinel = tmp_path / "must-not-exist"
    text = (
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n"
        "import unavailable_target_module\n"
        "@undefined_decorator()\n"
        "def target(value=undefined_default()) -> undefined_annotation():\n    return value\n"
        "raise RuntimeError('module executed')\n"
    ).encode()
    result = compile_sources(sources(source=text))
    assert len(result.code_records) == 2
    assert not sentinel.exists()
    assert "unavailable_target_module" not in sys.modules


def test_explicit_flags_do_not_inherit_future_annotations_or_optimization():
    value = sources(
        source=b"def target(value: SomeType):\n    'docstring'\n    assert value\n    return value\n"
    )
    result = compile_sources(value)
    direct = compile(
        value.modules[0].source_bytes,
        "/opt/aep/gateway/python/ai_support/selected.py",
        "exec",
        dont_inherit=True,
        optimize=0,
    )
    assert canonicalize_code_object(direct) in {row.canonical_code for row in result.code_records}
    assert canonicalize_code_object(direct) != canonicalize_code_object(
        compile(
            value.modules[0].source_bytes, direct.co_filename, "exec", dont_inherit=True, optimize=2
        )
    )


def test_disk_and_loaded_metadata_do_not_change_retained_expectations(tmp_path, monkeypatch):
    value = sources()
    before = compile_sources(value)
    target = tmp_path / "ai_support" / "selected.py"
    target.parent.mkdir()
    target.write_text("raise RuntimeError('mutable target')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sys.modules, "ai_support.selected", object())
    assert compile_sources(value) == before
    renamed = plan(
        modules=[{"module_name": "ai_support.renamed", "member_path": "ai_support/renamed.py"}],
        root_bindings=[],
    )
    other = compile_sources(
        sources(selection=renamed, extra={"ai_support/renamed.py": value.modules[0].source_bytes})
    )
    assert {r.canonical_code_sha256 for r in before.code_records}.isdisjoint(
        {r.canonical_code_sha256 for r in other.code_records}
    )


def test_actual_compiler_metadata_and_false_authority_are_separate_from_declared_trust():
    value = sources()
    result = compile_sources(value)
    assert result.python_version == platform.python_version()
    assert result.cache_tag == sys.implementation.cache_tag
    assert result.compiler_platform == sys.platform + "/" + platform.machine()
    assert result.compiler_soabi == sysconfig.get_config_var("SOABI")
    assert result.manifest_sha256 == value.manifest_sha256
    assert result.plan_sha256 == value.plan_sha256
    assert result.trusted_base_sha256 == "a" * 64
    assert (
        result.authority_granted
        is result.complete_bindings
        is result.compatibility_qualified
        is result.qualified_for_runtime
        is False
    )
    assert not hasattr(result, "bindings")


@pytest.mark.parametrize(
    "field",
    [
        "manifest_sha256",
        "application_wheel_sha256",
        "plan_sha256",
        "runtime_lock_sha256",
        "trusted_base_sha256",
    ],
)
def test_changed_capture_digests_fail(field):
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(dataclasses.replace(sources(), **{field: "b" * 64}))


@pytest.mark.parametrize(
    "field", ["manifest_bytes", "wheel_bytes", "plan_bytes", "runtime_lock_bytes"]
)
def test_changed_original_bytes_fail(field):
    value = sources()
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(dataclasses.replace(value, **{field: getattr(value, field) + b"\n"}))


@pytest.mark.parametrize(
    "change",
    [
        {"source_bytes": b"changed = 1\n"},
        {"source_sha256": "c" * 64},
        {"member_path": "ai_support/other.py"},
        {"module_name": "ai_support.other"},
    ],
)
def test_source_and_path_joins_fail(change):
    value = sources()
    altered = dataclasses.replace(value.modules[0], **change)
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(dataclasses.replace(value, modules=(altered,)))


def test_hostile_objects_are_rejected_before_custom_hooks():
    class Hostile:
        def __eq__(self, other):
            pytest.fail("custom equality invoked")

        def __len__(self):
            pytest.fail("custom length invoked")

    value = sources()
    for changed in (
        Hostile(),
        dataclasses.replace(value, modules=Hostile()),
        dataclasses.replace(value, root_bindings=((Hostile(), "target"),)),
        dataclasses.replace(value, wheel_bytes=Hostile()),
        dataclasses.replace(
            value, modules=(dataclasses.replace(value.modules[0], source_bytes=Hostile()),)
        ),
    ):
        with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
            compile_sources(changed)


@pytest.mark.parametrize(
    "source",
    [
        b"invalid syntax !!!\n",
        b"# coding: unknown-codec\nx=1\n",
        b"x='\xff'\n",
        b"x=1\x00\n",
        b"value = 1e999\n",
    ],
)
def test_invalid_encoding_syntax_and_unsupported_constants_fail_sanitized(source):
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(sources(source=source))


def test_declared_python_version_must_match_actual_compiler():
    version = "3.12.0" if platform.python_version() != "3.12.0" else "3.12.1"
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(sources(selection=plan(python_version=version)))


@pytest.mark.parametrize(
    "name, version, tag",
    [
        ("pypy", (3, 12), "cpython-312"),
        ("cpython", (3, 13), "cpython-312"),
        ("cpython", (3, 12), "other-tag"),
    ],
)
def test_actual_implementation_minor_and_cache_tag_must_match(monkeypatch, name, version, tag):
    value = sources()
    monkeypatch.setattr(
        c,
        "sys",
        SimpleNamespace(
            version_info=version, implementation=SimpleNamespace(name=name, cache_tag=tag)
        ),
    )
    with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
        compile_sources(value)


def test_declared_source_encoding_and_deep_constant_index_paths_are_preserved():
    value = sources(
        source=b"# coding: latin-1\ndef outer():\n    def inner():\n        return '\xe9'\n    return inner\n"
    )
    result = compile_sources(value)
    assert len(result.code_records) == 3
    nested_id = "code:" + sha(
        canonical_json({"module_name": "ai_support.selected", "const_index_path": [0, 1]})
    )
    nested = next(row for row in result.code_records if row.code_id == nested_id)
    assert "é" in nested.canonical_code.decode()
    assert nested.source_sha256 == sha(value.modules[0].source_bytes)


def test_record_and_aggregate_code_bounds(monkeypatch):
    value = sources()
    for name, limit in (("CODE_RECORD_LIMIT", 1), ("CLOSURE_LIMIT", 1)):
        with monkeypatch.context() as patch:
            patch.setattr(c, name, limit)
            with pytest.raises(ValueError, match="^gateway_expected_code_input$"):
                compile_sources(value)


def test_cancellation_before_after_compile_and_during_traversal(monkeypatch):
    value = sources()
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        c.compile_expected_codes(value, cancel_event=event)
    event.clear()

    def stopping_compile(*args, **kwargs):
        result = compile(*args, **kwargs)
        event.set()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(c, "compile", stopping_compile, raising=False)
        with pytest.raises(RuntimeError, match="^verification_cancelled$"):
            c.compile_expected_codes(value, cancel_event=event)
    event.clear()

    def stopping_canonicalize(code):
        result = canonicalize_code_object(code)
        event.set()
        return result

    monkeypatch.setattr(c, "canonicalize_code_object", stopping_canonicalize)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        c.compile_expected_codes(value, cancel_event=event)
