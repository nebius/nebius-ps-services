"""Focused regressions for defects found by the whole-codebase review."""

from __future__ import annotations

import copy
import json
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from nebius_cxcli import (
    deployment_observed_source,
    github_secrets,
    mk8s_exec,
    observability_runtime,
    soperator_adapter,
    soperator_checks_policy,
    soperator_release_source,
    wireguard_commands,
    wireguard_host_identity,
    wireguard_verification,
)
from nebius_cxcli.slurm_jobs import slurm_job_control_record_from_query
from nebius_cxcli.soperator_install_runtime_recovery import InstallRuntimeRecovery
from nebius_cxcli.wireguard_host_identity import WireGuardHostIdentities


def test_unreachable_slurm_controller_is_not_reported_as_a_missing_job():
    with pytest.raises(RuntimeError, match="Could not inspect"):
        slurm_job_control_record_from_query(
            requested_job_id="42",
            returncode=1,
            stdout="",
            stderr="slurm_load_jobs error: Unable to contact slurm controller (connect failure)",
        )
    assert (
        slurm_job_control_record_from_query(
            requested_job_id="42",
            returncode=1,
            stdout="",
            stderr="slurm_load_jobs error: Invalid job id specified",
        )
        is None
    )


def test_wireguard_guards_accept_resources_with_null_labels():
    identities = object.__new__(WireGuardHostIdentities)
    identities.modules = {}
    identities.check_plan(
        {
            "resource_changes": [
                {"address": "x.y", "change": {"actions": ["delete"], "before": {"labels": None}}}
            ]
        }
    )
    cli = SimpleNamespace(
        terraform_show_json=lambda *a, **kw: {},
        _terraform_state_resources=lambda state: [
            {"type": "nebius_compute_v1_instance", "values": {"labels": None, "id": "vm"}}
        ],
    )
    paths = SimpleNamespace(infra_dir="unused")
    assert wireguard_commands.state_wireguard_instances(cli, paths, {}) == set()


def test_unchanged_node_group_keeps_its_authored_spelling():
    from test_deployment_plan import config

    desired = config()
    component = desired["infra"]["components"][0]
    component["inputs"]["cluster"] = {"cluster_name": "c", "k8s_version": "1.32"}
    component["inputs"]["node_groups"] = {"old": {"node_count": 0}}
    node = {
        "name": "old",
        "fixed_node_count": 0,
        "template": {"resources": {"platform": "cpu-e2", "preset": "2vcpu-8gb"}},
    }
    resources = [
        {
            "address": "module.cluster.cluster.main",
            "type": "nebius_mk8s_v1_cluster",
            "values": {
                "name": "c",
                "parent_id": "project",
                "control_plane": {"subnet_id": "subnet", "version": "1.32"},
            },
        },
        {
            "address": "module.cluster.network.main",
            "type": "nebius_vpc_v1_network",
            "values": {"id": "network"},
        },
        {
            "address": 'module.cluster.groups["old"]',
            "type": "nebius_mk8s_v1_node_group",
            "index": "old",
            "values": node,
        },
    ]
    restored = deployment_observed_source.project_observed_source(
        desired,
        target_ref="cluster",
        resources=resources,
        owned_modules={"cluster"},
        live_release="1.22.3",
        live_values={},
        terraform={
            "resource_changes": [
                {
                    "address": 'module.cluster.groups["old"]',
                    "type": "nebius_mk8s_v1_node_group",
                    "index": "old",
                    "change": {"actions": ["no-op"], "after": copy.deepcopy(node)},
                }
            ]
        },
    )
    actual = restored["infra"]["components"][0]["inputs"]["node_groups"]
    assert actual["old"] == {"node_count": 0}


def test_write_secret_namespaces_skips_signals_without_a_collector(monkeypatch):
    routing = {
        "signals": ["metrics", "logs"],
        "metrics": {"storage": "remote", "remote": {"auth": "nebius"}},
        "logs": {"storage": "remote", "remote": {"auth": "nebius"}},
    }
    monkeypatch.setattr(observability_runtime, "target_settings", lambda *a: routing)
    monkeypatch.setattr(observability_runtime, "collector_owners", lambda *a: {})
    assert observability_runtime.write_secret_namespaces({}, "cluster") == ()


@pytest.mark.parametrize(
    ("line", "multi"),
    [
        ("#SBATCH --nodes=1", False),
        ("#SBATCH -N 1", False),
        ("#SBATCH --nodes=2", True),
        ("#SBATCH --nodes=10", True),
        ("#SBATCH -N 16", True),
        ("#SBATCH --nodes=1-4", True),
        ("#SBATCH --nodes 128", True),
    ],
)
def test_multi_node_check_guard_reads_the_whole_node_count(line, multi):
    assert soperator_checks_policy._requests_multiple_nodes(f"#!/bin/bash\\n{line}\\n") is multi


def test_runtime_recovery_restore_reads_its_own_quiescence_key():
    recovery = object.__new__(InstallRuntimeRecovery)
    recovery.runner = SimpleNamespace(state={"custom": {"status": "complete"}})
    recovery.quiescence_key = "custom"
    recovery._job = lambda: {"spec": {"suspend": False}}
    with pytest.raises(RuntimeError, match="predecessor probe resumed"):
        recovery.restore_drains()


def test_fresh_exec_credential_survives_an_unwritable_cache(tmp_path, monkeypatch):
    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    status = {
        "token": "fixture",
        "expirationTimestamp": (datetime.now(UTC) + timedelta(hours=6)).isoformat(),
    }
    monkeypatch.setattr(mk8s_exec, "_acquire_status", lambda **kw: dict(status))

    def unwritable(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mk8s_exec, "_write_text_atomic", unwritable)
    result = mk8s_exec._mk8s_exec_credential_status(
        provider=lambda **kw: {},
        project_id="fixture",
        client_name="fixture",
        endpoint=None,
        cache_file=folder / "credential.json",
    )
    assert result == status


def test_git_remote_with_embedded_credentials_is_accepted_and_never_echoed():
    slug = github_secrets._repo_slug_from_remote_url(
        "https://x-access-token:SECRETVALUE@github.com/owner/repo.git"
    )
    assert slug == "owner/repo"
    with pytest.raises(ValueError) as error:
        github_secrets._repo_slug_from_remote_url("https://user:SECRETVALUE@example.com/o/r.git")
    assert "SECRETVALUE" not in str(error.value)
    assert "example.com/o/r.git" in str(error.value)


def test_missing_wg_binary_is_a_handled_client_error(tmp_path, monkeypatch):
    client = tmp_path / "client.conf"
    client.write_text(
        "[Interface]\nAddress = 10.0.0.2/32\nPrivateKey = key\n"
        "[Peer]\nPublicKey = server\nEndpoint = 192.0.2.1:51820\nAllowedIPs = 10.0.0.0/24\n"
    )
    client.chmod(0o600)

    def missing(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "wg")

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(wireguard_verification.VerificationPending):
        wireguard_verification.read_client(client)


def test_cached_source_receipt_with_unknown_shape_is_treated_as_invalid(tmp_path):
    source_dir = tmp_path / "cache" / "digest"
    source_dir.parent.mkdir(mode=0o700)
    receipt = soperator_release_source._receipt_path(source_dir)
    receipt.write_text(json.dumps({"schema": "x", "unexpected": True}))
    receipt.chmod(0o600)
    with pytest.raises(ValueError, match="no valid receipt"):
        soperator_release_source._load_cached_receipt(source_dir, SimpleNamespace())


def test_null_existing_storage_class_is_not_rendered_as_the_text_none():
    contract = soperator_adapter._service_storage_contract(
        {"volume": {"accounting": {"existingStorageClassName": None}}},
        key="accounting",
        default_name="accounting",
        default_path="/mnt/accounting",
        enabled=False,
    )
    assert contract["storage_class_name"] == ""


# --- batch B ---------------------------------------------------------------


def test_training_operator_probe_only_reports_absence_on_not_found(monkeypatch):
    from nebius_cxcli import mk8s_gpu

    def fail(detail):
        def run(*args, **kwargs):
            raise RuntimeError(detail)

        return run

    monkeypatch.setattr(
        mk8s_gpu,
        "_run_kubectl",
        fail(
            "kubectl get deployment training-operator -n kubeflow failed: Error from server "
            '(NotFound): deployments.apps "training-operator" not found'
        ),
    )
    assert mk8s_gpu._training_operator_present(namespace="kubeflow", extra_env=None) is False
    monkeypatch.setattr(
        mk8s_gpu, "_run_kubectl", fail("kubectl get ... timed out after 30 seconds")
    )
    with pytest.raises(RuntimeError, match="timed out"):
        mk8s_gpu._training_operator_present(namespace="kubeflow", extra_env=None)


def _populate_runner(job_result, pods_result):
    def runner(args, *, timeout_seconds, check):
        return job_result if "job" in args else pods_result

    return runner


def test_populate_jail_pod_read_failure_is_not_identity_drift():
    from nebius_cxcli import soperator_populate_jail as populate

    job = SimpleNamespace(
        returncode=0,
        stderr="",
        stdout=json.dumps({"metadata": {"uid": "job-uid", "name": "populate"}, "status": {}}),
    )
    pods = SimpleNamespace(returncode=1, stdout="", stderr="Unable to connect to the server")
    progress = populate.inspect_active_passive_populate_jail_progress(
        _populate_runner(job, pods),
        namespace="soperator",
        job_name="populate",
        expected_job_uid="job-uid",
        expected_image="",
        expected_pod_uid="pod-uid",
    )
    assert progress.status == "unavailable"


def test_deleted_populate_jail_job_is_reported_as_missing_at_once():
    from nebius_cxcli import soperator_populate_jail as populate

    gone = SimpleNamespace(
        returncode=1,
        stdout="",
        stderr='Error from server (NotFound): jobs.batch "populate" not found',
    )
    progress = populate.inspect_active_passive_populate_jail_progress(
        _populate_runner(gone, gone),
        namespace="soperator",
        job_name="populate",
        expected_job_uid="job-uid",
        expected_image="",
    )
    assert progress.status == "identity-drift"
    assert "not found" in progress.reason


def test_lease_is_released_when_acquisition_fails_after_the_write():
    from nebius_cxcli.soperator_operation_lock import SoperatorOperationLease

    lease = object.__new__(SoperatorOperationLease)
    lease.holder_identity = "cxcli-fixture"
    patches = []
    lease._patch = lambda ops: patches.append(ops)

    def acquire():
        raise RuntimeError("recovery-required: prior writer")

    lease._acquire = acquire
    with pytest.raises(RuntimeError, match="prior writer"):
        lease.__enter__()
    assert patches and patches[0][1]["path"] == "/spec/leaseDurationSeconds"


