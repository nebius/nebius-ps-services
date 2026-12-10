from __future__ import annotations

import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml

from nebius_cxcli import cli
from nebius_cxcli import soperator_rootfs_refresh as refresh
from nebius_cxcli.soperator_recovery_journal import SoperatorRecoveryJournal
from test_soperator_cli_surface import _rootfs_admission
from test_soperator_recovery_journal import _identity, _JournalRunner


class RefreshFixture:
    def __init__(self, tmp_path, monkeypatch):
        self.preflight = _rootfs_admission()
        self.journal_runner = _JournalRunner()
        self.identity = replace(
            _identity(),
            target_jail_image=self.preflight.target_image,
            rootfs_classification_sha256=self.preflight.receipt_sha256,
        )
        self.journal = SoperatorRecoveryJournal(
            runner=self.journal_runner,
            kube_context="ctx",
            identity=self.identity,
            local_path=tmp_path / "journal.json",
            assert_authority=lambda: None,
        )
        self.journal.establish()
        target = self.preflight.storage_authority["targetGeneration"]
        self.objects = {
            ("pvc", self.preflight.live_pvc_name): {
                "metadata": {
                    "name": self.preflight.live_pvc_name,
                    "namespace": "soperator",
                    "uid": self.preflight.live_pvc_uid,
                }
            },
            ("pvc", self.preflight.target_pvc_name): {
                "metadata": {
                    "name": self.preflight.target_pvc_name,
                    "namespace": "soperator",
                    "uid": "pvc-target",
                },
                "spec": {
                    "volumeName": target["pv_name"],
                    "storageClassName": self.preflight.target_storage_class_name,
                    "resources": {"requests": {"storage": self.preflight.target_capacity}},
                },
                "status": {"phase": "Bound"},
            },
            ("pv", target["pv_name"]): {
                "metadata": {"name": target["pv_name"], "uid": "pv-target"},
                "spec": {
                    "local": {"path": target["local_path"]},
                    "persistentVolumeReclaimPolicy": "Retain",
                    "claimRef": {
                        "name": self.preflight.target_pvc_name,
                        "namespace": "soperator",
                        "uid": "pvc-target",
                    },
                },
            },
            ("storageclass", self.preflight.target_storage_class_name): {
                "provisioner": self.preflight.target_provisioner
            },
        }
        self.job = None
        self.pods = []
        self.creates = 0
        self.fail = ""
        self.live_claim = self.preflight.live_pvc_name
        self.activated = False
        monkeypatch.setattr(cli.kubernetes_process, "run", self.run)
        monkeypatch.setattr(refresh, "wait_for_active_passive_populate_jail_job", self.wait)

    def run(self, args, **kwargs):
        def result(value, code=0):
            return SimpleNamespace(
                returncode=code,
                stdout=json.dumps(value) if value else "",
                stderr="NotFound" if code else "",
            )

        if "create" in args:
            manifest = yaml.safe_load(kwargs.get("input") or kwargs.get("input_text"))
            if "--dry-run=server" in args:
                return result(manifest)
            if self.fail == "before-create":
                self.fail = ""
                raise RuntimeError("interrupted before create")
            self.job = copy.deepcopy(manifest)
            self.job["metadata"]["uid"] = "job-uid"
            self.job["status"] = {
                "succeeded": 1,
                "conditions": [{"type": "Complete", "status": "True"}],
            }
            template = self.job["spec"]["template"]
            self.pods = [
                {
                    "metadata": {
                        **copy.deepcopy(template["metadata"]),
                        "name": "population-pod",
                        "uid": "pod-uid",
                        "namespace": "soperator",
                        "ownerReferences": [
                            {
                                "kind": "Job",
                                "name": self.job["metadata"]["name"],
                                "uid": "job-uid",
                                "controller": True,
                            }
                        ],
                    },
                    "spec": copy.deepcopy(template["spec"]),
                    "status": {"phase": "Succeeded"},
                }
            ]
            self.creates += 1
            if self.fail == "after-create":
                self.fail = ""
                raise RuntimeError("lost create acknowledgement")
            return result({})
        assert "delete" not in args
        kind_index = args.index("get") + 1
        kind = args[kind_index]
        if kind == "pods":
            return result({"items": self.pods})
        if kind == "job":
            return result(self.job, 0 if self.job else 1)
        return result(self.objects[(kind, args[kind_index + 1])])

    def wait(self, runner, **kwargs):
        assert kwargs["expected_job_uid"] == self.job["metadata"]["uid"]
        assert kwargs["expected_image"] == self.preflight.target_image
        if self.fail == "after-binding":
            self.fail = ""
            raise RuntimeError("interrupted after binding")
        assert not refresh._job_failed(self.job)
        return SimpleNamespace(job_uid=self.job["metadata"]["uid"])

    def activation(self, consumers):
        if not self.activated:
            raise RuntimeError("no exact activation authority")

    def execute(self, **overrides):
        args = dict(
            transition={
                "desiredActiveSlot": self.preflight.target_slot,
                "targetPvcName": self.preflight.target_pvc_name,
                "livePvcName": self.preflight.live_pvc_name,
            },
            adapter_state={
                "activeSlot": self.preflight.target_slot,
                "activePvc": self.preflight.target_pvc_name,
            },
            target_image=self.preflight.target_image,
            kube_context="ctx",
            journal=self.journal,
            preflight=self.preflight,
            operation_id=self.identity.operation_id,
            fencing_epoch=self.journal.identity.fencing_epoch,
            read_live_claim=lambda: self.live_claim,
            assert_authority=lambda: None,
            ensure_job=lambda manifest, **kw: cli._ensure_protected_data_plane_job(
                manifest, kube_context="ctx", extra_env={}, **kw
            ),
            verify_job_pod=lambda **kw: cli._verify_protected_data_plane_job_pod(
                namespace="soperator", kube_context="ctx", extra_env={}, **kw
            ),
            verify_activation=self.activation,
        )
        args.update(overrides)
        return refresh.refresh_passive_rootfs(self.run, **args)

    def sealed(self):
        return refresh.sealed_refresh_evidence(
            self.journal.snapshot(),
            preflight=self.preflight,
            operation_id=self.identity.operation_id,
            cluster_id=self.identity.cluster_id,
            kubernetes_uid=self.identity.kubernetes_uid,
            source_release=self.identity.source_release,
            target_release=self.identity.target_release,
            infrastructure_sha256=self.identity.infrastructure_receipt_sha256,
        )


