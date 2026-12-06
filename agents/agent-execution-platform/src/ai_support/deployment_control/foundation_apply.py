"""One private, original-input Foundation install; no public activation path."""

from __future__ import annotations

import asyncio
import base64
import os
import threading
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

from ai_support import configuration_artifacts
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import coordination as protocol
from ai_support.deployment_control import kubernetes_ownership as kube
from ai_support.deployment_control.foundation_inputs import (
    FoundationOriginalInputs,
    _Authority,
    _digest,
    _invocation,
    _normalize_render,
    _pairs,
    _read_regular,
    _target,
    _verify,
)
from ai_support.deployment_control.foundation_observation import _absent, _documents
from ai_support.deployment_control.foundation_process import _Helm, _private_directory, _write
from ai_support.deployment_control.inputs import protected_read, timestamp
from ai_support.login_credentials import KubernetesRuntime
from ai_support.release_archives import _chart_metadata
from ai_support.release_artifacts import _Payloads


class FoundationApplyError(ValueError):
    """Fixed content-free pre-dispatch failure; never an approval or retry grant."""


@dataclass(frozen=True, slots=True, repr=False)
class FoundationApplyObservation:
    state: str
    intent_sha256: str
    coordination: protocol.CoordinationObservation | None
    child_exit_code: int | None
    qualified_for_runtime: bool = field(default=False, init=False)


def _rehash(original: FoundationOriginalInputs, *, cancel_event: threading.Event) -> None:
    for root, paths in (
        (original.artifact_root, original.payload_paths),
        (original.evidence_root, original.evidence_paths),
    ):
        payloads = _Payloads(root, _pairs(paths, str), cancel_event=cancel_event)
        try:
            for digest in payloads.paths:
                payloads.read(digest, cancel_event=cancel_event)
        finally:
            os.close(payloads.root)


def _credential_config(runtime: KubernetesRuntime, ca: bytes, bearer: bytes) -> bytes:
    text = bearer.decode("ascii")
    if not text or len(text) > 16384 or any(ord(char) < 33 or ord(char) > 126 for char in text):
        raise ValueError("foundation_credential")
    return canonical_json(
        {
            "apiVersion": "v1",
            "kind": "Config",
            "preferences": {},
            "clusters": [
                {
                    "name": "target",
                    "cluster": {
                        "server": runtime.api_origin,
                        "certificate-authority-data": base64.b64encode(ca).decode(),
                    },
                }
            ],
            "users": [{"name": "installer", "user": {"token": text}}],
            "contexts": [
                {
                    "name": "apply",
                    "context": {
                        "cluster": "target",
                        "user": "installer",
                        "namespace": runtime.namespace,
                    },
                }
            ],
            "current-context": "apply",
        }
    )


async def _settle(owner, intent_digest, exit_code, authority):
    observation = None
    with suppress(Exception):
        observation = await owner._foundation_readback(authority)
    if (
        observation is not None
        and observation.state in {"observed", "failed"}
        and observation.holder_identity == ""
    ):
        return FoundationApplyObservation(observation.state, intent_digest, observation, exit_code)
    if not owner._blocked and not owner._released:
        with suppress(Exception):
            observation = await owner.mark_unknown()
    return FoundationApplyObservation("unknown", intent_digest, observation, exit_code)


def _cancelled(cancel_event):
    if type(cancel_event) is not threading.Event:
        raise TypeError("cancel_event")
    if cancel_event.is_set():
        raise asyncio.CancelledError


async def _verify_originals(original, target, cosign, *, cancel_event):
    """Retain and join the fixed verifier thread before releasing its files."""
    _cancelled(cancel_event)
    pending = asyncio.to_thread(_verify, original, target, cosign, cancel_event=cancel_event)
    try:
        task = asyncio.create_task(pending)
    except BaseException:
        pending.close()
        cancel_event.set()
        raise
    try:
        while not task.done():
            _cancelled(cancel_event)
            await asyncio.wait((task,), timeout=0.05)
        _cancelled(cancel_event)
        return task.result()
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    finally:
        if not task.done():
            cancel_event.set()
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    cancel_event.set()
                except Exception:
                    break
            with suppress(BaseException):
                task.result()
        elif cancel_event.is_set():
            with suppress(BaseException):
                task.result()


