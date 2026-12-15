"""Authenticated wheel capture; returned content is never a reusable trust grant."""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from ai_support._protected_key import check_cancelled
from ai_support.contracts import canonical_json, strict_json
from ai_support.migration_artifacts import RUNTIME_LOCK, WHEEL_LIMIT, inspect_migration_wheel
from ai_support.release_inventory import verify_release_inventory

PLAN_MEMBER = "ai_support/data/gateway-expectation-plan.json"
FILENAME_ROOT = "/opt/aep/gateway/python"
PLAN_LIMIT = 64 * 1024
MODULE_LIMIT = 128
SOURCE_LIMIT = 1024**2
TOTAL_SOURCE_LIMIT = 16 * 1024**2
ROOT_LIMIT = 4096
_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*\Z")
_FIELDS = {
    "format",
    "python_version",
    "cache_tag",
    "compile_mode",
    "dont_inherit",
    "optimize",
    "filename_root",
    "modules",
    "root_bindings",
    "trusted_base_sha256",
}


def _require(condition):
    if not condition:
        raise ValueError("gateway_expected_sources_input")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _name(value):
    _require(type(value) is str and 0 < len(value) <= 256 and _NAME.fullmatch(value))
    return value


def _digest(value):
    _require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExpectedSource:
    module_name: str
    member_path: str
    source_bytes: bytes
    source_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExpectedSources:
    """Detached originals and selections; callers can construct these inert values."""

    manifest_bytes: bytes
    manifest_sha256: str
    wheel_bytes: bytes
    application_wheel_sha256: str
    plan_bytes: bytes
    plan_sha256: str
    runtime_lock_bytes: bytes
    runtime_lock_sha256: str
    modules: tuple[ExpectedSource, ...]
    root_bindings: tuple[tuple[str, str], ...]
    python_version: str
    cache_tag: str
    trusted_base_sha256: str


def _plan(raw, contents):
    _require(type(raw) is bytes and 0 < len(raw) <= PLAN_LIMIT)
    value = strict_json(raw, max_bytes=PLAN_LIMIT, max_nodes=20000)
    _require(type(value) is dict and set(value) == _FIELDS and canonical_json(value) == raw)
    for key, expected in {
        "format": "aep.gateway-expectation-plan.v1",
        "cache_tag": "cpython-312",
        "compile_mode": "exec",
        "dont_inherit": True,
        "optimize": 0,
        "filename_root": FILENAME_ROOT,
    }.items():
        _require(type(value[key]) is type(expected) and value[key] == expected)
    version = value["python_version"]
    _require(type(version) is str and len(version) <= 32)
    _require(re.fullmatch(r"3\.12\.(0|[1-9][0-9]*)", version) is not None)
    _digest(value["trusted_base_sha256"])
    modules, roots = value["modules"], value["root_bindings"]
    _require(type(modules) is list and 0 < len(modules) <= MODULE_LIMIT)
    _require(type(roots) is list and len(roots) <= ROOT_LIMIT)
    names, paths, captured, total = set(), set(), [], 0
    for row in modules:
        _require(type(row) is dict and set(row) == {"module_name", "member_path"})
        name, path = _name(row["module_name"]), row["member_path"]
        _require(type(path) is str and len(path) <= 4096)
        _require(name == "ai_support" or name.startswith("ai_support."))
        _require("__init__" not in name.split("."))
        stem = name.replace(".", "/")
        candidates = {stem + ".py", stem + "/__init__.py"}
        _require(path in candidates and candidates.intersection(contents) == {path})
        _require(name not in names and path not in paths)
        source = contents[path]
        _require(type(source) is bytes and len(source) <= SOURCE_LIMIT)
        total += len(source)
        _require(total <= TOTAL_SOURCE_LIMIT)
        names.add(name)
        paths.add(path)
        captured.append(
            ExpectedSource(
                module_name=name, member_path=path, source_bytes=source, source_sha256=_sha(source)
            )
        )
    selections = []
    for row in roots:
        _require(type(row) is dict and set(row) == {"module_name", "qualified_name"})
        name, qualified = _name(row["module_name"]), _name(row["qualified_name"])
        _require(name in names)
        selections.append((name, qualified))
    _require(len(set(selections)) == len(selections))
    return (
        value,
        tuple(sorted(captured, key=lambda item: item.module_name)),
        tuple(sorted(selections)),
    )