def test_population_seals_identity_and_read_only_reverification(tmp_path, monkeypatch):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    evidence = fixture.execute()
    assert evidence == fixture.sealed()
    version = fixture.journal_runner.version
    assert fixture.execute(verify_only=True) == evidence
    assert fixture.creates == 1 and fixture.journal_runner.version == version
    assert "ttlSecondsAfterFinished" not in fixture.job["spec"]


@pytest.mark.parametrize("boundary", ["after-create", "after-binding"])
def test_lost_population_ack_adopts_exact_original_job(tmp_path, monkeypatch, boundary):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    fixture.fail = boundary
    with pytest.raises(RuntimeError):
        fixture.execute()
    fixture.journal.identity = replace(fixture.identity, lease_uid="new-lease", fencing_epoch=4)
    fixture.journal.establish()
    evidence = fixture.execute()
    assert fixture.creates == 1 and evidence["jobUid"] == "job-uid"
    assert fixture.job["metadata"]["labels"]["nebius-cxcli/fence-epoch"] == "3"


def test_intent_without_created_job_pauses_without_retrying_write(tmp_path, monkeypatch):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    fixture.fail = "before-create"
    with pytest.raises(RuntimeError):
        fixture.execute()
    with pytest.raises(RuntimeError):
        fixture.execute()
    assert fixture.creates == 0


@pytest.mark.parametrize(
    "change",
    [
        "failed-job",
        "missing-job",
        "replaced-job",
        "pod-owner",
        "pod-command",
        "pod-image",
        "pvc-uid",
        "pv-uid",
        "pv-path",
    ],
)
def test_completed_population_rejects_identity_drift_without_mutation(
    tmp_path, monkeypatch, change
):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    fixture.execute()
    if change == "failed-job":
        fixture.job["status"] = {"failed": 1}
    elif change == "missing-job":
        fixture.job = None
    elif change == "replaced-job":
        fixture.job["metadata"]["uid"] = "other"
    elif change == "pod-owner":
        fixture.pods[0]["metadata"]["ownerReferences"][0]["uid"] = "other"
    elif change == "pod-command":
        fixture.pods[0]["spec"]["containers"][0]["command"] = ["foreign"]
    elif change == "pod-image":
        fixture.pods[0]["spec"]["containers"][0]["image"] = "foreign"
    elif change == "pvc-uid":
        fixture.objects[("pvc", fixture.preflight.target_pvc_name)]["metadata"]["uid"] = "other"
    else:
        pv = fixture.objects[
            ("pv", fixture.preflight.storage_authority["targetGeneration"]["pv_name"])
        ]
        if change == "pv-uid":
            pv["metadata"]["uid"] = "other"
        else:
            pv["spec"]["local"]["path"] = "/foreign"
    version = fixture.journal_runner.version
    with pytest.raises((RuntimeError, ValueError)):
        fixture.execute(verify_only=True)
    assert fixture.creates == 1 and fixture.journal_runner.version == version


@pytest.mark.parametrize("spoof", ["job-label", "terminal-pod", "live-claim"])
def test_target_consumption_without_population_proof_is_never_success(tmp_path, monkeypatch, spoof):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    if spoof == "live-claim":
        fixture.live_claim = fixture.preflight.target_pvc_name
    else:
        fixture.pods = [
            {
                "metadata": {"name": "foreign", "labels": {"job-name": "cxcli-populate"}},
                "status": {"phase": "Succeeded" if spoof == "terminal-pod" else "Running"},
                "spec": {
                    "volumes": [
                        {"persistentVolumeClaim": {"claimName": fixture.preflight.target_pvc_name}}
                    ]
                },
            }
        ]
    with pytest.raises(RuntimeError, match="consumed"):
        fixture.execute()
    assert fixture.creates == 0