async def apply_foundation(
    *,
    original: FoundationOriginalInputs,
    target_path: Path,
    invocation_path: Path,
    cosign_executable: Path,
    helm_executable: Path,
    private_directory: Path,
    cancel_event: threading.Event,
) -> FoundationApplyObservation:
    """Authenticate originals, render once and own at most one first-install child.

    The protected target/invocation are independent inputs. The private directory
    must be new, empty and mode 0700. No verifier callback or success assertion is
    accepted. Returned observations never qualify a release or enable local auth.
    """
    process = None
    submitted = False
    owner = None
    intent_digest = ""
    exit_code = None
    credential_files = []
    root = private_directory
    try:
        _cancelled(cancel_event)
        _private_directory(root)
        target, target_raw, runtime = _target(target_path)
        invocation, invocation_raw = _invocation(invocation_path)
        expires = timestamp(invocation["expires_at"])
        if expires <= kube._now():
            raise ValueError("foundation_expired")
        ca, bearer = (
            protected_read(runtime.ca_file, 65536),
            protected_read(runtime.token_file, 16384),
        )
        # Tool copies are independently pinned before any child sees them.
        for name, executable, digest in (
            ("helm", helm_executable, invocation["helm_sha256"]),
            ("cosign", cosign_executable, invocation["cosign_sha256"]),
        ):
            raw = _read_regular(executable, 160 * 1024**2)
            if _digest(raw) != digest:
                raise ValueError("foundation_tool")
            _write(root, name, raw, 0o500)
        prepared = await _verify_originals(
            original, target, root / "cosign", cancel_event=cancel_event
        )
        _cancelled(cancel_event)
        instance = strict_json(prepared.instance)
        _write(root, "chart.tgz", prepared.chart)
        _write(root, "values.json", prepared.values)
        for name, raw in prepared.installed:
            path = root / "installed-chart" / name
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            _write(path.parent, path.name, raw)
        intent = {
            "schema_version": 1,
            "deployment_id": target["deployment_id"],
            "environment_id": target["environment_id"],
            "owner_id": target["owner_id"],
            "cluster_binding": target["cluster_binding"],
            "control_namespace": target["control_namespace"],
            "api_origin": runtime.api_origin,
            "ca_sha256": _digest(ca),
            "operation_id": invocation["operation_id"],
            "attempt_id": invocation["attempt_id"],
            "expires_at": invocation["expires_at"],
            "instance_id": instance["instance_id"],
            "chart_artifact_id": prepared.chart_artifact_id,
            "release_manifest_sha256": _digest(original.raw_manifest),
            "configuration_manifest_sha256": _digest(original.raw_revision),
            "configuration_sha256": _digest(original.raw_payload),
            "profile_sha256": _digest(prepared.profile),
            "plan_sha256": _digest(prepared.plan),
            "chart_sha256": _digest(prepared.chart),
            "values_sha256": _digest(prepared.values),
            "tool_sha256": invocation["helm_sha256"],
        }
        intent_raw = canonical_json(intent)
        intent_digest = _digest(intent_raw)
        intent_path = _write(root, "intent.json", intent_raw)
        authority = _Authority(
            prepared,
            target_path,
            target_raw,
            invocation_path,
            invocation_raw,
            runtime,
            ca,
            bearer,
            helm_executable,
            cosign_executable,
            root,
            cancel_event,
        )
        process = _Helm(root, authority)
        deadline = monotonic() + min(60.0, (expires - kube._now()).total_seconds())
        shown = []
        for operation, chart in (
            ("show-installed", "installed-chart"),
            ("show-archive", "chart.tgz"),
        ):
            code, output = await process.run(
                operation, ("show", "chart", str(root / chart)), deadline=deadline
            )
            _cancelled(cancel_event)
            if code:
                raise ValueError("foundation_chart_probe")
            shown.append(_chart_metadata(output, cancel_event=cancel_event))
        if shown[0][1] != shown[1][1]:
            raise ValueError("foundation_chart_interpretation")
        code, output = await process.run(
            "template",
            (
                "template",
                instance["release_name"],
                str(root / "chart.tgz"),
                "--namespace",
                instance["namespace"],
                "--values",
                str(root / "values.json"),
                "--no-hooks",
                "--skip-crds",
            ),
            deadline=deadline,
        )
        _cancelled(cancel_event)
        if code:
            raise ValueError("foundation_render")
        objects = _documents(output)
        _normalize_render(prepared, objects)
        _write(root, "render.yaml", output)

        def unchanged():
            try:
                _cancelled(cancel_event)
                authority.check()
            except Exception:
                if owner is not None:
                    owner._blocked = True
                raise

        unchanged()
        _rehash(original, cancel_event=cancel_event)
        if configuration_artifacts._schemas()[2] != prepared.schema:
            raise ValueError("foundation_schema_changed")
        for name, content in (
            ("target-ca.pem", ca),
            ("target-token", bearer),
            ("kubeconfig.json", _credential_config(runtime, ca, bearer)),
        ):
            credential_files.append(_write(root, name, content))
        private_runtime = KubernetesRuntime(
            runtime.api_origin, runtime.namespace, credential_files[0], credential_files[1]
        )
        async with protocol.coordination(private_runtime, intent_path) as owner:
            try:
                await owner.acquire()
                unchanged()
                _rehash(original, cancel_event=cancel_event)
                await _absent(owner._reader, objects, instance)
                unchanged()
                submitted = True
                await owner.submit()  # Includes exact receipt/Lease-pointer reread before spawn.
                unchanged()

                async def pulse():
                    while True:
                        await asyncio.sleep(5)
                        unchanged()
                        await owner.renew()

                remaining = owner._reader.remaining()
                tasks = []
                try:
                    heartbeat = asyncio.create_task(pulse())
                    tasks.append(heartbeat)
                    install = asyncio.create_task(
                        process.run(
                            "install",
                            (
                                "install",
                                instance["release_name"],
                                str(root / "chart.tgz"),
                                "--namespace",
                                instance["namespace"],
                                "--kubeconfig",
                                str(credential_files[2]),
                                "--values",
                                str(root / "values.json"),
                                "--no-hooks",
                                "--skip-crds",
                                "--server-side=false",
                                "--wait=hookOnly",
                                "--timeout",
                                f"{remaining:.3f}s",
                                "--hide-notes",
                                "--output",
                                "json",
                                "--description",
                                "aep-foundation:" + intent_digest,
                            ),
                            deadline=owner._reader.deadline,
                        )
                    )
                    tasks.append(install)
                    done, _ = await asyncio.wait(
                        (heartbeat, install), return_when=asyncio.FIRST_COMPLETED
                    )
                    if heartbeat in done:
                        heartbeat.result()
                        raise ValueError("foundation_renewal_stopped")
                    exit_code, _ = install.result()
                    unchanged()
                    # A nonzero exit does not replace actual independent postconditions.
                    observation = await owner._finish_foundation(
                        prepared, objects, process, shown[1][0], authority
                    )
                    _cancelled(cancel_event)
                    return FoundationApplyObservation(
                        "observed", intent_digest, observation, exit_code
                    )
                finally:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    joined = asyncio.gather(*tasks, return_exceptions=True)
                    interrupted = False
                    while not joined.done():
                        try:
                            await asyncio.shield(joined)
                        except asyncio.CancelledError:
                            interrupted = True
                    joined.result()
                    if interrupted:
                        raise asyncio.CancelledError
            except Exception:
                _cancelled(cancel_event)
                if submitted:
                    if process.spawn_failed and not owner._blocked:
                        unchanged()
                        with suppress(Exception):
                            observation = await owner._finish_unstarted_foundation(
                                prepared, objects, process, authority
                            )
                            _cancelled(cancel_event)
                            return FoundationApplyObservation(
                                "failed", intent_digest, observation, None
                            )
                    settled = await _settle(owner, intent_digest, exit_code, authority)
                    _cancelled(cancel_event)
                    return settled
                raise
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    except Exception:
        _cancelled(cancel_event)
        if submitted:
            return FoundationApplyObservation("unknown", intent_digest, None, exit_code)
        raise FoundationApplyError("foundation_pre_dispatch_failed") from None
    finally:
        cancelled = False
        if process is not None:
            cleanup = asyncio.create_task(process.stop())
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancel_event.set()
                    cancelled = True
            cleanup.result()
        if process is None or process.quiet:
            # No credential deletion before a positive retained child/group barrier.
            for path in credential_files:
                path.unlink(missing_ok=True)
        if cancelled:
            raise asyncio.CancelledError
