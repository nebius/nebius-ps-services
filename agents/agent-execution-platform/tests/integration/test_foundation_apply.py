"""Pinned native offline Helm composition only; never a target-apply test.

Set AEP_HELM_EXECUTABLE and AEP_HELM_SHA256 to an independently verified Helm
4.3.2 executable. This test owns no Kubernetes credentials, client or listener.
"""

import asyncio
import dataclasses
import json
import os
import threading
from pathlib import Path
from time import monotonic

import pytest
from aep_deployment.foundation_chart import compile_foundation_values
from tests.fixtures.foundation_apply import documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control.foundation_inputs import (
    _chart_equivalence,
    _digest,
    _normalize_render,
    _read_regular,
)
from ai_support.deployment_control.foundation_observation import _documents
from ai_support.deployment_control.foundation_process import _Helm, _private_directory, _write
from ai_support.release_archives import _chart_metadata

PROJECT = Path(__file__).resolve().parents[2]


@pytest.fixture
def foundation_native_cancel():
    """The external resource owner may request cooperative cancellation here."""
    return threading.Event()


def test_pinned_helm_two_metadata_probes_and_one_offline_render(
    tmp_path, record_property, foundation_native_cancel
):
    cancel_event = threading.Event()
    executable, expected_digest = (
        os.environ.get("AEP_HELM_EXECUTABLE"),
        os.environ.get("AEP_HELM_SHA256"),
    )
    if not executable or not expected_digest:
        pytest.skip("Pinned Helm 4.3.2 executable and independent digest are required")
    raw_tool = _read_regular(Path(executable), 160 * 1024**2)
    assert _digest(raw_tool) == expected_digest
    fixture = documents(tmp_path)
    profile = next(
        row["value"]
        for row in json.loads((PROJECT / "docs/contracts/fixtures/domain.json").read_bytes())[
            "fixtures"
        ]
        if row["name"] == "DeploymentProfile-valid"
    )
    profile["spec"]["namespace_bindings"] = {
        role: role for role in ("control", "integrations", "data", "temporal", "observability")
    }
    profile["metadata"].update(name="deployment", owner="owner")
    profile["spec"]["cluster_binding"] = "cluster"
    instance = dict(fixture.instance)
    values = compile_foundation_values(
        profile=profile, deployment_id="deployment", instance=instance
    )
    instance["values_digest"] = values.sha256
    prepared = dataclasses.replace(
        fixture.prepared,
        profile=canonical_json(profile),
        instance=canonical_json(instance),
        values=values.canonical_bytes,
    )
    # The expected resource identities were declared by the fixture before render.
    assert len(json.loads(prepared.plan)["rendered_resources"]) == 14
    _chart_equivalence(prepared.chart, cancel_event=cancel_event)
    root = tmp_path / "offline"
    root.mkdir(mode=0o700)
    _private_directory(root)
    _write(root, "helm", raw_tool, 0o500)
    _write(root, "chart.tgz", prepared.chart)
    _write(root, "values.json", prepared.values)
    for name, raw in prepared.installed:
        path = root / "installed-chart" / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _write(path.parent, path.name, raw)
    process = _Helm(root)
    groups, results = [], []

    async def run():
        deadline = monotonic() + 30
        try:
            for operation, chart in (
                ("show-installed", "installed-chart"),
                ("show-archive", "chart.tgz"),
            ):
                code, output = await process.run(
                    operation, ("show", "chart", str(root / chart)), deadline=deadline
                )
                groups.append(process.child.pid)
                assert code == 0
                results.append(_chart_metadata(output, cancel_event=cancel_event)[1])
                assert process.quiet and not process._group_present()
            assert results[0] == results[1]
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
            record_property("render_sha256", _digest(output))
            assert process.quiet and not process._group_present()
        finally:
            await process.stop()

    async def supervised():
        child = asyncio.create_task(run())
        try:
            while not child.done():
                if foundation_native_cancel.is_set():
                    child.cancel()
                await asyncio.wait((child,), timeout=0.05)
            return await child
        finally:
            if not child.done():
                child.cancel()
            await asyncio.gather(child, return_exceptions=True)

    try:
        asyncio.run(supervised())
    finally:
        if process.child is not None and process.child.pid not in groups:
            groups.append(process.child.pid)
        record_property("owned_groups", json.dumps(groups))
        record_property("commands", json.dumps(process.commands))
        record_property(
            "scope",
            "two offline metadata probes and one render; no target apply or signature admission",
        )
        assert process.quiet
        for group in groups:
            with pytest.raises(ProcessLookupError):
                os.killpg(group, 0)
    assert process.commands == ["show-installed", "show-archive", "template"]
    assert not process.started
    assert not (root / "kubeconfig.json").exists()
    assert _digest(_read_regular(Path(executable), 160 * 1024**2)) == expected_digest