def _capture_content(raw_manifest, wheel_bytes, cancel_event):
    """Validate byte joins only. This private path supplies no authentication claim."""
    check_cancelled(cancel_event)
    _require(type(raw_manifest) is bytes and 0 < len(raw_manifest) <= 1024**2)
    _require(type(wheel_bytes) is bytes and 0 < len(wheel_bytes) <= WHEEL_LIMIT)
    manifest = strict_json(raw_manifest)
    _require(type(manifest) is dict and type(manifest.get("artifacts")) is list)
    artifacts = manifest["artifacts"]
    _require(len(artifacts) <= 500 and all(type(row) is dict for row in artifacts))
    selected = [row for row in artifacts if row.get("artifact_id") == "wheel:aep-python"]
    _require(len(selected) == 1)
    wheel = selected[0]
    digest = _sha(wheel_bytes)
    _require(wheel.get("kind") == "wheel" and wheel.get("digest_kind") == "blob")
    _require(wheel.get("catalog_id") == "wheel:aep-python" and wheel.get("digest") == digest)
    # ReleaseManifest has no declared blob-size field. The existing wheel and
    # complete RECORD/member bounds govern size; only its digest is authenticated.
    inspected = inspect_migration_wheel(wheel_bytes)
    check_cancelled(cancel_event)
    contents = dict(inspected.files)
    _require(PLAN_MEMBER in contents)
    plan, modules, roots = _plan(contents[PLAN_MEMBER], contents)
    lock = contents[RUNTIME_LOCK]
    result = ExpectedSources(
        manifest_bytes=raw_manifest,
        manifest_sha256=_sha(raw_manifest),
        wheel_bytes=wheel_bytes,
        application_wheel_sha256=digest,
        plan_bytes=contents[PLAN_MEMBER],
        plan_sha256=_sha(contents[PLAN_MEMBER]),
        runtime_lock_bytes=lock,
        runtime_lock_sha256=_sha(lock),
        modules=modules,
        root_bindings=roots,
        python_version=plan["python_version"],
        cache_tag=plan["cache_tag"],
        trusted_base_sha256=plan["trusted_base_sha256"],
    )
    check_cancelled(cancel_event)
    return result


def _validate_sources(value, cancel_event):
    """Preflight exact detached types before checking all retained original joins."""
    check_cancelled(cancel_event)
    _require(type(value) is ExpectedSources)
    for name, maximum in (
        ("manifest_bytes", 1024**2),
        ("wheel_bytes", WHEEL_LIMIT),
        ("plan_bytes", PLAN_LIMIT),
        ("runtime_lock_bytes", SOURCE_LIMIT),
    ):
        raw = getattr(value, name)
        _require(type(raw) is bytes and 0 < len(raw) <= maximum)
    for name in (
        "manifest_sha256",
        "application_wheel_sha256",
        "plan_sha256",
        "runtime_lock_sha256",
        "trusted_base_sha256",
    ):
        _digest(getattr(value, name))
    _require(type(value.python_version) is str and len(value.python_version) <= 32)
    _require(type(value.cache_tag) is str and value.cache_tag == "cpython-312")
    _require(type(value.modules) is tuple and 0 < len(value.modules) <= MODULE_LIMIT)
    total = 0
    for row in value.modules:
        _require(type(row) is ExpectedSource)
        _name(row.module_name)
        _require(type(row.member_path) is str and len(row.member_path) <= 4096)
        _require(type(row.source_bytes) is bytes and len(row.source_bytes) <= SOURCE_LIMIT)
        total += len(row.source_bytes)
        _require(total <= TOTAL_SOURCE_LIMIT)
        _digest(row.source_sha256)
    _require(type(value.root_bindings) is tuple and len(value.root_bindings) <= ROOT_LIMIT)
    for row in value.root_bindings:
        _require(type(row) is tuple and len(row) == 2)
        _name(row[0])
        _name(row[1])
    expected = _capture_content(value.manifest_bytes, value.wheel_bytes, cancel_event)
    _require(value == expected)
    check_cancelled(cancel_event)
    return expected


def capture_expected_sources(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    configuration_schema_bytes: bytes,
    wheel_bytes: bytes,
    cancel_event: threading.Event,
) -> ExpectedSources:
    """Authenticate original inventory, then capture the exact selected wheel bytes.

    No target imports, callbacks, preverified records, writes or runtime admission.
    The independent caller owns trust-policy/key provenance and the cancellation event.
    """
    check_cancelled(cancel_event)
    _require(type(wheel_bytes) is bytes and 0 < len(wheel_bytes) <= WHEEL_LIMIT)
    verify_release_inventory(
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=configuration_schema_bytes,
        cancel_event=cancel_event,
    )
    try:
        return _capture_content(raw_manifest, wheel_bytes, cancel_event)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("gateway_expected_sources_input") from None
