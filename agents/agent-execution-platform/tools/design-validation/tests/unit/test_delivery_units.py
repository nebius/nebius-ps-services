"""Structural coverage from captured bytes, independent of delivery-status claims."""

import hashlib
import json

import pytest

from aep_design_validation import snapshot
from aep_design_validation.delivery_units import document_units
from aep_design_validation.snapshot import InvalidInput


def expected(locator, kind, value_bytes):
    return {
        "locator": locator,
        "kind": kind,
        "sha256": hashlib.sha256(value_bytes).hexdigest(),
    }


def test_json_covers_metadata_arrays_and_empty_containers_with_exact_pointers():
    raw = b'{"z":[],"a/b":{"~name":[true,null,{},[]]},"metadata":{"version":2},"":0}'
    assert document_units("contracts/example.json", raw) == [
        expected("/", "scalar", b"0"),
        expected("/a~1b/~0name/0", "scalar", b"true"),
        expected("/a~1b/~0name/1", "scalar", b"null"),
        expected("/a~1b/~0name/2", "object", b"{}"),
        expected("/a~1b/~0name/3", "array", b"[]"),
        expected("/metadata/version", "scalar", b"2"),
        expected("/z", "array", b"[]"),
    ]


def test_pointer_escapes_are_unambiguous_without_uri_encoding_or_unicode_normalization():
    raw = '{"~1":1,"/":2,"é":3,"é":4,"%2F":5}'.encode()
    assert document_units("example.json", raw) == [
        expected("/%2F", "scalar", b"5"),
        expected("/~1", "scalar", b"2"),
        expected("/é", "scalar", b"4"),
        expected("/~01", "scalar", b"1"),
        expected("/é", "scalar", b"3"),
    ]


@pytest.mark.parametrize(
    ("raw", "kind", "canonical"),
    [
        (b" {} ", "object", b"{}"),
        (b"[]", "array", b"[]"),
        (b"null", "scalar", b"null"),
        (b"false", "scalar", b"false"),
        (b"42", "scalar", b"42"),
        (b"1e2", "scalar", b"100.0"),
        (b'"caf\\u00e9"', "scalar", '"café"'.encode()),
    ],
)
def test_root_values_have_an_empty_pointer_and_canonical_value_hash(raw, kind, canonical):
    assert document_units("document.json", raw) == [expected("", kind, canonical)]


def test_reformatting_mapping_order_and_unicode_escapes_do_not_change_units():
    first = b'{"b":{"x":2},"a":"caf\\u00e9"}'
    second = '{\n "a": "café", "b": {"x":2}\n}\n'.encode()
    assert document_units("document.json", first) == document_units("document.json", second)


def test_array_positions_and_every_value_affect_units():
    first = document_units("document.json", b'["a","b"]')
    reordered = document_units("document.json", b'["b","a"]')
    assert [unit["locator"] for unit in first] == ["/0", "/1"]
    assert [unit["sha256"] for unit in first] == [unit["sha256"] for unit in reversed(reordered)]
    assert first != reordered


@pytest.mark.parametrize(
    "raw",
    [
        b'{"x":1,"x":2}',
        b'{"nested":{"x":1,"\\u0078":2}}',
        b"NaN",
        b"Infinity",
        b"-Infinity",
        b"1e400",
        b'{"x":[-1e400]}',
        b'{"x":1,}',
        b"null null",
        b" \n\t",
        b'"\\ud800"',
        b'{"\\ud800":0}',
    ],
)
def test_json_rejects_ambiguous_nonfinite_or_unrepresentable_values(raw):
    with pytest.raises(InvalidInput):
        document_units("document.json", raw)


def test_yaml_covers_all_safe_json_values_and_empty_containers():
    raw = 'z: []\na/b:\n  "~name": [true, null, {}, []]\nmetadata:\n  version: 2\ntext: café\n'.encode()
    assert document_units("document.yaml", raw) == [
        expected("/a~1b/~0name/0", "scalar", b"true"),
        expected("/a~1b/~0name/1", "scalar", b"null"),
        expected("/a~1b/~0name/2", "object", b"{}"),
        expected("/a~1b/~0name/3", "array", b"[]"),
        expected("/metadata/version", "scalar", b"2"),
        expected("/text", "scalar", '"café"'.encode()),
        expected("/z", "array", b"[]"),
    ]