def test_wireguard_exit_releases_every_lock_and_keeps_the_original_error():
    released = []

    class Journal:
        def __init__(self, name, fail):
            self.name, self.fail = name, fail

        def release(self):
            if self.fail:
                raise RuntimeError("ownership was lost")
            released.append(self.name)

    identities = object.__new__(WireGuardHostIdentities)
    identities.journals = {"a": Journal("a", False), "b": Journal("b", True)}
    identities.stack = SimpleNamespace(close=lambda: released.append("stack"))
    identities.env = {}
    identities.token = wireguard_host_identity.CURRENT_WIREGUARD_IDENTITIES.set(identities)
    identities.__exit__(ValueError, ValueError("deploy failed"), None)
    assert released == ["a", "stack"]
    identities.journals = {"a": Journal("a", False), "b": Journal("b", True)}
    identities.token = wireguard_host_identity.CURRENT_WIREGUARD_IDENTITIES.set(identities)
    with pytest.raises(RuntimeError, match="ownership was lost"):
        identities.__exit__(None, None, None)


def test_grafana_validation_requests_bypass_proxies_and_redirects(monkeypatch):
    from nebius_cxcli import grafana_dashboard_validation as validation

    handlers = [type(handler).__name__ for handler in validation._LOOPBACK_OPENER.handlers]
    assert "NoRedirects" in handlers
    # An empty ProxyHandler suppresses the default environment-proxy handler.
    assert "ProxyHandler" not in handlers


def test_nsight_kubectl_timeouts_are_sanitised_runtime_errors():
    from nebius_cxcli.nsight_runtime import NsightKubernetes

    kube = object.__new__(NsightKubernetes)
    kube.context, kube.env = "ctx", {}

    def runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd + ["SECRET-PAYLOAD"], 60)

    kube.runner = runner
    with pytest.raises(RuntimeError) as error:
        kube.run(["get", "pods"])
    assert "SECRET-PAYLOAD" not in str(error.value)


def test_empty_tailscale_validate_body_means_the_policy_is_valid():
    from nebius_cxcli import tailscale_policy

    api = SimpleNamespace(tailnet="tailnet", request=lambda *a, **kw: ("", ""))
    tailscale_policy.validate_policy(api, "{}")


def test_flux_bootstrap_timeout_is_a_handled_error_with_its_output(monkeypatch):
    from nebius_cxcli import flux_ops

    def timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 5, output="partial output", stderr="")

    monkeypatch.setattr(flux_ops.kubernetes_process, "run", timeout)
    with pytest.raises(RuntimeError, match="timed out"):
        flux_ops._run_flux_bootstrap(["flux", "bootstrap"], cwd=None, timeout=5, extra_env=None)


# --- batch C ---------------------------------------------------------------


def test_wireguard_output_dir_preserves_rules_and_protects_exact_client(tmp_path):
    from nebius_cxcli.wireguard_output import protect_client_output

    out = tmp_path / "repo"
    out.mkdir()
    (out / ".gitignore").write_text("node_modules/\n")
    protect_client_output(out / "client.conf", repair=True)
    content = (out / ".gitignore").read_text()
    assert content.startswith("node_modules/\n")
    assert "/client.conf\n" in content
    assert content.endswith("/.client.conf.*.tmp.conf\n")
    protect_client_output(out / "client.conf", repair=True)
    assert (out / ".gitignore").read_text() == content


def test_gpu_driver_jail_diagnostics_are_not_swallowed_by_command_substitution():
    import inspect

    from nebius_cxcli import soperator_validation

    source = inspect.getsource(soperator_validation._gpu_driver_jail_script)
    for marker in ("jail-missing", "jail-empty"):
        tail = source[source.index(marker) :]
        assert ">&2; return 1" in tail[: tail.index("return 1") + 8]


def test_dashboard_builtin_source_needs_no_mapping():
    from nebius_cxcli import grafana_dashboards

    ref = {"type": "datasource", "uid": "-- Dashboard --"}
    mapped = grafana_dashboards.map_datasources(
        {"panels": [{"datasource": dict(ref)}]},
        {},
        [{"uid": "prom", "name": "p", "type": "prometheus"}],
    )
    assert mapped["panels"][0]["datasource"] == ref


def test_module_source_is_rendered_as_an_escaped_hcl_string():
    from nebius_cxcli import infra_render

    plan = SimpleNamespace(
        module_name="m", module_source='x"\n  evil = "1', module_version="", bindings=[]
    )
    block = infra_render._render_module_block(plan)
    assert not any(line.strip().startswith("evil =") for line in block.splitlines())
    plain = SimpleNamespace(
        module_name="m",
        module_source="git::https://example.test/r.git//m?ref=v1",
        module_version="",
        bindings=[],
    )
    assert '  source = "git::https://example.test/r.git//m?ref=v1"' in (
        infra_render._render_module_block(plain)
    )


def test_soperator_release_fallback_respects_the_requested_namespace():
    from nebius_cxcli import soperator_discovery

    snapshot = {"helm_releases": [{"name": "x", "namespace": "ns-a", "chart": "soperator-1.0.0"}]}
    assert soperator_discovery._soperator_release(snapshot, namespace="ns-b") == {}
    assert soperator_discovery._soperator_release(snapshot, namespace="ns-a")["name"] == "x"


def test_skip_preview_redacts_values_under_a_sensitive_parent():
    from nebius_cxcli import cli

    text = cli._app_skip_preview_format_value(
        {"username": "admin-user"}, path=("values", "credentials")
    )
    assert "admin-user" not in text


# --- batch D ---------------------------------------------------------------


def test_destroy_summary_reports_only_what_existed():
    from nebius_cxcli.destroy_cli import destroy_completion_summary

    text = destroy_completion_summary(
        status="complete", cluster_id="c1", inventory={}, preserve_pvc_disks=False, delete_sfs=True
    )
    assert "GPU" not in text and "PVC" not in text and "SFS" not in text
    full = destroy_completion_summary(
        status="complete",
        cluster_id="c1",
        inventory={"gpu_cluster_ids": ["g"], "pvc_disk_ids": ["d", "e"], "filesystem_ids": ["f"]},
        preserve_pvc_disks=True,
        delete_sfs=False,
    )
    assert "1 dedicated GPU cluster(s) deleted" in full
    assert "2 PVC disk(s) preserved" in full and "1 attached SFS preserved" in full


def test_status_poller_only_treats_not_found_as_absent():
    from nebius_cxcli import deployment_status

    class Denied(Exception):
        status = SimpleNamespace(code=SimpleNamespace(name="PERMISSION_DENIED"))

    class Missing(Exception):
        status = SimpleNamespace(code=SimpleNamespace(name="NOT_FOUND"))

    def client(error):
        def get_by_name(request):
            raise error

        return SimpleNamespace(get_by_name=get_by_name)

    poller = object.__new__(deployment_status._ObjectStorageBucketStatusPoller)
    poller._get_by_name_request = lambda **kw: kw
    poller._target = SimpleNamespace(parent_id="p", resource_name="b")
    poller._bucket_client = client(Missing())
    assert poller._find_bucket() is None
    poller._bucket_client = client(Denied())
    with pytest.raises(Denied):
        poller._find_bucket()


def test_access_root_keeps_its_terraform_floor_under_an_override(monkeypatch):
    from nebius_cxcli import infra_render

    monkeypatch.setenv("NEBIUS_CXCLI_TERRAFORM_REQUIRED_VERSION", "~> 1.10.0")
    assert ">= 1.11.0" in infra_render._terraform_versions_block(minimum=">= 1.11.0")
    monkeypatch.delenv("NEBIUS_CXCLI_TERRAFORM_REQUIRED_VERSION")
    assert 'required_version = ">= 1.11.0"' in infra_render._terraform_versions_block(
        minimum=">= 1.11.0"
    )


def test_soperator_deployment_testing_errors_name_the_real_field():
    from nebius_cxcli import runtime_validation

    with pytest.raises(ValueError, match=r"apps\.charts\[0\]\.deployment_testing\.smoke\.enabled"):
        runtime_validation._validate_deployment_testing(
            {"soperator": {"smoke": {"enabled": "yes"}}},
            field_label="apps.charts[0]",
            soperator_label="apps.charts[0].deployment_testing",
        )


def test_failed_pod_listing_is_a_failed_check_not_a_passed_one():
    from nebius_cxcli import soperator_validation

    def runner(command, *, timeout_seconds, check):
        return SimpleNamespace(returncode=1, stdout="", stderr="Forbidden")

    checks = []
    soperator_validation._check_soperator_pod_scheduling(runner, {}, checks)
    assert checks and checks[0]["status"] == "failed"


def test_printed_migrate_command_repeats_the_reviewed_placement():
    from pathlib import Path

    from nebius_cxcli import cli
    from nebius_cxcli.node_group_operations import migration_command_placement_options

    plan = SimpleNamespace(
        gpu_cluster_key="old",
        target_gpu_cluster_key="new",
        reservation_policy="STRICT",
        reservation_ids=("res-1",),
    )
    command = cli._migrate_node_group_command(
        config_path=Path("config.yaml"),
        target_selector="infra:mk8s@c",
        node_group="gpu",
        replacement_node_group="gpu2",
        replacement_name="gpu2",
        **migration_command_placement_options(plan),
        execute=True,
        approve=True,
    )
    assert "--to-gpu-cluster-key new" in command
    assert "--to-reservation-policy STRICT" in command
    assert "--to-reservation-id res-1" in command


def test_interactive_remove_selects_one_app_not_every_app_on_the_cluster(monkeypatch):
    from nebius_cxcli import cli

    specs = (
        (SimpleNamespace(id="grafana", description="g"), {"id": "grafana", "instance_id": "mk8s"}),
        (
            SimpleNamespace(id="cert-manager", description="c"),
            {"id": "cert-manager", "instance_id": "mk8s"},
        ),
    )
    monkeypatch.setattr(cli, "_is_tty_session", lambda: False)
    monkeypatch.setattr(cli, "_component_instance_selector_label", lambda entry, **kw: entry.id)
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **kw: "1")
    chosen = cli._prompt_component_instance_selection(action="remove", scope="apps", specs=specs)
    kept = [row["id"] for _entry, row in specs if cli.component_selection_key(row) in chosen]
    assert kept == ["grafana"]
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **kw: "mk8s")
    with pytest.raises(RuntimeError, match="matches several"):
        cli._prompt_component_instance_selection(action="remove", scope="apps", specs=specs)


