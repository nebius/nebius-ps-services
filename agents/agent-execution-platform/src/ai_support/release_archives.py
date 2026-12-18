"""Read-only chart archive observations composed with release authentication."""

from __future__ import annotations

import json
import math
import os
import tarfile
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

import yaml

from ai_support import _protected_key
from ai_support.boundaries._common import Budget, Denied, require
from ai_support.boundaries._tar import tar_members
from ai_support.contracts import strict_json
from ai_support.release_artifacts import (
    VerifiedReleaseArtifacts,
    _Payloads,
    verify_release_artifacts,
)

_MAX_YAML_BYTES = 1024**2
_MAX_YAML_EVENTS = 100_000
_MAX_YAML_DEPTH = 32
_FIRST_PARTY_FILES = frozenset(
    {
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        "README.md",
        "templates/_helpers.tpl",
        "templates/NOTES.txt",
    }
)
_JSON_TAGS = {
    "tag:yaml.org,2002:" + name for name in ("null", "bool", "int", "float", "str", "seq", "map")
}


def _unsupported_yaml(loader, node):
    raise ValueError("chart_metadata")


class _ChartLoader(yaml.SafeLoader):
    # Copy the constructor registry; never mutate PyYAML's global SafeLoader.
    yaml_constructors = {
        tag: constructor
        for tag, constructor in yaml.SafeLoader.yaml_constructors.items()
        if tag in _JSON_TAGS
    } | {None: _unsupported_yaml}

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise ValueError("chart_metadata")
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            if type(key) is not str or key == "<<" or key in result:
                raise ValueError("chart_metadata")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _json_bytes(value: object, *, cancel_event: threading.Event) -> bytes:
    _protected_key.check_cancelled(cancel_event)
    pending = [value]
    while pending:
        _protected_key.check_cancelled(cancel_event)
        item = pending.pop()
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("chart_metadata")
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif (
            item is not None
            and type(item) not in {str, bool, int, float}
            or type(item) is float
            and not math.isfinite(item)
        ):
            raise ValueError("chart_metadata")
    encoded = json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    if len(encoded) > _MAX_YAML_BYTES:
        raise ValueError("chart_metadata_limit")
    _protected_key.check_cancelled(cancel_event)
    return encoded


def _check_chart_work(cancel_event: threading.Event, deadline: float | None) -> None:
    _protected_key.check_cancelled(cancel_event)
    if deadline is not None and time.monotonic() >= deadline:
        raise ValueError("chart_dependency_deadline")


def _chart_metadata(
    data: bytes, *, cancel_event: threading.Event, deadline: float | None = None
) -> tuple[dict, bytes]:
    _check_chart_work(cancel_event, deadline)
    if len(data) > _MAX_YAML_BYTES:
        raise ValueError("chart_metadata_limit")
    try:
        text = data.decode("utf-8", errors="strict")
        depth = documents = 0
        for count, event in enumerate(yaml.parse(text, Loader=_ChartLoader), start=1):
            _check_chart_work(cancel_event, deadline)
            if count > _MAX_YAML_EVENTS:
                raise ValueError("chart_metadata_limit")
            if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
                raise ValueError("chart_metadata")
            tag = getattr(event, "tag", None)
            if tag is not None and tag not in _JSON_TAGS:
                raise ValueError("chart_metadata")
            if isinstance(event, yaml.DocumentStartEvent):
                documents += 1
                if documents != 1:
                    raise ValueError("chart_metadata")
            if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                depth += 1
                if depth > _MAX_YAML_DEPTH:
                    raise ValueError("chart_metadata_limit")
            elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                depth -= 1
        _check_chart_work(cancel_event, deadline)
        value = yaml.load(text, Loader=_ChartLoader)
        _check_chart_work(cancel_event, deadline)
        if documents != 1 or type(value) is not dict:
            raise ValueError("chart_metadata")
        encoded = _json_bytes(value, cancel_event=cancel_event)
        _check_chart_work(cancel_event, deadline)
        return value, encoded
    except (yaml.YAMLError, UnicodeError, TypeError, OverflowError, RecursionError, KeyError):
        raise ValueError("chart_metadata") from None
    except ValueError as error:
        if str(error) in {"chart_metadata", "chart_metadata_limit", "chart_dependency_deadline"}:
            raise
        raise ValueError("chart_metadata") from None


