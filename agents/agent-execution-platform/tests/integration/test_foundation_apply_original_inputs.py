"""Real signed-original admission and offline render; no Kubernetes target apply."""

import asyncio
import base64
import dataclasses
import json
import os
import threading
from pathlib import Path
from time import monotonic

import pytest
from tests.fixtures.foundation_original_inputs import digest, produce, retain

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.foundation_inputs import (
    _normalize_render,
    _read_regular,
    _verify,
)
from ai_support.deployment_control.foundation_observation import _documents
from ai_support.deployment_control.foundation_process import _Helm, _private_directory, _write
from ai_support.release_archives import _chart_metadata


@pytest.fixture
def foundation_native_cancel():
    """Cooperative cancellation owned by the external native resource supervisor."""
    return threading.Event()


@pytest.fixture
def originals(tmp_path, record_property):
    wheel, verifier = (
        os.environ.get("AEP_FOUNDATION_APPLICATION_WHEEL"),
        os.environ.get("AEP_COSIGN_EXECUTABLE"),
    )
    if not wheel or not verifier:
        pytest.skip("Current ordinary application wheel and pinned Cosign are required")
    fixture = produce(tmp_path, Path(wheel))
    index = retain(tmp_path, fixture.original, fixture.target, "original-inputs")
    record_property("original_input_index", str(index))
    record_property("original_input_sha256", digest(index.read_bytes()))
    return fixture, Path(verifier)


def test_real_original_verifiers_then_exact_offline_helm(
    originals, tmp_path, record_property, foundation_native_cancel
):
    fixture, cosign = originals
    executable, expected_digest = (
        os.environ.get("AEP_HELM_EXECUTABLE"),
        os.environ.get("AEP_HELM_SHA256"),
    )
    if not executable or not expected_digest:
        pytest.skip("Pinned Helm 4.3.2 executable and independent digest are required")
    prepared = _verify(fixture.original, fixture.target, cosign, cancel_event=threading.Event())
    assert prepared.original is fixture.original
    assert prepared.plan == fixture.original.raw_plan
    assert fixture.artifact_count == 61 and fixture.instance_count == 27
    instance = strict_json(prepared.instance)
    tool = _read_regular(Path(executable), 160 * 1024**2)
    assert digest(tool) == expected_digest
    root = tmp_path / "offline"
    root.mkdir(mode=0o700)
    _private_directory(root)
    _write(root, "helm", tool, 0o500)
    _write(root, "chart.tgz", prepared.chart)
    _write(root, "values.json", prepared.values)
    for name, raw in prepared.installed:
        path = root / "installed-chart" / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _write(path.parent, path.name, raw)
    process = _Helm(root)
    groups = []

    async def commands():
        deadline = monotonic() + 30
        shown = []
        try:
            for operation, chart in (
                ("show-installed", "installed-chart"),
                ("show-archive", "chart.tgz"),
            ):
                code, output = await process.run(
                    operation, ("show", "chart", str(root / chart)), deadline=deadline
                )
                groups.append(process.child.pid)
                assert code == 0 and process.quiet and not process._group_present()
                shown.append(_chart_metadata(output)[1])
            assert shown[0] == shown[1]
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
            groups.append(process.child.pid)
            assert code == 0
            _normalize_render(prepared, _documents(output))
            record_property("render_sha256", digest(output))
        finally:
            await process.stop()

    async def supervised():
        task = asyncio.create_task(commands())
        try:
            while not task.done():
                if foundation_native_cancel.is_set():
                    task.cancel()
                await asyncio.wait((task,), timeout=0.05)
            return await task
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        asyncio.run(supervised())
    finally:
        if process.child is not None and process.child.pid not in groups:
            groups.append(process.child.pid)
        record_property("helm_groups", json.dumps(groups))
        record_property("helm_commands", json.dumps(process.commands))
        assert process.quiet
        for group in groups:
            with pytest.raises(ProcessLookupError):
                os.killpg(group, 0)
    assert process.commands == ["show-installed", "show-archive", "template"]
    assert not process.started and not (root / "kubeconfig.json").exists()
    assert digest(_read_regular(Path(executable), 160 * 1024**2)) == expected_digest
    record_property("original_payloads", len(fixture.original.payload_paths))
    record_property("original_evidence_files", len(fixture.original.evidence_paths))
    record_property(
        "scope",
        "signed synthetic original integrity and offline normalization; no approval, release qualification or target apply",
    )


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        ("configuration-signature", "configuration_signature"),
        ("release-signature", "release_signature"),
        ("other-payload", "payload_digest"),
        ("evidence", "payload_missing"),
        ("full-plan", "foundation_full_plan"),
        ("independent-target", "foundation_target_join"),
    ],
)
def test_real_original_chain_rejects_changed_inputs_without_helm(
    originals, mutation, expected_error, tmp_path, record_property
):
    fixture, cosign = originals
    original, target = fixture.original, dict(fixture.target)
    if mutation in {"configuration-signature", "release-signature"}:
        field = (
            "configuration_bundle_bytes"
            if mutation.startswith("configuration")
            else "release_bundle_bytes"
        )
        bundle = strict_json(getattr(original, field))
        signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
        signature[-1] ^= 1
        bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
        changed = {field: canonical_json(bundle)}
        if mutation == "release-signature":
            metadata = strict_json(original.release_signature)
            metadata["bundle_digest"] = digest(changed[field])
            changed["release_signature"] = canonical_json(metadata)
        original = dataclasses.replace(original, **changed)
    elif mutation == "other-payload":
        row = next(
            row
            for row in strict_json(original.raw_manifest)["artifacts"]
            if row["artifact_id"] == "image:aep-frontend"
        )
        path = original.artifact_root / dict(original.payload_paths)[row["digest"]]
        path.write_bytes(path.read_bytes() + b"\n")
    elif mutation == "evidence":
        original = dataclasses.replace(original, evidence_paths=original.evidence_paths[1:])
    elif mutation == "full-plan":
        plan = strict_json(original.raw_plan)
        next(row for row in plan["instances"] if row["unit_id"] == "core")["needs"] = []
        original = dataclasses.replace(original, raw_plan=canonical_json(plan))
    else:
        target["owner_id"] = "unrelated-owner"
    changed_index = retain(tmp_path, original, target, "changed-inputs")
    record_property("changed_input_index", str(changed_index))
    record_property("changed_input_sha256", digest(changed_index.read_bytes()))
    with pytest.raises(ValueError, match="^" + expected_error + "$"):
        _verify(original, target, cosign, cancel_event=threading.Event())
