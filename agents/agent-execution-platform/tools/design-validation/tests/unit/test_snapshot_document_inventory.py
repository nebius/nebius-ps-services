"""Complete document evidence and deterministic static Markdown unit boundaries."""

import hashlib
from collections import Counter

import pytest

from aep_design_validation.snapshot import (
    DEPLOYMENT_MODULES,
    InvalidInput,
    Snapshot,
    markdown_blocks,
    markdown_headings,
    markdown_sections,
)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    files = {
        "docs/contracts/openapi.json": b"{}",
        "docs/current.md": b"# Current\n",
        "tools/design-validation/source.py": b"# validator\n",
        **dict.fromkeys(DEPLOYMENT_MODULES, b"# captured first-party input\n"),
    }
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def test_complete_documents_are_distinct_from_active_validation_inputs(project):
    historical = {
        "docs/design-extractions/retained/source/contracts/broken.json": b"not current JSON",
        "docs/.hidden.md": b"# Hidden\n",
        "docs/.private/blob.bin": b"\x00\xff",
        "docs/build/record.txt": b"retained build document",
        "docs/dist/record.json": b"not current JSON either",
        "docs/__pycache__/record.pyc": b"retained bytes",
        "docs/_version.py": b"historical version",
        "docs/example.egg-info/PKG-INFO": b"historical metadata",
    }
    for name, data in historical.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    ignored_tool = project / "tools/design-validation/.cache"
    ignored_tool.write_bytes(b"excluded tool cache")

    snapshot = Snapshot(project)

    assert snapshot.documents == {
        "docs/contracts/openapi.json": b"{}",
        "docs/current.md": b"# Current\n",
        **historical,
    }
    assert set(snapshot.data) == {
        "docs/contracts/openapi.json",
        "docs/current.md",
        "tools/design-validation/source.py",
        *DEPLOYMENT_MODULES,
    }
    assert snapshot.json == {"docs/contracts/openapi.json": {}}
    assert snapshot.data["docs/current.md"] is snapshot.documents["docs/current.md"]
    assert snapshot.hashes() == {
        name: hashlib.sha256(data).hexdigest()
        for name, data in (snapshot.documents | snapshot.data).items()
    }
    assert "tools/design-validation/.cache" not in snapshot.hashes()
    snapshot.unchanged()


@pytest.mark.parametrize(
    "relative",
    ["docs/new.md", "docs/.hidden/new.txt", "docs/design-extractions/old/new.json"],
)
def test_new_document_cannot_be_omitted_from_frozen_inventory(project, relative):
    snapshot = Snapshot(project)
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    with pytest.raises(InvalidInput, match="inventory changed"):
        snapshot.unchanged()


@pytest.mark.parametrize("operation", ["delete", "mutate"])
@pytest.mark.parametrize(
    "relative", ["docs/current.md", "docs/.hidden.txt", "docs/design-extractions/old/data.json"]
)
def test_document_deletion_or_byte_drift_rejects(project, relative, operation):
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"original")
    snapshot = Snapshot(project)
    if operation == "delete":
        path.unlink()
    else:
        path.write_bytes(b"mutated!")
    with pytest.raises(InvalidInput, match="changed"):
        snapshot.unchanged()


@pytest.mark.parametrize(
    "relative", ["docs/link", "docs/.hidden/link", "docs/design-extractions/link"]
)
@pytest.mark.parametrize("target_kind", ["file", "directory", "missing"])
def test_all_document_symlinks_reject_even_in_excluded_active_paths(
    project, tmp_path, relative, target_kind
):
    outside = tmp_path / "outside"
    if target_kind == "file":
        outside.write_bytes(b"must not be captured")
    elif target_kind == "directory":
        outside.mkdir()
        (outside / "payload.md").write_bytes(b"must not be captured")
    link = project / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside, target_is_directory=target_kind == "directory")
    with pytest.raises(InvalidInput, match="Symlink"):
        Snapshot(project)


def test_document_root_symlink_rejects(project):
    (project / "docs").rename(project / "retained-docs")
    (project / "docs").symlink_to(project / "retained-docs", target_is_directory=True)
    with pytest.raises(InvalidInput, match="Symlink"):
        Snapshot(project)


def test_symlink_added_after_capture_rejects(project, tmp_path):
    snapshot = Snapshot(project)
    (project / "docs/.hidden-link").symlink_to(tmp_path / "missing")
    with pytest.raises(InvalidInput, match="Symlink"):
        snapshot.unchanged()


def test_sections_have_inclusive_nested_spans_and_ancestor_anchors():
    text = "# Main\n## Child\nbody\n### Leaf\ntext\n## Next\n# Final\n"
    assert markdown_sections(text) == [
        {"level": 1, "anchor": "main", "line_start": 1, "line_end": 6, "ancestors": []},
        {"level": 2, "anchor": "child", "line_start": 2, "line_end": 5, "ancestors": ["main"]},
        {
            "level": 3,
            "anchor": "leaf",
            "line_start": 4,
            "line_end": 5,
            "ancestors": ["main", "child"],
        },
        {"level": 2, "anchor": "next", "line_start": 6, "line_end": 6, "ancestors": ["main"]},
        {"level": 1, "anchor": "final", "line_start": 7, "line_end": 7, "ancestors": []},
    ]


