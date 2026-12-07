"""Real pinned Cosign and authenticated TLS review of original installation inputs.

Source trials explicitly stage current package resources. Set the test-only
AEP_TEST_ORIGINALS_INSTALLED=1 for a separately proven ordinary-wheel replay;
that mode requires actual packaged resources and never replaces their owner.
Synthetic artifact/evidence content is not executed or qualified for deployment.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path

import pytest
from tests.fixtures.reviewed_installation_originals import (
    ReviewedOriginals,
    observed_children,
    owned_directory,
    resign_revision,
)
from tests.unit.test_configuration_assembly import signed
from tests.unit.test_configuration_review_evidence import H, M, P
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.contracts import DATA, canonical_json

pytestmark = pytest.mark.local_network


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def package_resources(request):
    selected = os.environ.get("AEP_TEST_ORIGINALS_INSTALLED", "0")
    if selected == "0":
        request.getfixturevalue("current_package_resources")
    else:
        assert selected == "1", "Invalid installed-origin test selection"
        assert (DATA / "agent-runtime.uv.lock").is_file(), "Installed runtime resource missing"


@pytest.fixture
def verifier():
    from ai_support.deployment_control.installation_originals import InstallationVerifier

    value = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not value:
        pytest.skip("Explicit existing pinned Cosign executable required")
    path = Path(value).resolve(strict=True)
    return InstallationVerifier(path, digest(path.read_bytes()))


@pytest.fixture
def trial(package_resources, monkeypatch):
    with owned_directory() as directory, observed_children(monkeypatch):
        value = ReviewedOriginals(directory)
        try:
            yield value
        finally:
            value.close()


def arguments(trial, verifier):
    return {
        "original_inputs": trial.original,
        "selection": trial.signed.selection,
        "review_inputs": trial.review_inputs(),
        "verifier": verifier,
        "private_directory": trial.workspace(),
        "cancel_event": threading.Event(),
    }


def execute(values):
    from ai_support.deployment_control.installation_originals import review_installation_originals

    return asyncio.run(review_installation_originals(**values))


def test_actual_signatures_and_tls_review_agree_on_exact_originals(trial, verifier):
    values = arguments(trial, verifier)
    result = execute(values)
    observed = result.review
    intent = json.loads(observed.intent_bytes)
    assert observed.merge_commit_sha == M and observed.review_head_commit_sha == H
    assert intent["configuration_digest"] == digest(trial.original.raw_payload)
    assert observed.release_manifest_digest == digest(trial.original.raw_manifest)
    assert observed.counted_approvals == (("10", "111"),)
    assert result.content.configuration_sha256 == digest(trial.original.raw_payload)
    assert result.content.manifest_sha256 == digest(trial.original.raw_manifest)
    assert result.content.plan == trial.original.raw_plan
    assert len(trial.calls) == 42 and sum(row["raw_blob"] for row in trial.calls) == 8
    assert all(row["method"] == "GET" and row["authenticated"] for row in trial.calls)
    assert all(row["raw_accept"] == row["raw_blob"] for row in trial.calls)
    assert {row["version"] for row in trial.calls} == {"2026-03-10"}
    assert datetime.fromisoformat(result.started_at) <= datetime.fromisoformat(observed.started_at)
    assert datetime.fromisoformat(observed.completed_at) <= datetime.fromisoformat(
        result.completed_at
    )
    hashes = dict(result.input_sha256)
    for name in ("raw_revision", "raw_payload", "raw_manifest"):
        assert hashes["original." + name] == digest(getattr(trial.original, name))
    assert not hasattr(observed, "evidence_bytes")
    assert trial.arguments["reader_credential"] not in observed.intent_bytes
    assert trial.arguments["reader_credential"].decode() not in repr(result)
    assert trial.arguments["reader_credential"].decode() not in repr(values["review_inputs"])
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.completed_at = result.started_at
    assert digest((values["private_directory"] / "cosign").read_bytes()) == verifier.cosign_sha256


@pytest.mark.parametrize(
    "case",
    ["project", "scope-deployment", "scope-environment", "repository", "deployment", "environment"],
)
def test_selected_scope_and_original_selectors_refuse_before_repository_io(trial, verifier, case):
    values = arguments(trial, verifier)
    review = values["review_inputs"]
    if case in {"project", "scope-deployment", "scope-environment"}:
        scope = json.loads(review.raw_expected_review_scope)
        if case == "project":
            scope = {
                "kind": "project",
                "tenant_id": "fixture-tenant",
                "application_project_id": "fixture-project",
            }
        else:
            scope["deployment_id" if case == "scope-deployment" else "environment_id"] = "foreign"
        policy = json.loads(review.raw_policy)
        policy["review_scope"] = scope
        values["review_inputs"] = dataclasses.replace(
            review,
            raw_expected_review_scope=canonical_json(scope),
            raw_policy=canonical_json(policy),
        )
    else:
        name = {
            "repository": "expected_repository_binding_id",
            "deployment": "expected_deployment_id",
            "environment": "expected_environment_id",
        }[case]
        values["review_inputs"] = dataclasses.replace(review, **{name: "foreign"})
    with pytest.raises(ValueError):
        execute(values)
    assert not trial.calls


@pytest.mark.parametrize(
    "case",
    [
        "commit",
        "payload",
        "manifest",
        "schema",
        "directory",
        "request",
        "policy",
        "head",
        "review-id",
        "signature",
    ],
)
def test_mismatched_original_or_observed_input_cannot_return_reviewed_content(
    trial, verifier, case
):
    values = arguments(trial, verifier)
    if case == "commit":
        values["original_inputs"] = resign_revision(trial.original, commit_sha="a" * 40)
    elif case == "payload":
        files = dict(trial.files)
        profile = json.loads(files["application.yaml"])
        profile["spec"]["services"][0]["residency"] = "different-synthetic-region"
        files["application.yaml"] = canonical_json(profile)
        trial.source(tuple(files.items()))
    elif case == "manifest":
        files = dict(trial.files)
        files["release.yaml"] = canonical_json({"release_manifest_digest": "e" * 64})
        trial.source(tuple(files.items()))
    elif case == "schema":
        manifest = json.loads(trial.original.raw_manifest)
        manifest["configuration_schema_digest"] = "f" * 64
        raw = canonical_json(manifest)
        public, key, bundle = signed(raw)
        trust = json.loads(trial.original.release_trust_policy)
        trust["trusted_keys"] = [
            {"signer_identity": manifest["signer_identity"], "public_key_digest": key}
        ]
        signature = json.loads(trial.original.release_signature)
        signature.update(manifest_digest=digest(raw), bundle_digest=digest(bundle))
        values["original_inputs"] = dataclasses.replace(
            trial.original,
            raw_manifest=raw,
            release_public_key_pem=public,
            release_bundle_bytes=bundle,
            release_trust_policy=canonical_json(trust),
            release_signature=canonical_json(signature),
        )
    elif case in {"directory", "request", "review-id"}:
        name, value = {
            "directory": ("application_directory", "other/directory"),
            "request": ("review_request_id", "4"),
            "review-id": ("review_evidence_id", "other-review"),
        }[case]
        values["review_inputs"] = dataclasses.replace(values["review_inputs"], **{name: value})
    elif case == "policy":
        policy = json.loads(trial.arguments["raw_policy"])
        policy["rules"][0]["required_approvals"] = 2
        values["review_inputs"] = dataclasses.replace(
            values["review_inputs"], raw_policy=canonical_json(policy)
        )
    elif case == "head":
        trial.data[P + "/pulls/3"]["head"]["sha"] = "b" * 40
    else:
        bundle = json.loads(trial.original.configuration_bundle_bytes)
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        values["original_inputs"] = dataclasses.replace(
            trial.original, configuration_bundle_bytes=canonical_json(bundle)
        )
    with pytest.raises(ValueError) as failure:
        execute(values)
    assert trial.arguments["reader_credential"].decode() not in str(failure.value)
    assert all(row["method"] == "GET" for row in trial.calls)


@pytest.mark.parametrize("case", ["credential", "tls"])
def test_real_authentication_and_tls_failure_returns_no_content(trial, verifier, case):
    values = arguments(trial, verifier)
    if case == "credential":
        values["review_inputs"] = dataclasses.replace(
            values["review_inputs"], reader_credential=b"wrong-fixture-reader"
        )
    else:
        ca = certificate_material()[0]
        values["review_inputs"] = dataclasses.replace(
            values["review_inputs"], tls_ca_pem=ca, expected_tls_ca_sha256=digest(ca)
        )
    with pytest.raises(ValueError):
        execute(values)
    assert (
        not trial.calls
        if case == "tls"
        else trial.calls and not any(row["authenticated"] for row in trial.calls)
    )


@pytest.mark.parametrize("external", [False, True])
def test_cancel_during_actual_tls_read_joins_client_and_completed_verifier(
    trial, verifier, external
):
    from ai_support.deployment_control.installation_originals import review_installation_originals

    trial.block_review = True
    values = arguments(trial, verifier)

    async def run():
        task = asyncio.create_task(review_installation_originals(**values))
        try:
            assert await asyncio.to_thread(trial.received.wait, 15)
            if external:
                values["cancel_event"].set()
            else:
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 10)
        finally:
            trial.release.set()
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 10)

    asyncio.run(run())
    assert len(trial.calls) == 1 and trial.calls[0]["authenticated"]


def test_cancel_joins_actual_stopped_pinned_cosign_child(package_resources, verifier, monkeypatch):
    from ai_support.deployment_control.installation_originals import review_installation_originals

    with (
        owned_directory() as directory,
        observed_children(monkeypatch, stop_verifier=True) as received,
    ):
        trial = ReviewedOriginals(directory)
        try:
            values = arguments(trial, verifier)

            async def run():
                task = asyncio.create_task(review_installation_originals(**values))
                try:
                    assert await asyncio.to_thread(received.wait, 10)
                    task.cancel()
                    await asyncio.sleep(0)
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await asyncio.wait_for(task, 15)
                finally:
                    if not task.done():
                        task.cancel()
                        with pytest.raises(asyncio.CancelledError):
                            await asyncio.wait_for(task, 10)

            asyncio.run(run())
            assert not trial.calls
        finally:
            trial.close()


def test_original_preview_stays_local_and_uses_actual_helm(trial, verifier):
    from ai_support.deployment_control.installation_preview import (
        ProductPreviewTools,
        preview_product_release,
    )

    selected = os.environ.get("AEP_TEST_HELM")
    if not selected:
        pytest.skip("Explicit existing Helm executable required")
    helm = Path(selected).resolve(strict=True)
    tools = ProductPreviewTools(
        helm, digest(helm.read_bytes()), verifier.cosign_path, verifier.cosign_sha256, "1.35.0"
    )
    result = asyncio.run(
        preview_product_release(
            original_inputs=trial.original,
            selection=trial.signed.selection,
            tools=tools,
            private_directory=trial.workspace(),
            cancel_event=threading.Event(),
        )
    )
    assert result.configuration_sha256 == digest(trial.original.raw_payload)
    assert result.manifest_sha256 == digest(trial.original.raw_manifest)
    assert not result.qualified_for_apply and not result.qualified_for_runtime
    assert not trial.calls and json.loads(result.normalized_resources)
