from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nebius_cxcli.compatibility_adapters import provider_evidence, terraform_evidence
from nebius_cxcli.compatibility_execution import frozen_manifest_inputs, verify_constraint_replay
from nebius_cxcli.compatibility_matrix import assess
from nebius_cxcli.frozen_catalog import freeze_catalog


def test_generated_validation_rejects_missing_or_changed_inputs_before_work():
    config = {"infra": {"components": []}, "apps": {"charts": []}, "version": "v2"}
    frozen = {"schema": "invalid"}
    calls = []

    @frozen_manifest_inputs
    def validate(config, paths, *, manifest):
        calls.append(True)

    with pytest.raises(ValueError, match="missing or malformed"):
        validate(config, None, manifest={})
    with pytest.raises(ValueError, match="registry/evaluator changed"):
        validate(
            config,
            None,
            manifest={
                "render": {
                    "inputs": freeze_catalog(config),
                    "compatibility": frozen,
                }
            },
        )
    assert not calls


def test_module_and_provider_lock_bytes_are_bound_to_recovery(tmp_path, monkeypatch):
    lock = tmp_path / ".terraform.lock.hcl"
    lock.write_text('provider "example/test" {}\n')
    (tmp_path / "main.tf").write_text('module "sample" { source = "./module" }\n')
    module = tmp_path / "module"
    module.mkdir()
    (module / "main.tf").write_text('output "value" { value = 1 }\n')
    manifest = tmp_path / ".terraform/modules/modules.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "Modules": [
                    {"Key": "sample", "Dir": "module", "Source": "./module"},
                ]
            }
        )
    )
    commands = []
    monkeypatch.setattr(
        "nebius_cxcli.managed_tools.resolve_terraform_binary", lambda: "/managed/terraform"
    )
    monkeypatch.setattr(
        "nebius_cxcli.compatibility_adapters.kubernetes_process.run",
        lambda command, **kw: (
            commands.append(command)
            or SimpleNamespace(
                stdout=json.dumps(
                    {
                        "terraform_version": "1.11.4",
                        "platform": "darwin_arm64",
                        "provider_selections": {"example/test": "1.0"},
                    }
                )
            )
        ),
    )
    subject = {
        "component_id": "example",
        "instance_id": "cluster",
        "distribution": "unknown",
        "required_adapters": ["resolved_terraform_constraints"],
    }
    before = assess([subject], receipts=[terraform_evidence(subject, tmp_path)], admission=True)
    # A clean CI runner has no `terraform` on PATH; only the managed binary exists.
    assert commands[0][0] == "/managed/terraform"
    verify_constraint_replay(before, before)
    (module / "main.tf").write_text('output "value" { value = 2 }\n')
    after = assess([subject], receipts=[terraform_evidence(subject, tmp_path)], admission=True)
    with pytest.raises(ValueError, match="cannot reinterpret"):
        verify_constraint_replay(before, after)


@pytest.mark.parametrize("incompatible", [False, True])
def test_provider_admission_checks_each_group_version_and_driver_owner(monkeypatch, incompatible):
    import nebius.api.nebius.mk8s.v1 as api

    from nebius_cxcli.mk8s_upgrade import CompatibilityChoice

    requests = []
    closed = []
    sdk = SimpleNamespace(sync_close=lambda: closed.append(True))

    def wait(result):
        return SimpleNamespace(wait=lambda: result)

    monkeypatch.setattr("nebius_cxcli.sdk_auth.init_nebius_sdk", lambda **kw: sdk)
    monkeypatch.setattr(
        api,
        "ClusterServiceClient",
        lambda sdk: SimpleNamespace(
            list_control_plane_versions=lambda *a, **kw: wait(
                SimpleNamespace(items=[SimpleNamespace(version="1.35")])
            )
        ),
    )

    def lookup(request, **kwargs):
        requests.append((request.cluster_kubernetes_version, request.platform))
        return wait(request.platform)

    monkeypatch.setattr(
        api, "NodeGroupServiceClient", lambda sdk: SimpleNamespace(get_compatibility_matrix=lookup)
    )
    monkeypatch.setattr(
        "nebius_cxcli.mk8s_upgrade.compatibility_choices_from_response",
        lambda response, **kw: (
            CompatibilityChoice(response, "ubuntu24.04", "cuda13" if response == "gpu" else ""),
        ),
    )
    groups = [
        SimpleNamespace(
            key="cpu",
            os="ubuntu24.04",
            platform="cpu",
            gpu_stack_preset="",
            gpu_stack_source="operator",
        ),
        SimpleNamespace(
            key="gpu",
            os="ubuntu24.04",
            platform="gpu",
            gpu_stack_preset="wrong" if incompatible else "cuda13",
            gpu_stack_source="nebius_image",
        ),
    ]
    monkeypatch.setattr(
        "nebius_cxcli.mk8s_node_groups.iter_node_groups", lambda inputs: iter(groups)
    )
    config = {
        "client_info": {"nebius": {"project_id": "project-example"}},
        "infra": {
            "components": [
                {
                    "id": "mk8s",
                    "instance_id": "cluster",
                    "inputs": {
                        "node_groups": {"cpu": {"version": "1.34"}, "gpu": {"version": "1.35"}},
                    },
                }
            ]
        },
    }
    subject = {"component_id": "mk8s", "instance_id": "cluster", "kubernetes_minor": "1.35"}
    if incompatible:
        with pytest.raises(ValueError, match="rejected gpu"):
            provider_evidence(subject, config)
    else:
        proof = provider_evidence(subject, config)
        assert [row["version"] for row in proof[1]["node_groups"]] == ["1.34", "1.35"]
    assert requests == [("1.34", "cpu"), ("1.35", "gpu")]
    assert closed == [True]


