"""Detached process observations; these records authenticate no issuer or runtime."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from ai_support.contracts import strict_json

from .process_code import _encode, _parse, _scan
from .process_records import decode_process_profile

CHALLENGE_LIMIT = 8192
CAPTURE_LIMIT = 65536
NAMESPACES = ("cgroup", "ipc", "mnt", "net", "pid", "user", "uts")
_ERRORS = frozenset(
    "gateway_execution_" + name
    for name in (
        "record_input",
        "record_bounds",
        "record_noncanonical",
        "capture_platform",
        "capture_unavailable",
        "capture_owner",
        "capture_closed",
        "capture_changed",
        "capture_cancelled",
        "capture_deadline",
        "capture_cleanup",
        "capture_correspondence",
    )
)


class ExecutionCaptureError(ValueError):
    def __init__(self, code: str):
        self.code = code if code in _ERRORS else "gateway_execution_record_input"
        super().__init__(self.code)


def _fail(code="record_input"):
    raise ExecutionCaptureError("gateway_execution_" + code) from None


def _require(condition, code="record_input"):
    if not condition:
        _fail(code)


def _closed(value, fields):
    _require(type(value) is dict and value.keys() == fields)


def _text(value, maximum=512):
    _require(type(value) is str and 0 < len(value) <= maximum)
    try:
        _require(len(value.encode("utf-8")) <= maximum)
    except UnicodeError:
        _fail()
    _require(all(unicodedata.category(char) != "Cc" for char in value))
    return value


def _sha(value):
    _require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def _integer(value, minimum=1, maximum=2**53 - 1):
    _require(type(value) is int and minimum <= value <= maximum)
    return value


def _decimal(value, *, positive=False):
    _require(
        type(value) is str
        and len(value) <= 20
        and re.fullmatch(r"0|[1-9][0-9]*", value) is not None
    )
    _require((1 if positive else 0) <= int(value) <= 2**64 - 1)
    return value


def _instant(value):
    _require(
        type(value) is str
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    try:
        return datetime(
            int(value[:4]),
            int(value[5:7]),
            int(value[8:10]),
            int(value[11:13]),
            int(value[14:16]),
            int(value[17:19]),
            int(value[20:26]),
            tzinfo=UTC,
        )
    except ValueError:
        _fail()


def _timestamp(value):
    return (
        f"{value.year:04}-{value.month:02}-{value.day:02}T{value.hour:02}:"
        f"{value.minute:02}:{value.second:02}.{value.microsecond:06}Z"
    )


def _uuid(value):
    _require(
        type(value) is str
        and re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", value)
        is not None
    )
    return value


def _read(raw, maximum):
    _require(type(raw) is bytes and bool(raw))
    _require(len(raw) <= maximum, "record_bounds")
    try:
        return _parse(raw, maximum)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        # Reuse the bounded scanner/encoder to classify spelling without leaking
        # the original parser exception. No unbounded fallback parser is used.
        try:
            _scan(raw, maximum)
            value = strict_json(raw, max_bytes=maximum)
            canonical = _encode(value, maximum)
        except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
            _fail()
        if canonical != raw:
            _fail("record_noncanonical")
        _fail()


def _encode_capture(value):
    try:
        return _encode(value, CAPTURE_LIMIT)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        _fail("record_bounds")


@dataclass(frozen=True, slots=True, repr=False)
class ExecutionChallengeRecord:
    raw_bytes: bytes
    challenge_sha256: str
    process_profile_sha256: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class ExecutionCaptureRecord:
    raw_bytes: bytes
    capture_sha256: str
    challenge_sha256: str
    process_profile_sha256: str
    started_at: datetime
    finished_at: datetime


_CHALLENGE_FIELDS = frozenset(
    (
        "schema_version",
        "kind",
        "challenge_id",
        "operation_id",
        "nonce",
        "deployment_id",
        "environment_id",
        "registration_id",
        "registration_revision",
        "designation_revision",
        "boot_id",
        "boot_epoch",
        "recovery_generation",
        "fence_revision",
        "process_profile_sha256",
        "issued_at",
        "expires_at",
    )
)
_CAPTURE_FIELDS = frozenset(
    (
        "schema_version",
        "kind",
        "challenge_sha256",
        "process_profile_sha256",
        "process",
        "python",
        "started_at",
        "finished_at",
        "elapsed_ns",
        "capture_sha256",
        "authority_granted",
        "runtime_qualified",
    )
)


def decode_execution_challenge(raw: bytes) -> ExecutionChallengeRecord:
    value = _read(raw, CHALLENGE_LIMIT)
    _closed(value, _CHALLENGE_FIELDS)
    _integer(value["schema_version"], 1, 1)
    _require(value["kind"] == "gateway_execution_challenge")
    for key in (
        "challenge_id",
        "operation_id",
        "deployment_id",
        "environment_id",
        "registration_id",
        "boot_id",
    ):
        _text(value[key])
    for key in ("nonce", "process_profile_sha256"):
        _sha(value[key])
    for key in ("registration_revision", "designation_revision", "boot_epoch", "fence_revision"):
        _integer(value[key])
    _integer(value["recovery_generation"], 0)
    issued, expires = _instant(value["issued_at"]), _instant(value["expires_at"])
    _require(timedelta(0) < expires - issued <= timedelta(seconds=30))
    return ExecutionChallengeRecord(
        raw, sha256(raw).hexdigest(), value["process_profile_sha256"], issued, expires
    )


def _python(value):
    _closed(
        value, frozenset(("implementation", "version", "cache_tag", "soabi", "isolated", "no_site"))
    )
    for key, expected in (
        ("implementation", "cpython"),
        ("cache_tag", "cpython-312"),
        ("soabi", "cpython-312-x86_64-linux-gnu"),
    ):
        _require(type(value[key]) is str and value[key] == expected)
    version = value["version"]
    _require(
        type(version) is str
        and 6 <= len(version) <= 256
        and re.fullmatch(r"3\.12\.(0|[1-9][0-9]*)", version) is not None
    )
    _require(type(value["isolated"]) is bool and type(value["no_site"]) is bool)


def _memberships(value):
    _require(type(value) is list and len(value) <= 64)
    keys = []
    for row in value:
        _closed(row, frozenset(("hierarchy_id", "controllers", "path")))
        hierarchy = _integer(row["hierarchy_id"], 0, 2**31 - 1)
        controllers = row["controllers"]
        _require(type(controllers) is list and len(controllers) <= 32)
        for controller in controllers:
            _require(
                type(controller) is str
                and 1 <= len(controller) <= 64
                and re.fullmatch(r"[a-z][a-z0-9_]*|name=[A-Za-z0-9_.-]+", controller) is not None
            )
        _require(all(a < b for a, b in zip(controllers, controllers[1:], strict=False)))
        _require(sum(token.startswith("name=") for token in controllers) <= 1)
        _require((hierarchy == 0) == (not controllers))
        path = _text(row["path"], 4096)
        _require(path.startswith("/") and all(part not in (".", "..") for part in path.split("/")))
        _require(not any(part == "" for part in path.split("/")[1:-1]))
        keys.append((hierarchy, tuple(controllers), path))
    _require(all(a < b for a, b in zip(keys, keys[1:], strict=False)))
    _require(len({key[0] for key in keys}) == len(keys))


def _process(value):
    _closed(
        value, frozenset(("pid", "start_ticks", "host_boot_id", "namespaces", "cgroup_memberships"))
    )
    _integer(value["pid"], 1, 2**31 - 1)
    _decimal(value["start_ticks"], positive=True)
    _uuid(value["host_boot_id"])
    namespaces = value["namespaces"]
    _require(type(namespaces) is list and len(namespaces) == len(NAMESPACES))
    for name, row in zip(NAMESPACES, namespaces, strict=True):
        _closed(row, frozenset(("name", "device", "inode")))
        _require(type(row["name"]) is str and row["name"] == name)
        _decimal(row["device"])
        _decimal(row["inode"], positive=True)
    _memberships(value["cgroup_memberships"])


def decode_execution_capture(raw: bytes) -> ExecutionCaptureRecord:
    value = _read(raw, CAPTURE_LIMIT)
    _closed(value, _CAPTURE_FIELDS)
    _integer(value["schema_version"], 1, 1)
    _require(value["kind"] == "gateway_execution_process_capture")
    for key in ("challenge_sha256", "process_profile_sha256", "capture_sha256"):
        _sha(value[key])
    _require(value["authority_granted"] is False and value["runtime_qualified"] is False)
    _process(value["process"])
    _python(value["python"])
    start, finish = _instant(value["started_at"]), _instant(value["finished_at"])
    _require(start <= finish)
    _decimal(value["elapsed_ns"])
    content = {key: item for key, item in value.items() if key != "capture_sha256"}
    _require(sha256(_encode_capture(content)).hexdigest() == value["capture_sha256"])
    return ExecutionCaptureRecord(
        raw,
        value["capture_sha256"],
        value["challenge_sha256"],
        value["process_profile_sha256"],
        start,
        finish,
    )


def check_execution_capture_correspondence(
    challenge_bytes: bytes, profile_bytes: bytes, capture_bytes: bytes
) -> None:
    challenge = decode_execution_challenge(challenge_bytes)
    capture = decode_execution_capture(capture_bytes)
    try:
        profile = decode_process_profile(profile_bytes)
    except ValueError:
        _fail("capture_correspondence")
    _require(
        capture.challenge_sha256 == challenge.challenge_sha256
        and capture.process_profile_sha256
        == challenge.process_profile_sha256
        == sha256(profile_bytes).hexdigest(),
        "capture_correspondence",
    )
    _require(
        challenge.issued_at <= capture.started_at <= capture.finished_at < challenge.expires_at,
        "capture_correspondence",
    )
    observed = _read(capture_bytes, CAPTURE_LIMIT)["python"]
    _require(
        all(
            observed[key] == getattr(profile, field)
            for key, field in (
                ("implementation", "implementation"),
                ("version", "python_version"),
                ("cache_tag", "cache_tag"),
                ("soabi", "soabi"),
            )
        )
        and observed["isolated"] is True
        and observed["no_site"] is True,
        "capture_correspondence",
    )