def test_duplicate_and_literal_suffix_headings_have_unique_anchors():
    text = "# A\n# A\n# A-1\n# A\n# A-1\n"
    expected = ["a", "a-1", "a-1-1", "a-2", "a-1-2"]
    assert markdown_headings(text) == (set(expected), [(1, anchor) for anchor in expected])
    assert [row["anchor"] for row in markdown_sections(text)] == expected


def test_existing_label_normalization_and_explicit_html_anchors_are_retained():
    text = (
        "## A *bold* `name` <em>ok</em> #\n"
        '<a id="Kept"></a> <a name=other></a>\n'
        "<a\n name='multiline'></a>\n"
        '<a data-id="not-an-id"></a>\n'
        "<a title=\"id='not-an-attribute-either'\"></a>\n"
        'plain id="not-an-attribute"\n'
    )
    assert markdown_headings(text) == (
        {"a-bold-name-ok", "Kept", "other", "multiline"},
        [(2, "a-bold-name-ok")],
    )


@pytest.mark.parametrize("fence", ["```", "~~~~", "````"])
def test_fenced_headings_and_html_ids_are_not_navigation(fence):
    text = f'# Real\n{fence}\n## Fake\n<a id="fake"></a>\n{fence}\n## Next\n'
    assert markdown_headings(text) == ({"real", "next"}, [(1, "real"), (2, "next")])
    assert [row["line_start"] for row in markdown_sections(text)] == [1, 6]


def test_fence_closer_must_match_character_and_minimum_length():
    text = "````python\n```\n# Still code\n~~~~\n# Also code\n````\n# Visible\n"
    assert markdown_headings(text) == ({"visible"}, [(1, "visible")])
    assert markdown_blocks(text)[0]["text"] == text[: text.index("# Visible")]


def test_unclosed_fence_and_comments_hide_fake_headings():
    text = (
        "<!--\n# Hidden\n<a id='hidden'></a>\n-->\n"
        "# Real <!-- invisible label -->\n"
        "~~~\n# Never a heading\n"
    )
    assert markdown_headings(text) == ({"real"}, [(1, "real")])
    assert [row["kind"] for row in markdown_blocks(text)] == ["comment", "heading", "fenced_code"]


def test_adjacent_fenced_blocks_remain_separate_units():
    text = "```\nfirst\n```\n~~~\nsecond\n~~~\n"
    blocks = markdown_blocks(text)
    assert [row["kind"] for row in blocks] == ["fenced_code", "fenced_code"]
    assert [row["ordinal"] for row in blocks] == [1, 2]
    assert [(row["line_start"], row["line_end"]) for row in blocks] == [(1, 3), (4, 6)]


def test_blocks_cover_each_nonblank_line_once_with_raw_text_and_per_anchor_ordinals():
    text = (
        "preamble\n\n# Main\nparagraph\ncontinued\n\n"
        "- one\n  continuation\n- two\n\n"
        "| a | b |\n| --- | :---: |\n| 1 | 2 |\n\n"
        "```text\n# Fake\n\n```\n<!--\n# Hidden\n-->\n## Child\ntail\n"
    )
    blocks = markdown_blocks(text)
    assert [(row["anchor"], row["ordinal"], row["kind"]) for row in blocks] == [
        ("", 1, "prose"),
        ("main", 1, "heading"),
        ("main", 2, "prose"),
        ("main", 3, "list"),
        ("main", 4, "table"),
        ("main", 5, "fenced_code"),
        ("main", 6, "comment"),
        ("child", 1, "heading"),
        ("child", 2, "prose"),
    ]
    lines = text.splitlines(keepends=True)
    coverage = Counter()
    for block in blocks:
        start, end = block["line_start"], block["line_end"]
        assert block["text"] == "".join(lines[start - 1 : end])
        coverage.update(range(start, end + 1))
    assert all(count == 1 for count in coverage.values())
    assert {line for line, raw in enumerate(lines, 1) if raw.strip()} <= set(coverage)
    assert markdown_blocks(text) == blocks


def test_non_table_pipe_prose_and_inline_comments_preserve_bytes():
    text = "alpha | beta\r\nnext <!-- hidden --> word\r\n\r\n# End"
    assert markdown_blocks(text) == [
        {
            "anchor": "",
            "ordinal": 1,
            "kind": "prose",
            "line_start": 1,
            "line_end": 2,
            "text": "alpha | beta\r\nnext <!-- hidden --> word\r\n",
        },
        {
            "anchor": "end",
            "ordinal": 1,
            "kind": "heading",
            "line_start": 4,
            "line_end": 4,
            "text": "# End",
        },
    ]


@pytest.mark.parametrize("text", ["", "\n \t\n"])
def test_blank_document_has_no_sections_anchors_or_units(text):
    assert markdown_sections(text) == []
    assert markdown_headings(text) == (set(), [])
    assert markdown_blocks(text) == []
