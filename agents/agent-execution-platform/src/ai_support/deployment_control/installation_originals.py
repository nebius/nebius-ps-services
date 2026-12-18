"""Authenticated original content and observed review; no installation authority."""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from ai_support._protected_key import _CleanupPending, check_cancelled
from ai_support.configuration_review_evidence import read_configuration_review_evidence
from ai_support.configuration_review_reader import ReviewCleanupPending
from ai_support.contracts import canonical_json, strict_json

from .chart_preview import _private_directory, _write
from .configuration_review_join import join_configuration_review
from .inputs import identity
from .installation_inputs import (
    MAX_BYTES,
    InstallationReviewInputs,
    InstallationVerifier,
    _capture,
    _digest,
    _read_regular,
)
from .installation_verification import (
    VerifiedInstallationOriginals,
    _selection,
    _verify_installation_originals,
)


@dataclass(frozen=True, slots=True, repr=False)
class InstallationReviewObservation:
    """Exact observation digests and semantics, excluding raw reader-secret references."""

    intent_bytes: bytes
    evidence_digest: str
    candidate_digest: str
    review_policy_digest: str
    input_sha256: tuple[tuple[str, str], ...]
    schema_sha256: str
    release_manifest_digest: str
    review_head_commit_sha: str
    merge_commit_sha: str
    target_base_commit_sha: str
    review_base_commit_sha: str
    counted_approvals: tuple[tuple[str, str], ...]
    provider_profile: str
    started_at: str
    completed_at: str


@dataclass(frozen=True, slots=True, repr=False)
class ReviewedInstallationOriginals:
    content: VerifiedInstallationOriginals
    review: InstallationReviewObservation
    input_sha256: tuple[tuple[str, str], ...]
    started_at: str
    completed_at: str


def _raise_cleanup_custody(error):
    pending, seen = [error], set()
    while pending:
        value = pending.pop()
        if value is None or id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, (_CleanupPending, ReviewCleanupPending)):
            raise value
        pending.extend((value.__cause__, value.__context__))


