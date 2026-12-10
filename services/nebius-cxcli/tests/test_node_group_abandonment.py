"""Abandonment exercises real generation publication with deterministic cloud boundaries."""

from __future__ import annotations

import copy
import hashlib
import json
from contextlib import nullcontext
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from nebius_cxcli import cli
from nebius_cxcli import node_group_abandonment as abandonment
from nebius_cxcli.mk8s_node_group_migration import (
    MigrationConfigTransitionStore,
    _new_receipt,
    _write,
    create_or_resume_node_group_migration,
    load_node_group_migration_receipt,
    node_group_migration_receipt_path,
)
from nebius_cxcli.operation_config_authority import apply_project_generation_transition, file_sha256
from nebius_cxcli.project_bundle_transaction import ProjectBundleTransaction
from nebius_cxcli.render import ProjectGenerationPlan, project_generation_snapshot_sha256
from nebius_cxcli.terraform_backend import TerraformBackendSettings
from test_mk8s_node_group_migration import _intent
from test_operation_config_authority import _paths

NG = "nebius_mk8s_v1_node_group"
GPU = "nebius_compute_v1_gpu_cluster"
SOURCE = 'module.cluster.nebius_mk8s_v1_node_group.this["worker"]'
REPLACEMENT = 'module.cluster.nebius_mk8s_v1_node_group.this["worker-b200"]'
OWNED_GPU = 'module.cluster.nebius_compute_v1_gpu_cluster.this["workers-b200"]'


def _values(identities):
    return {
        "root_module": {
            "resources": [
                {
                    "address": address,
                    "type": row["type"],
                    "mode": "managed",
                    "index": address.split('["')[-1].removesuffix('"]'),
                    "values": {"id": row["id"]},
                }
                for address, row in identities.items()
            ]
        }
    }


def _plan(before, after):
    return {
        "complete": True,
        "prior_state": {"values": _values(before)},
        "planned_values": _values(after),
        "resource_changes": [
            {
                "address": address,
                "type": row["type"],
                "mode": "managed",
                "change": {
                    "actions": ["no-op"] if address in after else ["delete"],
                    "before": {"id": row["id"]},
                    "after": {"id": row["id"]} if address in after else None,
                    "after_unknown": {},
                },
            }
            for address, row in before.items()
        ],
    }


def _scope():
    return {
        "retained": {SOURCE: {"type": NG, "id": "source"}},
        "deletes": {REPLACEMENT: {"type": NG, "id": "replacement"}},
    }


@pytest.mark.parametrize(
    "bad",
    [
        "update",
        "create",
        "replace",
        "import",
        "move",
        "deposed",
        "unknown",
        "retained-id",
        "unrelated-delete",
        "drift",
        "drift-change",
        "drift-before",
        "incomplete",
        "omitted",
    ],
)
def test_plan_rejects_every_action_outside_exact_frozen_deletes(bad):
    scope = _scope()
    before = scope["retained"] | scope["deletes"]
    plan = _plan(before, scope["retained"])
    row = plan["resource_changes"][1]
    if bad in {"update", "create", "replace"}:
        row["change"]["actions"] = {
            "update": ["update"],
            "create": ["create"],
            "replace": ["delete", "create"],
        }[bad]
    elif bad == "import":
        row["change"]["importing"] = {"id": "foreign"}
    elif bad == "move":
        row["previous_address"] = "old"
    elif bad == "deposed":
        row["deposed"] = "deadbeef"
    elif bad == "unknown":
        row["change"]["after_unknown"] = {"id": True}
    elif bad == "retained-id":
        plan["planned_values"] = _values({SOURCE: {"type": NG, "id": "changed"}})
    elif bad == "unrelated-delete":
        row["address"] = "unrelated"
    elif bad.startswith("drift"):
        plan["resource_drift"] = [
            {
                "address": SOURCE,
                "type": NG,
                "change": {"actions": ["delete"], "before": {"id": "source"}, "after": None},
            }
        ]
        if bad == "drift-change":
            plan["resource_drift"][0]["change"] = "malformed"
        if bad == "drift-before":
            plan["resource_drift"][0]["change"]["before"] = "malformed"
    elif bad == "incomplete":
        plan["complete"] = False
    else:
        plan["resource_changes"].pop(0)
    with pytest.raises(RuntimeError):
        abandonment.validate_abandonment_plan(plan, scope)


def test_plan_allows_only_exact_deletion_then_final_noop():
    scope = _scope()
    plan = _plan(scope["retained"] | scope["deletes"], scope["retained"])
    abandonment.validate_abandonment_plan(plan, scope)
    with pytest.raises(RuntimeError):
        abandonment.validate_abandonment_plan(plan, scope, final=True)
    abandonment.validate_abandonment_plan(
        _plan(scope["retained"], scope["retained"]), scope, final=True
    )


