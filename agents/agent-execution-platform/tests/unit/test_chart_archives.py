"""Chart structure and finite-resource checks, with no extraction or runtime proof."""

import gzip
import io
import tarfile
import time
import traceback

import pytest

from ai_support import chart_archives

ARTIFACT = {"name": "example", "version": "1.2.3", "origin": "first_party"}
METADATA = b"apiVersion: v2\nname: example\nversion: 1.2.3\n"


def tar_bytes(metadata=METADATA, entries=()):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data, kind in [("example/Chart.yaml", metadata, tarfile.REGTYPE), *entries]:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            entry.size = len(data)
            if kind in {tarfile.SYMTYPE, tarfile.LNKTYPE}:
                entry.linkname = "../../outside"
            archive.addfile(entry, io.BytesIO(data))
    return stream.getvalue()


def inspect(raw=None, artifact=ARTIFACT):
    inspector = chart_archives.ChartInspector(time.monotonic() + 120)
    inspector.inspect(gzip.compress(tar_bytes(), mtime=0) if raw is None else raw, artifact)
    return inspector


def test_valid_chart_inspection_never_extracts(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("chart inspection attempted filesystem extraction")

    monkeypatch.setattr(tarfile.TarFile, "extract", forbidden)
    monkeypatch.setattr(tarfile.TarFile, "extractall", forbidden)
    result = inspect()
    assert result.expanded == len(tar_bytes())


@pytest.mark.parametrize(
    "case",
    [
        "gzip_truncated",
        "gzip_tail",
        "gzip_concatenated",
        "tar_concatenated",
        "tar_tail",
        "partial_padding_block",
        "tar_truncated",
        "no_end_blocks",
        "one_end_block",
        "checksum",
        "padding",
    ],
)
def test_complete_single_stream_and_archive_required(case):
    data = tar_bytes()
    if case.startswith("gzip"):
        raw = gzip.compress(data, mtime=0)
        raw = {
            "gzip_truncated": raw[:-4],
            "gzip_tail": raw + b"extra",
            "gzip_concatenated": raw + gzip.compress(b"hidden", mtime=0),
        }[case]
    else:
        if case == "tar_concatenated":
            data += data
        elif case == "tar_tail":
            data += b"hidden"
        elif case == "partial_padding_block":
            data += b"\x00"
        elif case == "tar_truncated":
            data = data[: 512 + len(METADATA) - 1]
        elif case == "no_end_blocks":
            data = data[:1024]
        elif case == "one_end_block":
            data = data[:1536]
        elif case == "checksum":
            data = b"x" + data[1:]
        else:
            offset = 512 + len(METADATA)
            data = data[:offset] + b"x" + data[offset + 1 :]
        raw = gzip.compress(data, mtime=0)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect(raw)


@pytest.mark.parametrize(
    "entries",
    [
        [("../outside", b"x", tarfile.REGTYPE)],
        [("/absolute", b"x", tarfile.REGTYPE)],
        [("example/../outside", b"x", tarfile.REGTYPE)],
        [("example//file", b"x", tarfile.REGTYPE)],
        [("example/./file", b"x", tarfile.REGTYPE)],
        [("example\\file", b"x", tarfile.REGTYPE)],
        [("other/file", b"x", tarfile.REGTYPE)],
        [("example/Chart.yaml", METADATA, tarfile.REGTYPE)],
        [("example/dir", b"x", tarfile.REGTYPE), ("example/dir/file", b"x", tarfile.REGTYPE)],
        [("example/dir/file", b"x", tarfile.REGTYPE), ("example/dir", b"x", tarfile.REGTYPE)],
        [("example/dir", b"x", tarfile.DIRTYPE)],
        *[
            [("example/special", b"", kind)]
            for kind in (
                tarfile.SYMTYPE,
                tarfile.LNKTYPE,
                tarfile.FIFOTYPE,
                tarfile.CHRTYPE,
                tarfile.GNUTYPE_SPARSE,
                tarfile.XHDTYPE,
                tarfile.GNUTYPE_LONGNAME,
            )
        ],
    ],
)
def test_member_identity_types_and_collisions_reject(entries):
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect(gzip.compress(tar_bytes(entries=entries), mtime=0))


@pytest.mark.parametrize(
    "metadata",
    [
        b"",
        b"- example\n",
        METADATA.replace(b"name: example", b"name: wrong"),
        METADATA.replace(b"version: 1.2.3", b"version: 1.2.4"),
        METADATA.replace(b"apiVersion: v2", b"apiVersion: v1"),
        METADATA.replace(b"version: 1.2.3", b"version: null"),
        METADATA.replace(b"version: 1.2.3", b"version: [1.2.3]"),
        METADATA + b"name: example\n",
        METADATA + b"nested: {key: one, key: two}\n",
        METADATA + b"1: value\n",
        METADATA + b"nested: &ref {key: one}\ncopy: *ref\n",
        METADATA + b"nested: {<<: {key: one}}\n",
        METADATA + b"object: !!python/object:builtins.object {}\n",
        METADATA + b"---\n" + METADATA,
        METADATA + b"broken: [\n",
        METADATA + b"bad: \xff\n",
    ],
)
def test_metadata_identity_and_unsafe_yaml_reject(metadata):
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect(gzip.compress(tar_bytes(metadata), mtime=0))


def test_upstream_v1_chart_is_not_given_first_party_api_policy():
    inspect(
        gzip.compress(tar_bytes(METADATA.replace(b"v2", b"v1")), mtime=0),
        {**ARTIFACT, "origin": "upstream"},
    )


@pytest.mark.parametrize(
    "limit", ["MAX_COMPRESSED", "_MAX_EXPANDED", "_MAX_TOTAL", "_MAX_YAML", "_MAX_EVENTS"]
)
def test_finite_limits_reject(limit, monkeypatch):
    monkeypatch.setattr(chart_archives, limit, 1)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect()


def test_member_and_yaml_depth_limits(monkeypatch):
    monkeypatch.setattr(chart_archives, "_MAX_MEMBERS", 1)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect(gzip.compress(tar_bytes(entries=[("example/values.yaml", b"{}", tarfile.REGTYPE)])))
    monkeypatch.setattr(chart_archives, "_MAX_DEPTH", 2)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspect(gzip.compress(tar_bytes(METADATA + b"nested: [[[value]]]\n")))


def test_expansion_budget_is_cumulative_and_accepts_exact_limit(monkeypatch):
    data = tar_bytes()
    raw = gzip.compress(data)
    monkeypatch.setattr(chart_archives, "_MAX_EXPANDED", len(data))
    monkeypatch.setattr(chart_archives, "_MAX_TOTAL", 2 * len(data) - 1)
    inspector = inspect(raw)
    with pytest.raises(ValueError, match="payload_chart_structure"):
        inspector.inspect(raw, ARTIFACT)


def test_shared_deadline_is_enforced_inside_inspection(monkeypatch):
    values = iter([0, 0, 121])
    monkeypatch.setattr(chart_archives.time, "monotonic", lambda: next(values, 121))
    with pytest.raises(ValueError, match="payload_deadline"):
        chart_archives.ChartInspector(120).inspect(gzip.compress(tar_bytes()), ARTIFACT)


def test_parser_diagnostics_do_not_include_archive_content():
    content = METADATA + b"broken: [private-fixture-marker\n"
    with pytest.raises(ValueError) as failure:
        inspect(gzip.compress(tar_bytes(content)))
    assert "private-fixture-marker" not in "".join(traceback.format_exception(failure.value))
