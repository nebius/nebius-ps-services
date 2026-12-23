"""Preview composition controls; native signature/render evidence is explicit."""

import asyncio
import copy
import dataclasses
import os
import threading
from pathlib import Path
from time import monotonic

import pytest
from tests.fixtures.product_preview_originals import produce

from ai_support._protected_key import _CleanupPending
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_originals as originals_owner
from ai_support.deployment_control import installation_preview as owner
from ai_support.deployment_control import installation_verification as verification
from ai_support.deployment_control.installation_inputs import _digest


@pytest.fixture(scope="module")
def originals(tmp_path_factory):
    return produce(tmp_path_factory.mktemp("signed-product-originals"))


@pytest.fixture
def prepared(originals):
    """Explicit unit input, not an authenticated observation or native proof."""
    source = originals.original
    plan = strict_json(source.raw_plan)
    release = next(row for row in plan["releases"] if row["release_instance_id"] == "product")
    manifest = strict_json(source.raw_manifest)
    chart = next(row for row in manifest["artifacts"] if row["catalog_id"] == "chart:aep")
    archive = (source.artifact_root / chart["archive_digest"]).read_bytes()
    installed, metadata = verification._chart_equivalence(archive, cancel_event=threading.Event())
    return verification.VerifiedInstallationOriginals(
        canonical_json(originals.profile),
        source.raw_plan,
        source.deployment_catalog_bytes,
        canonical_json(release),
        dict(originals.selection.values_by_release)["product"],
        archive,
        installed,
        metadata,
        chart["artifact_id"],
        plan["configuration_digest"],
        plan["release_manifest_digest"],
        None,  # Explicit unit observation; no verification claim.
    )


@pytest.fixture
def unit_tools(tmp_path):
    for name in ("helm-source", "cosign-source"):
        (tmp_path / name).write_bytes(b"unit-only-not-executed")
    return owner.ProductPreviewTools(
        tmp_path / "helm-source",
        _digest(b"unit-only-not-executed"),
        tmp_path / "cosign-source",
        _digest(b"unit-only-not-executed"),
        "1.35.0",
    )


def workspace(tmp_path):
    path = tmp_path / "preview"
    path.mkdir(mode=0o700)
    return path


def test_values_limit_matches_release_binding_and_rejects_before_work(originals):
    from aep_deployment.instance_bindings import MAX_VALUES_BYTES

    assert verification.MAX_PREVIEW_VALUES_BYTES == MAX_VALUES_BYTES
    accepted = dataclasses.replace(
        originals.selection, values_by_release=(("product", b" " * (1024**2 + 1)),)
    )
    assert verification._selection(accepted) is accepted
    with pytest.raises(ValueError, match="preview_values"):
        verification._selection(
            dataclasses.replace(
                accepted, values_by_release=(("product", b" " * (MAX_VALUES_BYTES + 1)),)
            )
        )
    with pytest.raises(ValueError):
        verification._selection(dataclasses.replace(accepted, values_by_release=[]))


def test_tool_drift_rejects_before_verifier_or_renderer(
    originals, unit_tools, tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        originals_owner, "_verify_installation_originals", lambda *a, **k: calls.append(1)
    )
    tools = dataclasses.replace(unit_tools, helm_sha256="0" * 64)
    target = workspace(tmp_path)
    with pytest.raises(ValueError, match="tool_digest"):
        asyncio.run(
            owner.preview_product_release(
                original_inputs=originals.original,
                selection=originals.selection,
                tools=tools,
                private_directory=target,
                cancel_event=threading.Event(),
            )
        )
    assert not calls and list(target.iterdir()) == []


@pytest.mark.parametrize("wrapped", [False, True])
def test_verifier_custody_survives_cancellation_and_wrapped_errors(tmp_path, monkeypatch, wrapped):
    started = threading.Event()
    pending = _CleanupPending(object(), tmp_path)

    def verifier(*args, cancel_event):
        started.set()
        assert cancel_event.wait(5)
        if wrapped:
            try:
                raise pending
            except RuntimeError as exc:
                raise ValueError("wrapper") from exc
        raise pending

    monkeypatch.setattr(originals_owner, "_verify_installation_originals", verifier)

    async def run():
        task = asyncio.create_task(
            owner._joined_verification(None, None, None, threading.Event(), monotonic() + 10)
        )
        while not started.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(_CleanupPending) as caught:
            await task
        assert caught.value is pending

    asyncio.run(run())


def test_verifier_cancellation_joins_worker_before_return(monkeypatch):
    started, stopped = threading.Event(), threading.Event()

    def verifier(*args, cancel_event):
        started.set()
        assert cancel_event.wait(5)
        stopped.set()
        raise RuntimeError("verification_cancelled")

    monkeypatch.setattr(originals_owner, "_verify_installation_originals", verifier)

    async def run():
        task = asyncio.create_task(
            owner._joined_verification(None, None, None, threading.Event(), monotonic() + 10)
        )
        while not started.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()

    asyncio.run(run())


