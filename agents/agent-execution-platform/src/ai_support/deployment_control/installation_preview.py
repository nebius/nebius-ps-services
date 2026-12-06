"""Read-only verified product-release preview; never an installation entry point."""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from types import MappingProxyType

from ai_support._protected_key import _CleanupPending, check_cancelled
from ai_support.contracts import canonical_json, strict_json
from ai_support.release_archives import _chart_metadata

from .chart_preview import ChartPreviewProcess, _private_directory, _write
from .installation_inputs import MAX_BYTES, _capture, _digest, _read_regular
from .installation_parsing import parse_render
from .installation_verification import (
    MAX_PREVIEW_VALUES_BYTES,
    _prepare_product_preview,
    _selection,
)

_PREFIX = "aep.nebius.com/"
_SCOPES = {
    ("", "v1", "ResourceQuota"): "Namespaced",
    ("", "v1", "Service"): "Namespaced",
    ("apps", "v1", "Deployment"): "Namespaced",
    ("batch", "v1", "Job"): "Namespaced",
    ("networking.k8s.io", "v1", "NetworkPolicy"): "Namespaced",
}


class ProductPreviewCleanupPending(RuntimeError):
    """Retain the renderer owner when cancellation could not establish quiescence."""

    def __init__(self, process):
        super().__init__("installation_preview_cleanup_unconfirmed")
        self.process = process
        self.directory = process.root


def _raise_verifier_custody(error):
    pending, seen = [error], set()
    while pending:
        value = pending.pop()
        if value is None or id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, _CleanupPending):
            raise value
        pending.extend((value.__cause__, value.__context__))


def _immutable(value):
    if type(value) is dict:
        return MappingProxyType({key: _immutable(item) for key, item in value.items()})
    if type(value) is list or type(value) is tuple:
        return tuple(_immutable(item) for item in value)
    return value


@dataclass(frozen=True, slots=True, repr=False)
class ProductPreviewTools:
    """Operator-supplied local tool pins, not a remote invocation or release grant."""

    helm_path: Path
    helm_sha256: str
    cosign_path: Path
    cosign_sha256: str
    kubernetes_version: str


@dataclass(frozen=True, slots=True, repr=False)
class ProductReleasePreview:
    release_instance_id: str
    artifact_id: str
    manifest_sha256: str
    configuration_sha256: str
    plan_sha256: str
    values_sha256: str
    archive_sha256: str
    helm_sha256: str
    kubernetes_version: str
    render_sha256: str
    normalized_resources: bytes
    scope: str = field(default="local-selected-product-release-render", init=False)
    complete_installation_rendered: bool = field(default=False, init=False)
    live_ownership_verified: bool = field(default=False, init=False)
    evidence_authenticity_verified: bool = field(default=False, init=False)
    qualified_for_apply: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _tool_inputs(tools):
    if type(tools) is not ProductPreviewTools:
        raise ValueError("installation_preview_tools")
    for path, digest in (
        (tools.helm_path, tools.helm_sha256),
        (tools.cosign_path, tools.cosign_sha256),
    ):
        if (
            not isinstance(path, Path)
            or not path.is_absolute()
            or type(digest) is not str
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        ):
            raise ValueError("installation_preview_tools")
    if (
        type(tools.kubernetes_version) is not str
        or len(tools.kubernetes_version) > 32
        or re.fullmatch(r"[1-9][0-9]*\.[0-9]+\.[0-9]+", tools.kubernetes_version) is None
    ):
        raise ValueError("installation_preview_tools")


async def _joined_verification(original, selection, cosign, external_cancel, deadline):
    """Cancellation retains the worker until its original-byte owners have stopped."""
    local_cancel = threading.Event()
    task = asyncio.create_task(
        asyncio.to_thread(
            _prepare_product_preview, original, selection, cosign, cancel_event=local_cancel
        )
    )
    try:
        while not task.done():
            check_cancelled(external_cancel)
            if monotonic() >= deadline:
                raise ValueError("installation_preview_deadline")
            await asyncio.sleep(0.025)
        check_cancelled(external_cancel)
        if monotonic() >= deadline:
            raise ValueError("installation_preview_deadline")
        return task.result()
    finally:
        if not task.done():
            local_cancel.set()
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                break
        # Retrieve a failed worker even when cancellation/timeout is the outward result.
        if task.done() and not task.cancelled():
            _raise_verifier_custody(task.exception())
        if cancelled:
            raise asyncio.CancelledError


