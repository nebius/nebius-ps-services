from __future__ import annotations

import time

import pytest

from nebius_cxcli import observability_e2e as e2e
from nebius_cxcli.tempo_trace_proto import decode_tempo_trace

TRACE_ID = "0123456789abcdef0123456789abcdef"
IDENTITY = {"cxcli_run": "run-1", "cxcli_target": "mk8s"}


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _field(number: int, payload: bytes) -> bytes:
    return _varint(number << 3 | 2) + _varint(len(payload)) + payload


def _key_value(key: str, value: str) -> bytes:
    return _field(1, key.encode()) + _field(2, _field(1, value.encode()))


def _trace(started: float, identity: dict[str, str] = IDENTITY) -> bytes:
    """Encode a Tempo trace with one resource and one span, as the reader returns it."""
    span = (
        _field(1, bytes.fromhex(TRACE_ID))
        + _field(2, b"\x01" * 8)
        + _field(5, b"cxcli-observability-probe")
        + _varint(6 << 3)
        + _varint(1)
        + _varint(7 << 3 | 1)
        + int(started * 1e9).to_bytes(8, "little")
        + _field(9, _key_value("span.kind", "probe"))
    )
    resource = b"".join(_field(1, _key_value(k, v)) for k, v in identity.items())
    resource_spans = _field(2, _field(2, span)) + _field(1, resource)
    return _field(1, resource_spans)


def test_decoded_trace_satisfies_the_delivery_check() -> None:
    started = time.time() - 5

    decoded = decode_tempo_trace(_trace(started))

    span = decoded["batches"][0]["scopeSpans"][0]["spans"][0]
    assert span["traceId"] == TRACE_ID
    assert span["startTimeUnixNano"] == str(int(started * 1e9))
    assert span["attributes"] == [{"key": "span.kind", "value": {"stringValue": "probe"}}]
    assert e2e.matches("tempo", decoded, IDENTITY, TRACE_ID, started - 1)


def test_v2_envelope_is_unwrapped() -> None:
    started = time.time() - 5

    assert decode_tempo_trace(_field(1, _trace(started))) == decode_tempo_trace(_trace(started))


def test_trace_from_another_run_does_not_match() -> None:
    started = time.time() - 5
    decoded = decode_tempo_trace(_trace(started, {**IDENTITY, "cxcli_run": "other"}))

    assert not e2e.matches("tempo", decoded, IDENTITY, TRACE_ID, started - 1)


@pytest.mark.parametrize(
    "data", [b"", b"<html>sign in</html>", b"\x0a\xff", _field(3, b"x"), b"\x0a\x05abc"]
)
def test_other_bytes_are_rejected(data: bytes) -> None:
    with pytest.raises(ValueError):
        decode_tempo_trace(data)


def test_api_client_uses_the_binary_decoder_only_for_non_json_bodies() -> None:
    import io

    bodies = [b'{"ok": true}', b"\x0a\x00binary"]

    class Opener:
        def open(self, request, timeout):
            return io.BytesIO(bodies.pop(0))

    client = e2e.GrafanaClient(
        "https://read.example.invalid/", e2e.GrafanaAuth("Bearer t"), assert_authority=lambda: None
    )
    client.opener = Opener()

    assert client.request("GET", "a", binary_decoder=lambda _data: {"decoded": True}) == {
        "ok": True
    }
    assert client.request("GET", "a", binary_decoder=lambda _data: {"decoded": True}) == {
        "decoded": True
    }