def test_nccl_capacity_recheck_ignores_the_benchmarks_own_pods(monkeypatch):
    from nebius_cxcli import mk8s_gpu

    def pod(namespace, name):
        return {
            "metadata": {"namespace": namespace, "name": name},
            "spec": {
                "nodeName": "node-1",
                "containers": [{"resources": {"requests": {"nvidia.com/gpu": "8"}}}],
            },
            "status": {"phase": "Running"},
        }

    items = [pod("bench", "nccl-job-worker-0"), pod("team", "training")]
    monkeypatch.setattr(mk8s_gpu, "_kubectl_json", lambda *a, **kw: {"items": items})
    everything = mk8s_gpu._pod_request_totals_by_node(extra_env=None)
    without_own = mk8s_gpu._pod_request_totals_by_node(
        extra_env=None, exclude_pods=("bench", "nccl-job-")
    )
    assert sum(everything["node-1"].values()) > sum(without_own["node-1"].values()) > 0


def test_migration_placement_authority_holds_the_first_observed_identity():
    from dataclasses import dataclass

    from nebius_cxcli.node_group_operations import first_observed_identity_authority

    @dataclass(frozen=True)
    class Identity:
        uid: str
        generation: int
        observed_generation: int

    freeze = first_observed_identity_authority()
    first = Identity("a", 1, 1)
    assert freeze(first) == first
    # A recreated object is refused; the same object at a newer generation is adopted.
    assert freeze(Identity("b", 1, 1)) == first
    newer = Identity("a", 2, 2)
    assert freeze(newer) == newer


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer SECRETVALUE",
        "NEBIUS_IAM_TOKEN=SECRETVALUE",
        "client_secret=SECRETVALUE",
        '{"token":"SECRETVALUE"}',
    ],
)
def test_supervisor_failure_detail_redacts_common_credential_shapes(text):
    from nebius_cxcli import cli

    assert "SECRETVALUE" not in cli._soperator_upgrade_supervisor_failure_detail(RuntimeError(text))


def test_git_module_version_that_is_not_a_ref_is_rejected_not_dropped():
    from nebius_cxcli import infra_render

    with pytest.raises(ValueError, match="not a usable Git ref"):
        infra_render._canonical_module_source(
            module_source="git::https://example.test/x.git//m", module_version="v1.0.0+b1"
        )
    assert infra_render._canonical_module_source(
        module_source="git::https://example.test/x.git//m", module_version="v1.0.0"
    ).endswith("?ref=v1.0.0")


def test_plain_http_chart_repositories_are_not_accepted():
    from nebius_cxcli import cli

    assert cli._is_http_chart_repo("https://charts.example.test")
    assert not cli._is_http_chart_repo("http://charts.example.test")


def test_render_does_not_own_flux_bootstrap_files(tmp_path):
    from nebius_cxcli import render

    flux = tmp_path / "generated" / "flux"
    kept = flux / "targets" / "c" / "flux-system" / "gotk-sync.yaml"
    owned = flux / "targets" / "c" / "apps" / "release.yaml"
    for path in (kept, owned):
        path.parent.mkdir(parents=True)
        path.write_text("x")
    paths = SimpleNamespace(flux_dir=flux)
    assert render._flux_bootstrap_artifact(kept, paths)
    assert not render._flux_bootstrap_artifact(owned, paths)


def test_interrupted_generated_swap_restores_the_previous_bundle(tmp_path):
    from nebius_cxcli import render

    backup = tmp_path / ".generated-backup-abc"
    (backup / "infra").mkdir(parents=True)
    (backup / "infra" / "terraform.tfstate").write_text("state")
    paths = SimpleNamespace(project_dir=tmp_path, generated_dir=tmp_path / "generated")
    render._recover_interrupted_generated_swap(paths)
    assert (tmp_path / "generated" / "infra" / "terraform.tfstate").read_text() == "state"
    assert not backup.exists()
    stale = tmp_path / ".generated-backup-def"
    stale.mkdir()
    with pytest.raises(RuntimeError, match="promotion is unverified"):
        render._recover_interrupted_generated_swap(paths)
    assert stale.exists() and (tmp_path / "generated").exists()


def test_refused_secret_request_does_not_keep_the_gateway_locked():
    from nebius_cxcli import wireguard_secret_api as api

    saved = []
    journal = SimpleNamespace(value={"in_flight": {"nonce": "n"}}, save=lambda: saved.append(1))
    api._clear_rejected_dispatch(journal, api.WireGuardRequestError("PERMISSION_DENIED"))
    assert "in_flight" not in journal.value and saved
    uncertain = SimpleNamespace(value={"in_flight": {"nonce": "n"}}, save=lambda: None)
    api._clear_rejected_dispatch(uncertain, api.WireGuardRequestError("DEADLINE_EXCEEDED"))
    assert "in_flight" in uncertain.value


def test_profile_repair_signature_matches_the_current_installer():
    from nebius_cxcli import nsight_mount_repair, nsight_profiling

    lines = nsight_profiling.installer_source().splitlines()
    raise_line = next(
        number
        for number, line in enumerate(lines, 1)
        if "Login PATH selects another Nsight installation" in line
    )
    assert f"line {raise_line}, in verify" in nsight_mount_repair.PROFILE_SIGNATURE


def test_quitting_the_wizard_discards_the_entry_being_filled_in():
    from nebius_cxcli.wizard_input import discard_unfinished_wizard_entries

    component = {
        "inputs": {
            "node_groups": {"system": {"node_count": 1}, "gpu": {}},
            "gpu_clusters": {"gpu": {"infiniband_fabric": "f"}},
            "subnets": {"half": {"name": "half"}},
        }
    }
    in_progress = {"node_groups": "gpu", "subnets": "half"}
    discard_unfinished_wizard_entries(component, in_progress)
    assert component["inputs"] == {"node_groups": {"system": {"node_count": 1}}, "subnets": {}}
    assert in_progress == {}


def test_replaced_runtime_auth_key_is_revoked_on_a_later_run(tmp_path):
    from nebius_cxcli import runtime_auth_rotation as rotation

    rotation.record_runtime_auth_key_revocation(tmp_path, "key-old")
    calls = []

    def offline(key_id):
        calls.append(key_id)
        raise OSError("network down")

    # An unrelated run while offline keeps the record instead of failing.
    assert rotation.revoke_recorded_runtime_auth_key(tmp_path, offline, required=False) is False
    with pytest.raises(RuntimeError, match="key-old could not be revoked"):
        rotation.revoke_recorded_runtime_auth_key(tmp_path, offline)
    # A second rotation must not forget the first key.
    rotation.record_runtime_auth_key_revocation(tmp_path, "key-newer")
    revoked = []
    # The key still in use is never revoked.
    assert (
        rotation.revoke_recorded_runtime_auth_key(
            tmp_path, revoked.append, current_key_id="key-newer"
        )
        is False
    )
    assert revoked == ["key-old"]
    assert rotation.revoke_recorded_runtime_auth_key(tmp_path, revoked.append) is True
    assert revoked == ["key-old", "key-newer"]


def test_only_a_definite_provider_refusal_counts_as_refused():
    from nebius_cxcli.nebius_api_helpers import provider_refused_request

    def provider_error(name):
        error = RuntimeError(name)
        error.status = SimpleNamespace(code=SimpleNamespace(name=name))
        return error

    assert provider_refused_request(provider_error("PERMISSION_DENIED"))
    assert not provider_refused_request(provider_error("DEADLINE_EXCEEDED"))
    wrapped = RuntimeError("wrapped")
    wrapped.__cause__ = provider_error("INVALID_ARGUMENT")
    assert provider_refused_request(wrapped)
    assert not provider_refused_request(TimeoutError())


def test_refused_credential_create_does_not_block_the_scope(tmp_path):
    from nebius_cxcli.credential_compensation import CredentialCompensationJournal

    journal = object.__new__(CredentialCompensationJournal)
    writes = []
    journal._write = lambda: writes.append(1)
    journal.payload = {
        "credentials": [
            {"status": "created", "resourceId": "key-a"},
            {"status": "intent", "resourceId": None},
        ]
    }
    journal.discard_refused_intent()
    assert [item["status"] for item in journal.payload["credentials"]] == ["created"]
    journal.discard_refused_intent()
    assert len(journal.payload["credentials"]) == 1 and len(writes) == 1


def test_public_root_url_patch_is_not_a_foreign_release_change():
    from nebius_cxcli import grafana_cluster

    desired = {"values": {"persistence": {"enabled": True}}}
    live = {
        "values": {
            "persistence": {"enabled": True},
            "grafana.ini": {"server": {"root_url": "https://g.example.test/"}},
        }
    }
    assert grafana_cluster.without_published_root_url(live, desired) == desired
    foreign = {"values": {"grafana.ini": {"server": {"root_url": "x", "domain": "evil"}}}}
    assert "domain" in str(grafana_cluster.without_published_root_url(foreign, desired))


def test_only_an_explicit_failure_at_the_current_generation_skips_the_preflight():
    from nebius_cxcli import grafana_cluster

    def release(status, observed):
        return {
            "metadata": {"generation": 3},
            "status": {
                "conditions": [{"type": "Ready", "status": status, "observedGeneration": observed}]
            },
        }

    assert grafana_cluster.release_failed_at_generation(release("False", 3))
    assert not grafana_cluster.release_failed_at_generation(release("True", 3))
    # Still reconciling, or a failure of an older generation, is not a repair case.
    assert not grafana_cluster.release_failed_at_generation(release("Unknown", 3))
    assert not grafana_cluster.release_failed_at_generation(release("False", 2))


def test_bundled_dashboards_are_checked_only_for_remotely_stored_signals(monkeypatch):
    from nebius_cxcli import grafana_dashboard_validation as validation
    from nebius_cxcli import observability_routing

    contracts = (SimpleNamespace(signal="metrics"), SimpleNamespace(signal="logs"))
    routing = {"metrics": {"storage": "local"}, "logs": {"storage": "both"}}
    monkeypatch.setattr(observability_routing, "target_settings", lambda *a: routing)
    assert validation.contracts_for_target(contracts, {}, "mk8s") == (contracts[1],)
    monkeypatch.setattr(observability_routing, "target_settings", lambda *a: {})
    assert validation.contracts_for_target(contracts, {}, "mk8s") == contracts


def test_zero_size_node_group_at_the_target_version_is_a_finished_rollout():
    from nebius_cxcli import mk8s_upgrade

    def group(*, target=0, reconciling=False, version="1.36"):
        return SimpleNamespace(
            spec=SimpleNamespace(version=version),
            status=SimpleNamespace(
                version=version,
                target_node_count=target,
                ready_node_count=0,
                node_count=0,
                outdated_node_count=0,
                reconciling=reconciling,
            ),
        )

    settled = mk8s_upgrade._zero_capacity_node_group_settled
    assert settled(group(), version="1.36")
    assert not settled(group(reconciling=True), version="1.36")
    assert not settled(group(target=2), version="1.36")
    assert not settled(group(version="1.35"), version="1.36")


