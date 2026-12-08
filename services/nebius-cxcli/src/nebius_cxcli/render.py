"""Render orchestration for Terraform and Flux artifacts."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from .component_sources import SourceProfile
from .flux_render import render_flux
from .infra_render import render_terraform_artifacts
from .mk8s_gpu import materialize_mk8s_gpu_app_values, prune_inactive_mk8s_gpu_app_rows
from .mysterybox_eso import materialize_mysterybox_eso_app_values
from .observability import (
    materialize_observability_app_values,
    materialize_observability_infra_values,
)
from .paths import ProjectPaths
from .project_bundle_transaction import ProjectBundleTransaction, normalize_project_bundle_target
from .soperator_child_charts import materialize_soperator_child_chart_values
from .soperator_config_materialization import (
    _materialize_soperator_component_defaults,
    _materialize_soperator_render_only_values,
)
from .ssh_trust import DEFAULT_SSH_KNOWN_HOSTS_FILENAME


@dataclass(frozen=True)
class RenderResult:
    files_written: list[Path]


@dataclass(frozen=True)
class ProjectGenerationPlan:
    """Complete render-owned postimage for one project transaction."""

    writes: dict[Path, bytes]
    removals: tuple[Path, ...]
    sha256: str
    expected_preimages: dict[Path, str]
    preimage_sha256: str


_LIFECYCLE_REPORT_FILENAMES = frozenset(
    {
        "deploy-report.md",
        "wireguard-client-verification.md",
        "wireguard-client-verification.json",
        "tailscale-report.json",
        "tailscale-client-verification.json",
        "ordinary-apps-baseline.json",
        "deployment-applications.json",
        # Admission is refreshed by validation during an executing lifecycle.
        # A render tombstone would invalidate its own committed generation.
        "compatibility-admission.json",
        "soperator-campaign-application-generations.json",
        "soperator-campaign-dependencies.json",
        "soperator-release-reconcile.json",
        "soperator-upgrade-report.md",
        "soperator-upgrade-report.json",
        "migrate-node-group-report.md",
        "migrate-node-group-report.json",
        "upgrade-node-template-report.md",
        "upgrade-node-template-report.json",
    }
)
_LIFECYCLE_REPORT_GLOBS = (
    "acceptance-benchmark-report*.json",
    "acceptance-smoke-report*.json",
    "cluster-inventory-report*.json",
    "deploy-smoke-report*.json",
    "deploy-gpu-stack-readiness-report*.json",
    "deploy-gpu-visibility-report*.json",
    # Written by every deployment validation run; it is runtime evidence, not
    # render output, and must not change the project generation snapshot.
    "observability-ingestion-report*.json",
    "soperator-campaign-checks-*.json",
    "soperator-checks-*.json",
    "soperator-fast-readiness-*.json",
    "destroy-*.json",
    # Unsupported predecessor receipts require explicit operator retirement.
    "soperator-destroy-*.json",
    # Frozen by the operation itself just before it seals; counting it would make
    # the operation's own final authority check see project drift.
    "soperator-operation-completion-*.json",
    "soperator-install-render-repair-*.json",
    "soperator-install-checks-repair-*.json",
    "soperator-install-rest-repair-*.json",
    "soperator-install-login-repair-*.json",
    "soperator-install-collector-repair-*.json",
    "soperator-install-gpu-maintenance-repair-*.json",
    "soperator-install-runtime-repair-*.json",
    "soperator-protected-data-plane-*.json",
    "soperator-protected-source-ownership-*.json",
    "soperator-recovery-*.json",
    "soperator-release-intent-*.json",
    "soperator-release-reconcile-*.json",
    "soperator-release-snapshot-*.json",
    "soperator-observability-*.json",
    "soperator-slurm-actions-*.json",
    "soperator-upgrade-admission-*.json",
)
_LIFECYCLE_REPORT_DIRNAMES = frozenset({".locks", "soperator-clusters", "soperator-discovery"})
_REPORT_JSON_REF_RE = re.compile(r"`([^`/\\]+\.json)`")
_TERRAFORM_RUNTIME_NAMES = frozenset(
    {
        ".terraform",
        "terraform.tfstate.d",
        "terraform.tfstate",
        "terraform.tfstate.backup",
        ".terraform.tfstate.lock.info",
    }
)


def _terraform_runtime_artifact(path: Path, paths: ProjectPaths) -> bool:
    """Classify runtime paths only inside the generated Terraform working directory."""
    return any(
        path.is_relative_to(root)
        and path != root
        and path.relative_to(root).parts[0] in _TERRAFORM_RUNTIME_NAMES
        for root in paths.terraform_dirs
    )


def reset_generated_bundle(paths: ProjectPaths) -> None:
    """Remove the previously generated bundle completely."""
    if paths.generated_dir.exists():
        shutil.rmtree(paths.generated_dir)


def staged_generated_paths(paths: ProjectPaths) -> ProjectPaths:
    """Create a sibling staging directory for a transactional generated/ replacement."""
    staging_dir = Path(
        tempfile.mkdtemp(
            prefix=".generated-staging-",
            dir=paths.project_dir,
        )
    ).resolve()
    return replace(
        paths,
        generated_dir=staging_dir,
        infra_dir=staging_dir / "infra",
        flux_dir=staging_dir / "flux",
        reports_dir=staging_dir / "reports",
    )


def _lifecycle_report_artifact_names(reports_dir: Path) -> tuple[str, ...]:
    if not reports_dir.is_dir():
        return ()
    names = {name for name in _LIFECYCLE_REPORT_FILENAMES if (reports_dir / name).is_file()}
    for pattern in _LIFECYCLE_REPORT_GLOBS:
        names.update(path.name for path in reports_dir.glob(pattern) if path.is_file())
    for report_name in tuple(names):
        if not report_name.endswith(".md"):
            continue
        with suppress(OSError, UnicodeDecodeError):
            report_text = (reports_dir / report_name).read_text(encoding="utf-8")
            for match in _REPORT_JSON_REF_RE.finditer(report_text):
                names.add(match.group(1))
    return tuple(sorted(names))


def _lifecycle_report_artifact_dirnames(reports_dir: Path) -> tuple[str, ...]:
    if not reports_dir.is_dir():
        return ()
    return tuple(
        sorted(name for name in _LIFECYCLE_REPORT_DIRNAMES if (reports_dir / name).is_dir())
    )


def _lifecycle_report_artifact_paths(reports_dir: Path) -> tuple[Path, ...]:
    paths = {reports_dir / name for name in _lifecycle_report_artifact_names(reports_dir)}
    for dirname in _lifecycle_report_artifact_dirnames(reports_dir):
        paths.update(path for path in (reports_dir / dirname).rglob("*") if path.is_file())
    return tuple(sorted(path for path in paths if path.is_file()))


def render_replaceable_generated_files(paths: ProjectPaths) -> tuple[Path, ...]:
    """Return existing generated files that render will replace or remove."""
    if not paths.generated_dir.exists():
        return ()
    preserved_reports = set(_lifecycle_report_artifact_paths(paths.reports_dir))
    return tuple(
        sorted(
            path
            for path in paths.generated_dir.rglob("*")
            if path.is_file()
            and path not in preserved_reports
            and not _terraform_runtime_artifact(path, paths)
            and not _flux_bootstrap_artifact(path, paths)
            and path != paths.generated_dir / DEFAULT_SSH_KNOWN_HOSTS_FILENAME
        )
    )


def _flux_bootstrap_artifact(path: Path, paths: ProjectPaths) -> bool:
    """Return whether ``path`` is a file `flux bootstrap` committed, which render never owns."""
    try:
        parts = path.relative_to(paths.flux_dir).parts
    except ValueError:
        return False
    return len(parts) > 3 and parts[0] == "targets" and parts[2] == "flux-system"


def _project_generation_snapshot_digest(
    *,
    project_dir: Path,
    files: dict[Path, bytes],
) -> str:
    payload = [
        {
            "path": path.relative_to(project_dir).as_posix(),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        for path, content in sorted(
            files.items(),
            key=lambda item: item[0].relative_to(project_dir).as_posix(),
        )
    ]
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def project_generation_snapshot_sha256(paths: ProjectPaths) -> str:
    """Hash the exact config plus render-owned generated-file postimage."""

    files: dict[Path, bytes] = {}
    for path in (paths.config_path, *render_replaceable_generated_files(paths)):
        canonical = path.resolve()
        try:
            metadata = path.lstat()
        except FileNotFoundError as exc:
            raise RuntimeError(f"project generation target is missing: {path}") from exc
        if path.is_symlink() or not path.is_file() or metadata.st_nlink != 1:
            raise RuntimeError(f"project generation target is unsafe: {path}")
        files[canonical] = path.read_bytes()
    return _project_generation_snapshot_digest(
        project_dir=paths.project_dir.resolve(),
        files=files,
    )


def project_generation_plan_postimage_sha256(
    *,
    project_dir: Path,
    plan: ProjectGenerationPlan,
) -> str:
    """Hash the exact config plus generated postimage represented by a plan."""

    return _project_generation_snapshot_digest(
        project_dir=project_dir.resolve(),
        files={path.resolve(): bytes(content) for path, content in plan.writes.items()},
    )


def build_project_generation_plan(
    *,
    final_paths: ProjectPaths,
    staged_paths: ProjectPaths,
    config_path: Path,
    config_content: bytes | str,
) -> ProjectGenerationPlan:
    """Build exact writes and tombstones without targeting runtime artifacts."""

    from .wireguard_dependencies import assert_rendered_access_continuity

    assert_rendered_access_continuity(final_paths, staged_paths)

    encoded_config = (
        config_content.encode("utf-8") if isinstance(config_content, str) else bytes(config_content)
    )
    canonical_config_path = normalize_project_bundle_target(
        final_paths.project_dir,
        config_path,
    )
    writes: dict[Path, bytes] = {canonical_config_path: encoded_config}
    staged_destinations: set[Path] = set()
    for staged in render_replaceable_generated_files(staged_paths):
        if staged.is_symlink():
            raise RuntimeError(f"staged generated file is an unsafe symlink: {staged}")
        relative = staged.relative_to(staged_paths.generated_dir)
        destination = final_paths.generated_dir / relative
        staged_destinations.add(destination)
        writes[destination] = staged.read_bytes()

    current_render_owned = set(render_replaceable_generated_files(final_paths))
    removals = tuple(sorted(current_render_owned - staged_destinations))
    expected_preimages = {
        path: _project_generation_target_preimage(path) for path in (*writes, *removals)
    }
    sha256, preimage_sha256 = project_generation_plan_fingerprints(
        project_dir=final_paths.project_dir,
        writes=writes,
        removals=removals,
        expected_preimages=expected_preimages,
    )
    return ProjectGenerationPlan(
        writes=writes,
        removals=removals,
        sha256=sha256,
        expected_preimages=expected_preimages,
        preimage_sha256=preimage_sha256,
    )


def completed_render_generation_matches(
    *,
    paths: ProjectPaths,
    desired: ProjectGenerationPlan,
    admitted_sha256: str,
    admitted_preimage_sha256: str,
) -> bool:
    """Verify an admitted publication after its tombstones have taken effect.

    A fresh render cannot reproduce deleted-file preimages. Recover those
    from the completed transaction, verify both admitted digests, and prove
    every current render-owned byte. Lifecycle receipts belong to their
    writers, so a historical render deletion cannot own their later contents.
    """
    journal = ProjectBundleTransaction(paths.project_dir).completed_generation()
    if journal is None or journal["generationSha256"] != admitted_sha256:
        return False
    writes: dict[Path, bytes] = {}
    removals: list[Path] = []
    preimages: dict[Path, str] = {}
    lifecycle = set(_lifecycle_report_artifact_paths(paths.reports_dir))
    for item in journal["targets"]:
        target = normalize_project_bundle_target(paths.project_dir, Path(item["path"]))
        preimages[target] = item["oldSha256"]
        if item["action"] == "write":
            content = desired.writes.get(target)
            if (
                content is None
                or "sha256:" + hashlib.sha256(content).hexdigest() != item["newSha256"]
            ):
                return False
            if _project_generation_target_preimage(target) != item["newSha256"]:
                return False
            writes[target] = content
        else:
            removals.append(target)
            observed = _project_generation_target_preimage(target)
            if target not in lifecycle and observed != "absent":
                return False
    if set(writes) != set(desired.writes) or not set(desired.removals) <= set(removals):
        return False
    return project_generation_plan_fingerprints(
        project_dir=paths.project_dir,
        writes=writes,
        removals=tuple(sorted(removals)),
        expected_preimages=preimages,
    ) == (admitted_sha256, admitted_preimage_sha256)


def _project_generation_target_preimage(path: Path) -> str:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return "absent"
    if path.is_symlink() or not path.is_file() or metadata.st_nlink != 1:
        raise RuntimeError(f"canonical generated target is unsafe: {path}")
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def project_generation_plan_fingerprints(
    *,
    project_dir: Path,
    writes: dict[Path, bytes],
    removals: tuple[Path, ...],
    expected_preimages: dict[Path, str],
) -> tuple[str, str]:
    """Return stable postimage and preimage digests for an exact generation plan."""

    digest_payload = []
    for path, content in sorted(
        writes.items(),
        key=lambda item: item[0].relative_to(project_dir).as_posix(),
    ):
        digest_payload.append(
            {
                "action": "write",
                "path": path.relative_to(project_dir).as_posix(),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    for path in removals:
        digest_payload.append(
            {
                "action": "delete",
                "path": path.relative_to(project_dir).as_posix(),
            }
        )
    encoded_plan = json.dumps(
        digest_payload,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    preimage_payload = [
        {
            "path": path.relative_to(project_dir).as_posix(),
            "sha256": digest,
        }
        for path, digest in sorted(
            expected_preimages.items(),
            key=lambda item: item[0].relative_to(project_dir).as_posix(),
        )
    ]
    encoded_preimages = json.dumps(
        preimage_payload,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return (
        "sha256:" + hashlib.sha256(encoded_plan).hexdigest(),
        "sha256:" + hashlib.sha256(encoded_preimages).hexdigest(),
    )


def _preserve_lifecycle_report_artifacts(
    staged_paths: ProjectPaths,
    final_paths: ProjectPaths,
) -> None:
    names = _lifecycle_report_artifact_names(final_paths.reports_dir)
    dirnames = _lifecycle_report_artifact_dirnames(final_paths.reports_dir)
    if not names and not dirnames:
        return
    staged_paths.reports_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        source = final_paths.reports_dir / name
        target = staged_paths.reports_dir / name
        if not source.is_file() or target.exists():
            continue
        shutil.copy2(source, target)
    for name in dirnames:
        source = final_paths.reports_dir / name
        target = staged_paths.reports_dir / name
        if not source.is_dir():
            continue
        _copy_missing_lifecycle_report_tree(source, target)


def _preserve_flux_bootstrap_artifacts(
    staged_paths: ProjectPaths,
    final_paths: ProjectPaths,
) -> None:
    """Keep the `flux-system/` manifests `flux bootstrap` committed inside a target.

    Flux owns those files and commits them to the customer repository. A render
    that dropped them would show up as a deletion in the next commit of the
    bundle, and the next bootstrap would have to recreate them. They are kept
    only for targets the new render still produces.
    """
    final_targets = final_paths.flux_dir / "targets"
    if not final_targets.is_dir():
        return
    for target_dir in sorted(final_targets.iterdir()):
        source = target_dir / "flux-system"
        staged_target = staged_paths.flux_dir / "targets" / target_dir.name
        if source.is_symlink() or not source.is_dir() or not staged_target.is_dir():
            continue
        destination = staged_target / "flux-system"
        if destination.exists():
            continue
        shutil.copytree(source, destination, symlinks=True)


def _copy_missing_lifecycle_report_tree(source: Path, target: Path) -> None:
    if source.is_file():
        if target.exists():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return
    if not source.is_dir() or (target.exists() and not target.is_dir()):
        return
    target.mkdir(parents=True, exist_ok=True)
    for child in source.iterdir():
        _copy_missing_lifecycle_report_tree(child, target / child.name)


def _preserve_terraform_runtime_artifacts(
    staged_paths: ProjectPaths, final_paths: ProjectPaths
) -> None:
    """Carry current state and caches through promotion without following links."""
    for final_root, staged_root in zip(
        final_paths.terraform_dirs, staged_paths.terraform_dirs, strict=True
    ):
        for name in sorted(_TERRAFORM_RUNTIME_NAMES):
            source = final_root / name
            if not source.exists() and not source.is_symlink():
                continue
            target = staged_root / name
            if target.exists() or target.is_symlink():
                raise RuntimeError(
                    f"staged render contains conflicting Terraform runtime: {target}"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target, follow_symlinks=False)


@contextmanager
def _preserve_ssh_trust(staged_paths: ProjectPaths, final_paths: ProjectPaths) -> Iterator[None]:
    """Keep runtime pins through publication, excluding concurrent enrollment."""
    destination = staged_paths.generated_dir / DEFAULT_SSH_KNOWN_HOSTS_FILENAME
    if destination.exists() or destination.is_symlink():
        raise RuntimeError("Staged render cannot supply SSH trust")
    try:
        directory = os.open(final_paths.generated_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        yield
        return
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("SSH trust is being updated; retry render") from None
        name = DEFAULT_SSH_KNOWN_HOSTS_FILENAME
        try:
            source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            source = None
        if source is not None:
            with os.fdopen(source, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_nlink != 1
                    or info.st_mode & 0o022
                    or info.st_size > 1024 * 1024
                ):
                    raise RuntimeError("Cannot preserve unsafe SSH trust during render")
                data = stream.read(1024 * 1024 + 1)
                if len(data) > 1024 * 1024:
                    raise RuntimeError("Cannot preserve oversized SSH trust during render")
            target = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(target, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
        yield
    finally:
        os.close(directory)


def _recover_interrupted_generated_swap(final_paths: ProjectPaths) -> None:
    """Finish or undo a generated/ swap that a crash left half done.

    The swap is two renames. A process killed between them leaves the previous
    bundle, with its local Terraform state, only in a backup directory.
    """
    backups = sorted(final_paths.project_dir.glob(".generated-backup-*"))
    if not backups:
        return
    if final_paths.generated_dir.exists():
        promoted = any(
            path.is_file() and path.relative_to(final_paths.generated_dir).parts[0] != "reports"
            for path in final_paths.generated_dir.rglob("*")
        )
        if not promoted:
            # A later command may have recreated an empty generated/ (for a report).
            # The backup is then still the only copy of the previous bundle.
            raise RuntimeError(
                f"An interrupted render left the previous bundle in {backups[0].name} and "
                "generated/ holds no rendered files. Move generated/ aside, rename the "
                "backup to generated/, then run the command again."
            )
        # The swap completed; only the cleanup was lost.
        for backup in backups:
            shutil.rmtree(backup)
        return
    if len(backups) != 1:
        raise RuntimeError(
            "Several interrupted generated-bundle backups exist in "
            f"{final_paths.project_dir}; keep the one to restore as generated/ and remove the rest."
        )
    backups[0].rename(final_paths.generated_dir)


def promote_staged_generated_paths(
    staged_paths: ProjectPaths,
    final_paths: ProjectPaths,
    *,
    config: Any = None,
) -> None:
    """Swap a fully rendered staged bundle into the canonical generated/ path."""
    from .wireguard_dependencies import assert_rendered_access_continuity

    _recover_interrupted_generated_swap(final_paths)
    assert_rendered_access_continuity(final_paths, staged_paths, config)
    backup_dir: Path | None = None
    runtime = ExitStack()
    try:
        runtime.enter_context(_preserve_ssh_trust(staged_paths, final_paths))
        _preserve_lifecycle_report_artifacts(staged_paths, final_paths)
        _preserve_flux_bootstrap_artifacts(staged_paths, final_paths)
        _preserve_terraform_runtime_artifacts(staged_paths, final_paths)
        if final_paths.generated_dir.exists():
            backup_dir = final_paths.project_dir / f".generated-backup-{uuid4().hex}"
            final_paths.generated_dir.rename(backup_dir)
        staged_paths.generated_dir.rename(final_paths.generated_dir)
    except BaseException:
        if (
            backup_dir is not None
            and backup_dir.exists()
            and not final_paths.generated_dir.exists()
        ):
            backup_dir.rename(final_paths.generated_dir)
        raise
    finally:
        runtime.close()
        if staged_paths.generated_dir.exists():
            shutil.rmtree(staged_paths.generated_dir, ignore_errors=True)
    if backup_dir is not None and backup_dir.exists():
        shutil.rmtree(backup_dir)


def _render_project_to_paths(
    config: Any,
    paths: ProjectPaths,
    *,
    component_output_values: dict[str, Any] | None = None,
    source_profile: SourceProfile = SourceProfile.PORTABLE,
) -> RenderResult:
    """Render Terraform and Flux artifacts into the provided target paths."""
    if isinstance(config, dict):
        _materialize_soperator_component_defaults(config)
        _materialize_soperator_render_only_values(config)
    prune_inactive_mk8s_gpu_app_rows(config)
    materialize_mk8s_gpu_app_values(config)
    materialize_soperator_child_chart_values(config)
    materialize_observability_infra_values(config)
    materialize_observability_app_values(config)
    materialize_mysterybox_eso_app_values(
        config,
        component_output_values=component_output_values,
    )
    paths.infra_dir.mkdir(parents=True, exist_ok=True)
    paths.flux_dir.mkdir(parents=True, exist_ok=True)
    paths.reports_dir.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    written.extend(render_terraform_artifacts(config, paths, source_profile=source_profile))
    written.extend(render_flux(config, paths, component_output_values=component_output_values))
    return RenderResult(files_written=sorted(written))


def render_project(
    config: Any,
    paths: ProjectPaths,
    *,
    component_output_values: dict[str, Any] | None = None,
    source_profile: SourceProfile = SourceProfile.PORTABLE,
) -> RenderResult:
    """Render Terraform and Flux artifacts transactionally for one validated config."""
    staged_paths = staged_generated_paths(paths)
    try:
        staged_result = _render_project_to_paths(
            config,
            staged_paths,
            component_output_values=component_output_values,
            source_profile=source_profile,
        )
        promote_staged_generated_paths(staged_paths, paths, config=config)
    except Exception:
        reset_generated_bundle(staged_paths)
        raise
    return RenderResult(
        files_written=sorted(
            paths.generated_dir / item.relative_to(staged_paths.generated_dir)
            for item in staged_result.files_written
        )
    )
