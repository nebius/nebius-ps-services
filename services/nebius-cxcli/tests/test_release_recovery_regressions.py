from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nebius_cxcli import soperator_rootfs_refresh as refresh


def _activated_worker(*, legacy_binding=False):
    def resource(api, kind, name, uid, owner=None):
        metadata = {"name": name, "namespace": "soperator", "uid": uid}
        if owner:
            metadata["ownerReferences"] = [
                {
                    "apiVersion": owner["apiVersion"],
                    "kind": owner["kind"],
                    "name": owner["metadata"]["name"],
                    "uid": owner["metadata"]["uid"],
                    "controller": True,
                }
            ]
        return {"apiVersion": api, "kind": kind, "metadata": metadata, "spec": {}}

    cluster = resource("slurm.nebius.ai/v1", "SlurmCluster", "cluster", "cluster-uid")
    cluster["spec"]["volumeSources"] = [
        {"name": "jail", "persistentVolumeClaim": {"claimName": "target-jail"}}
    ]
    node = resource("slurm.nebius.ai/v1alpha1", "NodeSet", "workers", "nodeset-uid")
    node["spec"] = {
        "clusterName": "cluster",
        "slurmd": {"volumes": {"jail": {"persistentVolumeClaim": {"claimName": "target-jail"}}}},
    }
    if legacy_binding:
        del node["spec"]["clusterName"]
        node["metadata"]["annotations"] = {"slurm.nebius.ai/parental-cluster-ref": "cluster"}
    sts = resource("apps.kruise.io/v1beta1", "StatefulSet", "workers", "sts-uid", node)
    pod = resource("v1", "Pod", "workers-0", "pod-uid", sts)
    pod["spec"]["volumes"] = [
        {"name": "jail", "persistentVolumeClaim": {"claimName": "target-jail"}}
    ]
    objects = {
        ("slurmclusters.slurm.nebius.ai", "cluster"): cluster,
        ("statefulsets.apps.kruise.io", "workers"): sts,
        ("nodesets.slurm.nebius.ai", "workers"): node,
    }

    def runner(args):
        i = args.index("get")
        value = objects.get(tuple(args[i + 1 : i + 3]))
        return SimpleNamespace(returncode=0 if value else 1, stdout=json.dumps(value))

    return pod, node, sts, runner


@pytest.mark.parametrize("legacy_binding", [False, True])
def test_activated_native_worker_is_authenticated(legacy_binding):
    pod, _, _, runner = _activated_worker(legacy_binding=legacy_binding)
    refresh.verify_activated_consumers(
        runner, context="ctx", consumers=[pod], cluster_name="cluster", claim="target-jail"
    )


@pytest.mark.parametrize("drift", ["nodeset-uid", "sts-uid", "cluster", "claim", "api-group"])
def test_activated_native_worker_rejects_identity_drift(drift):
    pod, node, sts, runner = _activated_worker()
    if drift == "nodeset-uid":
        node["metadata"]["uid"] = "replacement"
    elif drift == "sts-uid":
        sts["metadata"]["uid"] = "replacement"
    elif drift == "cluster":
        node["spec"]["clusterName"] = "other-cluster"
    elif drift == "claim":
        node["spec"]["slurmd"]["volumes"]["jail"]["persistentVolumeClaim"]["claimName"] = (
            "other-claim"
        )
    else:
        pod["metadata"]["ownerReferences"][0]["apiVersion"] = "foreign.example/v1"
    with pytest.raises(RuntimeError):
        refresh.verify_activated_consumers(
            runner, context="ctx", consumers=[pod], cluster_name="cluster", claim="target-jail"
        )


@pytest.mark.parametrize("backup_count", [1, 2])
@pytest.mark.parametrize(
    "partial_file", ["ssh_known_hosts", "reports/progress.json", "infra/main.tf"]
)
def test_interrupted_render_preserves_ambiguous_backups(tmp_path, backup_count, partial_file):
    from nebius_cxcli import render

    states = []
    for i in range(backup_count):
        state = tmp_path / f".generated-backup-{i}" / "infra" / "terraform.tfstate"
        state.parent.mkdir(parents=True)
        state.write_text(f"preserved-state-{i}")
        states.append(state)
    output = tmp_path / "generated" / partial_file
    output.parent.mkdir(parents=True)
    output.write_text("partial-output")
    paths = SimpleNamespace(project_dir=tmp_path, generated_dir=tmp_path / "generated")
    with pytest.raises(RuntimeError, match="interrupted render"):
        render._recover_interrupted_generated_swap(paths)
    assert [state.read_text() for state in states] == [
        f"preserved-state-{i}" for i in range(backup_count)
    ]
    assert output.read_text() == "partial-output"