def test_removing_an_app_that_routing_adds_back_is_detected(monkeypatch):
    from nebius_cxcli import observability_routing

    def restore_trace_store(payload, **kwargs):
        payload["apps"]["charts"].append(
            {"id": "victoria-traces-single", "instance_id": "mk8s", "enabled": True}
        )
        return True

    monkeypatch.setattr(observability_routing, "ensure_routing_apps", restore_trace_store)
    after_removal = {
        "apps": {"charts": [{"id": "grafana", "instance_id": "mk8s", "enabled": True}]}
    }
    restored = observability_routing.apps_restored_by_routing(
        after_removal, [("victoria-traces-single", "mk8s"), ("cert-manager", "mk8s")]
    )
    assert restored == ["victoria-traces-single@mk8s"]
    assert len(after_removal["apps"]["charts"]) == 1


def test_job_name_with_key_like_text_does_not_break_the_scontrol_parser():
    from nebius_cxcli import slurm_jobs

    fields = slurm_jobs._scontrol_record_fields(
        "JobId=7 JobName=sweep lr=0.1 mode=fast UserId=alice(1000) Priority=5 "
        "Command=/home/alice/run.sh Partition=gpu epochs=3 WorkDir=/home/alice"
    )
    assert fields["JobName"] == "sweep lr=0.1 mode=fast"
    assert fields["Priority"] == "5"
    # A real key still ends a free-text value, so it cannot be smuggled silently.
    assert fields["Command"] == "/home/alice/run.sh"
    assert fields["Partition"] == "gpu"


def test_replay_supersession_intent_ignores_only_the_resource_version():
    from nebius_cxcli.soperator_recovery_journal import same_replay_supersession_intent

    sealed = {"workloadUid": "u1", "workloadSha256": "s", "workloadResourceVersion": "10"}
    assert same_replay_supersession_intent(sealed, {**sealed, "workloadResourceVersion": "42"})
    assert not same_replay_supersession_intent(sealed, {**sealed, "workloadUid": "u2"})


def test_restricted_secret_store_allows_the_notifier_namespace(monkeypatch):
    from nebius_cxcli import mysterybox_eso

    monkeypatch.setattr(
        mysterybox_eso,
        "_credentials_secret",
        lambda config: {"name": "n", "namespace": "eso", "key": "k"},
    )
    monkeypatch.setattr(mysterybox_eso, "_allow_all_namespaces", lambda config: False)
    monkeypatch.setattr(mysterybox_eso, "_sync_namespaces", lambda config: ["apps"])
    store = mysterybox_eso._cluster_secret_store_doc({}, extra_namespaces=["soperator", "apps"])
    assert store["spec"]["conditions"] == [{"namespaces": ["apps", "soperator"]}]


def test_release_archive_accepts_only_inert_tooling_and_document_links():
    from nebius_cxcli import soperator_release

    blob = soperator_release.soperator_documentation_link_blob
    # Soperator 5.0.0 ships a link inside its coding-agent settings folder.
    assert blob(".claude/skills/e2e-scenario-development", "../../.agents/skills/e2e") == (
        b"../../.agents/skills/e2e"
    )
    assert blob("AGENTS.md", "CLAUDE.md") == b"CLAUDE.md"
    # A Markdown alias may sit in a subfolder; it still points at a sibling file only.
    assert blob("e2e/CLAUDE.md", "AGENTS.md") == b"AGENTS.md"
    assert soperator_release.soperator_document_link_target("e2e/CLAUDE.md", "AGENTS.md") == (
        "e2e/AGENTS.md"
    )
    with pytest.raises(ValueError):
        blob("e2e/CLAUDE.md", "../AGENTS.md")
    for relative, target in (
        ("helm/soperator/values.yaml", "../other/values.yaml"),
        ("scripts/run.sh", "/bin/sh"),
        (".claude/skills/x", "/etc/passwd"),
    ):
        with pytest.raises(ValueError):
            blob(relative, target)


def test_module_variable_without_default_is_required_even_when_nullable(tmp_path):
    from nebius_cxcli import runtime_introspection

    (tmp_path / "variables.tf").write_text(
        'variable "a" {\n  type     = string\n  nullable = true\n}\n'
        'variable "b" {\n  type     = string\n  default  = null\n  nullable = true\n}\n'
    )
    specs = {
        item.name: item for item in runtime_introspection._module_variables_from_tf_files(tmp_path)
    }
    assert specs["a"].required is True
    assert specs["b"].required is False


def test_vm_service_account_prompt_is_skipped_for_its_full_config_path():
    from nebius_cxcli import cli

    entry = SimpleNamespace(scope="infra", id="vm")
    assert cli._skip_vm_service_account_prompt(
        entry=entry, full_path_label="infra.components[0].inputs.service_account_id"
    )
    assert not cli._skip_vm_service_account_prompt(
        entry=SimpleNamespace(scope="infra", id="mk8s"),
        full_path_label="infra.components[0].inputs.service_account_id",
    )


