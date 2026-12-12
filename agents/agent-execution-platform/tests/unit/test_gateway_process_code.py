"""Code declarations preserve meaningful differences without target execution."""

import base64
import hashlib
import math
import types

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_gateway import process_code as c


def code(source="answer = 7\n", filename="package/module.py"):
    return compile(source, filename, "exec")


def test_code_round_trip_preserves_exact_declared_fields():
    original = code(
        "def outer(a, /, *args, kw=3):\n    x = 1\n    def inner():\n        return a + x\n    return inner\n"
    )
    raw = c.canonicalize_code_object(original)
    result = c._code_record(raw)
    assert result["format"] == "aep.cpython312-code.v1"
    assert c._unblob(result["code_bytes"], c.CODE_LIMIT) == original.co_code
    assert c._unblob(result["linetable"], c.CODE_LIMIT) == original.co_linetable
    assert c._unblob(result["exceptiontable"], c.CODE_LIMIT) == original.co_exceptiontable
    assert result["filename"] == original.co_filename
    assert result["firstlineno"] == original.co_firstlineno
    assert canonical_json(result) == raw
    assert any(item["tag"] == "code" for item in result["consts"])


@pytest.mark.parametrize(
    "change",
    [
        {"co_consts": (8, None)},
        {"co_names": ("changed",)},
        {"co_filename": "other/module.py"},
        {"co_firstlineno": 101},
        {"co_name": "different"},
        {"co_qualname": "module.different"},
        {"co_linetable": b""},
        {"co_exceptiontable": b"\x80\x01\x00\x00"},
        {"co_code": b"\x97\x00\x64\x01\x53\x00"},
    ],
)
def test_changed_code_components_have_different_fingerprints(change):
    original = code()
    changed = original.replace(**change)
    assert c.canonicalize_code_object(original) != c.canonicalize_code_object(changed)


def test_constant_tagging_preserves_types_negative_zero_and_original_bytes():
    values = (
        None,
        Ellipsis,
        True,
        False,
        1,
        -(2**4095),
        0.0,
        -0.0,
        2 + 3j,
        "\ufeffa\r\nb",
        b"\x00\xff",
        (1, "x"),
        frozenset((1, "x")),
    )
    raw = c.canonicalize_code_object(code().replace(co_consts=values))
    items = c._code_record(raw)["consts"]
    assert [v["tag"] for v in items] == [
        "none",
        "ellipsis",
        "bool",
        "bool",
        "int",
        "int",
        "float",
        "float",
        "complex",
        "str",
        "bytes",
        "tuple",
        "frozenset",
    ]
    assert items[6]["value"] == "0000000000000000"
    assert items[7]["value"] == "8000000000000000"
    assert items[9]["value"] == "\ufeffa\r\nb"
    assert c._unblob(items[10]["value"], c.CONSTANT_LIMIT) == b"\x00\xff"
    encoded = [canonical_json(x) for x in items[-1]["items"]]
    assert encoded == sorted(encoded)


@pytest.mark.parametrize(
    "constant",
    [
        float("nan"),
        float("inf"),
        -float("inf"),
        complex(1, math.inf),
        2**4096,
        [],
        {},
        set(),
        bytearray(b"x"),
    ],
)
def test_unsupported_constants_refuse_without_execution(constant):
    with pytest.raises(ValueError, match="^gateway_process_input$"):
        c.canonicalize_code_object(code().replace(co_consts=(constant,)))


def test_exact_type_checks_do_not_invoke_hostile_hooks():
    calls = []

    class Hostile(str):
        def __hash__(self):
            calls.append("hash")
            return 1

        def __eq__(self, other):
            calls.append("eq")
            return False

        def encode(self, *args, **kwargs):
            calls.append("encode")
            raise AssertionError

        def __repr__(self):
            calls.append("repr")
            raise AssertionError

    value = Hostile("hidden")
    for item in (value, (value,), frozenset((value,))):
        calls.clear()
        with pytest.raises(ValueError, match="^gateway_process_input$"):
            c.canonicalize_code_object(code().replace(co_consts=(item,)))
        assert calls == []
    with pytest.raises(ValueError):
        c.canonicalize_code_object(value)
    assert calls == []


