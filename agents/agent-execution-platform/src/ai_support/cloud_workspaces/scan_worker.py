"""Bounded UTF-8 format admission. This is not a malware/content classifier.

The fixed container command reads one bounded JSON line followed by exact original
bytes. It emits metadata only. Nothing supplied on stdin is executed or rendered.
"""

from __future__ import annotations

import codecs
import hashlib
import json
import math
import re
import signal
import sys
import time
from typing import BinaryIO

from .upload_types import (
    IO_CHUNK_BYTES,
    MAX_UPLOAD_BYTES,
    MEDIA_TYPES,
    PROFILE_DIGEST,
    SCAN_RESULT_BYTES,
    SCAN_SECONDS,
)

DIGEST = re.compile(r"[0-9a-f]{64}")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
HEADER_FIELDS = frozenset(
    {
        "scan_id",
        "input_binding_digest",
        "expected_sha256",
        "expected_bytes",
        "media_type",
        "policy_digest",
        "scanner_profile_digest",
        "image_digest",
        "deadline",
    }
)
BLOCKING_CODES = frozenset(
    {"scan_invalid_utf8", "scan_control_character", "scan_size", "scan_digest"}
)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("scan_header")
        result[key] = value
    return result


def read_header(stream: BinaryIO) -> dict:
    raw = stream.readline(SCAN_RESULT_BYTES + 1)
    if len(raw) > SCAN_RESULT_BYTES or not raw.endswith(b"\n"):
        raise ValueError("scan_header")
    value = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=_unique)
    if not isinstance(value, dict) or set(value) != HEADER_FIELDS:
        raise ValueError("scan_header")
    if not isinstance(value["scan_id"], str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,128}", value["scan_id"]
    ):
        raise ValueError("scan_header")
    for key in (
        "input_binding_digest",
        "expected_sha256",
        "policy_digest",
        "scanner_profile_digest",
    ):
        if not isinstance(value[key], str) or not DIGEST.fullmatch(value[key]):
            raise ValueError("scan_header")
    if (
        type(value["expected_bytes"]) is not int
        or not 1 <= value["expected_bytes"] <= MAX_UPLOAD_BYTES
        or value["media_type"] not in MEDIA_TYPES
        or value["policy_digest"] != PROFILE_DIGEST
        or value["scanner_profile_digest"] != PROFILE_DIGEST
        or not isinstance(value["image_digest"], str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", value["image_digest"])
        or type(value["deadline"]) not in (int, float)
        or not math.isfinite(value["deadline"])
        or value["deadline"] <= time.time()
    ):
        raise ValueError("scan_header")
    return value


def scan(stream: BinaryIO, header: dict) -> dict:
    """Consume completely within the fixed byte ceiling, including decoder EOF."""
    checksum = hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    size = 0
    code = None
    while chunk := stream.read(min(IO_CHUNK_BYTES, MAX_UPLOAD_BYTES + 1 - size)):
        size += len(chunk)
        checksum.update(chunk)
        if size > MAX_UPLOAD_BYTES:
            code = "scan_size"
            break
        if code is None:
            try:
                if CONTROL.search(decoder.decode(chunk)):
                    code = "scan_control_character"
            except UnicodeDecodeError:
                code = "scan_invalid_utf8"
    if code is None:
        try:
            if CONTROL.search(decoder.decode(b"", final=True)):
                code = "scan_control_character"
        except UnicodeDecodeError:
            code = "scan_invalid_utf8"
    actual = checksum.hexdigest()
    if size != header["expected_bytes"]:
        code = "scan_size"
    elif actual != header["expected_sha256"]:
        code = "scan_digest"
    return {
        "scan_id": header["scan_id"],
        "input_binding_digest": header["input_binding_digest"],
        "actual_sha256": actual,
        "actual_bytes": size,
        "policy_digest": header["policy_digest"],
        "scanner_profile_digest": header["scanner_profile_digest"],
        "image_digest": header["image_digest"],
        "verdict": "blocked" if code else "accepted",
        "blocking_code": code,
    }


def _deadline(_signal: int, _frame: object) -> None:
    raise TimeoutError("scan_deadline")


def main() -> int:
    # Install a handler: Linux PID 1 ignores default-action termination signals.
    signal.signal(signal.SIGALRM, _deadline)
    signal.signal(signal.SIGTERM, _deadline)
    signal.signal(signal.SIGINT, _deadline)
    signal.setitimer(signal.ITIMER_REAL, SCAN_SECONDS)
    try:
        header = read_header(sys.stdin.buffer)
        signal.setitimer(
            signal.ITIMER_REAL, max(0.001, min(SCAN_SECONDS, header["deadline"] - time.time()))
        )
        result = scan(sys.stdin.buffer, header)
        encoded = json.dumps(result, separators=(",", ":"), sort_keys=True).encode() + b"\n"
        if len(encoded) > SCAN_RESULT_BYTES:
            return 2
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.flush()
        return 0
    except (ValueError, TypeError, OSError, TimeoutError, RecursionError):
        # Never print the supplied header, original text, exception, or traceback.
        return 2
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


if __name__ == "__main__":
    raise SystemExit(main())