@dataclass(frozen=True, slots=True)
class InspectedChartArchive:
    """Immutable observations of one exact archive, not Helm qualification."""

    artifact_id: str
    archive_digest: str
    name: str
    version: str
    origin: str
    metadata_json: bytes
    files: tuple[str, ...]
    declared_dependencies_json: bytes | None
    chart_lock_present: bool


@dataclass(frozen=True, slots=True)
class VerifiedReleaseArchives:
    artifacts: VerifiedReleaseArtifacts
    charts: tuple[InspectedChartArchive, ...]
    inspected_bytes: int
    inspected_members: int
    scope: str = "local-chart-archive-inspection"
    dependencies_verified: bool = False
    nested_charts_verified: bool = False
    evidence_verified: bool = False
    rendering_verified: bool = False
    qualified_for_runtime: bool = False


def _inspect_chart_files(
    data: bytes,
    artifact: dict,
    budget: Budget,
    *,
    cancel_event: threading.Event,
    deadline: float | None = None,
    depth_offset: int = 0,
) -> tuple[InspectedChartArchive, tuple[tuple[str, bytes], ...], int]:
    # A deadline selects packaged dependency closure. The observation-only
    # entry keeps None and deliberately leaves all dependency content opaque.
    # The gzip framing is intentionally stricter than the general scanner:
    # exactly one complete stream, with no appended streams or raw remainder.
    _check_chart_work(cancel_event, deadline)
    if not data.startswith(b"\x1f\x8b"):
        raise ValueError("chart_compression")
    decoder = zlib.decompressobj(wbits=31)
    expanded = decoder.decompress(data, budget.remaining + 1)
    _check_chart_work(cancel_event, deadline)
    budget.take(len(expanded), "archive")
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("chart_compression")
    files, directories = {}, set()
    maximum_depth = 0
    root = artifact["name"]
    # Eagerly consume every member and the final padding check before parsing
    # metadata; a valid first Chart.yaml cannot hide a malformed tail.
    for entry, name, content, place in tar_members(expanded, budget, depth_offset, "archive"):
        _check_chart_work(cancel_event, deadline)
        name.encode("utf-8", errors="strict")
        parts = name.split("/")
        maximum_depth = max(maximum_depth, len(parts))
        require(len(parts) + depth_offset <= budget.limits["max_depth"], "LIMIT", place)
        if parts[0] != root or (len(parts) == 1 and not entry.isdir()):
            raise ValueError("chart_root")
        if (
            entry.type not in {tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE}
            or entry.sparse is not None
        ):
            raise ValueError("chart_member")
        if entry.isdir():
            if deadline is not None and len(parts) > 2 and parts[1] == "charts":
                raise ValueError("chart_dependency_format")
            directories.add(name)
        else:
            files[name] = content
    for name in set(files) | directories:
        _check_chart_work(cancel_event, deadline)
        parts = name.split("/")
        if any("/".join(parts[:index]) in files for index in range(1, len(parts))):
            raise ValueError("chart_path")
    chart_yaml = files.get(root + "/Chart.yaml")
    if chart_yaml is None:
        raise ValueError("chart_metadata_missing")
    metadata, encoded = _chart_metadata(chart_yaml, cancel_event=cancel_event, deadline=deadline)
    relative_files = tuple(sorted((name[len(root) + 1 :], data) for name, data in files.items()))
    _validate_chart_identity(metadata, dict(relative_files), artifact)
    dependencies = (
        _json_bytes(metadata["dependencies"], cancel_event=cancel_event)
        if "dependencies" in metadata
        else None
    )
    _check_chart_work(cancel_event, deadline)
    inspection = InspectedChartArchive(
        artifact["artifact_id"],
        artifact["archive_digest"],
        root,
        artifact["version"],
        artifact["origin"],
        encoded,
        tuple(sorted(name[len(root) + 1 :] for name in files)),
        dependencies,
        root + "/Chart.lock" in files,
    )

    return inspection, relative_files, maximum_depth