@pytest.mark.parametrize(
    "constant",
    [
        "x" * (c.CONSTANT_LIMIT + 1),
        b"x" * (c.CONSTANT_LIMIT + 1),
        "é" * (c.CONSTANT_LIMIT // 2 + 1),
        "\ud800",
    ],
)
def test_constant_size_and_unicode_bounds(constant):
    with pytest.raises(ValueError, match="^gateway_process_input$"):
        c.canonicalize_code_object(code().replace(co_consts=(constant,)))


def test_repeated_aliases_charge_every_expansion_before_base64(monkeypatch):
    leaf = b"x" * c.CONSTANT_LIMIT
    actual = c.base64.b64encode
    calls = []

    def observe(raw):
        calls.append(len(raw))
        return actual(raw)

    monkeypatch.setattr(c.base64, "b64encode", observe)
    with pytest.raises(ValueError):
        c.canonicalize_code_object(code().replace(co_consts=(leaf,) * 10000))
    # The output budget rejects while still bounded, before encoding every alias.
    assert calls.count(len(leaf)) < 7


def test_deep_alias_tree_refuses_without_expanding_it():
    value = "x"
    for _ in range(80):
        value = (value, value)
    with pytest.raises(ValueError):
        # Exercise capture directly: CodeType construction itself recursively
        # interns tuple constants before our API can inspect the code object.
        c._tag(value, c._Budget(c.CODE_LIMIT), 0)
    value = "x"
    for _ in range(80):
        value = (value,)
    with pytest.raises(ValueError):
        c.canonicalize_code_object(code().replace(co_consts=(value,)))


@pytest.mark.parametrize(
    "bad",
    [
        b'{"x":1,"x":2}',
        b'{"x":1.0}',
        b'{"x":NaN}',
        b'{ "x":1}',
        b'{"x":"\xff"}',
        b"[" * 10000 + b"]" * 10000,
    ],
)
def test_raw_json_is_strict_and_bounded(bad):
    with pytest.raises(ValueError, match="^gateway_process_input$"):
        c._parse(bad, c.CODE_LIMIT)


def test_code_decoder_refuses_forged_byte_hash_and_noncanonical_constant():
    value = strict_json(c.canonicalize_code_object(code()))
    value["code_bytes"]["sha256"] = "f" * 64
    with pytest.raises(ValueError):
        c._code_record(canonical_json(value))
    value = strict_json(c.canonicalize_code_object(code()))
    value["consts"] = [{"tag": "int", "value": "-0"}]
    with pytest.raises(ValueError):
        c._code_record(canonical_json(value))


@pytest.mark.parametrize(
    "tagged",
    [
        {"tag": "float", "value": "7ff0000000000000"},
        {"tag": "int", "value": "01"},
        {"tag": "bool", "value": 1},
        {"tag": "none", "value": None},
        {"tag": "unknown"},
        {"tag": "frozenset", "items": [{"tag": "int", "value": "1"}] * 2},
    ],
)
def test_malformed_tagged_values_refuse(tagged):
    with pytest.raises(ValueError):
        c._value_record(canonical_json(tagged))


def test_noncanonical_base64_is_not_accepted_even_with_matching_payload_hash():
    raw = b"x"
    normal = base64.b64encode(raw).decode()
    assert normal == "eA=="
    forged = {"encoding": "base64", "sha256": hashlib.sha256(raw).hexdigest(), "data": "eB=="}
    with pytest.raises(ValueError):
        c._unblob(forged, 10)


def test_code_format_has_no_execution_or_reconstruction_path():
    value = code("raise RuntimeError('must not run')\n")
    raw = c.canonicalize_code_object(value)
    assert type(raw) is bytes
    assert not isinstance(c._code_record(raw), types.CodeType)