def test_validate_rejects_mk8s_node_groups_that_admission_cannot_evaluate():
    from nebius_cxcli.compatibility_runtime import require_node_group_admission_inputs

    def config(group):
        return {
            "infra": {
                "components": [
                    {
                        "id": "mk8s",
                        "instance_id": "mk8s",
                        "enabled": True,
                        "inputs": {"node_groups": {"cpu": group}},
                    },
                    {"id": "mk8s", "instance_id": "off", "enabled": False, "inputs": {}},
                    {"id": "vpc", "instance_id": "vpc", "enabled": True, "inputs": {}},
                ]
            }
        }

    require_node_group_admission_inputs(
        config({"node_count": 1, "platform": "cpu-d3", "preset": "4vcpu-16gb", "os": "ubuntu24.04"})
    )
    require_node_group_admission_inputs(config({"enabled": False}))
    require_node_group_admission_inputs({"infra": "not-a-mapping"})

    with pytest.raises(
        ValueError, match=r"node group cpu requires an explicit os .*node_groups\.cpu\.os"
    ):
        require_node_group_admission_inputs(
            config({"node_count": 1, "platform": "cpu-d3", "preset": "4vcpu-16gb"})
        )
    with pytest.raises(ValueError, match="explicit os and platform"):
        require_node_group_admission_inputs(config({"node_count": 1}))


def test_validate_requires_a_name_for_every_enabled_mk8s_cluster():
    from nebius_cxcli.compatibility_runtime import require_mk8s_cluster_names

    def config(cluster, *, enabled=True):
        return {
            "infra": {
                "components": [
                    {"id": "mk8s", "enabled": enabled, "inputs": {"cluster": cluster}},
                    {"id": "vpc", "enabled": True, "inputs": {}},
                ]
            }
        }

    require_mk8s_cluster_names(config({"cluster_name": "prod"}))
    require_mk8s_cluster_names(config({}, enabled=False))
    require_mk8s_cluster_names({"infra": "not-a-mapping"})
    for cluster in ({}, {"cluster_name": "  "}, {"cluster_name": None}):
        with pytest.raises(ValueError, match="inputs.cluster.cluster_name"):
            require_mk8s_cluster_names(config(cluster))


def test_campaign_replay_accepts_only_the_jail_projection_of_a_soperator_release():
    def report(inputs, package="sha256:chart"):
        parent = {"owner": "soperator", "instance_id": "mk8s", "effective_inputs_sha256": inputs}
        child = {"owner": "soperator", "instance_id": "mk8s/child", "parent_sha256": inputs}
        rows = [
            {
                "axis": "constraints",
                "check_id": check,
                "subject": subject,
                "subject_sha256": "sha256:" + inputs + subject["instance_id"],
                "outcome": "pass",
                "evidence": [
                    {"input_sha256": inputs, "artifact": {"package_sha256": package, **extra}}
                ],
            }
            for check, subject, extra in (
                ("frozen_soperator_release_contract", parent, {}),
                ("exact_artifact_kube_version", parent, {"effective_values_sha256": inputs}),
                ("exact_artifact_kube_version", child, {}),
            )
        ]
        return {"admitted": True, "matrix_sha256": "sha256:matrix", "rows": rows}

    admitted, published = report("slot-a"), report("slot-b")
    with pytest.raises(ValueError, match="changed: exact_artifact_kube_version, frozen_soperator"):
        verify_constraint_replay(admitted, published)
    verify_constraint_replay(admitted, published, jail_projected=True)
    with pytest.raises(ValueError, match="changed: exact_artifact_kube_version"):
        verify_constraint_replay(admitted, report("slot-b", "sha256:other"), jail_projected=True)