def test_target_activation_requires_completed_population_and_exact_authority(tmp_path, monkeypatch):
    fixture = RefreshFixture(tmp_path, monkeypatch)
    evidence = fixture.execute()
    fixture.live_claim = fixture.preflight.target_pvc_name
    with pytest.raises(RuntimeError, match="activation authority"):
        fixture.execute(verify_only=True)
    fixture.activated = True
    assert fixture.execute(verify_only=True) == evidence
    assert fixture.creates == 1


def test_in_place_cli_establishes_refresh_journal_with_available_runner(tmp_path, monkeypatch):
    from dataclasses import asdict

    from nebius_cxcli.soperator_operation import soperator_sha256
    from soperator_fixtures import sample_snapshot
    from test_soperator_release_reconciler import _paths, _spec

    paths = _paths(tmp_path)
    (paths.flux_dir / "configmap-terraform-fluxcd-values.yaml").write_text("{}")
    snapshot = sample_snapshot()
    strategy = cli.resolve_soperator_reconcile_strategy(
        current_release="4.1.6",
        target_release=snapshot.release,
        source_contract="upstream-flux-v1",
        target_contract=snapshot.capability_contract,
    )
    spec = _spec(snapshot, strategy, paths)
    preflight = _rootfs_admission()
    values = {
        "flux_dir_has_rendered_resources": lambda *_: True,
        "load_soperator_release_snapshot": lambda *_: snapshot,
        "ensure_soperator_release_source": lambda *_: SimpleNamespace(source_dir=str(tmp_path)),
        "compile_checks_policy": lambda *_: None,
        "_rendered_soperator_upstream_values": lambda *_: {},
        "_rendered_soperator_adapter_state": lambda *_: {},
        "_rendered_soperator_cluster_values": lambda *_: {"clusterName": "cluster"},
        "rendered_soperator_jail_image_authority": lambda *a, **kw: SimpleNamespace(
            image=spec.target_jail_image, source="upstream-default"
        ),
        "verify_soperator_release_artifacts": lambda *a, **kw: None,
        "load_soperator_adapter_documents": lambda *_: [],
        "flux_controllers_installed": lambda **kw: True,
        "flux_crds_installed": lambda **kw: True,
        "_live_soperator_release_for_reconcile": lambda **kw: "4.1.6",
        "_read_kube_system_namespace_uid": lambda **kw: "kube-a",
        "build_soperator_operation_spec": lambda **kw: spec,
        "SoperatorOperationAnchor": lambda **kw: SimpleNamespace(
            operation_id=soperator_sha256(asdict(spec)), establish=lambda: None
        ),
    }
    for name, value in values.items():
        monkeypatch.setattr(cli, name, value)
    monkeypatch.setattr(
        "nebius_cxcli.soperator_graph_transition.prepare_transition", lambda *a, **kw: None
    )
    monkeypatch.setattr(cli.shutil, "which", lambda *_: "kubectl")
    monkeypatch.setattr(
        cli.kubernetes_process,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    observed = []
    monkeypatch.setattr(
        cli,
        "_run_soperator_upgrade_process",
        lambda args, **kw: observed.append(args) or SimpleNamespace(returncode=0),
    )

    class ReachedJournal(Exception):
        pass

    def journal(**kwargs):
        assert kwargs["identity"].rootfs_classification_sha256 == preflight.receipt_sha256
        kwargs["runner"](["fixture-observation"])
        raise ReachedJournal

    monkeypatch.setattr(cli, "SoperatorRecoveryJournal", journal)
    lease = cli.SoperatorLeaseAuthority(
        lease_name="lease",
        lease_uid="lease-uid",
        holder_identity_sha256="sha256:" + "a" * 64,
        fencing_epoch=3,
        operation_fingerprint="sha256:" + "b" * 64,
    )
    with pytest.raises(ReachedJournal):
        cli._apply_rendered_flux(
            paths,
            config={},
            target_ref="cluster-a",
            strategy=strategy,
            source_capability_sha256="sha256:" + "c" * 64,
            operation_source_release="4.1.6",
            assert_authority=lambda: lease,
            rootfs_admission_preflight=preflight,
            admission_evidence={
                "strategy": "in-place",
                "rootfsTransition": {"targetPvcName": preflight.target_pvc_name},
            },
            extra_env={
                cli.GRAFANA_TARGET_CLUSTER_ID_ENV: "mk8s-a",
                cli.GRAFANA_TARGET_KUBE_CONTEXT_ENV: "ctx",
            },
        )
    assert observed == [["fixture-observation"]]