class Fixture:
    def __init__(self, tmp_path, monkeypatch, *, replacement=True, owned_gpu=True):
        self.paths = _paths(tmp_path)
        self.paths.generated_dir.mkdir()
        self.config = self.paths.config_path
        self.backend = TerraformBackendSettings(
            "project", "client", "region", "bucket", "key", "https://example.test"
        )
        self.manifest = {"execution": {"backend": asdict(self.backend)}}
        self.manifest_bytes = json.dumps(self.manifest, sort_keys=True).encode()
        (self.paths.generated_dir / "manifest.json").write_bytes(self.manifest_bytes)
        inputs = {
            "node_groups": {"worker": {"name": "worker"}},
            "gpu_clusters": {"workers": {}},
            "soperator": {"worker_node_groups": {"worker": {}}},
        }
        if replacement:
            inputs["node_groups"]["worker-b200"] = {
                "name": "worker-b200",
                "gpu_cluster_key": "workers-b200",
            }
            inputs["gpu_clusters"]["workers-b200"] = {}
            inputs["soperator"]["worker_node_groups"]["worker-b200"] = {}
        self.config.write_text(
            json.dumps(
                {
                    "version": "v2",
                    "infra": {
                        "components": [
                            {
                                "id": "mk8s",
                                "instance_id": "cluster-a",
                                "enabled": True,
                                "inputs": inputs,
                            }
                        ]
                    },
                },
                sort_keys=True,
            )
        )
        self.intent = replace(
            _intent(),
            source_config_sha256=file_sha256(self.config),
            source_project_snapshot_sha256=project_generation_snapshot_sha256(self.paths),
        )
        self.path = node_group_migration_receipt_path(
            tmp_path, instance_id="cluster-a", source_key="worker"
        )
        receipt = _new_receipt(self.intent)
        receipt = replace(
            receipt,
            creation_ownership={
                "sourceNodeGroupId": "source",
                "createdGpuClusterKey": "workers-b200" if owned_gpu and replacement else "",
            },
        )
        _write(self.path, receipt)
        self.state = {SOURCE: {"type": NG, "id": "source"}}
        if replacement:
            self.state.update(
                {
                    REPLACEMENT: {"type": NG, "id": "replacement"},
                    OWNED_GPU: {"type": GPU, "id": "owned-gpu"},
                }
            )

        def resource(identifier, name, parent, gpu=None):
            return {
                "metadata": {"id": identifier, "name": name, "parent_id": parent},
                "spec": {"template": {"gpu_cluster": {"id": gpu}} if gpu else {}},
                "status": {},
            }

        self.cloud = {
            ("cluster", "mk8scluster-a"): resource("mk8scluster-a", "cluster", "project"),
            ("node_group", "source"): resource("source", "worker", "mk8scluster-a"),
        }
        if replacement:
            self.cloud.update(
                {
                    ("node_group", "replacement"): resource(
                        "replacement", "worker-b200", "mk8scluster-a", "owned-gpu"
                    ),
                    ("gpu_cluster", "owned-gpu"): resource("owned-gpu", "gpu", "project"),
                }
            )
        self.applied = []
        self.published = []
        self.fail = ""
        owner = SimpleNamespace(assert_held=lambda: None)
        cloud = SimpleNamespace(project_id="project", close=lambda: None)
        cloud.get = lambda kind, identifier, absent_ok=False: self.cloud.get((kind, identifier))
        cloud.list = lambda kind, parent: [
            row
            for (rowkind, _), row in self.cloud.items()
            if rowkind == kind and row["metadata"]["parent_id"] == parent
        ]
        monkeypatch.setattr(abandonment, "DestroyCloud", lambda *a, **kw: cloud)
        monkeypatch.setattr(abandonment, "backend_settings_from_config", lambda _: self.backend)
        monkeypatch.setattr(abandonment, "apply_saved_terraform_plan", self.apply)
        self.cli = SimpleNamespace(
            _load_source_payload=lambda _: json.loads(self.config.read_text()),
            _sha256_file=file_sha256,
            render_updated_source_payload=lambda p: json.dumps(p, sort_keys=True),
            _node_group_migration_source_inputs=cli._node_group_migration_source_inputs,
            _deployment_execution=lambda **kw: nullcontext(owner),
            SoperatorOperationLocalLock=lambda p: nullcontext(),
            SoperatorOperationLease=lambda **kw: nullcontext(owner),
            _load_deploy_context_readonly=lambda _: ({}, self.paths, self.manifest),
            _resolve_managed_mk8s_upgrade_target=lambda *a, **kw: {},
            _managed_mk8s_target_with_cluster_id=lambda *a, **kw: {},
            _prepare_cluster_handoff_kube_env=lambda *a, **kw: {"context": "ctx"},
            GRAFANA_TARGET_KUBE_CONTEXT_ENV="context",
            _read_kube_system_namespace_uid=lambda **kw: "uid-a",
            _terraform_runtime_env=lambda _: {},
            terraform_show_json=lambda *a, **kw: {"values": _values(self.state)},
            _generated_bundle_mk8s_module_index=lambda _: {"cluster": (None, "cluster-a")},
            _commit_upgrade_source_payload=self.commit,
            console=SimpleNamespace(print=lambda *a, **kw: None),
        )

    def commit(self, **kwargs):
        payload = json.dumps(kwargs["payload"], sort_keys=True).encode()

        def build():
            paths = (self.config, self.paths.generated_dir / "manifest.json")
            expected = {
                p: v.sha256
                for p, v in ProjectBundleTransaction(self.paths.project_dir)
                .snapshot_preimages(paths)
                .items()
            }
            return ProjectGenerationPlan(
                writes={self.config: payload, paths[1]: self.manifest_bytes},
                removals=(),
                sha256="sha256:" + hashlib.sha256(payload).hexdigest(),
                expected_preimages=expected,
                preimage_sha256=project_generation_snapshot_sha256(self.paths),
            )

        store = kwargs["transition_store"]
        original_record = store.record

        def record(transition):
            if self.fail == "published" and transition.status == "applied":
                self.fail = ""
                raise RuntimeError("lost publication acknowledgement")
            original_record(transition)
            if self.fail == "planned" and transition.status == "planned":
                self.fail = ""
                raise RuntimeError("lost planned acknowledgement")

        result = apply_project_generation_transition(
            project_dir=self.paths.project_dir,
            config_path=self.config,
            owner=kwargs["transition_owner"],
            stage=kwargs["transition_stage"],
            store=SimpleNamespace(get=store.get, record=record),
            build_plan=build,
            assert_authority=kwargs["assert_authority"],
            current_project_snapshot_sha256=lambda: project_generation_snapshot_sha256(self.paths),
        )
        self.published.append(result.stage)
        return result.project_generation_sha256

    def apply(self, *args, **kwargs):
        receipt = load_node_group_migration_receipt(self.path)
        scope = receipt.abandonment["scope"]
        kwargs["assert_authority"]()
        if self.fail == "final" and not kwargs["apply"]:
            self.fail = ""
            raise RuntimeError("lost final acknowledgement")
        plan = _plan(self.state, scope["retained"])
        kwargs["validate_plan"](plan)
        if kwargs["apply"]:
            self.applied.append(copy.deepcopy(plan))
            for address, row in scope["deletes"].items():
                self.state.pop(address, None)
                self.cloud.pop(
                    ("node_group" if row["type"] == NG else "gpu_cluster", row["id"]), None
                )
            if self.fail == "deleted":
                self.fail = ""
                raise RuntimeError("lost deletion acknowledgement")
        return "sha256:" + "d" * 64

    def run(self):
        abandonment.abandon_node_group_migration(
            self.cli,
            config_path=self.config,
            paths=self.paths,
            receipt_path=self.path,
            target_selector="infra:mk8s@cluster-a",
            node_group="worker",
        )