def _normalize(prepared, objects):
    from aep_deployment.plan import normalize_installation_resources

    plan, release = strict_json(prepared.plan), strict_json(prepared.release)
    steps = {row["step_id"]: row for row in plan["steps"]}
    expected = {
        "deployment-id": plan["deployment_id"],
        "owner-id": release["owner_id"],
        "cluster-binding": release["cluster_binding"],
        "release-instance-id": release["release_instance_id"],
        "delivery-owner": release["delivery_owner"],
        "delivery-owner-ref": release["delivery_owner_ref"],
    }
    attributed = []
    for obj in objects:
        if type(obj) is not dict or set(obj) != {"apiVersion", "kind", "metadata", "spec"}:
            raise ValueError("installation_preview_object")
        metadata = obj["metadata"]
        if type(metadata) is not dict or type(obj["spec"]) is not dict:
            raise ValueError("installation_preview_object")
        annotations, labels = metadata.get("annotations"), metadata.get("labels")
        if (
            type(annotations) is not dict
            or type(labels) is not dict
            or any(key.startswith("helm.sh/hook") for key in annotations)
            or any(annotations.get(_PREFIX + key) != value for key, value in expected.items())
            or labels.get("app.kubernetes.io/instance") != release["release_name"]
            or labels.get("app.kubernetes.io/managed-by") != "Helm"
        ):
            raise ValueError("installation_preview_attribution")
        step_id = annotations.get(_PREFIX + "placement-step-id")
        step = steps.get(step_id) if type(step_id) is str else None
        if step is None or step["release_instance_id"] != release["release_instance_id"]:
            raise ValueError("installation_preview_attribution")
        attributed.append(
            dict(
                owner_instance_id=release["release_instance_id"],
                placement_step_id=step_id,
                object=obj,
            )
        )
    normalized = normalize_installation_resources(
        profile=_immutable(strict_json(prepared.profile)),
        plan=_immutable(plan),
        catalog=_immutable(strict_json(prepared.catalog)),
        rendered=_immutable(dict(objects=tuple(attributed), kind_scopes=_SCOPES)),
        cluster_owners={},
    )
    return canonical_json([dict(row) for row in normalized])


async def preview_product_release(
    *, original_inputs, selection, tools, private_directory, cancel_event, timeout_seconds=120
):
    """Authenticate complete originals, then preview one selected closed product chart.

    The caller supplies an empty private directory and trusted local tool pins.
    Files remain in that directory for caller-owned disposal after this function
    returns. Cancellation joins every verifier and Helm process before returning.
    Upstream/reused releases, retained objects and target observations are outside
    this preview. No installer, credential, database or Kubernetes client is opened.
    """
    check_cancelled(cancel_event)
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 300:
        raise ValueError("installation_preview_deadline")
    deadline = monotonic() + timeout_seconds
    original_inputs, selection = _capture(original_inputs), _selection(selection)
    _tool_inputs(tools)
    _private_directory(private_directory)
    for name, path, expected in (
        ("helm", tools.helm_path, tools.helm_sha256),
        ("cosign", tools.cosign_path, tools.cosign_sha256),
    ):
        check_cancelled(cancel_event)
        content = _read_regular(path, 256 * MAX_BYTES)
        if _digest(content) != expected:
            raise ValueError("installation_preview_tool_digest")
        _write(private_directory, name, content, 0o500)
        del content
    prepared = await _joined_verification(
        original_inputs, selection, private_directory / "cosign", cancel_event, deadline
    )
    check_cancelled(cancel_event)
    if monotonic() >= deadline:
        raise ValueError("installation_preview_deadline")
    _write(private_directory, "selected-chart.tgz", prepared.chart)
    _write(private_directory, "values.json", prepared.values)
    installed = private_directory / "installed-chart"
    installed.mkdir(mode=0o700)
    (installed / "templates").mkdir(mode=0o700)
    for name, content in prepared.installed_chart:
        _write(installed, name, content)
    release = strict_json(prepared.release)
    process = ChartPreviewProcess(
        private_directory,
        release_name=release["release_name"],
        namespace=release["namespace"],
        kubernetes_version=tools.kubernetes_version,
    )

    async def execute():
        for operation in ("show-installed", "show-archive"):
            check_cancelled(cancel_event)
            code, raw = await process.run(operation, deadline=deadline, limit=MAX_BYTES)
            if (
                code
                or _chart_metadata(raw, cancel_event=cancel_event)[1] != prepared.chart_metadata
            ):
                raise ValueError("installation_preview_metadata")
        code, raw = await process.run("template", deadline=deadline)
        if code:
            raise ValueError("installation_preview_render_failed")
        return raw

    render = asyncio.create_task(execute())
    try:
        while not render.done():
            check_cancelled(cancel_event)
            if monotonic() >= deadline:
                raise ValueError("installation_preview_deadline")
            await asyncio.sleep(0.025)
        raw = render.result()
    finally:
        if not render.done():
            render.cancel()
        cancelled = False
        while not render.done():
            try:
                await asyncio.shield(render)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                break
        if render.done() and not render.cancelled():
            render.exception()
        if not process.quiet:
            raise ProductPreviewCleanupPending(process)
        if cancelled:
            raise asyncio.CancelledError
    check_cancelled(cancel_event)
    values = strict_json(prepared.values, max_bytes=MAX_PREVIEW_VALUES_BYTES)
    count = (10 if values["foundation"] else 0) + sum(
        1 + any(port["service"] for port in row["runtime"]["ports"]) for row in values["workloads"]
    )
    resources = _normalize(prepared, parse_render(raw, expected_count=count))
    if monotonic() >= deadline:
        raise ValueError("installation_preview_deadline")
    check_cancelled(cancel_event)
    return ProductReleasePreview(
        release["release_instance_id"],
        prepared.artifact_id,
        prepared.manifest_sha256,
        prepared.configuration_sha256,
        _digest(prepared.plan),
        _digest(prepared.values),
        _digest(prepared.chart),
        tools.helm_sha256,
        tools.kubernetes_version,
        _digest(raw),
        resources,
    )