def _validate_chart_identity(metadata: dict, files: dict, artifact: dict) -> None:
    """Repeat the original per-artifact policy even when archive bytes are cached."""
    if any(
        type(metadata.get(key)) is not str or metadata[key] != artifact[key]
        for key in ("name", "version")
    ):
        raise ValueError("chart_identity")
    if artifact["origin"] != "first_party" and (
        type(metadata.get("apiVersion")) is not str or metadata["apiVersion"] not in {"v1", "v2"}
    ):
        raise ValueError("chart_metadata")
    if artifact["origin"] == "first_party" and (
        metadata.get("apiVersion") != "v2"
        or type(metadata.get("appVersion")) is not str
        or not metadata["appVersion"].strip()
    ):
        raise ValueError("chart_first_party_metadata")
    # Product first-party convention, not a universal Helm requirement. The TAR
    # has already been fully consumed; directories cannot satisfy regular files.
    # Presence says nothing about schema closure, helper semantics or test proof.
    if artifact["origin"] == "first_party" and any(
        name not in files for name in _FIRST_PARTY_FILES
    ):
        raise ValueError("chart_first_party_files")


def _inspect_chart(
    data: bytes, artifact: dict, budget: Budget, *, cancel_event: threading.Event
) -> InspectedChartArchive:
    return _inspect_chart_files(data, artifact, budget, cancel_event=cancel_event)[0]


def verify_release_archives(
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
    artifact_root: Path,
    payload_paths: dict[str, str],
    limits: dict[str, int] | None = None,
    cancel_event: threading.Event,
) -> VerifiedReleaseArchives:
    """Authenticate all release payloads, then inspect exact local chart bytes.

    The shared inspection budget covers compressed bytes, expanded TAR bytes
    and member contents across all charts. Nested chart packages stay opaque.
    No caller-supplied verification flags, extraction, network or Helm execution.
    """
    _protected_key.check_cancelled(cancel_event)
    try:
        budget = Budget.create(limits)
    except Denied:
        raise ValueError("chart_limits") from None
    artifacts = verify_release_artifacts(
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=configuration_schema_bytes,
        artifact_root=artifact_root,
        payload_paths=payload_paths,
        cancel_event=cancel_event,
    )
    manifest = strict_json(artifacts.inventory.manifest.manifest_bytes)
    payloads = None
    charts = []
    try:
        payloads = _Payloads(artifact_root, payload_paths, cancel_event=cancel_event)
        for artifact in manifest["artifacts"]:
            _protected_key.check_cancelled(cancel_event)
            if artifact["kind"] != "chart":
                continue
            data = payloads.read(
                artifact["archive_digest"], bytes_limit=budget.remaining, cancel_event=cancel_event
            )
            budget.take(len(data), "archive")
            charts.append(_inspect_chart(data, artifact, budget, cancel_event=cancel_event))
        _protected_key.check_cancelled(cancel_event)
        return VerifiedReleaseArchives(artifacts, tuple(charts), budget.bytes_used, budget.members)
    except Denied as error:
        raise ValueError(
            "chart_limit" if error.code == "BOUNDARY_LIMIT" else "chart_archive"
        ) from None
    except (OSError, tarfile.TarError, zlib.error, EOFError, UnicodeError, RecursionError):
        raise ValueError("chart_archive") from None
    finally:
        if payloads is not None:
            os.close(payloads.root)