@pytest.mark.parametrize("owned_gpu", [True, False])
def test_abandon_preserves_source_and_unowned_resources(tmp_path, monkeypatch, owned_gpu):
    fixture = Fixture(tmp_path, monkeypatch, owned_gpu=owned_gpu)
    fixture.run()
    payload = json.loads(fixture.config.read_text())["infra"]["components"][0]["inputs"]
    assert list(payload["node_groups"]) == ["worker"]
    assert list(payload["soperator"]["worker_node_groups"]) == ["worker"]
    assert ("workers-b200" in payload["gpu_clusters"]) is not owned_gpu
    assert (OWNED_GPU in fixture.state) is not owned_gpu
    assert fixture.state[SOURCE]["id"] == "source"
    assert not fixture.path.exists()
    archived = list(fixture.path.parent.glob("abandoned-*.json"))
    receipt = load_node_group_migration_receipt(archived[0])
    assert receipt.status == "abandoned"
    assert receipt.abandonment["evidence"]["finalPlanSha256"] == "sha256:" + "d" * 64


def test_abandon_before_configuration_never_applies(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path, monkeypatch, replacement=False)
    fixture.run()
    assert fixture.published == []
    assert fixture.applied == []


@pytest.mark.parametrize("boundary", ["planned", "published", "deleted", "final"])
def test_abandon_recovers_each_durable_boundary(tmp_path, monkeypatch, boundary):
    fixture = Fixture(tmp_path, monkeypatch)
    fixture.fail = boundary
    with pytest.raises(RuntimeError, match="acknowledgement"):
        fixture.run()
    receipt = load_node_group_migration_receipt(fixture.path)
    assert receipt is not None and receipt.abandonment is not None
    with pytest.raises(RuntimeError, match="abandon"):
        create_or_resume_node_group_migration(path=fixture.path, intent=fixture.intent)
    fixture.run()
    assert not fixture.path.exists()
    assert fixture.state == {SOURCE: {"type": NG, "id": "source"}}