@pytest.mark.parametrize("trigger", ["task-cancel", "external-cancel", "deadline"])
def test_renderer_unconfirmed_cleanup_retains_actual_owner(
    originals, prepared, unit_tools, tmp_path, monkeypatch, trigger
):
    started = asyncio.Event()
    instances = []

    async def verified(*args):
        return prepared

    class Process:
        def __init__(self, root, **kwargs):
            self.root, self.quiet = root, True
            instances.append(self)

        async def run(self, *args, **kwargs):
            self.quiet = False
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                raise ValueError("modeled_cleanup_unconfirmed")

    monkeypatch.setattr(owner, "_joined_verification", verified)
    monkeypatch.setattr(owner, "ChartPreviewProcess", Process)
    clock = [0.0]
    monkeypatch.setattr(owner, "monotonic", lambda: clock[0])

    async def run():
        cancellation = threading.Event()
        target = workspace(tmp_path)
        task = asyncio.create_task(
            owner.preview_product_release(
                original_inputs=originals.original,
                selection=originals.selection,
                tools=unit_tools,
                private_directory=target,
                cancel_event=cancellation,
            )
        )
        await started.wait()
        if trigger == "task-cancel":
            task.cancel()
        elif trigger == "external-cancel":
            cancellation.set()
        else:
            clock[0] = 121
        with pytest.raises(owner.ProductPreviewCleanupPending) as caught:
            await task
        assert caught.value.process is instances[0]
        assert caught.value.directory == target and target.is_dir()
        assert not instances[0].quiet

    asyncio.run(run())


def quota(prepared):
    plan, release = strict_json(prepared.plan), strict_json(prepared.release)
    annotations = {
        "deployment-id": plan["deployment_id"],
        "owner-id": release["owner_id"],
        "cluster-binding": release["cluster_binding"],
        "release-instance-id": release["release_instance_id"],
        "delivery-owner": release["delivery_owner"],
        "delivery-owner-ref": release["delivery_owner_ref"],
        "placement-step-id": "foundation",
    }
    return dict(
        apiVersion="v1",
        kind="ResourceQuota",
        metadata=dict(
            name="aep-foundation-quota",
            namespace=release["namespace"],
            labels={
                "app.kubernetes.io/instance": release["release_name"],
                "app.kubernetes.io/managed-by": "Helm",
            },
            annotations={owner._PREFIX + k: v for k, v in annotations.items()},
        ),
        spec={},
    )


@pytest.mark.parametrize(
    "key",
    [
        "deployment-id",
        "owner-id",
        "cluster-binding",
        "release-instance-id",
        "delivery-owner",
        "delivery-owner-ref",
        "placement-step-id",
    ],
)
def test_render_attribution_is_checked_before_normalization(prepared, key):
    obj = quota(prepared)
    assert len(strict_json(owner._normalize(prepared, (obj,)))) == 1
    for value in (None, "foreign"):
        changed = copy.deepcopy(obj)
        changed["metadata"]["annotations"][owner._PREFIX + key] = value
        with pytest.raises(ValueError, match="attribution"):
            owner._normalize(prepared, (changed,))


def test_render_unknown_scope_collision_hook_and_list_are_rejected(prepared):
    original = quota(prepared)
    with pytest.raises(ValueError):
        owner._normalize(prepared, (original, original))
    for field, value in (("apiVersion", "v9"), ("kind", "Namespace"), ("kind", "List")):
        obj = copy.deepcopy(original)
        obj[field] = value
        with pytest.raises(ValueError):
            owner._normalize(prepared, (obj,))
    obj = copy.deepcopy(original)
    obj["metadata"]["annotations"]["helm.sh/hook"] = "pre-install"
    with pytest.raises(ValueError):
        owner._normalize(prepared, (obj,))


@pytest.fixture
def native_tools():
    cosign, helm = os.environ.get("AEP_COSIGN_EXECUTABLE"), os.environ.get("AEP_TEST_HELM")
    if not cosign or not helm:
        pytest.skip("Explicit pinned Cosign and Helm paths required for native preview proof")
    paths = [Path(p).resolve(strict=True) for p in (helm, cosign)]
    return owner.ProductPreviewTools(
        paths[0], _digest(paths[0].read_bytes()), paths[1], _digest(paths[1].read_bytes()), "1.35.0"
    )


@pytest.fixture
def current_package_resources(tmp_path, monkeypatch):
    """Native component input; ordinary-wheel production is verified separately."""
    from ai_support import configuration_artifacts

    root = Path(__file__).resolve().parents[2]
    package = tmp_path / "package-data"
    (package / "schemas").mkdir(parents=True)
    for relative in ("schemas/domain.schema.json", "current-human-access.json"):
        (package / relative).write_bytes((root / "src/ai_support/data" / relative).read_bytes())
    (package / "agent-runtime.uv.lock").write_bytes((root / "uv.lock").read_bytes())
    monkeypatch.setattr(configuration_artifacts, "DATA", package)
    from ai_support import human_access_catalog

    monkeypatch.setattr(human_access_catalog, "DATA", package)


