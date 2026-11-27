"""Synthetic regressions for bytes beyond TAR member and compression boundaries."""

from __future__ import annotations

import bz2
import gzip
import io
import json
import lzma
import tarfile

import pytest

from ai_support.boundaries import check

WRAPPERS = [
    ("tar", bytes),
    ("tar.gz", gzip.compress),
    ("tar.bz2", bz2.compress),
    ("tar.xz", lzma.compress),
]


def tar_bytes(*members, format=tarfile.PAX_FORMAT):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=format) as archive:
        for name, content in members:
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


def inspect(tmp_path, data, suffix="tar", **values):
    path = tmp_path / ("input." + suffix)
    path.write_bytes(data)
    report = check(
        {
            "schema": "aep/boundary-request-v1",
            "operation": "scan",
            "root": str(path),
            "mode": "public",
            **values,
        }
    )
    assert path.read_bytes() == data
    assert list(tmp_path.iterdir()) == [path]
    return report


@pytest.mark.parametrize("suffix,wrap", WRAPPERS)
@pytest.mark.parametrize("remainder", ["text", "archive", "invalid-block"])
def test_tar_nonpadding_remainder_is_rejected_and_redacted(tmp_path, suffix, wrap, remainder):
    marker = "synthetic-private-trailing-content"
    prefix = tar_bytes(("safe.txt", b"safe"))
    if remainder == "text":
        data = prefix + marker.encode()
    elif remainder == "archive":
        data = prefix + tar_bytes(("hidden.txt", marker.encode()))
    else:
        # An invalid header before the terminator must not truncate inspection.
        data = prefix[:1024] + b"invalid header".ljust(512, b"!") + prefix
    report = inspect(tmp_path, wrap(data), suffix, private_identifiers=[marker])
    assert report["ok"] is False
    assert report["findings"][0]["code"] == "BOUNDARY_UNINSPECTABLE"
    assert marker not in json.dumps(report)


@pytest.mark.parametrize("suffix,wrap", WRAPPERS[1:])
def test_compressed_tar_raw_trailing_bytes_are_rejected(tmp_path, suffix, wrap):
    marker = "synthetic-uninspected-compression-tail"
    data = wrap(tar_bytes(("safe.txt", b"safe"))) + marker.encode()
    report = inspect(tmp_path, data, suffix, private_identifiers=[marker])
    assert report["ok"] is False
    assert report["findings"][0]["code"] == "BOUNDARY_UNINSPECTABLE"
    assert marker not in json.dumps(report)


def test_bzip2_extra_stream_is_rejected(tmp_path):
    first = bz2.compress(tar_bytes(("safe.txt", b"safe")))
    second = bz2.compress(tar_bytes(("hidden.txt", b"synthetic remainder")))
    report = inspect(tmp_path, first + second, "tar.bz2")
    assert report["ok"] is False
    assert report["findings"][0]["code"] == "BOUNDARY_UNINSPECTABLE"


@pytest.mark.parametrize("tail", [b"", bytes(512), bytes(1023), bytes(1025)])
def test_tar_missing_or_partial_terminator_is_rejected(tmp_path, tail):
    data = tar_bytes(("safe.txt", b"safe"))[:1024] + tail
    report = inspect(tmp_path, data)
    assert report["ok"] is False
    assert report["findings"][0]["code"] == "BOUNDARY_UNINSPECTABLE"


@pytest.mark.parametrize("suffix,wrap", WRAPPERS)
@pytest.mark.parametrize("format", [tarfile.USTAR_FORMAT, tarfile.GNU_FORMAT, tarfile.PAX_FORMAT])
def test_tar_clean_formats_compression_and_nesting_remain_supported(tmp_path, suffix, wrap, format):
    name = "safe.txt" if format == tarfile.USTAR_FORMAT else "a" * 120 + ".txt"
    nested = tar_bytes(("inside.txt", b"synthetic clean nested member"), format=format)
    data = tar_bytes((name, b"safe"), ("nested.tar", nested), format=format)
    assert inspect(tmp_path, wrap(data), suffix)["ok"] is True


@pytest.mark.parametrize("suffix,wrap", WRAPPERS)
def test_empty_tar_with_zero_padding_remains_supported(tmp_path, suffix, wrap):
    assert inspect(tmp_path, wrap(tar_bytes() + bytes(512)), suffix)["ok"] is True


def test_nested_tar_remainder_is_rejected(tmp_path):
    nested = tar_bytes(("safe.txt", b"safe")) + b"synthetic hidden remainder"
    report = inspect(tmp_path, tar_bytes(("nested.tar", nested)))
    assert report["ok"] is False
    assert report["findings"][0]["code"] == "BOUNDARY_UNINSPECTABLE"