def _verifier_input(verifier):
    if (
        type(verifier) is not InstallationVerifier
        or not isinstance(verifier.cosign_path, Path)
        or not verifier.cosign_path.is_absolute()
        or type(verifier.cosign_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", verifier.cosign_sha256) is None
    ):
        raise ValueError("installation_originals_verifier")


def _copy_verifier(verifier, directory, cancel_event):
    _verifier_input(verifier)
    check_cancelled(cancel_event)
    content = _read_regular(verifier.cosign_path, 256 * MAX_BYTES)
    if _digest(content) != verifier.cosign_sha256:
        raise ValueError("installation_preview_tool_digest")
    check_cancelled(cancel_event)
    return _write(directory, "cosign", content, 0o500)


def _review_inputs(review, original):
    if type(review) is not InstallationReviewInputs:
        raise ValueError("installation_originals_review_inputs")
    values = {field.name: getattr(review, field.name) for field in fields(review)}
    for field in fields(review):
        value = values[field.name]
        if field.type == "bytes":
            limit = (
                MAX_BYTES
                if field.name == "tls_ca_pem"
                else 16 * 1024
                if field.name == "reader_credential"
                else 64 * 1024
            )
            if type(value) is not bytes or not 0 < len(value) <= limit:
                raise ValueError("installation_originals_review_inputs")
        elif field.type == "str" and (
            type(value) is not str
            or not 0 < len(value.encode("utf-8", "strict")) <= 512
            or "\x00" in value
        ):
            raise ValueError("installation_originals_review_inputs")
    for field in (
        "expected_repository_binding_id",
        "expected_environment_id",
        "expected_deployment_id",
    ):
        identity(values[field])
        if values[field] != getattr(original, field):
            raise ValueError("installation_originals_review_scope")
    identity(review.review_evidence_id)
    if (
        any(not 0x21 <= value <= 0x7E for value in review.reader_credential)
        or _digest(review.tls_ca_pem) != review.expected_tls_ca_sha256
        or strict_json(review.raw_expected_review_scope)
        != {
            "kind": "deployment",
            "deployment_id": review.expected_deployment_id,
            "environment_id": review.expected_environment_id,
        }
        or review.prior_desired_commit_sha is not None
        and (
            type(review.prior_desired_commit_sha) is not str
            or re.fullmatch(r"[0-9a-f]{40}", review.prior_desired_commit_sha) is None
        )
    ):
        raise ValueError("installation_originals_review_inputs")
    del values["review_evidence_id"]
    return {**values, "raw_manifest": original.raw_manifest}


def _source_digests(original, selection, review, verifier):
    digests = {}
    for prefix, source in (("original", original), ("selection", selection), ("review", review)):
        for field in fields(source):
            value = getattr(source, field.name)
            name = prefix + "." + field.name
            if field.name == "reader_credential" or isinstance(value, Path):
                continue
            if type(value) is bytes:
                digests[name] = _digest(value)
            elif type(value) is str or value is None:
                digests[name] = _digest(canonical_json(value))
            elif field.name == "historical_manifest_inputs":
                for digest, history in value:
                    for item in fields(history):
                        digests[name + "." + digest + "." + item.name] = _digest(
                            getattr(history, item.name)
                        )
            else:
                for key, raw in value:
                    digests[name + "." + key] = _digest(
                        raw if type(raw) is bytes else canonical_json(raw)
                    )
    digests["verifier.cosign"] = verifier.cosign_sha256
    return tuple(sorted(digests.items()))


async def _joined_verification(original, selection, cosign, external_cancel, deadline):
    """Share the actual original verifier owner with local-only product preview."""
    check_cancelled(external_cancel)
    if monotonic() >= deadline:
        raise ValueError("installation_preview_deadline")
    local_cancel = threading.Event()
    pending = asyncio.to_thread(
        _verify_installation_originals, original, selection, cosign, cancel_event=local_cancel
    )
    try:
        task = asyncio.create_task(pending)
    except BaseException:
        pending.close()
        local_cancel.set()
        raise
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
        if task.done() and not task.cancelled():
            _raise_cleanup_custody(task.exception())
        if cancelled:
            raise asyncio.CancelledError


async def _joined_review(arguments, cancel_event, deadline):
    check_cancelled(cancel_event)
    if monotonic() >= deadline:
        raise ValueError("installation_originals_deadline")
    pending = read_configuration_review_evidence(**arguments)
    try:
        task = asyncio.create_task(pending)
    except BaseException:
        pending.close()
        raise
    try:
        while not task.done():
            check_cancelled(cancel_event)
            if monotonic() >= deadline:
                raise ValueError("installation_originals_deadline")
            await asyncio.sleep(0.025)
        check_cancelled(cancel_event)
        if monotonic() >= deadline:
            raise ValueError("installation_originals_deadline")
        return task.result()
    finally:
        if not task.done():
            task.cancel()
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                break
        if task.done() and not task.cancelled():
            _raise_cleanup_custody(task.exception())
        if cancelled:
            raise asyncio.CancelledError


async def review_installation_originals(
    *,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    private_directory,
    cancel_event,
    timeout_seconds=120,
):
    """Verify complete originals and their observed review without persistence or apply.

    The caller owns the empty private directory and disposes its pinned verifier
    copy after all retained cleanup owners are quiet. Reader credentials are
    transient; only reference digests survive in the returned observations.
    """
    try:
        check_cancelled(cancel_event)
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 300:
            raise ValueError("installation_originals_deadline")
        deadline = monotonic() + timeout_seconds
        started = datetime.now(UTC).isoformat()
        original_inputs, selection = _capture(original_inputs), _selection(selection)
        arguments = _review_inputs(review_inputs, original_inputs)
        _verifier_input(verifier)
        digests = _source_digests(original_inputs, selection, review_inputs, verifier)
        _private_directory(private_directory)
        cosign = _copy_verifier(verifier, private_directory, cancel_event)
        content = await _joined_verification(
            original_inputs, selection, cosign, cancel_event, deadline
        )
        observed = await _joined_review(arguments, cancel_event, deadline)
        expected = {
            "review_evidence_id": review_inputs.review_evidence_id,
            "repository_binding_id": review_inputs.expected_repository_binding_id,
            "environment_id": review_inputs.expected_environment_id,
            "deployment_id": review_inputs.expected_deployment_id,
            "application_directory": review_inputs.application_directory,
            "review_request_id": review_inputs.review_request_id,
        }
        join_configuration_review(
            content.assembly,
            observed,
            raw_revision=original_inputs.raw_revision,
            raw_manifest=original_inputs.raw_manifest,
            raw_expected_review_scope=review_inputs.raw_expected_review_scope,
            expected=expected,
        )
        check_cancelled(cancel_event)
        if monotonic() >= deadline:
            raise ValueError("installation_originals_deadline")
        projected = InstallationReviewObservation(
            **{
                field.name: getattr(observed, field.name)
                for field in fields(InstallationReviewObservation)
            }
        )
        return ReviewedInstallationOriginals(
            content, projected, digests, started, datetime.now(UTC).isoformat()
        )
    except asyncio.CancelledError:
        raise
    except (_CleanupPending, ReviewCleanupPending):
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
        RuntimeError,
        OverflowError,
        RecursionError,
    ) as error:
        _raise_cleanup_custody(error)
        raise ValueError("installation_originals_rejected") from None
