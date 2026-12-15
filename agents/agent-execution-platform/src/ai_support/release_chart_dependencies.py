"""Authenticated, offline closure of the explicitly supported packaged chart format."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tarfile
import threading
import time
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ai_support import _protected_key
from ai_support.boundaries._common import Budget, Denied, require
from ai_support.chart_dependency_contract import (
    FORMAT_ID,
    ChartDependencyContract,
    ChartDependencyError,
    parse_chart_dependency_contract,
)
from ai_support.contracts import strict_json
from ai_support.release_archives import (
    InspectedChartArchive,
    _inspect_chart_files,
    _validate_chart_identity,
)
from ai_support.release_artifacts import (
    VerifiedReleaseArtifacts,
    _Payloads,
    verify_release_artifacts,
)

_MAX_CHARTS = 200
_MAX_EDGES = 4096
_MAX_OBSERVATION_BYTES = 1024**2
_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.tgz\Z", re.ASCII)


def _guard(cancel_event: threading.Event, deadline: float) -> None:
    _protected_key.check_cancelled(cancel_event)
    if time.monotonic() >= deadline:
        raise ChartDependencyError("chart_dependency_deadline")


class _ClosureBudget(Budget):
    """Carry the same cooperative guard into every shared TAR budget operation."""

    def __init__(self, limits: dict[str, int], cancel_event: threading.Event, deadline: float):
        super().__init__(limits)
        self.cancel_event = cancel_event
        self.deadline = deadline

    def check(self) -> None:
        _guard(self.cancel_event, self.deadline)

    def size(self, size, location):
        self.check()
        super().size(size, location)

    def take(self, size, location):
        self.check()
        super().take(size, location)

    def member(self, depth):
        self.check()
        return super().member(depth)


@dataclass(frozen=True, slots=True)
class LockedChart:
    artifact_id: str
    name: str
    version: str
    archive_digest: str
    chart_yaml_sha256: str
    chart_lock_sha256: str | None
    lock_digest: str | None


@dataclass(frozen=True, slots=True)
class LockedChartEdge:
    parent_artifact_id: str
    declaration_index: int
    dependency_name: str
    effective_name: str
    version: str
    repository_declaration_sha256: str
    child_artifact_id: str
    child_archive_digest: str
    member_path: str


@dataclass(frozen=True, slots=True)
class VerifiedReleaseChartDependencies:
    artifacts: VerifiedReleaseArtifacts = field(repr=False)
    charts: tuple[LockedChart, ...]
    edges: tuple[LockedChartEdge, ...]
    inspected_bytes: int
    inspected_members: int
    traversed_edge_occurrences: int
    format_id: str = field(default=FORMAT_ID, init=False)
    scope: str = field(default="authenticated-locked-packaged-chart-closure", init=False)
    evidence_verified: bool = field(default=False, init=False)
    repository_origin_verified: bool = field(default=False, init=False)
    rendering_verified: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class _ParsedChart:
    inspection: InspectedChartArchive
    files: tuple[tuple[str, bytes], ...]
    maximum_depth: int
    contract: ChartDependencyContract


@dataclass(frozen=True, slots=True)
class _Package:
    member_path: str
    archive_digest: str
    data: bytes = field(repr=False)
    name: str
    version: str


class _Closure:
    def __init__(self, artifacts: dict[str, dict], budget: _ClosureBudget):
        self.artifacts = artifacts
        self.budget = budget
        self.cache: dict[str, _ParsedChart] = {}
        self.charts: dict[str, LockedChart] = {}
        self.edges: dict[tuple[str, int], LockedChartEdge] = {}
        self.traversed_edges = 0

    def digest(self, data: bytes) -> str:
        digest = hashlib.sha256()
        for offset in range(0, len(data), 65536):
            self.budget.check()
            digest.update(data[offset : offset + 65536])
        self.budget.check()
        return digest.hexdigest()

    def parsed(self, data: bytes, artifact: dict, depth_offset: int) -> _ParsedChart:
        self.budget.check()
        digest = self.digest(data)
        if digest != artifact["archive_digest"]:
            raise ChartDependencyError("chart_dependency_inventory")
        parsed = self.cache.get(digest)
        if parsed is None:
            self.budget.take(len(data), "archive")
            try:
                inspection, files, maximum_depth = _inspect_chart_files(
                    data,
                    artifact,
                    self.budget,
                    cancel_event=self.budget.cancel_event,
                    deadline=self.budget.deadline,
                    depth_offset=depth_offset,
                )
            except RecursionError:
                # Preserve the existing archive owner's diagnostic boundary.
                raise ValueError("chart_archive") from None
            contents = dict(files)
            if "requirements.yaml" in contents or "requirements.lock" in contents:
                raise ChartDependencyError("chart_dependency_format")
            contract = parse_chart_dependency_contract(
                raw_chart_yaml=contents["Chart.yaml"],
                raw_chart_lock=contents.get("Chart.lock"),
                cancel_event=self.budget.cancel_event,
                deadline=self.budget.deadline,
            )
            parsed = _ParsedChart(inspection, files, maximum_depth, contract)
            self.cache[digest] = parsed
        # Both checks belong to the occurrence, never only to the digest cache.
        require(
            parsed.maximum_depth + depth_offset <= self.budget.limits["max_depth"],
            "LIMIT",
            "archive",
        )
        _validate_chart_identity(
            strict_json(parsed.inspection.metadata_json), dict(parsed.files), artifact
        )
        self.budget.check()
        return parsed

    def packages(
        self, parsed: _ParsedChart, artifact: dict, depth_offset: int
    ) -> tuple[_Package, ...]:
        contents = dict(parsed.files)
        packages = []
        sidecars = []
        identities = set()
        for path, data in parsed.files:
            self.budget.check()
            if path == "charts":
                raise ChartDependencyError("chart_dependency_format")
            if not path.startswith("charts/"):
                continue
            basename = path[len("charts/") :]
            if basename.endswith(".tgz.prov") and _PACKAGE.fullmatch(basename[:-5]):
                sidecars.append(path)
                continue
            if not _PACKAGE.fullmatch(basename):
                raise ChartDependencyError("chart_dependency_format")
            digest = self.digest(data)
            candidates = [
                self.artifacts[key]
                for key in artifact["dependencies"]
                if key in self.artifacts and self.artifacts[key]["archive_digest"] == digest
            ]
            if not candidates:
                raise ChartDependencyError("chart_dependency_inventory")
            candidate = min(candidates, key=lambda item: item["artifact_id"])
            child = self.parsed(data, candidate, depth_offset + len(path.split("/")))
            identity = (child.contract.chart_name, child.contract.chart_version)
            if identity in identities:
                raise ChartDependencyError("chart_dependency_graph")
            identities.add(identity)
            packages.append(_Package(path, digest, data, *identity))
        if any(path[:-5] not in contents for path in sidecars):
            raise ChartDependencyError("chart_dependency_format")
        return tuple(packages)

    def walk(self, artifact: dict, data: bytes, depth_offset: int, active: frozenset[str]) -> None:
        self.budget.check()
        artifact_id = artifact["artifact_id"]
        if artifact_id in active:
            raise ChartDependencyError("chart_dependency_graph")
        parsed = self.parsed(data, artifact, depth_offset)
        contract = parsed.contract
        self.charts[artifact_id] = LockedChart(
            artifact_id,
            contract.chart_name,
            contract.chart_version,
            artifact["archive_digest"],
            contract.chart_yaml_sha256,
            contract.chart_lock_sha256,
            contract.lock_digest,
        )
        packages = self.packages(parsed, artifact, depth_offset)
        consumed = set()
        for dependency in contract.dependencies:
            self.budget.check()
            self.traversed_edges += 1
            if self.traversed_edges > _MAX_EDGES:
                raise ChartDependencyError("chart_dependency_limit")
            matches = [
                package
                for package in packages
                if (package.name, package.version) == (dependency.name, dependency.version)
            ]
            if len(matches) != 1:
                raise ChartDependencyError("chart_dependency_graph")
            package = matches[0]
            candidates = [
                self.artifacts[key]
                for key in artifact["dependencies"]
                if key in self.artifacts
                and (
                    self.artifacts[key]["name"],
                    self.artifacts[key]["version"],
                    self.artifacts[key]["archive_digest"],
                )
                == (dependency.name, dependency.version, package.archive_digest)
            ]
            if len(candidates) != 1:
                raise ChartDependencyError("chart_dependency_inventory")
            child = candidates[0]
            consumed.add(package.member_path)
            edge = LockedChartEdge(
                artifact_id,
                dependency.declaration_index,
                dependency.name,
                dependency.effective_name,
                dependency.version,
                self.digest(dependency.repository.encode("ascii")),
                child["artifact_id"],
                package.archive_digest,
                package.member_path,
            )
            self.edges[(artifact_id, dependency.declaration_index)] = edge
            self.walk(
                child,
                package.data,
                depth_offset + len(package.member_path.split("/")),
                active | {artifact_id},
            )
        if len(consumed) != len(packages):
            raise ChartDependencyError("chart_dependency_graph")


def _bound_observations(result: VerifiedReleaseChartDependencies, budget: _ClosureBudget) -> None:
    observation = {
        "format_id": result.format_id,
        "scope": result.scope,
        "charts": [asdict(chart) for chart in result.charts],
        "edges": [asdict(edge) for edge in result.edges],
        "inspected_bytes": result.inspected_bytes,
        "inspected_members": result.inspected_members,
        "traversed_edge_occurrences": result.traversed_edge_occurrences,
        "evidence_verified": False,
        "repository_origin_verified": False,
        "rendering_verified": False,
        "qualified_for_runtime": False,
    }
    length = 0
    for chunk in json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).iterencode(
        observation
    ):
        budget.check()
        length += len(chunk.encode("utf-8"))
        if length > _MAX_OBSERVATION_BYTES:
            raise ChartDependencyError("chart_dependency_limit")


def verify_release_chart_dependencies(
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
) -> VerifiedReleaseChartDependencies:
    _protected_key.check_cancelled(cancel_event)
    try:
        settings = Budget.create(limits).limits
    except Denied:
        raise ChartDependencyError("chart_dependency_limit") from None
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
    # This deadline starts after authentication, never resets for a root or child,
    # and does not claim to bound the earlier signature/authentication chain.
    budget = _ClosureBudget(settings, cancel_event, time.monotonic() + 120.0)
    payloads = None
    try:
        budget.check()
        manifest = strict_json(artifacts.inventory.manifest.manifest_bytes)
        charts = {
            row["artifact_id"]: row for row in manifest["artifacts"] if row["kind"] == "chart"
        }
        if not charts:
            raise ChartDependencyError("chart_dependency_inventory")
        if len(charts) > _MAX_CHARTS:
            raise ChartDependencyError("chart_dependency_limit")
        payloads = _Payloads(artifact_root, payload_paths, cancel_event=cancel_event)
        closure = _Closure(charts, budget)
        for artifact_id in sorted(charts):
            budget.check()
            artifact = charts[artifact_id]
            # Reopen and authenticate concrete bytes even when this digest was
            # previously encountered inside another authenticated package.
            remaining = budget.remaining
            if artifact["archive_digest"] in closure.cache:
                remaining = budget.limits["max_bytes"]
            require(remaining > 0, "LIMIT", "archive")
            data = payloads.read(
                artifact["archive_digest"], bytes_limit=remaining, cancel_event=cancel_event
            )
            budget.check()
            closure.walk(artifact, data, 0, frozenset())
        result = VerifiedReleaseChartDependencies(
            artifacts,
            tuple(closure.charts[key] for key in sorted(closure.charts)),
            tuple(closure.edges[key] for key in sorted(closure.edges)),
            budget.bytes_used,
            budget.members,
            closure.traversed_edges,
        )
        _bound_observations(result, budget)
    except ChartDependencyError:
        raise
    except Denied as error:
        if error.code == "BOUNDARY_LIMIT":
            raise ChartDependencyError("chart_dependency_limit") from None
        raise ValueError("chart_archive") from None
    except (OSError, tarfile.TarError, zlib.error, EOFError, UnicodeError):
        raise ValueError("chart_archive") from None
    except (TypeError, OverflowError, RecursionError, KeyError):
        raise ChartDependencyError("chart_dependency_format") from None
    except ValueError as error:
        if str(error) in {"chart_dependency_format", "chart_dependency_deadline"}:
            raise ChartDependencyError(str(error)) from None
        raise
    finally:
        if payloads is not None:
            os.close(payloads.root)
    budget.check()
    return result