def test_native_original_signatures_selected_archive_render_and_ownership(
    originals, native_tools, current_package_resources, tmp_path
):
    result = asyncio.run(
        owner.preview_product_release(
            original_inputs=originals.original,
            selection=originals.selection,
            tools=native_tools,
            private_directory=workspace(tmp_path),
            cancel_event=threading.Event(),
        )
    )
    rows = strict_json(result.normalized_resources)
    # Independently declared current packaging members plus the five explicit
    # registry, permission and model-content records. Tenant budgets stay private.
    expected_artifacts = {
        "chart:aep",
        "chart:barman-cloud",
        "chart:cert-manager",
        "chart:cloudnative-pg",
        "chart:cnpg-cluster",
        "chart:grafana",
        "chart:grafana-mcp",
        "chart:loki",
        "chart:opentelemetry-collector",
        "chart:redis-ha",
        "chart:strimzi-kafka-operator",
        "chart:tempo-distributed",
        "chart:temporal",
        "chart:victoriametrics-cluster",
        "chart:victoriametrics-mcp",
        "codec:aep-payload-codec",
        "dataset:aep-evaluation",
        "human-permissions",
        "image:aep-agent-runner",
        "image:aep-backend",
        "image:aep-frontend",
        "image:aep-installer",
        "image:aep-integrations",
        "image:aep-site-connector",
        "image:aep-task-sandbox",
        "image:aep-temporal-server",
        "image:barman-cloud",
        "image:cert-manager",
        "image:cnpg-operator",
        "image:grafana",
        "image:grafana-mcp",
        "image:kafka",
        "image:loki",
        "image:otel-contrib",
        "image:pgbouncer",
        "image:postgresql-pgvector",
        "image:redis",
        "image:strimzi",
        "image:tempo",
        "image:temporal-admin-tools",
        "image:temporal-ui",
        "image:victoriametrics",
        "image:victoriametrics-mcp",
        "model-policy",
        "model-schema",
        "model-tools",
        "policy:aep-policy",
        "registry-v2",
        "schema:aep-knowledge-schema",
        "schema:aep-memory-schema",
        "schema:aep-schema",
        "skill_bundle:aep-skills",
        "tool:aep-installer-toolchain",
        "tool:github-mcp",
        "wheel:aep-python",
    }
    expected_releases = {
        "activation-release",
        "app-db-release",
        "application-schema-release",
        "barman-release",
        "certificates-release",
        "cnpg-release",
        "configuration-import-release",
        "installation-reservation-release",
        "knowledge-schema-release",
        "memory-schema-release",
        "otel-cluster-release",
        "otel-export-release",
        "otel-node-release",
        "product",
        "protected-control-release",
        "redis-release",
        "temporal-bootstrap-release",
        "temporal-db-release",
        "temporal-release",
        "temporal-schema-release",
        "verification-release",
    }
    artifacts = strict_json(originals.original.raw_manifest)["artifacts"]
    releases = strict_json(originals.original.raw_plan)["releases"]
    assert len(artifacts) == originals.artifact_count == len(expected_artifacts) == 55
    assert {row["artifact_id"] for row in artifacts} == expected_artifacts
    assert len(releases) == originals.release_count == len(expected_releases) == 21
    assert {row["release_instance_id"] for row in releases} == expected_releases
    assert len([row for row in rows if row["kind"] == "ResourceQuota"]) == 5
    assert len([row for row in rows if row["kind"] == "NetworkPolicy"]) == 5
    assert any(
        row["kind"] == "Deployment" and row["placement_step_id"] == "workers" for row in rows
    )
    assert all(row["owner_instance_id"] == "product" for row in rows)
    assert result.archive_sha256 == _digest((tmp_path / "preview/selected-chart.tgz").read_bytes())
    assert not result.complete_installation_rendered
    assert not result.live_ownership_verified
    assert not result.evidence_authenticity_verified
    assert not result.qualified_for_apply and not result.qualified_for_runtime


def test_native_altered_selected_archive_rejects_before_render(
    originals, native_tools, current_package_resources, tmp_path
):
    original = originals.original
    manifest = strict_json(original.raw_manifest)
    chart = next(row for row in manifest["artifacts"] if row["catalog_id"] == "chart:aep")
    changed = tmp_path / "payloads"
    changed.mkdir(mode=0o700)
    for digest, name in original.payload_paths:
        raw = (original.artifact_root / name).read_bytes()
        if digest == chart["archive_digest"]:
            raw = bytes([raw[0] ^ 1]) + raw[1:]
        (changed / name).write_bytes(raw)
    source = dataclasses.replace(original, artifact_root=changed)
    target = workspace(tmp_path)
    with pytest.raises(ValueError, match="^payload_digest$"):
        asyncio.run(
            owner.preview_product_release(
                original_inputs=source,
                selection=originals.selection,
                tools=native_tools,
                private_directory=target,
                cancel_event=threading.Event(),
            )
        )
    assert not (target / "selected-chart.tgz").exists()
    assert not (target / "installed-chart").exists()
