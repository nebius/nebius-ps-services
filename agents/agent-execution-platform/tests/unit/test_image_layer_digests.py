"""Streaming DiffID checks; these bytes never qualify tar application or runtime."""

import gzip
import hashlib
import time

import pytest

from ai_support import image_layer_digests

RAW = "application/vnd.oci.image.layer.v1.tar"
GZIP = RAW + "+gzip"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify(raw, expanded, media=GZIP, *, inspector=None, chunk=7):
    inspector = inspector or image_layer_digests.LayerDigests(time.monotonic() + 120)

    def read(*, consume):
        for offset in range(0, len(raw), chunk):
            consume(raw[offset : offset + chunk])

    inspector.verify(sha(raw), media, "sha256:" + sha(expanded), read)
    return inspector


@pytest.mark.parametrize(
    "media",
    [
        RAW,
        GZIP,
        "application/vnd.oci.image.layer.nondistributable.v1.tar",
        "application/vnd.oci.image.layer.nondistributable.v1.tar+gzip",
        "application/vnd.docker.image.rootfs.diff.tar",
        "application/vnd.docker.image.rootfs.diff.tar.gzip",
        "application/vnd.docker.image.rootfs.foreign.diff.tar.gzip",
    ],
)
def test_supported_media_stream_exact_uncompressed_bytes(media):
    data = b"bounded layer bytes" * 5000
    raw = gzip.compress(data, mtime=0) if media.endswith("gzip") else data
    assert verify(raw, data, media).expanded == len(data)


def test_multiple_gzip_members_form_one_diff_id():
    raw = gzip.compress(b"first", mtime=0) + gzip.compress(b"second", mtime=0)
    assert verify(raw, b"firstsecond", chunk=1).expanded == 11


@pytest.mark.parametrize("case", ["truncated", "crc", "junk", "padding", "empty"])
def test_complete_gzip_stream_required(case):
    raw = gzip.compress(b"layer", mtime=0)
    raw = {
        "truncated": raw[:-1],
        "crc": raw[:-8] + bytes([raw[-8] ^ 1]) + raw[-7:],
        "junk": raw + b"unexpected",
        "padding": raw + b"\0",
        "empty": b"",
    }[case]
    with pytest.raises(ValueError, match="payload_layer_encoding"):
        verify(raw, b"layer")


@pytest.mark.parametrize("media", [RAW + "+zstd", "application/octet-stream", "gzip", ""])
def test_unknown_codec_fails_without_reading(media):
    def forbidden(**_):
        pytest.fail("unsupported codec read input")

    inspector = image_layer_digests.LayerDigests(time.monotonic() + 120)
    with pytest.raises(ValueError, match="payload_layer_media_type"):
        inspector.verify("a" * 64, media, "sha256:" + "b" * 64, forbidden)


def test_mismatched_diff_id_and_cached_reference_rejected():
    raw = gzip.compress(b"layer", mtime=0)
    inspector = verify(raw, b"layer")
    assert verify(raw, b"layer", inspector=inspector).expanded == 5
    with pytest.raises(ValueError, match="payload_diff_id"):
        verify(raw, b"other", inspector=inspector)


@pytest.mark.parametrize("limit", ["_MAX_LAYER", "_MAX_TOTAL"])
def test_expansion_is_bounded_before_full_output(limit, monkeypatch):
    monkeypatch.setattr(image_layer_digests, limit, 31)
    raw = gzip.compress(b"x" * 10000, mtime=0)
    with pytest.raises(ValueError, match="payload_layer_limit"):
        verify(raw, b"x" * 10000, chunk=len(raw))


def test_shared_expansion_budget_and_member_limit(monkeypatch):
    monkeypatch.setattr(image_layer_digests, "_MAX_TOTAL", 9)
    inspector = verify(gzip.compress(b"first", mtime=0), b"first")
    with pytest.raises(ValueError, match="payload_layer_limit"):
        verify(gzip.compress(b"second", mtime=0), b"second", inspector=inspector)
    monkeypatch.setattr(image_layer_digests, "_MAX_MEMBERS", 1)
    with pytest.raises(ValueError, match="payload_layer_limit"):
        verify(gzip.compress(b"a", mtime=0) + gzip.compress(b"b", mtime=0), b"ab")


def test_expired_deadline_rejects_before_read():
    def forbidden(**_):
        pytest.fail("expired verification read input")

    with pytest.raises(ValueError, match="payload_deadline"):
        image_layer_digests.LayerDigests(0).verify("a" * 64, RAW, "sha256:" + "b" * 64, forbidden)