def test_absence_verified_resume_rejects_new_retained_drift(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path, monkeypatch)
    fixture.fail = "final"
    with pytest.raises(RuntimeError):
        fixture.run()
    assert (
        load_node_group_migration_receipt(fixture.path).abandonment["status"] == "absence-verified"
    )
    fixture.state[SOURCE]["id"] = "foreign"
    with pytest.raises(RuntimeError, match="retained"):
        fixture.run()
    assert fixture.path.exists()


def test_foreign_working_generation_prevents_mutation(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path, monkeypatch)
    fixture.config.write_text(fixture.config.read_text() + "\n")
    with pytest.raises(RuntimeError, match="durable operation generation"):
        fixture.run()
    assert fixture.applied == [] and fixture.published == []


def test_foreign_replacement_name_is_never_removed(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path, monkeypatch)
    fixture.cloud[("node_group", "replacement")]["metadata"]["id"] = "foreign"
    with pytest.raises(RuntimeError, match="differs"):
        fixture.run()
    assert fixture.applied == [] and fixture.published == []


@pytest.mark.parametrize("boundary", ["planned", "published"])
def test_abandon_settles_pending_forward_generation_before_rollback(
    tmp_path, monkeypatch, boundary
):
    fixture = Fixture(tmp_path, monkeypatch, replacement=False)
    receipt = load_node_group_migration_receipt(fixture.path)
    _write(
        fixture.path,
        replace(
            receipt,
            creation_ownership={
                "sourceNodeGroupId": "source",
                "createdGpuClusterKey": "workers-b200",
            },
        ),
    )
    payload = json.loads(fixture.config.read_text())
    plan = cli._node_group_migration_plan_from_intent(fixture.intent, source_payload=payload)
    cli._node_group_migration_replacement_payload(
        payload, plan=plan, desired_node_count=fixture.intent.desired_node_count
    )
    fixture.fail = boundary
    with pytest.raises(RuntimeError, match="acknowledgement"):
        fixture.commit(
            payload=payload,
            transition_store=MigrationConfigTransitionStore(fixture.path, fixture.intent),
            transition_owner="migrate-node-group",
            transition_stage="replacement-configured",
            assert_authority=lambda: None,
        )
    fixture.cli._node_group_migration_plan_from_intent = cli._node_group_migration_plan_from_intent
    fixture.cli._node_group_migration_replacement_payload = (
        cli._node_group_migration_replacement_payload
    )
    fixture.run()
    archived = load_node_group_migration_receipt(next(fixture.path.parent.glob("abandoned-*.json")))
    assert [row.stage for row in archived.config_generations] == [
        "replacement-configured",
        "abandon-configured",
    ]
    assert all(row.status == "applied" for row in archived.config_generations)
    assert fixture.applied == []


def test_abandon_rejects_gpu_cluster_consumed_outside_replacement(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path, monkeypatch)
    fixture.cloud[("node_group", "source")]["spec"]["template"] = {
        "gpu_cluster": {"id": "owned-gpu"}
    }
    with pytest.raises(RuntimeError, match="another node group"):
        fixture.run()
    assert fixture.applied == [] and fixture.published == []


def test_abandon_rejects_replaced_ready_identity_even_when_state_and_cloud_agree(
    tmp_path, monkeypatch
):
    from nebius_cxcli.mk8s_node_group_migration import _sha256

    fixture = Fixture(tmp_path, monkeypatch)
    receipt = load_node_group_migration_receipt(fixture.path)
    phases = list(receipt.phases)
    for index in range(3):
        evidence = (
            {"replacementNodeGroupId": "replacement"}
            if index == 2
            else {"phase": phases[index].name}
        )
        phases[index] = replace(
            phases[index],
            status="complete",
            attempts=1,
            evidence=evidence,
            evidence_sha256=_sha256(evidence),
        )
    _write(fixture.path, replace(receipt, phases=tuple(phases)))
    fixture.state[REPLACEMENT]["id"] = "foreign"
    group = fixture.cloud.pop(("node_group", "replacement"))
    group["metadata"]["id"] = "foreign"
    fixture.cloud[("node_group", "foreign")] = group
    with pytest.raises(RuntimeError, match="migration receipt"):
        fixture.run()
    assert fixture.applied == [] and fixture.published == []