@pytest.mark.parametrize("raw", [b"null\n", b"---\n", b" \n\t", b"# comment\n"])
def test_yaml_empty_document_is_an_explicit_root_null(raw):
    assert document_units("document.yml", raw) == [expected("", "scalar", b"null")]


def test_yaml_aliases_are_represented_at_each_distinct_pointer():
    raw = b"first: &shared\n  nested: [4, {}]\nsecond: *shared\n"
    assert document_units("document.yaml", raw) == [
        expected("/first/nested/0", "scalar", b"4"),
        expected("/first/nested/1", "object", b"{}"),
        expected("/second/nested/0", "scalar", b"4"),
        expected("/second/nested/1", "object", b"{}"),
    ]


def test_yaml_quoted_lookalike_keys_are_never_coerced_or_dropped():
    raw = b'"true": 1\n"1": 2\n"yes": 3\n"on": 4\n"": 5\n'
    assert document_units("document.yaml", raw) == [
        expected("/", "scalar", b"5"),
        expected("/1", "scalar", b"2"),
        expected("/on", "scalar", b"4"),
        expected("/true", "scalar", b"1"),
        expected("/yes", "scalar", b"3"),
    ]


@pytest.mark.parametrize(
    "raw",
    [
        b"a: 1\na: 2\n",
        b'nested: {a: 1, "a": 2}\n',
        b"true: a\n1: b\n",
        b"yes: a\non: b\n",
        b"null: a\n",
        b"? [a, b]\n: value\n",
        b"v: .inf\n",
        b"v: -.inf\n",
        b"v: .nan\n",
        b"v: 2001-01-01\n",
        b"v: !!binary SGVsbG8=\n",
        b"v: !!set {a: null}\n",
        b"v: !!omap [{a: 1}]\n",
        b"v: !unknown value\n",
        b"v: !!python/tuple [1, 2]\n",
        b"v: &cycle [*cycle]\n",
        b"v: &cycle {self: *cycle}\n",
        b"defaults: &base {a: 1}\nrow: {<<: *base, b: 2}\n",
        b"---\na: 1\n---\nb: 2\n",
    ],
)
def test_yaml_rejects_duplicate_coerced_typed_nonfinite_or_cyclic_values(raw):
    with pytest.raises(InvalidInput):
        document_units("document.yaml", raw)


def test_json_and_yaml_share_structural_semantics():
    encoded_json = b'{"metadata":{"enabled":true},"values":[3,null,"text",{},[]]}'
    encoded_yaml = b"values: [3, null, text, {}, []]\nmetadata: {enabled: true}\n"
    assert document_units("document.json", encoded_json) == document_units(
        "document.yaml", encoded_yaml
    )


def test_csv_header_and_ordered_rows_preserve_full_values_including_multiline_fields():
    raw = b'id,name,note\r\n1,A,"line 1\r\nline 2"\r\n1,A,"quote ""inside"""\r\n'
    assert document_units("records.csv", raw) == [
        expected("/header", "header", b'["id","name","note"]'),
        expected("/rows/0", "row", b'["1","A","line 1\\r\\nline 2"]'),
        expected("/rows/1", "row", b'["1","A","quote \\"inside\\""]'),
    ]


def test_csv_repeated_ids_and_identical_rows_have_distinct_positional_units():
    units = document_units("records.csv", b"id,name\n1,A\n1,A\n1,B\n")
    assert [unit["locator"] for unit in units] == ["/header", "/rows/0", "/rows/1", "/rows/2"]
    assert units[1]["sha256"] == units[2]["sha256"] != units[3]["sha256"]


def test_csv_header_only_and_empty_cells_are_preserved():
    assert document_units("records.csv", b"one,two\n") == [
        expected("/header", "header", b'["one","two"]')
    ]
    assert document_units("records.csv", b"one,two\n,\n")[-1] == expected(
        "/rows/0", "row", b'["",""]'
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"\n",
        b"id,id\n1,2\n",
        b'id,"id"\n1,2\n',
        b"id,\n1,2\n",
        b",name\n1,2\n",
        b"id,name\n1\n",
        b"id,name\n1,2,3\n",
        b"id,name\n\n",
        b'id,name\n1,"unterminated\n',
        b'id,name\n1,"quoted"suffix\n',
    ],
)
def test_csv_rejects_invalid_header_shape_rows_and_quoting(raw):
    with pytest.raises(InvalidInput):
        document_units("records.csv", raw)