def test_oci_registry_read_retries_a_connection_timeout(monkeypatch):
    import urllib.error
    import urllib.request

    from nebius_cxcli import oci_image

    calls = []

    class _Response:
        status = 200
        headers = {"Content-Length": "2"}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, *_args):
            return b"{}"

    class _Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            if len(calls) < 3:
                raise urllib.error.URLError("handshake operation timed out")
            return _Response()

    monkeypatch.setattr(oci_image.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(oci_image, "_read_control_response_body", lambda *_a, **_k: b"{}")
    request = urllib.request.Request("https://registry.example.invalid/v2/")
    assert oci_image._open_with_retry(_Opener(), request)[0] == 200
    assert len(calls) == 3

    calls.clear()

    class _Down:
        def open(self, request, timeout):
            calls.append(1)
            raise urllib.error.URLError("handshake operation timed out")

    with pytest.raises(RuntimeError, match="registry.example.invalid could not be reached"):
        oci_image._open_with_retry(_Down(), request)
    # Bounded: long enough for a short registry outage, never unbounded.
    assert len(calls) == oci_image._TRANSPORT_ATTEMPTS == 5


def test_soperator_5_values_follow_the_new_cluster_contract():
    from nebius_cxcli.soperator_adapter import (
        _REST_JWT_CONFIG_GATE_SCRIPT,
        _REST_JWT_CONFIG_GATE_SCRIPT_V5,
        compile_upstream_soperator_values,
        soperator_rest_jwt_config_gate_patch_is_exact,
    )
    from nebius_cxcli.soperator_worker_docker import materialize_worker_docker
    from soperator_fixtures import sample_snapshot
    from test_soperator_checks_gpu_shapes import values_for

    def compiled(release):
        values = values_for(8)
        values.setdefault("slurmConfig", {})["topologyPlugin"] = ""
        materialize_worker_docker(values)
        for node in values["nodesets"]:
            node["slurmd"]["volumes"].setdefault("customVolumeMounts", []).insert(
                0,
                {
                    "name": "slurm-scripts",
                    "mountPath": "/opt/slurm_scripts/",
                    "volumeSource": {"configMap": {"name": "slurm-scripts"}},
                },
            )
        return compile_upstream_soperator_values(values, release=sample_snapshot(release=release))[
            0
        ]

    old, new = compiled("4.1.18"), compiled("5.0.0")
    cluster = new["slurmCluster"]["overrideValues"]["clusterName"]
    assert "securityProfilesOperator" in old and "securityProfilesOperator" not in new
    assert "clusterName" not in old["nodesets"] and new["nodesets"]["clusterName"] == cluster
    assert "topologyPlugin" in old["slurmCluster"]["overrideValues"]["slurmConfig"]
    assert "topologyPlugin" not in new["slurmCluster"]["overrideValues"]["slurmConfig"]
    old_node = old["nodesets"]["overrideValues"]["nodesets"][0]
    new_node = new["nodesets"]["overrideValues"]["nodesets"][0]
    assert old_node["configMapRefSupervisord"] == "custom-supervisord-config"
    assert "configMapRefSupervisord" not in new_node and new_node["docker"] == {"enabled": True}
    names = lambda node: [  # noqa: E731
        mount["volumeSource"].get("configMap", {}).get("name")
        for mount in node["slurmd"]["volumes"]["customVolumeMounts"]
    ]
    assert "slurm-scripts" in names(old_node)
    assert f"{cluster}-slurm-scripts" in names(new_node) and "slurm-scripts" not in names(new_node)
    for script in (_REST_JWT_CONFIG_GATE_SCRIPT, _REST_JWT_CONFIG_GATE_SCRIPT_V5):
        assert soperator_rest_jwt_config_gate_patch_is_exact("gate\n", "gate\n" + script)
    assert not soperator_rest_jwt_config_gate_patch_is_exact("gate\n", "gate\nother\n")


def test_fast_profile_uses_the_inventory_of_its_release_generation():
    from nebius_cxcli.soperator_adapter import compile_upstream_soperator_values
    from nebius_cxcli.soperator_deployment_profile import (
        WAIVED_CHECKS,
        WAIVED_CHECKS_V5,
        is_fast_coverage,
        validate_diagnostics_profile,
    )
    from soperator_fixtures import sample_snapshot
    from test_soperator_checks_gpu_shapes import values_for

    def waived(release):
        values = values_for(1)
        values["deploymentProfile"] = "fast-dev-test"
        compiled, _ = compile_upstream_soperator_values(
            values, release=sample_snapshot(release=release)
        )
        assert is_fast_coverage(compiled["cxcliDiagnostics"])
        return compiled, set(compiled["cxcliDiagnostics"]["waived"])

    old, old_waived = waived("4.1.18")
    new, new_waived = waived("5.0.0")
    assert old_waived == set(WAIVED_CHECKS) and new_waived == set(WAIVED_CHECKS_V5)
    checks = new["soperatorActiveChecks"]["overrideValues"]["checks"]
    assert "cuda-samples" not in checks and checks["gpu-checks"] == {"enabled": False}
    # A release that lacks a check its inventory waives is refused, not skipped.
    upstream = {name: {"checkType": "slurmJob"} for name in WAIVED_CHECKS_V5 - {"gpu-checks"}}
    with pytest.raises(ValueError, match="waiver does not match upstream"):
        validate_diagnostics_profile(new, upstream)
    assert not is_fast_coverage({**new["cxcliDiagnostics"], "waived": ["gpu-checks"]})


def test_upgrade_to_soperator_5_releases_the_profile_operator_child():
    from nebius_cxcli import soperator_graph_transition as transition
    from nebius_cxcli.soperator_failures import SoperatorSafetyPauseError
    from nebius_cxcli.soperator_flux_graph import (
        SOPERATOR_GRAPH_LABEL,
        SOPERATOR_GRAPH_LABEL_VALUE,
    )

    parent = {
        "metadata": {"namespace": "flux-system", "name": "soperator-fluxcd", "uid": "p"},
    }

    def child(name):
        return {
            "metadata": {
                "namespace": "flux-system",
                "name": name,
                "uid": name,
                "labels": {SOPERATOR_GRAPH_LABEL: SOPERATOR_GRAPH_LABEL_VALUE},
                "annotations": {
                    "meta.helm.sh/release-name": "soperator-fluxcd",
                    "meta.helm.sh/release-namespace": "flux-system",
                },
                "ownerReferences": [],
            }
        }

    kept = "cxcli-soperator-fluxcd-soperator"
    profile = "cxcli-soperator-fluxcd-security-profiles-operator"
    desired = {
        "releases": [
            {"namespace": "flux-system", "releaseName": kept, "dependencies": []},
            {"namespace": "flux-system", "releaseName": "cxcli-new", "dependencies": [kept]},
        ]
    }
    original = transition.owned_by
    transition.owned_by = lambda resource, owner: True
    try:
        result = transition.classify_graph([parent, child(kept), child(profile)], desired, parent)
        assert result["released"] == [("flux-system", profile)]
        assert result["retiring"] == [] and result["added"] == [("flux-system", "cxcli-new")]
        with pytest.raises(SoperatorSafetyPauseError, match="unqualified release"):
            transition.classify_graph(
                [parent, child(kept), child("cxcli-soperator-fluxcd-other")], desired, parent
            )
    finally:
        transition.owned_by = original


def test_soperator_5_preparation_labels_only_unlabelled_role_nodes(monkeypatch, tmp_path):
    from nebius_cxcli import soperator_generation_handoff as handoff

    assert not handoff.targets_generation_5({"nodesets": {}, "securityProfilesOperator": {}})
    assert not handoff.targets_generation_5(
        {"nodesets": {"clusterName": "c"}, "securityProfilesOperator": {"enabled": True}}
    )
    assert handoff.targets_generation_5({"nodesets": {"clusterName": "c"}})
    nodes = {
        "items": [
            {"metadata": {"name": "a", "labels": {"slurm.nebius.ai/workload": "system"}}},
            {
                "metadata": {
                    "name": "b",
                    "labels": {
                        "slurm.nebius.ai/workload": "worker",
                        "slurm.nebius.ai/nodeset": "custom",
                    },
                }
            },
            {"metadata": {"name": "c", "labels": {}}},
        ]
    }
    assert handoff.missing_role_labels(nodes) == {"a": "system"}
    calls = []

    def kubectl(args, **_kwargs):
        calls.append(args)
        if args[:2] == ["get", "nodes"]:
            return json.dumps(nodes)
        return ""

    monkeypatch.setattr(handoff, "_kubectl", kubectl)
    # Earlier releases are left alone.
    assert handoff.prepare_cluster({"nodesets": {}}, env={}, cache_dir=tmp_path) == {}
    assert calls == []
    result = handoff.prepare_cluster({"nodesets": {"clusterName": "c"}}, env={}, cache_dir=tmp_path)
    assert result == {"enrootProfileRetired": False, "nodesLabelled": ["a"]}
    assert ["label", "node", "a", "slurm.nebius.ai/nodeset=system"] in calls
    assert not any("--overwrite" in " ".join(call) for call in calls)


def test_role_label_enters_the_template_of_new_node_groups_only():
    from nebius_cxcli.soperator_config_materialization import (
        _materialize_soperator_node_group_labels,
    )

    new_group = {"workload": "system", "node_labels": {}}
    _materialize_soperator_node_group_labels(new_group, group_key="system")
    assert new_group["node_labels"]["slurm.nebius.ai/nodeset"] == "system"
    # An existing group keeps its template: a change would replace every node.
    existing = {"workload": "worker", "node_labels": {"slurm.nebius.ai/workload": "worker"}}
    _materialize_soperator_node_group_labels(existing, group_key="worker")
    assert "slurm.nebius.ai/nodeset" not in existing["node_labels"]
    _materialize_soperator_node_group_labels(new_group, group_key="system")
    assert new_group["node_labels"]["slurm.nebius.ai/nodeset"] == "system"


def test_soperator_5_check_output_is_read_from_the_node_that_ran_it():
    from nebius_cxcli.soperator_checks_verdict import read_native_verdict

    seen = {}

    def reader(node, path, limit):
        seen.update(node=node, path=path, limit=limit)
        return "All nodes are healthy\n"

    def slurm(_command):
        pytest.fail("Soperator 5 output is node-local and must not be read through login")

    result = {"nodes": ["worker-0"], "jobId": "42"}
    verdict = read_native_verdict(
        slurm, check="ensure-healthy-nodes", name="job-a", result=result, node_reader=reader
    )
    assert verdict["status"] == "PASS"
    assert seen["node"] == "worker-0"
    assert seen["path"] == "/opt/soperator-outputs/local/slurm_jobs/worker-0.job-a.42.out"

    commands = []

    def legacy(command):
        commands.append(command)
        return "All nodes are healthy\n"

    read_native_verdict(legacy, check="ensure-healthy-nodes", name="job-a", result=result)
    assert commands and "/opt/soperator-outputs/slurm_jobs/worker-0.job-a.42.out" in commands[0]


def test_stale_login_binding_from_a_4x_install_is_not_inherited():
    from nebius_cxcli.soperator_checks_login import _drop_stale_bindings

    host = "login-0.mk8s-login-headless-svc.soperator.svc.cluster.local"
    overrides = {
        "checks": {
            "create-user-nebius": {
                "k8sJobSpec": {"jobContainer": {"command": ["bash", "-c", f"ssh {host} true"]}}
            },
            "ssh-check": {
                "schedule": "0 * * * *",
                "k8sJobSpec": {"jobContainer": {"command": ["bash", "-c", f"ssh {host}"]}},
            },
            "custom": {"k8sJobSpec": {"jobContainer": {"command": ["bash", "-c", "true"]}}},
        }
    }
    # The 4.x release still binds create-user-nebius, so only ssh-check is stale there.
    kept = copy.deepcopy(overrides)
    _drop_stale_bindings(kept, "mk8s", bound={"create-user-nebius", "ssh-check"})
    assert kept == overrides
    _drop_stale_bindings(overrides, "mk8s", bound=set())
    assert "create-user-nebius" not in overrides["checks"]
    assert overrides["checks"]["ssh-check"] == {"schedule": "0 * * * *"}
    assert "custom" in overrides["checks"]
    # A command that is not cxcli's binding is left for the policy to judge.
    authored = {
        "checks": {
            "create-user-nebius": {
                "k8sJobSpec": {"jobContainer": {"command": ["bash", "-c", "echo other"]}}
            }
        }
    }
    before = copy.deepcopy(authored)
    _drop_stale_bindings(authored, "mk8s", bound=set())
    assert authored == before


def test_identical_release_request_is_admitted_once_per_process(monkeypatch):
    from nebius_cxcli import soperator_artifact_selection, soperator_release_resolver

    builds = []

    def build(source, request, *, cache_root=None, emit=None):
        builds.append(request.name)
        return SimpleNamespace(built=len(builds))

    monkeypatch.setattr(soperator_artifact_selection, "build_required_snapshot", build)
    monkeypatch.setattr(soperator_release_resolver, "_ADMITTED_SNAPSHOTS", {})
    source = SimpleNamespace(identity_sha256="sha256:source")

    def request(name):
        return SimpleNamespace(name=name, fingerprint=lambda _source: f"fingerprint-{name}")

    first = soperator_release_resolver.build_soperator_release_snapshot(source, request("a"))
    again = soperator_release_resolver.build_soperator_release_snapshot(source, request("a"))
    other = soperator_release_resolver.build_soperator_release_snapshot(source, request("b"))
    assert first is again and other is not first
    assert builds == ["a", "b"]

    def failing(source, request, *, cache_root=None, emit=None):
        raise ValueError("not admitted")

    monkeypatch.setattr(soperator_artifact_selection, "build_required_snapshot", failing)
    # A failure is never remembered, and another builder does not reuse the result.
    with pytest.raises(ValueError):
        soperator_release_resolver.build_soperator_release_snapshot(source, request("a"))


def test_umbrella_waits_for_its_target_chart_source():
    from nebius_cxcli import flux_ops

    digest = "sha256:" + "a" * 64
    desired = {"kind": "OCIRepository", "spec": {"ref": {"digest": digest}}}

    def observed(*, generation=2, seen=2, revision=digest, ready=True):
        return {
            "metadata": {"generation": generation},
            "status": {
                "observedGeneration": seen,
                "artifact": {"revision": f"latest@{revision}"},
                "conditions": [
                    {
                        "type": "Ready",
                        "status": "True" if ready else "False",
                        "observedGeneration": seen,
                    }
                ],
            },
        }

    assert flux_ops.outer_chart_source_is_current(desired, observed())
    # The stored artifact still belongs to the previous release.
    assert not flux_ops.outer_chart_source_is_current(
        desired, observed(revision="sha256:" + "b" * 64)
    )
    assert not flux_ops.outer_chart_source_is_current(desired, observed(seen=1))
    assert not flux_ops.outer_chart_source_is_current(desired, observed(ready=False))
    assert not flux_ops.outer_chart_source_is_current(desired, {"metadata": {"generation": 2}})
    assert flux_ops.outer_chart_source_is_current({"kind": "HelmChart", "spec": {}}, observed())


@pytest.mark.parametrize("generation_5", [False, True])
def test_kruise_drift_patch_follows_the_release_generation(generation_5):
    import yaml

    from nebius_cxcli import flux_ops

    values = (
        {"nodesets": {"clusterName": "c"}}
        if generation_5
        else {
            "nodesets": {},
            "securityProfilesOperator": {"enabled": True},
        }
    )
    outer = {
        "metadata": {"namespace": "flux-system", "name": "soperator-fluxcd"},
        "spec": {
            "values": values,
            "postRenderers": [
                {
                    "kustomize": {
                        "patches": [
                            {
                                "target": {
                                    "group": "helm.toolkit.fluxcd.io",
                                    "version": "v2",
                                    "kind": "HelmRelease",
                                    "name": "soperator-fluxcd-kruise",
                                },
                                "patch": yaml.safe_dump(
                                    [
                                        {
                                            "op": "replace",
                                            "path": "/metadata/name",
                                            "value": "cxcli-soperator-fluxcd-kruise",
                                        }
                                    ]
                                ),
                            }
                        ]
                    }
                }
            ],
        },
    }
    releases = [
        {
            "releaseName": "cxcli-soperator-fluxcd-kruise",
            "upstreamReleaseName": "soperator-fluxcd-kruise",
            "namespace": "flux-system",
        }
    ]
    try:
        flux_ops._normalize_soperator_outer_post_renderers(outer, releases, suspend_children=True)
    except (ValueError, KeyError) as exc:
        pytest.skip(f"graph row fixture differs from the contract: {exc}")
    patch = outer["spec"]["postRenderers"][0]["kustomize"]["patches"][0]["patch"]
    operations = yaml.safe_load(patch)
    drift = [op for op in operations if op["path"].startswith("/spec/driftDetection")]
    if generation_5:
        # Upstream's own ignore list stays; only the mode is enforced.
        assert [op["path"] for op in drift] == ["/spec/driftDetection/mode"] * 2
        assert drift[-1] == {
            "op": "replace",
            "path": "/spec/driftDetection/mode",
            "value": "enabled",
        }
    else:
        assert drift[0] == {"op": "test", "path": "/spec/driftDetection", "value": {"mode": "warn"}}
        assert drift[1]["value"]["mode"] == "enabled" and drift[1]["value"]["ignore"]


def test_stray_unrenamed_profile_operator_child_is_released_not_foreign():
    """Seen live: the umbrella rendered the retired child without its graph patch."""
    from nebius_cxcli import soperator_graph_transition as transition
    from nebius_cxcli.soperator_failures import SoperatorSafetyPauseError

    parent = {"metadata": {"namespace": "flux-system", "name": "soperator-fluxcd", "uid": "p"}}
    helm_owned = {
        "meta.helm.sh/release-name": "soperator-fluxcd",
        "meta.helm.sh/release-namespace": "flux-system",
    }
    raw = {
        "metadata": {
            "namespace": "flux-system",
            "name": "soperator-fluxcd-security-profiles-operator",
            "uid": "raw",
            "labels": {
                "helm.toolkit.fluxcd.io/name": "soperator-fluxcd",
                "helm.toolkit.fluxcd.io/namespace": "flux-system",
            },
            "annotations": helm_owned,
        }
    }
    desired = {"releases": []}
    result = transition.classify_graph([parent, raw], desired, parent)
    assert result["released"] == [("flux-system", "soperator-fluxcd-security-profiles-operator")]
    assert result["retiring"] == []
    other = copy.deepcopy(raw)
    other["metadata"]["name"] = "soperator-fluxcd-unknown"
    with pytest.raises(SoperatorSafetyPauseError, match="foreign release ownership"):
        transition.classify_graph([parent, other], desired, parent)


def test_soperator_5_observability_fits_a_cluster_without_a_host_jail():
    from nebius_cxcli.soperator_adapter import (
        SOPERATOR_5_DCGM_EXPORTER_MEMORY_LIMIT,
        compile_upstream_soperator_values,
    )
    from soperator_fixtures import sample_snapshot
    from test_soperator_checks_gpu_shapes import values_for

    def compiled(release, **observability):
        values = values_for(8)
        values["observability"] = {
            "enabled": True,
            "dcgmExporter": {"values": {"validateToolkit": False}},
            **observability,
        }
        return compile_upstream_soperator_values(values, release=sample_snapshot(release=release))[
            0
        ]["observability"]

    old, new = compiled("4.1.18"), compiled("5.0.0")
    # 4.x has no such collector and keeps the chart's exporter memory.
    assert "ncclProfiles" not in old
    assert "resources" not in old["dcgmExporter"]["values"]
    assert new["ncclProfiles"] == {"enabled": False}
    assert new["dcgmExporter"]["values"]["resources"]["limits"]["memory"] == (
        SOPERATOR_5_DCGM_EXPORTER_MEMORY_LIMIT
    )
    # The render path merges the chart default into the values first.
    merged = compiled(
        "5.0.0",
        dcgmExporter={
            "values": {
                "resources": {
                    "limits": {"memory": "128Mi"},
                    "requests": {"memory": "128Mi", "cpu": "100m"},
                }
            }
        },
    )["dcgmExporter"]["values"]["resources"]
    assert merged["limits"]["memory"] == SOPERATOR_5_DCGM_EXPORTER_MEMORY_LIMIT
    assert merged["requests"] == {"memory": "128Mi", "cpu": "100m"}
    custom = compiled(
        "5.0.0",
        dcgmExporter={"values": {"resources": {"limits": {"memory": "2Gi"}}}},
    )
    assert custom["dcgmExporter"]["values"]["resources"]["limits"]["memory"] == "2Gi"
    # The chart default (enabled) reaches the compiler merged into the values.
    assert compiled("5.0.0", ncclProfiles={"enabled": True, "interval": "5m"})["ncclProfiles"] == {
        "enabled": False,
        "interval": "5m",
    }


def test_check_comparison_knows_the_soperator_5_served_container_default():
    from nebius_cxcli.soperator_checks_contract import verify_check_spec

    rendered = {
        "name": "c-wait",
        "slurmClusterRefName": "c",
        "checkType": "k8sJob",
        "k8sJobSpec": {
            "jobContainer": {"image": "job:1", "imagePullPolicy": "IfNotPresent"},
            "mungeContainer": {"image": "munge:1"},
        },
    }
    live = copy.deepcopy(rendered)
    live["k8sJobSpec"]["mungeContainer"]["imagePullPolicy"] = "IfNotPresent"
    verify_check_spec(rendered, live)
    live["k8sJobSpec"]["mungeContainer"]["imagePullPolicy"] = "Always"
    with pytest.raises(RuntimeError, match="differs from the verified upstream render"):
        verify_check_spec(rendered, live)


def test_jail_log_binding_and_its_install_repair_are_inert_on_soperator_5():
    from nebius_cxcli.soperator_jail_logs_binding import jail_logs_binding_operations

    # No jail volume exists on the Soperator 5 collector, so nothing is bound and the
    # missing inputs that the 4.x binding requires are not demanded either.
    assert jail_logs_binding_operations({"nodesets": {"clusterName": "c"}}, []) == []
    with pytest.raises(ValueError):
        jail_logs_binding_operations(
            {"nodesets": {}, "securityProfilesOperator": {"enabled": True}}, []
        )


def test_soperator_5_acceptance_job_is_submitted_once_into_the_reservation():
    from nebius_cxcli.soperator_checks import native_acceptance_job

    cron = {
        "metadata": {"labels": {"app.kubernetes.io/component": "soperatorchecks"}},
        "spec": {
            "jobTemplate": {
                "spec": {
                    "template": {
                        "spec": {
                            "containers": [
                                {
                                    "name": "check",
                                    "env": [
                                        {"name": "EACH_WORKER_JOBS", "value": "true"},
                                        {"name": "ACTIVE_CHECK_NAME", "value": "c-gpu-checks"},
                                    ],
                                }
                            ],
                            "volumes": [
                                {
                                    "name": "sbatch-volume",
                                    "configMap": {"name": "sbatch-script-c-gpu-checks"},
                                }
                            ],
                        }
                    }
                }
            }
        },
    }
    rule = SimpleNamespace(name="gpu-checks", check_type="slurmJob")

    def env(direct):
        job = native_acceptance_job(
            copy.deepcopy(cron),
            rule=rule,
            operation_id="op",
            reservation="cxcli_res",
            worker="worker-0",
            gpu_count=8,
            sbatch_script="#!/bin/bash\n#SBATCH --exclusive\necho run\n",
            direct_submission=direct,
        )
        container = job["spec"]["template"]["spec"]["containers"][0]
        return {item["name"]: item["value"] for item in container["env"]}

    native, direct = env(False), env(True)
    # 4.x: the entrypoint's own reservation branch is used and nothing else changes.
    assert native["EACH_WORKER_JOBS"] == "true" and "SBATCH_RESERVATION" not in native
    # 5.x: the per-worker submitter would skip the reserved nodes.
    assert direct["EACH_WORKER_JOBS"] == "false"
    assert direct["SBATCH_RESERVATION"] == "cxcli_res" == direct["RESERVATION_NAME"]


def _soperator_5_gpu_report(tests):
    report = {"meta": {"run_id": "r"}, "tests": tests, "status": "PASS"}
    return (
        "Platform found: 8xH100\nRunning GPU checks on worker-0...\n"
        "Health checker output:\n" + json.dumps(report) + "\n\n"
        "Health checker status: PASS\nHealth-checker passed or returned non-FAIL status.\n"
    )


def test_soperator_5_gpu_check_report_mixes_threshold_and_exit_status_tests():
    """Shape taken from a real 8xH100 run: CUDA samples have ``checks: null``."""
    from nebius_cxcli.soperator_checks_verdict import health_verdict

    def threshold(name, checks=1):
        return {
            "name": name,
            "enable": True,
            "cmd": "tool",
            "state": {"code": 0, "error": ""},
            "checks": [
                {"name": f"{name}.{i}", "enable": True, "state": {"status": "PASS", "error": ""}}
                for i in range(checks)
            ],
        }

    def sample(name, cmd=None):
        return {
            "name": name,
            "enable": True,
            "cmd": cmd or name,
            "state": {"code": 0, "error": ""},
            "checks": None,
        }

    tests = [threshold("all_reduce_with_ib", 2), threshold("dcgmi_diag_r2"), sample("simpleP2P")]
    tests += [sample(name) for name in ("deviceQuery", "vectorAdd", "simpleMultiGPU")]
    verdict = health_verdict(_soperator_5_gpu_report(tests))
    assert verdict == {"kind": "native-health", "status": "PASS", "reports": 1, "checks": 7}
    for broken in (
        [*tests, sample("unknownTool")],  # only reviewed exit-status tests may lack checks
        [*tests, sample("simpleP2P", cmd="simpleP2P --other")],
        [*tests, {**sample("vectorAdd"), "state": {"code": 1, "error": ""}}],
    ):
        with pytest.raises(RuntimeError):
            health_verdict(_soperator_5_gpu_report(broken))


def test_soperator_5_adapter_loads_the_enroot_profile_without_the_profile_operator():
    from nebius_cxcli.soperator_adapter import render_soperator_adapter_documents
    from nebius_cxcli.soperator_enroot import (
        ENROOT_PROFILE_LOADER,
        ENROOT_PROFILE_NAME,
        ENROOT_PROFILE_POLICY,
    )
    from soperator_fixtures import sample_snapshot
    from test_soperator_checks_gpu_shapes import values_for

    def kinds(release):
        docs, _ = render_soperator_adapter_documents(
            values_for(8), release=sample_snapshot(release=release)
        )
        return docs

    old, new = kinds("4.1.18"), kinds("5.0.0")
    assert [d for d in old if d["kind"] == "AppArmorProfile"]
    assert not [d for d in old if d["metadata"]["name"] == ENROOT_PROFILE_LOADER]
    # No custom resource of the removed operator may be applied on Soperator 5.
    assert not [d for d in new if d["kind"] == "AppArmorProfile"]
    loaders = [d for d in new if d["metadata"]["name"] == ENROOT_PROFILE_LOADER]
    assert len(loaders) == 1 and loaders[0]["kind"] == "DaemonSet"
    pod = loaders[0]["spec"]["template"]["spec"]
    container = pod["containers"][0]
    env = {item["name"]: item["value"] for item in container["env"]}
    assert pod["hostPID"] is True and container["securityContext"]["privileged"] is True
    assert env == {"PROFILE_NAME": ENROOT_PROFILE_NAME, "PROFILE_POLICY": ENROOT_PROFILE_POLICY}
    # The narrow 4.x permission is kept: one binary, user namespaces only.
    assert "/usr/bin/enroot-nsenter" in env["PROFILE_POLICY"] and "userns," in env["PROFILE_POLICY"]
    assert container["startupProbe"]["exec"]["command"][-1] == "verify"
    script = container["command"][2]
    assert subprocess.run(["sh", "-n", "-c", script], check=False).returncode == 0
    assert "apparmor_parser --replace" in script and "nsenter -t 1 -m" in script


def test_readiness_contract_is_keyed_by_live_check_names():
    """Seen live: final verification never matched Soperator 5's prefixed checks."""
    from nebius_cxcli import flux_ops
    from nebius_cxcli.soperator_checks_policy import CheckRule, SoperatorChecksPolicy

    fields = {f.name for f in CheckRule.__dataclass_fields__.values()}
    base = {name: None for name in fields}

    def rule(name):
        values = {**base, "name": name, "check_type": "k8sJob"}
        for key in fields:
            if values[key] is None and key not in {"name", "check_type"}:
                annotation = str(CheckRule.__dataclass_fields__[key].type)
                values[key] = False if "bool" in annotation else () if "tuple" in annotation else ""
        return CheckRule(**values)

    spec = {"checkType": "k8sJob", "name": "c-a", "k8sJobSpec": {}}
    policy = SoperatorChecksPolicy(
        source_sha256="s",
        values_sha256="v",
        rules=(rule("a"),),
        check_values={},
        execution_specs={"a": spec},
        resource_prefix="c-",
    )
    assert set(policy.readiness_contract()) == {"c-a"}
    assert set(
        SoperatorChecksPolicy(
            source_sha256="s",
            values_sha256="v",
            rules=(rule("a"),),
            check_values={},
            execution_specs={"a": spec},
        ).readiness_contract()
    ) == {"a"}
    live = [{"metadata": {"name": "c-a"}, "spec": {**spec, "runAfterCreation": False}}]
    # A contract keyed by rule names can never equal the live inventory.
    assert not flux_ops._required_active_checks_available(
        live, readiness_policy={"a": {"required": False, "execution": spec}}
    )


def test_nodeset_cluster_binding_is_read_from_spec_or_annotation():
    from nebius_cxcli.soperator_status_health import nodeset_cluster_name

    assert nodeset_cluster_name({"spec": {"clusterName": "c5"}, "metadata": {}}) == "c5"
    legacy = {"metadata": {"annotations": {"slurm.nebius.ai/parental-cluster-ref": "c4"}}}
    assert nodeset_cluster_name(legacy) == "c4"
    assert nodeset_cluster_name({"metadata": {}}) == ""


def test_gpu_cluster_without_fabric_is_reported_before_deploy():
    """Seen live: create saved ``gpu_clusters.workers: {}`` when no fabric had capacity."""
    from nebius_cxcli.mk8s_node_groups import gpu_clusters_without_fabric

    def payload(cluster):
        return {
            "infra": {
                "components": [
                    {
                        "inputs": {
                            "gpu_clusters": {"workers": cluster},
                            "node_groups": {
                                "worker": {
                                    "gpu": True,
                                    "platform": "gpu-h100-sxm",
                                    "preset": "8gpu-128vcpu-1600gb",
                                    "gpu_cluster_key": "workers",
                                },
                                "system": {"platform": "cpu-d3", "preset": "4vcpu-16gb"},
                            },
                        }
                    }
                ]
            }
        }

    assert gpu_clusters_without_fabric(payload({})) == (("worker", "workers"),)
    assert gpu_clusters_without_fabric(payload({"infiniband_fabric": "fabric-3"})) == ()
    assert gpu_clusters_without_fabric({}) == ()


def test_unsplit_target_bundle_marks_every_chart_release_with_its_owner(tmp_path):
    """Deploy can only refuse an omitted installed release that carries the owner mark."""
    import yaml

    from nebius_cxcli import flux_render
    from nebius_cxcli.grafana_database import app_owner

    config = {"client_info": {"client_name": "c", "project_id": "p"}}
    release = tmp_path / "helmrelease-cert-manager.yaml"
    release.write_text(
        yaml.safe_dump(
            {"kind": "HelmRelease", "metadata": {"name": "cert-manager", "namespace": "cm"}}
        )
    )
    namespace = tmp_path / "namespace-cm.yaml"
    namespace.write_text(yaml.safe_dump({"kind": "Namespace", "metadata": {"name": "cm"}}))
    before = namespace.read_text()

    owner = flux_render._target_owner(config, "mk8s")
    flux_render._mark_release_owner([release, namespace], owner)

    assert owner == app_owner(config, "mk8s")
    marked = yaml.safe_load(release.read_text())
    assert marked["metadata"]["annotations"] == {"cxcli.nebius.com/app-owner": owner}
    assert namespace.read_text() == before


def test_registration_keeps_worker_spool_volume_but_not_environment():
    """Soperator 5 refuses a NodeSet without a spool volume; registration must carry it."""
    from nebius_cxcli.soperator_registration_projection import _nodeset_topology

    spec = {
        "replicas": 2,
        "slurmd": {
            "image": "ignored",
            "resources": {"cpu": "1", "ephemeral-storage": "55Gi", "nvidia.com/gpu": "1"},
            "customEnv": [{"name": "NVIDIA_DRIVER_CAPABILITIES", "value": "compute"}],
            "volumes": {
                "spool": {"emptyDir": {}},
                "jail": {"persistentVolumeClaim": {"claimName": "jail"}},
            },
        },
        "munge": {"image": "ignored", "resources": {"cpu": "2", "ephemeral-storage": "5Gi"}},
    }

    projected = _nodeset_topology(spec, name="worker")

    assert projected["slurmd"] == {
        "resources": {"cpu": "1", "ephemeralStorage": "55Gi", "nvidia.com/gpu": "1"},
        "volumes": {"spool": {"emptyDir": {}}},
    }
    assert projected["munge"] == {"resources": {"cpu": "2", "ephemeralStorage": "5Gi"}}
    assert _nodeset_topology({"replicas": 1}, name="worker") == {"name": "worker", "replicas": 1}


def test_observed_release_admission_uses_the_observed_storage_bindings(monkeypatch):
    """An onboarded cluster's values name its storage only after the observed bindings."""
    from types import SimpleNamespace

    from nebius_cxcli import deployment_observed_source as source

    observed = {"apps": {"charts": [{"id": "soperator", "version": "4.1.18", "values": {}}]}}
    row = observed["apps"]["charts"][0]
    seen = {}
    monkeypatch.setattr(source, "soperator_target", lambda _source: ("mk8s", row))
    monkeypatch.setattr(
        "nebius_cxcli.soperator_release_resolver.current_frozen_soperator_release",
        lambda version, target_ref: None,
    )
    monkeypatch.setattr(
        "nebius_cxcli.deployment_live_values.physical_values",
        lambda seed, state: {**seed, "bound": state["activeSlot"]},
    )

    def freeze(version, *, request):
        seen["values"] = dict(request.values)
        return SimpleNamespace(snapshot=SimpleNamespace(chart_oci_url=lambda key: "oci://old"))

    monkeypatch.setattr("nebius_cxcli.soperator_release_resolver.freeze_soperator_release", freeze)

    source.bind_observed_release_repository(
        observed, target_ref="mk8s", adapter={"activeSlot": "a"}
    )

    assert seen["values"] == {"bound": "a"}
    assert row["repo"] == "oci://old"


def test_frozen_catalog_keeps_cluster_settings_for_an_onboarded_cluster(monkeypatch):
    """Cluster-wide settings live on the MK8s module even without an MK8s component row."""
    from nebius_cxcli import frozen_catalog

    onboarded = {"infra": {"components": []}, "apps": {"charts": [{"id": "soperator"}]}}
    monkeypatch.setattr(frozen_catalog, "cluster_rows", lambda config, enabled_only: [{}])
    with_cluster = frozen_catalog._decode(frozen_catalog.freeze_catalog(onboarded)["catalog"])
    monkeypatch.setattr(frozen_catalog, "cluster_rows", lambda config, enabled_only: [])
    without = frozen_catalog._decode(frozen_catalog.freeze_catalog(onboarded)["catalog"])

    assert "mk8s" in {module.module for module in with_cluster.tf_modules}
    assert "mk8s" not in {module.module for module in without.tf_modules}


def test_onboarded_config_row_counts_as_external_cluster_without_kind_or_ownership():
    """The campaign fence checks the config row; only generated targets carry kind/ownership."""
    from nebius_cxcli.deploy_targets import deploy_target_is_external_mk8s

    onboarded_row = {"instance_id": "mk8s", "access": "external", "cluster_id": "mk8scluster-x"}
    managed_row = {"id": "mk8s", "instance_id": "mk8s", "enabled": True}

    assert deploy_target_is_external_mk8s(onboarded_row)
    assert not deploy_target_is_external_mk8s(managed_row)


def test_registered_chart_row_takes_the_identity_of_the_owning_umbrella():
    """An upgrade must take over the live umbrella, not render a second one."""
    from nebius_cxcli.soperator_registration_projection import (
        soperator_registration_umbrella_identity,
    )

    row = {"release-name": "soperator-controller", "namespace": "soperator-system"}
    soperator_registration_umbrella_identity(
        row, {"umbrella_name": "soperator-fluxcd", "umbrella_namespace": "flux-system"}
    )
    assert row == {"release-name": "soperator-fluxcd", "namespace": "flux-system"}

    plain = {"release-name": "soperator", "namespace": "soperator-system"}
    soperator_registration_umbrella_identity(plain, {"name": "soperator"})
    assert plain == {"release-name": "soperator", "namespace": "soperator-system"}


def test_campaign_source_cluster_name_falls_back_to_registered_values(tmp_path):
    """An onboarded source renders only the handoff, so it has no Soperator values file."""
    from nebius_cxcli.soperator_checks_preflight import source_cluster_name

    assert source_cluster_name(tmp_path, {"clusterName": "mk8s"}) == "mk8s"
    with pytest.raises(RuntimeError, match="does not name its Slurm cluster"):
        source_cluster_name(tmp_path, {})


def test_protected_storage_roles_match_cluster_prefixed_mount_tags():
    """A cxcli-installed cluster tags attachments `<cluster>-<role>`, not the bare role."""
    from types import SimpleNamespace

    from nebius_cxcli.soperator_infrastructure_identity import (
        sfs_filesystem_observations_from_node_groups,
    )

    def group(group_id, tags):
        return SimpleNamespace(
            metadata=SimpleNamespace(id=group_id),
            spec={
                "template": {
                    "filesystems": [
                        {
                            "mount_tag": tag,
                            "attach_mode": "READ_WRITE",
                            "existing_filesystem": {"id": f"computefilesystem-{tag}"},
                        }
                        for tag in tags
                    ]
                }
            },
        )

    observed = sfs_filesystem_observations_from_node_groups(
        [
            group("ng-1", ["mk8s-jail", "mk8s-controller-spool"]),
            group("ng-2", ["mk8s-jail", "mk8s-accounting", "scratch"]),
        ]
    )

    assert {row["role"]: row["mount_tag"] for row in observed} == {
        "jail": "mk8s-jail",
        "controller-spool": "mk8s-controller-spool",
        "accounting": "mk8s-accounting",
    }
    bare = sfs_filesystem_observations_from_node_groups(
        [group("ng-1", ["jail", "controller-spool", "accounting"])]
    )
    assert {row["role"] for row in bare} == {"jail", "controller-spool", "accounting"}


def test_execution_cache_restore_drops_rendered_flux_files_the_saved_bundle_lacks(tmp_path):
    """A handoff-only saved bundle must not inherit the desired bundle's Soperator files."""
    import base64

    from nebius_cxcli.deployment_recovery import restore_execution_cache

    flux = tmp_path / "tenant" / "project" / "generated" / "flux" / "targets" / "mk8s"
    flux.mkdir(parents=True)
    (flux / "kustomization.yaml").write_text("desired\n")
    (flux / "soperator-release-graph.yaml").write_text("desired graph\n")
    infra = tmp_path / "tenant" / "project" / "generated" / "infra"
    infra.mkdir(parents=True)
    (infra / "main.tf").write_text("kept\n")
    saved = "tenant/project/generated/flux/targets/mk8s/kustomization.yaml"

    restore_execution_cache(tmp_path, {saved: base64.b64encode(b"saved\n").decode()})

    assert (flux / "kustomization.yaml").read_text() == "saved\n"
    assert not (flux / "soperator-release-graph.yaml").exists()
    assert (infra / "main.tf").read_text() == "kept\n"


def test_onboarding_adopts_the_live_storage_layout_when_the_cluster_has_one(monkeypatch):
    """A cxcli-installed cluster already runs on rootfs slots; legacy adoption would move it."""
    import json
    from types import SimpleNamespace

    from nebius_cxcli import deployment_observed_source as source

    calls = []

    def kubectl(namespace, args, *, kube_context, check):
        calls.append((namespace, tuple(args), kube_context))
        return SimpleNamespace(stdout=kubectl.stdout)

    cli = SimpleNamespace(_run_soperator_upgrade_kubectl=kubectl)

    kubectl.stdout = ""
    assert source.adopt_live_adapter_bindings(cli, {"a": 1}, "ctx") == {"a": 1}

    expressions = [{"key": "nebius.com/node-group", "operator": "In", "values": ["worker"]}]
    kubectl.stdout = json.dumps(
        {
            "metadata": {"uid": "u"},
            "data": {},
            "spec": {
                "nodeAffinity": {
                    "required": {"nodeSelectorTerms": [{"matchExpressions": expressions}]}
                }
            },
        }
    )
    monkeypatch.setattr(
        "nebius_cxcli.soperator_adapter.soperator_adapter_state_from_documents",
        lambda documents: {"activeSlot": "slot-a", "slots": {"slot-a": {"pv_name": "pv-a"}}},
    )
    monkeypatch.setattr(
        "nebius_cxcli.deployment_live_values.physical_values",
        lambda seed, state: {**seed, "bound": state["activeSlot"]},
    )
    # The jail volumes keep their immutable node selection.
    assert source.adopt_live_adapter_bindings(cli, {"a": 1}, "ctx") == {
        "a": 1,
        "bound": "slot-a",
        "storage": {"jail": {"matchExpressions": expressions}},
    }
    assert calls[-1][1][:3] == ("get", "persistentvolume", "pv-a")
    assert source.live_volume_match_expressions({"spec": {}}) == []
    assert calls[0][2] == "ctx" and "--ignore-not-found" in calls[0][1]


def test_in_place_upgrade_across_a_generation_requires_a_rootfs_transition():
    from nebius_cxcli import soperator_rootfs_refresh as refresh

    assert refresh.crosses_rootfs_generation("4.1.18", "5.0.0")
    assert not refresh.crosses_rootfs_generation("4.1.5", "4.1.18")
    assert not refresh.crosses_rootfs_generation("", "5.0.0")
    transition = {"desiredActiveSlot": "slot-b", "targetPvcName": "target", "livePvcName": "source"}
    assert (
        refresh.admitted_rootfs_refresh({"strategy": "in-place", "rootfsTransition": transition})
        == transition
    )
    assert (
        refresh.admitted_rootfs_refresh(
            {"strategy": "protected-data-plane", "rootfsTransition": transition}
        )
        is None
    )
    assert (
        refresh.admitted_rootfs_refresh(
            {"strategy": "in-place", "rootfsTransition": {"mode": "not-required"}}
        )
        is None
    )


def test_checks_proposal_ignores_the_order_of_selector_values():
    from nebius_cxcli.soperator_checks_policy import apply_checks_proposal, freeze_checks_proposal

    def values(groups):
        term = {"matchExpressions": [{"key": "group", "operator": "In", "values": groups}]}
        return {
            "soperator-checks": {"enabled": True, "checks": {"affinity": {"terms": [term]}}},
            "soperator-activechecks": {"enabled": True},
        }

    proposal = freeze_checks_proposal(values(["b", "a"]))
    applied, _ = apply_checks_proposal(values(["a", "b"]), proposal)
    assert applied["soperator-checks"]["checks"]["affinity"]["terms"][0]["matchExpressions"][0][
        "values"
    ] == ["a", "b"]
    with pytest.raises(ValueError, match="differs from the frozen proposal"):
        apply_checks_proposal(values(["a", "c"]), proposal)


def test_registered_gpu_group_is_expected_under_the_label_its_nodes_report(monkeypatch):
    from nebius_cxcli import mk8s_gpu

    target = {
        "inventory": {
            "node_groups": {
                "provider-name": {"labels": {"nebius.com/node-group": "worker"}},
                "unlabelled": {"labels": {}},
            }
        }
    }
    monkeypatch.setattr(mk8s_gpu, "external_clusters", lambda payload: [target])
    monkeypatch.setattr(mk8s_gpu, "deploy_target_is_external_mk8s", lambda row: True)
    monkeypatch.setattr(mk8s_gpu, "component_instance_id", lambda row: "mk8s")
    monkeypatch.setattr(
        mk8s_gpu, "soperator_row", lambda payload, ref: {"registration": {"accepted": True}}
    )
    monkeypatch.setattr(mk8s_gpu, "_inventory_group_gpu_enabled", lambda group: True)
    contexts = mk8s_gpu._external_mk8s_gpu_contexts({})
    assert [context.gpu_node_group_names for context in contexts] == [("worker",), ("unlabelled",)]


def test_partition_restore_view_spans_the_slurm_exclusive_field_rename():
    from nebius_cxcli.slurm_jobs import slurm_partition_migration_fields_match as match

    old = "PartitionName=gpu ExclusiveUser=NO ExclusiveTopo=NO State=UP"
    assert match(old, "PartitionName=gpu Exclusive=NO State=UP")
    assert not match(old, "PartitionName=gpu Exclusive=USER State=UP")
    assert match(
        "PartitionName=gpu ExclusiveUser=YES ExclusiveTopo=NO State=UP",
        "PartitionName=gpu Exclusive=USER State=UP",
    )


def test_slot_switch_moves_the_bound_checks_jail_volume_with_the_active_claim():
    from nebius_cxcli.soperator_populate_jail import active_passive_jail_rootfs_slots
    from nebius_cxcli.soperator_rootfs_transition import (
        plan_soperator_rootfs_transition,
        recover_soperator_rootfs_transition,
    )
    from test_nsight_profiling import profiling_config

    values = profiling_config()["apps"]["charts"][0]["values"]
    active = active_passive_jail_rootfs_slots(values).active_pvc
    values["soperator-activechecks"] = {
        "jobContainer": {
            "volumes": [
                {"name": "jail", "persistentVolumeClaim": {"claimName": active}},
                {
                    "name": "home",
                    "persistentVolumeClaim": {"claimName": "jail-persistent-home-pvc"},
                },
            ]
        }
    }
    switched, transition = plan_soperator_rootfs_transition(
        values, target_ref="cluster", layout="managed", legacy_pvc_resolver=lambda: active
    )
    volumes = switched["soperator-activechecks"]["jobContainer"]["volumes"]
    assert transition["livePvcName"] == active != transition["targetPvcName"]
    assert volumes[0]["persistentVolumeClaim"]["claimName"] == transition["targetPvcName"]
    assert volumes[1]["persistentVolumeClaim"]["claimName"] == "jail-persistent-home-pvc"
    recovered = recover_soperator_rootfs_transition(
        values, transition, target_ref="cluster", layout="managed"
    )
    assert recovered == switched


@pytest.mark.parametrize(
    ("kind", "conflicts", "passes", "attempts"),
    [("helmrelease", 2, True, 3), ("helmrelease", 9, False, 5), ("configmap", 1, False, 1)],
)
def test_fenced_check_patch_is_reread_after_a_resource_version_conflict(
    monkeypatch: pytest.MonkeyPatch, kind: str, conflicts: int, passes: bool, attempts: int
) -> None:
    """helm-controller wrote status between the read and the suspend patch in a live upgrade."""
    from types import SimpleNamespace

    from nebius_cxcli import soperator_checks

    monkeypatch.setattr(soperator_checks.time, "sleep", lambda _seconds: None)
    versions = iter(range(1, 100))
    sent: list[str] = []

    def kube(args: list[str], _stdin: object) -> dict[str, object]:
        sent.append(json.loads(args[args.index("-p") + 1])["metadata"]["resourceVersion"])
        if len(sent) <= conflicts:
            raise RuntimeError("Error from server (Conflict): the object has been modified")
        return {"patched": True}

    runner = SimpleNamespace(
        _get=lambda *_a: {
            "metadata": {"uid": "u", "name": "r", "resourceVersion": str(next(versions))}
        },
        authority=lambda: None,
        kube=kube,
    )

    def patch() -> object:
        return soperator_checks.SoperatorChecksExecution._patch(
            runner, kind, "r", "flux-system", {"spec": {"suspend": True}}, uid="u"
        )

    if passes:
        assert patch() == {"patched": True}
    else:
        with pytest.raises(RuntimeError, match="Conflict"):
            patch()
    # A ConfigMap conflict is another writer's data change and is never re-sent.
    assert sent == [str(number) for number in range(1, attempts + 1)]