def test_markdown_uses_shared_block_identity_and_raw_text_without_reparsing(monkeypatch):
    """A boundary double verifies ownership; the real block integration is separate."""
    raw = b"# Topic\r\n\r\nFull text.\r\n"
    calls = []

    def blocks(text):
        calls.append(text)
        return [
            {"anchor": "owned-anchor", "ordinal": 7, "kind": "heading", "text": "# Topic\r\n"},
            {"anchor": "owned-anchor", "ordinal": 8, "kind": "prose", "text": "Full text.\r\n"},
        ]

    monkeypatch.setattr(snapshot, "markdown_blocks", blocks)
    assert document_units("guide.md", raw) == [
        expected("#owned-anchor/block-7", "heading", b"# Topic\r\n"),
        expected("#owned-anchor/block-8", "prose", b"Full text.\r\n"),
    ]
    assert calls == [raw.decode()]


def test_markdown_real_helper_covers_preamble_heading_and_prose_without_line_ending_loss():
    raw = b"Preamble.\r\n\r\n# Topic\r\n\r\nFull text.\r\n"
    assert document_units("guide.md", raw) == [
        expected("#/block-1", "prose", b"Preamble.\r\n"),
        expected("#topic/block-1", "heading", b"# Topic\r\n"),
        expected("#topic/block-2", "prose", b"Full text.\r\n"),
    ]


@pytest.mark.parametrize("raw", [b" \n\t\r\n", b"\n\n"])
def test_markdown_without_blocks_still_has_an_explicit_file_unit(raw):
    assert document_units("guide.md", raw) == [expected("$file", "empty", raw)]


@pytest.mark.parametrize("suffix", ["json", "yaml", "yml", "csv", "md", "markdown"])
def test_known_text_formats_require_strict_utf8(suffix):
    with pytest.raises(InvalidInput):
        document_units("document." + suffix, b"\xff")


@pytest.mark.parametrize("suffix", ["json", "yaml", "csv", "md", "unknown", ""])
def test_raw_empty_files_are_never_silently_omitted(suffix):
    assert document_units("document." + suffix, b"") == [expected("$file", "empty", b"")]


def test_unknown_format_is_opaque_and_does_not_decode_or_parse_its_bytes():
    raw = b'\xff{"not": "valid"}\x00'
    assert document_units("document.bin", raw) == [expected("$file", "opaque", raw)]


def test_output_rows_have_only_the_three_contract_fields_and_are_fresh_each_call():
    raw = b'{"id":1,"name":"value"}'
    first = document_units("document.json", raw)
    assert all(set(unit) == {"locator", "kind", "sha256"} for unit in first)
    assert all(type(value) is str for unit in first for value in unit.values())
    first[0]["sha256"] = "changed"
    assert document_units("document.json", raw) == [
        expected("/id", "scalar", b"1"),
        expected("/name", "scalar", b'"value"'),
    ]


def test_structural_hashes_do_not_depend_on_the_file_name():
    raw = json.dumps({"value": "retained"}).encode()
    assert document_units("first.json", raw) == document_units("moved/second.JSON", raw)


def test_yaml_alias_expansion_has_a_finite_work_budget(monkeypatch):
    from aep_design_validation import delivery_units

    monkeypatch.setattr(delivery_units, "MAX_YAML_NODES", 16)
    with pytest.raises(InvalidInput, match="finite budget"):
        document_units("small.yaml", b"a: &a [x, x]\nb: &b [*a, *a]\nc: [*b, *b]\n")


def test_yaml_nesting_has_a_finite_depth_budget(monkeypatch):
    from aep_design_validation import delivery_units

    monkeypatch.setattr(delivery_units, "MAX_YAML_DEPTH", 2)
    with pytest.raises(InvalidInput, match="finite budget"):
        document_units("small.yaml", b"a: {b: {c: {d: value}}}\n")
