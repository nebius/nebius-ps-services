from __future__ import annotations

import json
import re
import shlex
import subprocess
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
import yaml
from click import unstyle
from typer.testing import CliRunner

import nebius_cxcli.cli as cli_module
import nebius_cxcli.component_sources as component_sources
import nebius_cxcli.deploy_targets as deploy_targets_module
import nebius_cxcli.soperator_config_materialization as soperator_config
import nebius_cxcli.templates as templates_module
from nebius_cxcli.cli import _load_context, _load_runtime_context, _with_infra_provider_groups, app
from nebius_cxcli.cluster_config import cluster_rows, require_cluster_row
from nebius_cxcli.cluster_handoffs import Handoff
from nebius_cxcli.component_sources import (
    ComponentOutput,
    SourceProfile,
    reset_component_sources_cache,
    set_component_sources_file_override,
    set_component_sources_profile_override,
)
from nebius_cxcli.components import (
    ComponentEntry,
    ComponentScope,
    component_entries,
    reset_component_entry_cache,
)
from nebius_cxcli.email_settings import EmailSettings
from nebius_cxcli.provider_options import ProviderOptionLookup
from nebius_cxcli.quota_checks import QuotaCheck, QuotaReport
from nebius_cxcli.runtime_config import to_plain_data
from nebius_cxcli.runtime_validation import (
    validate_dynamic_payload_structure,
    validate_runtime_payload,
)
from nebius_cxcli.vpc_choices import combined_vpc_choices
from nebius_cxcli.wizard_profiles import BUILTIN_WIZARD_PROFILES
from soperator_fixtures import sample_snapshot

pytestmark = pytest.mark.usefixtures("offline_shared_lease")

runner = CliRunner()
_VALID_ED25519_PUBLIC_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f demo@example"
)
_OTHER_VALID_ED25519_PUBLIC_KEY = _VALID_ED25519_PUBLIC_KEY.replace(
    "demo@example",
    "other@example",
)


def test_exit_with_error_prints_explicit_cause_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines: list[str] = []

    class RecordingConsole:
        def print(self, *values: object, **_kwargs: object) -> None:
            lines.append(" ".join(str(value) for value in values))

    monkeypatch.setattr(cli_module, "console", RecordingConsole())
    leaf = TypeError("SDK constructor rejected the domain")
    middle = ValueError("renewable SDK attempt failed")
    middle.__cause__ = leaf
    outer = RuntimeError("cluster handoff failed")
    outer.__cause__ = middle

    with pytest.raises(typer.Exit) as raised:
        cli_module._exit_with_error(outer)  # noqa: SLF001

    rendered = "\n".join(lines)
    assert raised.value.exit_code == 1
    assert "cluster handoff failed" in rendered
    assert "caused by ValueError: renewable SDK attempt failed" in rendered
    assert "caused by TypeError: SDK constructor rejected the domain" in rendered


def _minimal_project_identity_payload() -> dict[str, object]:
    return {
        "client_info": {
            "client_name": "test-client",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-456",
                "region_id": "eu-north1",
            },
            "notifications": {},
        }
    }


@pytest.fixture(autouse=True)
def _stub_provider_generated_kubeconfig_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep non-auth command tests isolated from local Nebius credentials."""

    monkeypatch.setattr(
        cli_module,
        "_mk8s_cluster_handoff_spec_for_identity",
        lambda **_kwargs: _test_provider_generated_kubeconfig_spec(),
    )


@pytest.mark.parametrize("initial_findings", [None, pytest.param("missing", id="missing")])
def _portable_chart_source(*, repo: str, chart: str, version: str = "") -> dict[str, object]:
    portable: dict[str, object] = {
        "repo": repo,
        "chart": chart,
    }
    if version:
        portable["version"] = version
    return {"portable": portable}


def _test_provider_generated_kubeconfig_spec() -> cli_module._Mk8sKubeconfigSpec:
    return cli_module._Mk8sKubeconfigSpec(
        cluster_entry_name="provider-cluster",
        user_entry_name="provider-user",
        context_name="provider-generated-context",
        server="https://mk8s.example.test",
        ca_pem="test-ca",
        exec_command="nebius-cxcli",
        exec_args=("mk8s-token", "--project-id", "project-456"),
    )


def test_apply_post_flux_manifest_skips_helm_oci_status_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configmap = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "rendered-soperator", "namespace": "soperator"},
    }
    manifest_path = tmp_path / "post-flux-helmrender-slurm-soperator.yaml"
    manifest_path.write_text(
        yaml.safe_dump_all(
            [
                {
                    "Pulled": "oci://example.invalid/charts/soperator:4.0.1-ps.2",
                    "Digest": "sha256:deadbeef",
                },
                configmap,
            ],
            explicit_start=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    applied_docs: list[list[dict[str, object]]] = []

    def fake_run_post_flux_kubectl(cmd, **kwargs):
        _ = kwargs
        if cmd[:2] == ["kubectl", "apply"]:
            docs = list(yaml.safe_load_all(Path(cmd[-1]).read_text(encoding="utf-8")))
            applied_docs.append(docs)

    monkeypatch.setattr(cli_module, "_run_post_flux_kubectl", fake_run_post_flux_kubectl)

    cli_module._apply_post_flux_manifest(manifest_path, env={})

    assert applied_docs == [[configmap]]


@pytest.mark.parametrize(
    ("api_version", "waits"),
    [
        ("external-secrets.io/v1", True),
        ("external-secrets.io/v1beta1", True),
        ("external-secrets.io.example.test/v1", False),
        ("example.test/external-secrets.io/v1", False),
        ("external-secrets.io", False),
    ],
)
def test_apply_post_flux_manifest_waits_for_exact_external_secrets_group(
    tmp_path, monkeypatch, api_version, waits
):
    manifest_path = tmp_path / "post-flux-secrets.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "apiVersion": api_version,
                "kind": "ExternalSecret",
                "metadata": {"name": "example", "namespace": "example"},
            }
        ),
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(
        cli_module, "_run_post_flux_kubectl", lambda command, **_kwargs: calls.append(command)
    )

    cli_module._apply_post_flux_manifest(manifest_path, env={})

    wait_commands = [command for command in calls if command[:2] == ["kubectl", "wait"]]
    assert wait_commands == (
        [
            [
                "kubectl",
                "wait",
                "--for=condition=Ready",
                "--timeout=180s",
                "ExternalSecret/example",
                "-n",
                "example",
            ]
        ]
        if waits
        else []
    )


def _empty_quota_report() -> cli_module.QuotaReport:
    return cli_module.QuotaReport(
        tenant_id="tenant-123",
        project_id="project-456",
        region_id="eu-north1",
        checked_at="2026-04-10T00:00:00+00:00",
    )


def _tenant_folder_name(tenant_id: str = "tenant-123") -> str:
    folder_by_tenant_id = {
        "tenant-123": "tenant-acme-labs",
        "tenant-999": "tenant-platform-ops",
    }
    return folder_by_tenant_id[tenant_id]


def _project_folder_name(project_id: str = "project-456") -> str:
    folder_by_project_id = {
        "project-456": "gpu-training-prod",
        "project-789": "model-serving-dev",
        "project-999": "quota-sandbox",
    }
    return folder_by_project_id[project_id]


def test_apply_vpc_ref_overrides_materializes_row_bindings() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "network": {"name": "worker-network"},
                        "subnets": {
                            "worker": {
                                "name": "worker-subnet",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/16"],
                            }
                        },
                    },
                },
                {
                    "id": "vm",
                    "instance_id": "worker",
                    "enabled": True,
                    "inputs": {},
                },
            ]
        }
    }

    cli_module._apply_vpc_ref_overrides(
        payload=payload,
        selected_infra={"worker"},
        network_refs=["infra:vm@worker=vpc@worker-vpc.network_id"],
        subnet_refs=["infra:vm@worker=vpc@worker-vpc.subnets.worker.id"],
    )

    vm = payload["infra"]["components"][1]
    assert vm["bindings"] == {
        "inputs.network_id": {
            "source_component": "vpc",
            "source_instance": "worker-vpc",
            "source_output": "network_id",
        },
        "inputs.subnet_id": {
            "source_component": "vpc",
            "source_instance": "worker-vpc",
            "source_output": "subnets",
            "key": "worker",
            "attribute": "id",
        },
    }


def test_network_command_is_not_available() -> None:
    result = runner.invoke(app, ["network", "create"])

    assert result.exit_code != 0
    assert "No such command" in result.output


@pytest.fixture(autouse=True)
def _reset_runtime_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("NEBIUS_CXCLI_COMPONENT_SOURCES_FILE", raising=False)
    monkeypatch.delenv("NEBIUS_CXCLI_COMPONENT_SOURCES_PROFILE", raising=False)
    monkeypatch.setattr(
        "nebius_cxcli.cli._validate_tenant_project_ids_or_prompt",
        lambda **kwargs: (kwargs["tenant_id"], kwargs["project_id"]),
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli._resolve_create_target_folders",
        lambda **kwargs: (
            _tenant_folder_name(kwargs["tenant_id"]),
            _project_folder_name(kwargs["project_id"]),
        ),
    )
    monkeypatch.setattr(
        component_sources,
        "_discover_terraform_outputs",
        lambda _source: (
            ComponentOutput(
                name="cluster_id",
                kind="terraform_output",
                source_path="cluster_id",
                sensitive=False,
            ),
            ComponentOutput(
                name="cluster_ca_certificate",
                kind="terraform_output",
                source_path="cluster_ca_certificate",
                sensitive=True,
            ),
        ),
    )
    monkeypatch.setattr("nebius_cxcli.cli.module_variables", lambda _source: ())
    monkeypatch.setattr("nebius_cxcli.cli.module_variable_names", lambda _source: ())
    monkeypatch.setattr("nebius_cxcli.cli.module_required_variables", lambda _source: ())
    monkeypatch.setattr(
        "nebius_cxcli.cli.rendered_module_sources",
        lambda _config, *, source_profile: (),
    )
    monkeypatch.setattr("nebius_cxcli.cli.validate_vpc_networking_preflight", lambda _cfg: None)
    monkeypatch.setattr("nebius_cxcli.infra_render.module_variables", lambda _source: ())
    monkeypatch.setattr(
        "nebius_cxcli.cli._try_generate_terraform_lock_file", lambda *_args, **_kwargs: False
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli._validate_active_component_sources",
        lambda _cfg, *, chart_meta_cache=None: None,
    )
    monkeypatch.setattr("nebius_cxcli.cli.helm_chart_default_values", lambda **_kwargs: {})
    original_dynamic_choices = cli_module._resolve_dynamic_field_choices

    def _fake_dynamic_provider_choices(**kwargs):  # type: ignore[no-untyped-def]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".network_id"):
            return [cli_module.OptionChoice(value="vpcnetwork-123", label="default network")]
        if full_path_label.endswith(".subnet_id"):
            return [cli_module.OptionChoice(value="vpcsubnet-123", label="default subnet")]
        if full_path_label.endswith(".infiniband_fabric"):
            return [cli_module.OptionChoice(value="fabric-1", label="default fabric")]
        return original_dynamic_choices(**kwargs)

    monkeypatch.setattr(
        "nebius_cxcli.cli._resolve_dynamic_field_choices",
        _fake_dynamic_provider_choices,
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli._helm_chart_metadata",
        lambda *, chart_name_or_ref, chart_repo, chart_version, cache=None: (
            chart_name_or_ref,
            set(),
            None,
        ),
    )
    monkeypatch.setattr("nebius_cxcli.cli._with_infra_provider_groups", lambda entries: entries)
    monkeypatch.setattr(
        cli_module,
        "assess_live_quotas",
        lambda *_args, **_kwargs: _empty_quota_report(),
    )
    monkeypatch.setattr(
        cli_module,
        "_ensure_runtime_auth_material",
        lambda *_args, **_kwargs: None,
    )
    set_component_sources_file_override(None)
    set_component_sources_profile_override(None)
    reset_component_sources_cache()
    reset_component_entry_cache()
    yield
    set_component_sources_file_override(None)
    set_component_sources_profile_override(None)
    reset_component_sources_cache()
    reset_component_entry_cache()


def _git_init(repo_root: Path) -> None:
    subprocess.run(
        ["git", "init", "-q"],
        check=True,
        cwd=repo_root,
        capture_output=True,
        text=True,
    )


def _mock_bootstrap_ci_github_sync(
    monkeypatch: pytest.MonkeyPatch,
    *,
    repo_slug: str = "owner/repo",
    github_token: str = "token-123",
    email_sync_result: cli_module.GitHubEmailSyncResult | None = None,
) -> None:
    material = cli_module.RuntimeAuthCacheMaterial(
        project_id="project-456",
        client_name="client-a",
        service_account_id="serviceaccount-cxcli",
        auth_public_key_id="publickey-cxcli",
        private_key_file=Path("/tmp/nebius-cxcli-test-auth.pem"),
        private_key_pem="TEST-PRIVATE-KEY",
        s3_access_key_id=None,
        s3_secret_access_key=None,
    )
    material_with_s3 = replace(
        material,
        s3_access_key_id="s3-access",
        s3_secret_access_key="s3-secret",
    )
    monkeypatch.setattr(
        cli_module,
        "_resolve_bootstrap_ci_github_target",
        lambda *, github_repo, github_token_env, repo_root: (
            github_repo or repo_slug,
            github_token,
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "_sync_github_email_settings",
        lambda *, repo_slug, github_environment, github_token, settings: (
            email_sync_result
            if email_sync_result is not None
            else cli_module.GitHubEmailSyncResult(
                updated_vars=[],
                updated_secrets=[],
                removed_vars=[],
                removed_secrets=[],
            )
        ),
    )
    monkeypatch.setattr(cli_module, "_runtime_auth_cache_material", lambda **_kwargs: material)
    monkeypatch.setattr(
        cli_module,
        "_ensure_runtime_auth_s3_material",
        lambda _material: material_with_s3,
    )
    monkeypatch.setattr(cli_module, "_export_runtime_auth_material", lambda _material: None)
    monkeypatch.setattr(
        cli_module,
        "_sync_runtime_auth_profile_to_ci_environment",
        lambda **_kwargs: (repo_slug, "client-a-project-456", ["NEBIUS_SA_ID"]),
    )


def _project_config_path(deployments_root: Path) -> Path:
    return _project_dir(deployments_root) / "config.yaml"


def _normalized_cli_output(text: str) -> str:
    without_soft_hyphen_wraps = re.sub(r"-\s*\n\s*", "-", unstyle(text))
    return " ".join(without_soft_hyphen_wraps.split())


def _project_dir(
    deployments_root: Path,
    *,
    tenant_id: str = "tenant-123",
    project_id: str = "project-456",
) -> Path:
    return deployments_root / _tenant_folder_name(tenant_id) / _project_folder_name(project_id)


def _catalog(
    *,
    infra: dict[str, object] | None = None,
    apps: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "components": {
            "infra": infra or {},
            "apps": apps or {},
        }
    }


def _write_compute_boot_disk_sources_file(path: Path, *, module_dir: Path) -> None:
    module_dir.mkdir(parents=True, exist_ok=True)
    (module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    (module_dir / "variables.tf").write_text(
        'variable "cluster" { type = any }\n'
        'variable "node_groups" { type = any }\n'
        'variable "node_group_defaults" { type = any }\n',
        encoding="utf-8",
    )
    boot_disk_defaults = {
        "disk_types": [
            {
                "value": "NETWORK_SSD",
                "allocation_unit_gib": 1,
                "label": "NETWORK_SSD",
            },
            {
                "value": "NETWORK_SSD_NON_REPLICATED",
                "allocation_unit_gib": 93,
                "label": "NETWORK_SSD_NON_REPLICATED",
            },
        ],
        "cpu": {
            "default_type": "NETWORK_SSD",
            "rules": [
                {
                    "max_vcpu": 8,
                    "max_memory_gib": 32,
                    "size_gib": 64,
                },
                {
                    "max_vcpu": 32,
                    "max_memory_gib": 128,
                    "size_gib": 93,
                },
                {
                    "max_vcpu": 64,
                    "max_memory_gib": 256,
                    "size_gib": 128,
                },
                {
                    "min_vcpu": 65,
                    "size_gib": 186,
                },
            ],
        },
    }
    path.write_text(
        yaml.safe_dump(
            _catalog(
                infra={
                    "mk8s": {
                        "source": {
                            "portable": "git::https://github.com/example/infra.git//modules/mk8s?ref=v1.2.3",
                            "local": str(module_dir),
                        },
                        "ui": {
                            "enabled": True,
                        },
                        "defaults": {
                            "inputs.cluster.cluster_name": "mk8s",
                            "inputs.node_group_defaults.cpu.platform": "cpu-any",
                            "inputs.node_group_defaults.cpu.preset": "32vcpu-128gb",
                            "inputs.node_groups.cpu.node_count": 2,
                            "inputs.node_groups.cpu.platform": "cpu-any",
                            "inputs.node_groups.cpu.preset": "32vcpu-128gb",
                            "inputs.node_groups.cpu.gpu": False,
                        },
                    }
                }
            ),
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    path.with_name("component_cli_settings.yaml").write_text(
        yaml.safe_dump(
            {
                "compute": {
                    "boot_disk_defaults": boot_disk_defaults,
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _create_non_interactive(deployments_root: Path, *extra: str):
    return runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
            *extra,
        ],
    )


def _create_named_non_interactive(
    deployments_root: Path,
    *,
    client_name: str,
    tenant_id: str,
    project_id: str,
    extra: tuple[str, ...] = (),
):
    return runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            client_name,
            "--tenant-id",
            tenant_id,
            "--project-id",
            project_id,
            "--no-validate-sources",
            *extra,
        ],
    )


def _discover_config_payload(
    *,
    client_name: str = "client-a",
    tenant_id: str = "tenant-123",
    project_id: str = "project-456",
) -> str:
    return yaml.safe_dump(
        {
            "client_info": {
                "client_name": client_name,
                "nebius": {
                    "tenant_id": tenant_id,
                    "project_id": project_id,
                    "region_id": "eu-north1",
                },
                "notifications": {"email_enabled": False, "email": None},
            },
            "infra": {"components": []},
            "apps": {"charts": []},
            "version": "v2",
        },
        sort_keys=False,
    )


def _component_add(config_path: Path, *extra: str, input_text: str | None = None):
    return runner.invoke(
        app,
        [
            "component",
            "add",
            *extra,
            "--config",
            str(config_path),
            "--no-validate-sources",
        ],
        input=input_text,
    )


def test_create_config_adds_named_tailscale_and_preserves_project(tmp_path):
    created = _create_non_interactive(tmp_path, "--infra", "object-storage", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = yaml.safe_load(config_path.read_text())
    sentinels = [config_path.parent / "keep.txt", config_path.parent / "generated" / "keep.txt"]
    for sentinel in sentinels:
        sentinel.write_bytes(b"preserve existing project files")

    result = runner.invoke(
        app,
        [
            "create",
            str(config_path),
            "--infra",
            "tailscale-gw@router",
            "--no-interactive",
            "--no-validate-sources",
            "--network-id",
            "vpcnetwork-123",
            "--subnet-id",
            "vpcsubnet-123",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--client-name",
            "client-a",
        ],
    )

    assert result.exit_code == 0, result.output
    updated = yaml.safe_load(config_path.read_text())
    assert updated["client_info"] == original["client_info"]
    for existing in original["infra"]["components"]:
        assert existing in updated["infra"]["components"]
    gateway = next(row for row in updated["infra"]["components"] if row["id"] == "tailscale-gw")
    assert gateway["instance_id"] == "router"
    assert gateway["tailscale"]["stage"] == "infrastructure"
    assert all(
        sentinel.read_bytes() == b"preserve existing project files" for sentinel in sentinels
    )
    assert "Only config.yaml was updated" in _normalized_cli_output(result.output)


@pytest.mark.parametrize(
    "flags",
    [
        ["--tenant-id", "different-tenant"],
        ["--project-id", "different-project"],
        ["--region-id", "different-region"],
        ["--client-name", "different-client"],
        ["--force"],
        ["--email", "owner@example.test"],
        ["--validate-config"],
        ["--no-validate-config"],
    ],
)
def test_create_config_rejects_conflicts_before_auth_or_writes(tmp_path, monkeypatch, flags):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = config_path.read_bytes()
    for name in ("_ensure_project_auth_identity", "_ensure_runtime_auth_material"):
        monkeypatch.setattr(cli_module, name, lambda *args, **kwargs: pytest.fail("auth reached"))
    result = runner.invoke(app, ["create", str(config_path), "--infra", "none", *flags])
    assert result.exit_code == 1, result.output
    assert flags[0] in _normalized_cli_output(result.output)
    assert config_path.read_bytes() == original


@pytest.mark.parametrize("answers", ["none\nnone\n", "qq\n", "vm\nqq\n"])
def test_create_config_interactive_selection_cancel_preserves_config(tmp_path, answers):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = config_path.read_bytes()
    result = runner.invoke(
        app, ["create", str(config_path), "--no-validate-sources"], input=answers
    )
    assert result.exit_code == 0, result.output
    assert config_path.read_bytes() == original


@pytest.mark.parametrize(
    "flags", [["--infra", "none"], ["--app", "none"], ["--infra", "none", "--app", "none"]]
)
def test_create_config_explicit_empty_selection_does_not_prompt(tmp_path, flags):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = config_path.read_bytes()
    result = runner.invoke(app, ["create", str(config_path), "--no-validate-sources", *flags])
    assert result.exit_code == 0, result.output
    assert "No components selected" in result.output
    assert config_path.read_bytes() == original


@pytest.mark.parametrize("kind", ["missing-yaml", "wrong-file", "broken-link", "fifo"])
def test_create_config_invalid_targets_fail_before_auth(tmp_path, monkeypatch, kind):
    import os

    target = tmp_path / "config.yaml"
    if kind == "wrong-file":
        target = tmp_path / "other.txt"
        target.write_text("not a config")
    elif kind == "broken-link":
        target.symlink_to(tmp_path / "missing-target")
    elif kind == "fifo":
        os.mkfifo(target)
    monkeypatch.setattr(
        cli_module, "_create_project", lambda **kwargs: pytest.fail("create reached")
    )
    monkeypatch.setattr(
        cli_module, "_ensure_project_auth_identity", lambda **kwargs: pytest.fail("auth reached")
    )
    result = runner.invoke(app, ["create", str(target)])
    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit)
    if kind == "missing-yaml":
        assert not target.exists()


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], None),
        (["--infra", "all"], ["infra:vm", "infra:object-storage"]),
        (["--app", "all"], ["apps:n8n", "apps:gateway-helm"]),
        (["--infra", "default"], ["infra:vm"]),
        (["--app", "defaults"], ["apps:n8n"]),
        (["--infra", "none", "--app", "2"], ["apps:gateway-helm"]),
        (
            ["--infra", "2@logs,infra:vm@worker", "--app", "n8n@cluster", "--app", "2@cluster"],
            [
                "infra:object-storage@logs",
                "infra:vm@worker",
                "apps:n8n@cluster",
                "apps:gateway-helm@cluster",
            ],
        ),
    ],
)
def test_create_config_selection_scopes(tmp_path, monkeypatch, flags, expected):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}")
    entries = {
        "infra": (
            ComponentEntry("hidden", "infra", "hidden", "", selectable=False),
            ComponentEntry("vm", "infra", "vm", "", default_enabled=True, group="Compute"),
            ComponentEntry("object-storage", "infra", "object_storage", "", group="Storage"),
        ),
        "apps": (
            ComponentEntry("soperator", "apps", "soperator", ""),
            ComponentEntry("n8n", "apps", "n8n", "", default_enabled=True),
            ComponentEntry("gateway-helm", "apps", "gateway_helm", ""),
        ),
    }
    monkeypatch.setattr(cli_module, "component_entries", entries.__getitem__)
    calls = []
    monkeypatch.setattr(
        cli_module, "_add_components_to_config", lambda **kwargs: calls.append(kwargs)
    )
    result = runner.invoke(app, ["create", str(config_path), *flags])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert calls[0]["component_ids"] == expected
    assert calls[0]["config_path"] == config_path.resolve()


@pytest.mark.parametrize("selector", ["1", "infra:1@worker"])
def test_create_config_infra_index_matches_displayed_picker(tmp_path, monkeypatch, selector):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}")
    entries = (
        ComponentEntry("vpc", "infra", "vpc", "", group="Network"),
        ComponentEntry("vm", "infra", "vm", "", group="Compute"),
    )
    monkeypatch.setattr(
        cli_module, "component_entries", lambda scope: entries if scope == "infra" else ()
    )
    monkeypatch.setattr(cli_module, "_with_infra_provider_groups", _with_infra_provider_groups)
    displayed = cli_module._with_infra_provider_groups(entries)
    assert displayed[0].id == "vm"
    calls = []
    monkeypatch.setattr(
        cli_module, "_add_components_to_config", lambda **kwargs: calls.append(kwargs)
    )
    result = runner.invoke(app, ["create", str(config_path), "--infra", selector])
    assert result.exit_code == 0, result.output
    suffix = "@worker" if "@" in selector else ""
    assert calls[0]["component_ids"] == [f"infra:vm{suffix}"]


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--no-interactive"], "Specify --infra or --app"),
        (["--infra", "apps:n8n"], "conflicts with --infra scope"),
        (["--app", "infra:vm"], "conflicts with --app scope"),
        (["--infra", "none,vm"], "must be used alone"),
        (["--infra", "9999"], "Invalid infra component index"),
        (["--app", "soperator"], "soperator create"),
    ],
)
def test_create_config_invalid_selection_fails_before_add(tmp_path, monkeypatch, flags, message):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}")
    monkeypatch.setattr(
        cli_module, "_add_components_to_config", lambda **kwargs: pytest.fail("add reached")
    )
    result = runner.invoke(app, ["create", str(config_path), *flags])
    assert result.exit_code == 1, result.output
    assert message in _normalized_cli_output(result.output)
    assert config_path.read_text() == "{}"


@pytest.mark.parametrize("kind", ["malformed-yaml", "missing-identity"])
def test_create_config_preserves_loader_validation(tmp_path, kind):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    if kind == "malformed-yaml":
        config_path.write_text("client_info: [")
    elif kind == "missing-identity":
        payload = yaml.safe_load(config_path.read_text())
        del payload["client_info"]["nebius"]["project_id"]
        config_path.write_text(yaml.safe_dump(payload))
    original = config_path.read_bytes()
    result = runner.invoke(
        app,
        [
            "create",
            str(config_path),
            "--infra",
            "object-storage",
            "--no-interactive",
            "--no-validate-sources",
        ],
    )
    assert result.exit_code == 1, result.output
    assert config_path.read_bytes() == original


def test_create_config_symlink_and_spaces_resolve_to_existing_project(tmp_path):
    root = tmp_path / "deployments with spaces"
    root.mkdir()
    created = _create_non_interactive(root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(root)
    link = tmp_path / "config link.yaml"
    link.symlink_to(config_path)
    result = runner.invoke(
        app,
        [
            "create",
            str(link),
            "--infra",
            "object-storage@logs",
            "--no-interactive",
            "--no-validate-sources",
        ],
    )
    assert result.exit_code == 0, result.output
    assert link.is_symlink()
    payload = yaml.safe_load(config_path.read_text())
    assert any(
        row["id"] == "object-storage" and row["instance_id"] == "logs"
        for row in payload["infra"]["components"]
    )


@pytest.mark.parametrize("via_add", [False, True])
def test_headless_grafana_selection_saves_local_private_backends(tmp_path, via_add):
    from nebius_cxcli.observability_routing import (
        SIGNALS,
        app_row,
        collector_owners,
        target_settings,
    )

    result = _create_non_interactive(
        tmp_path,
        "--infra",
        "mk8s",
        "--app",
        "none" if via_add else "grafana",
        "--no-validate-config",
    )
    assert result.exit_code == 0, result.output
    path = _project_config_path(tmp_path)
    if via_add:
        result = _component_add(path, "grafana", "--no-interactive")
        assert result.exit_code == 0, result.output
    data = yaml.safe_load(path.read_text())
    target = cli_module.enabled_cluster_target_refs(data)[0]
    settings = target_settings(data, target)
    assert settings and settings["grafana_access"] == "private"
    assert [settings[signal]["storage"] for signal in SIGNALS] == ["local"] * 3
    assert app_row(data, target, "victoria-metrics-k8s-stack")
    assert app_row(data, target, "victoria-logs-single")
    assert app_row(data, target, "victoria-traces-single")
    assert collector_owners(data, target) == {
        "metrics": "victoria-metrics-k8s-stack",
        "logs": "opentelemetry-collector",
        "traces": "opentelemetry-collector",
    }


def _select_wireguard_operator_group(config_yaml: str) -> str:
    """Model the required group selection in a completed offline field wizard."""
    payload = yaml.safe_load(config_yaml)
    for row in payload["infra"]["components"]:
        if row["id"] == "wireguard-gw" and row["enabled"]:
            row.setdefault("access", {}).update(operator_group_id="group-test-admins")
    return yaml.safe_dump(payload, sort_keys=False)


def _set_mk8s_public_endpoint_false(config_yaml: str) -> str:
    payload = yaml.safe_load(config_yaml) or {}
    assert isinstance(payload, dict)
    components = payload.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    mk8s_row = next(
        row
        for row in components
        if isinstance(row, dict)
        and str(row.get("id", "")).strip().lower() == "mk8s"
        and bool(row.get("enabled", False))
    )
    inputs = mk8s_row.setdefault("inputs", {})
    assert isinstance(inputs, dict)
    cluster = inputs.setdefault("cluster", {})
    assert isinstance(cluster, dict)
    cluster["public_endpoint"] = False
    return yaml.safe_dump(payload, sort_keys=False)


def _assert_private_mk8s_handoff(payload: dict, config_path: Path) -> None:
    mk8s_row = next(
        row
        for row in payload.get("infra", {}).get("components", [])
        if isinstance(row, dict) and str(row.get("id", "")).strip().lower() == "mk8s"
    )
    assert mk8s_row["inputs"]["cluster"]["public_endpoint"] is False

    handoff = next(
        item
        for item in cli_module._enabled_cluster_handoffs(payload)
        if item["component_id"] == "mk8s" and item["instance_id"] == "mk8s"
    )
    assert handoff["access"] == "internal"

    paths = cli_module.resolve_project_paths(config_path)
    target = next(
        item
        for item in cli_module._enabled_deploy_targets(payload, paths)
        if item["component_id"] == "mk8s" and item["instance_id"] == "mk8s"
    )
    assert target["access"] == "internal"


def test_region_or_prompt_rejects_unsupported_explicit_region(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Unsupported region id 'eu-north'"):
        cli_module._region_or_prompt("eu-north", interactive=False)
    with pytest.raises(RuntimeError, match="Unsupported region id '<empty>'"):
        cli_module._region_or_prompt("", interactive=False)

    assert cli_module._region_or_prompt(" eu-north1 ", interactive=False) == "eu-north1"

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(_minimal_project_identity_payload(), sort_keys=False),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="Unsupported region id 'eu-north'"):
        cli_module._resolve_soperator_onboard_config_target(
            config_path,
            interactive=False,
            client_name=None,
            tenant_id=None,
            project_id=None,
            region_id="eu-north",
            email=None,
            infra_entries=(),
            app_entries=(),
        )


def _registration_identity_payload() -> dict[str, object]:
    return {
        "client_info": {
            "client_name": "client-a",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-456",
                "region_id": "eu-north1",
            },
            "notifications": {},
        }
    }


def _component_remove(config_path: Path, *extra: str, input_text: str | None = None):
    return runner.invoke(
        app,
        [
            "component",
            "remove",
            *extra,
            "--config",
            str(config_path),
        ],
        input=input_text,
    )


def _infra_enabled_map(payload: dict) -> dict[str, bool]:
    rows = payload.get("infra", {}).get("components", [])
    if not isinstance(rows, list):
        return {}
    result: dict[str, bool] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        component_id = str(item.get("id", "")).strip().lower()
        if not component_id:
            continue
        result[component_id] = bool(item.get("enabled", False))
    return result


def test_create_does_not_preflight_unselected_app_source_tools_before_identity_prompts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(cli_module, "_validate_component_sources_or_raise", lambda **_kwargs: None)

    result = runner.invoke(app, ["create", str(deployments_root)], input="\n")

    assert result.exit_code != 0
    assert "helm missing from PATH" not in result.output
    assert "Tenant ID" in result.output


def test_create_creates_missing_deployments_root(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployment-example"

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "none",
        "--app",
        "none",
        "--no-validate-config",
    )

    assert result.exit_code == 0, result.output
    assert deployments_root.is_dir()
    assert _project_config_path(deployments_root).exists()
    assert "Target directory does not exist" not in result.output


def test_create_reprompts_invalid_interactive_client_name(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--infra",
            "none",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="Test\nclient-a\n\n\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "client_info.client_name must use lowercase" in result.output
    assert "letters, digits, and hyphens" in result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    assert payload["client_info"]["client_name"] == "client-a"


def test_create_guided_prefilled_infra_example_skips_source_and_post_write_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    captured: dict[str, object] = {}

    def fail_source_validation(**_kwargs: object) -> None:
        raise AssertionError("source validation should be skipped")

    def fail_runtime_validation(**_kwargs: object) -> None:
        raise AssertionError("post-write config validation should be skipped")

    def capture_field_wizard(**kwargs: object) -> tuple[str, bool]:
        captured["selected_infra"] = set(kwargs["selected_infra"])  # type: ignore[arg-type]
        captured["selected_apps"] = set(kwargs["selected_apps"])  # type: ignore[arg-type]
        return _select_wireguard_operator_group(str(kwargs["config_yaml"])), True

    def capture_quota_check(_config: object, *, phase: str, all_regions: bool = False):
        captured["quota_phase"] = phase
        captured["quota_all_regions"] = all_regions
        return _empty_quota_report()

    monkeypatch.setattr(
        cli_module,
        "_validate_component_sources_or_raise",
        fail_source_validation,
    )
    monkeypatch.setattr(cli_module, "_run_runtime_validation", fail_runtime_validation)
    monkeypatch.setattr(cli_module, "_run_component_field_wizard", capture_field_wizard)
    monkeypatch.setattr(cli_module, "_warn_on_live_quota_issues", capture_quota_check)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--infra",
            "mk8s,vm,wireguard-gw,ssh-jumphost",
            "--no-validate-sources",
            "--no-validate-config",
        ],
        input="\n\n\nnone\n",
    )

    assert result.exit_code == 0, result.output
    assert captured["selected_infra"] == {
        "mk8s",
        "vm",
        "wireguard-gw",
        "wireguard-gw-access",
        "ssh-jumphost",
    }
    assert captured["selected_apps"] == set()
    assert captured["quota_phase"] == "create"
    assert captured["quota_all_regions"] is False
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    infra_enabled = _infra_enabled_map(payload)
    assert infra_enabled == {
        "mk8s": True,
        "vm": True,
        "wireguard-gw": True,
        "mysterybox": True,
        "ssh-jumphost": True,
    }


def test_create_interactive_skips_app_selection_without_selected_mk8s(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    resolved_scopes: list[str] = []
    captured: dict[str, object] = {}

    def capture_component_selection(**kwargs: object) -> set[str]:
        scope = str(kwargs["scope"])
        resolved_scopes.append(scope)
        if scope == "infra":
            return {"vpc"}
        raise AssertionError("app selection should be skipped without a selected MK8s target")

    def capture_field_wizard(**kwargs: object) -> tuple[str, bool]:
        captured["selected_infra"] = set(kwargs["selected_infra"])  # type: ignore[arg-type]
        captured["selected_apps"] = set(kwargs["selected_apps"])  # type: ignore[arg-type]
        payload = yaml.safe_load(str(kwargs["config_yaml"]))
        vpc = next(row for row in payload["infra"]["components"] if row.get("id") == "vpc")
        vpc.setdefault("inputs", {}).setdefault("network", {})["ipv4_private_cidrs"] = [
            "172.16.0.0/12"
        ]
        return yaml.safe_dump(payload, sort_keys=False), True

    monkeypatch.setattr(cli_module, "_resolve_component_ids", capture_component_selection)
    monkeypatch.setattr(cli_module, "_run_component_field_wizard", capture_field_wizard)
    monkeypatch.setattr(
        cli_module,
        "_wizard_continue_phase",
        lambda *_args, **_kwargs: cli_module._WizardPhaseDecision(proceed=True),
    )
    monkeypatch.setattr(
        cli_module,
        "_warn_on_live_quota_issues",
        lambda *_args, **_kwargs: _empty_quota_report(),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--email",
            "ops@example.com",
            "--no-validate-sources",
            "--no-validate-config",
        ],
    )

    assert result.exit_code == 0, result.output
    assert resolved_scopes == ["infra"]
    assert captured["selected_infra"] == {"vpc"}
    assert captured["selected_apps"] == set()
    assert "Skipping app chart selection because no MK8s target was selected" in result.output


def test_create_interactive_explicit_app_without_mk8s_target_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        cli_module,
        "_wizard_continue_phase",
        lambda *_args, **_kwargs: cli_module._WizardPhaseDecision(proceed=True),
    )
    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("field wizard should not run for invalid app selection")
        ),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--email",
            "ops@example.com",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "none",
            "--app",
            "n8n",
        ],
    )

    assert result.exit_code == 1, result.output
    assert "Apps are Helm charts and require an enabled MK8s target" in result.output
    assert "Skipping app chart selection because no MK8s target was selected" not in result.output


def test_create_guided_prefilled_infra_and_apps_example_is_accepted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    captured: dict[str, object] = {}

    def capture_field_wizard(**kwargs: object) -> tuple[str, bool]:
        captured["selected_infra"] = set(kwargs["selected_infra"])  # type: ignore[arg-type]
        captured["selected_apps"] = set(kwargs["selected_apps"])  # type: ignore[arg-type]
        return _select_wireguard_operator_group(str(kwargs["config_yaml"])), True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", capture_field_wizard)
    monkeypatch.setattr(
        cli_module,
        "_warn_on_live_quota_issues",
        lambda *_args, **_kwargs: _empty_quota_report(),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--infra",
            "mk8s,vm",
            "--infra",
            "wireguard-gw,ssh-jumphost",
            "--app",
            "n8n,gateway-helm",
            "--app",
            "cert-manager",
            "--no-validate-sources",
            "--no-validate-config",
        ],
        input="\n\n\n",
    )

    assert result.exit_code == 0, result.output
    assert captured["selected_infra"] == {
        "mk8s",
        "vm",
        "wireguard-gw",
        "wireguard-gw-access",
        "ssh-jumphost",
    }
    assert captured["selected_apps"] == {"n8n", "gateway-helm", "cert-manager"}
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    infra_enabled = _infra_enabled_map(payload)
    apps_enabled = _apps_enabled_map(payload)
    for component_id in ("mk8s", "vm", "wireguard-gw", "ssh-jumphost"):
        assert infra_enabled[component_id] is True
    for app_id in ("n8n", "gateway-helm", "cert-manager"):
        assert apps_enabled[app_id] is True


def test_create_mk8s_public_endpoint_false_generates_internal_handoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    captured: dict[str, object] = {}

    def _field_wizard(**kwargs: object) -> tuple[str, bool]:
        captured["selected_infra"] = set(kwargs["selected_infra"])  # type: ignore[arg-type]
        captured["selected_apps"] = set(kwargs["selected_apps"])  # type: ignore[arg-type]
        return _set_mk8s_public_endpoint_false(str(kwargs["config_yaml"])), True

    monkeypatch.setattr(
        cli_module,
        "_wizard_continue_phase",
        lambda *_args, **_kwargs: cli_module._WizardPhaseDecision(proceed=True),
    )
    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _field_wizard)
    monkeypatch.setattr(
        cli_module,
        "_warn_on_live_quota_issues",
        lambda *_args, **_kwargs: _empty_quota_report(),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--email",
            "ops@example.com",
            "--infra",
            "mk8s",
            "--app",
            "none",
            "--no-validate-sources",
            "--no-validate-config",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured == {"selected_infra": {"mk8s"}, "selected_apps": set()}
    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    _assert_private_mk8s_handoff(payload, config_path)


def test_create_noninteractive_auto_selects_single_live_vpc_choice(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "vm",
        "--app",
        "none",
        "--no-validate-config",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    vm = next(row for row in payload["infra"]["components"] if row.get("id") == "vm")
    assert vm["inputs"]["network_id"] == "vpcnetwork-123"
    assert vm["inputs"]["subnet_id"] == "vpcsubnet-123"


def test_create_interactive_vpc_can_skip_live_network_and_create_network_without_subnets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    original_dynamic_choices = cli_module._resolve_dynamic_field_choices

    def _vpc_existing_network_choices(**kwargs):  # type: ignore[no-untyped-def]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".inputs.network.existing_id"):
            return [cli_module.OptionChoice(value="vpcnetwork-live", label="default network")]
        return original_dynamic_choices(**kwargs)

    monkeypatch.setattr(
        cli_module,
        "_resolve_dynamic_field_choices",
        _vpc_existing_network_choices,
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--email",
            "ops@example.com",
            "--infra",
            "vpc",
            "--app",
            "none",
            "--no-validate-sources",
            "--no-validate-config",
        ],
        input="y\ny\n\nmynetwork\n1\nfalse\n",
    )

    assert result.exit_code == 0, result.output
    assert "planned:" not in result.output
    assert "inputs.subnets.<new>.name" not in result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    vpc = next(row for row in payload["infra"]["components"] if row.get("id") == "vpc")
    assert vpc["inputs"]["network"] == {
        "name": "mynetwork",
        "ipv4_private_cidrs": ["10.8.0.0/13"],
    }
    assert "subnets" not in vpc["inputs"]


def test_create_interactive_vpc_selects_suggested_custom_network_cidr_and_subnet_cidr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    original_dynamic_choices = cli_module._resolve_dynamic_field_choices

    def _vpc_existing_network_choices(**kwargs):  # type: ignore[no-untyped-def]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".inputs.network.existing_id"):
            return [cli_module.OptionChoice(value="vpcnetwork-live", label="default network")]
        return original_dynamic_choices(**kwargs)

    monkeypatch.setattr(
        cli_module,
        "_resolve_dynamic_field_choices",
        _vpc_existing_network_choices,
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--email",
            "ops@example.com",
            "--infra",
            "vpc",
            "--app",
            "none",
            "--no-validate-sources",
            "--no-validate-config",
        ],
        input="y\ny\n\nmynetwork\n1\ntrue\nworkloads\n1\nfalse\n",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    vpc = next(row for row in payload["infra"]["components"] if row.get("id") == "vpc")
    assert vpc["inputs"]["network"] == {
        "name": "mynetwork",
        "ipv4_private_cidrs": ["10.8.0.0/13"],
    }
    assert vpc["inputs"]["subnets"] == {
        "workloads": {
            "name": "workloads",
            "use_network_private_pools": False,
            "ipv4_private_cidrs": ["10.8.0.0/16"],
        }
    }


def test_noninteractive_auto_selects_single_planned_vpc_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-456",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker-subnet",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/16"],
                            }
                        },
                    },
                },
                {
                    "id": "vm",
                    "instance_id": "worker",
                    "enabled": True,
                    "inputs": {"parent_id": "project-456"},
                },
            ]
        }
    }

    def _single_planned_vpc_choice(**kwargs):  # type: ignore[no-untyped-def]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".network_id"):
            return [
                cli_module.OptionChoice(
                    value="planned:vpc@worker-vpc.network_id",
                    label="planned network",
                )
            ]
        if full_path_label.endswith(".subnet_id"):
            return [
                cli_module.OptionChoice(
                    value="planned:vpc@worker-vpc.subnets.worker.id",
                    label="planned subnet",
                )
            ]
        return []

    monkeypatch.setattr(
        cli_module,
        "_resolve_dynamic_field_choices",
        _single_planned_vpc_choice,
    )

    cli_module._materialize_singleton_provider_defaults(
        payload=payload,
        selected_infra={"worker"},
        infra_entries=component_entries("infra"),
        provider_lookup=ProviderOptionLookup(),
    )
    cli_module._materialize_planned_vpc_binding_tokens(payload)

    vm = payload["infra"]["components"][1]
    assert vm["inputs"] == {"parent_id": "project-456"}
    assert vm["bindings"] == {
        "inputs.network_id": {
            "source_component": "vpc",
            "source_instance": "worker-vpc",
            "source_output": "network_id",
        },
        "inputs.subnet_id": {
            "source_component": "vpc",
            "source_instance": "worker-vpc",
            "source_output": "subnets",
            "key": "worker",
            "attribute": "id",
        },
    }


def test_component_field_wizard_configures_planned_vpc_before_mk8s_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "version": "v2",
        "client_info": {
            "client_name": "demo",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-456",
                "region_id": "eu-north1",
            },
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {
            "components": [
                {
                    "id": "mk8s",
                    "instance_id": "mk8s",
                    "enabled": True,
                    "inputs": {"cluster": {}},
                },
                {
                    "id": "vpc",
                    "instance_id": "vpc",
                    "enabled": True,
                    "inputs": {"network": {}},
                },
            ]
        },
        "apps": {"charts": []},
    }
    mk8s_entry = ComponentEntry(
        id="mk8s",
        scope="infra",
        config_path="infra.components[].inputs",
        description="Managed Kubernetes",
        wizard_fields={
            "inputs.cluster.network_id": {
                "options": {"from": "project_networks", "auto_select_single": True},
                "required": True,
                "type_hint": "string",
            },
            "inputs.cluster.subnet_id": {
                "options": {
                    "from": "project_subnets",
                    "args": {"network_id_path": "inputs.cluster.network_id"},
                    "auto_select_single": True,
                },
                "required": True,
                "type_hint": "string",
            },
        },
    )
    vpc_entry = ComponentEntry(
        id="vpc",
        scope="infra",
        config_path="infra.components[].inputs",
        description="VPC",
        wizard_fields=BUILTIN_WIZARD_PROFILES["vpc"],
    )
    phase_prompts: list[str] = []

    def _dynamic_choices(**kwargs):  # type: ignore[no-untyped-def]
        current_payload = kwargs["payload"]
        entry = kwargs["entry"]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".inputs.cluster.network_id"):
            return combined_vpc_choices(
                read_field=cli_module._read_payload_field,
                payload=current_payload,
                entry=entry,
                full_path_label=full_path_label,
                provider="project_networks",
                args={},
                live_choices=[],
            )
        if full_path_label.endswith(".inputs.cluster.subnet_id"):
            return combined_vpc_choices(
                read_field=cli_module._read_payload_field,
                payload=current_payload,
                entry=entry,
                full_path_label=full_path_label,
                provider="project_subnets",
                args={"network_id_path": full_path_label.removesuffix("subnet_id") + "network_id"},
                live_choices=[],
            )
        return []

    def _phase_decision(prompt_label: str, **_kwargs) -> cli_module._WizardPhaseDecision:
        phase_prompts.append(prompt_label)
        return cli_module._WizardPhaseDecision(proceed=True)

    def _answer_prompt(text: str, default=None, **_kwargs):  # type: ignore[no-untyped-def]
        if "inputs.network.name" in text:
            return "mynetwork"
        if "inputs.network.ipv4_private_cidrs" in text:
            return "1"
        if "inputs.subnets.add_another" in text:
            return "false"
        if "inputs.subnets.add" in text:
            return "true"
        if "inputs.subnets.<new>.name" in text:
            return "workloads"
        if "inputs.subnets.workloads.ipv4_private_cidrs" in text:
            return "1"
        return "" if default is None else str(default)

    monkeypatch.setattr(cli_module, "_is_tty_session", lambda: False)
    monkeypatch.setattr(cli_module, "_resolve_dynamic_field_choices", _dynamic_choices)
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", _phase_decision)
    monkeypatch.setattr(cli_module.typer, "prompt", _answer_prompt)

    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload, sort_keys=False),
        selected_infra={"mk8s", "vpc"},
        selected_apps=set(),
        infra_entries=(mk8s_entry, vpc_entry),
        app_entries=(),
        provider_lookup=ProviderOptionLookup(),
    )

    assert completed is True
    assert phase_prompts[:2] == [
        "Configure 'vpc' component fields now?",
        "Configure 'mk8s' component fields now?",
    ]
    updated_payload = yaml.safe_load(updated_yaml)
    cli_module._materialize_planned_vpc_binding_tokens(updated_payload)
    mk8s = updated_payload["infra"]["components"][0]
    vpc = updated_payload["infra"]["components"][1]
    assert vpc["inputs"]["network"] == {
        "name": "mynetwork",
        "ipv4_private_cidrs": ["10.8.0.0/13"],
    }
    assert vpc["inputs"]["subnets"] == {
        "workloads": {
            "name": "workloads",
            "use_network_private_pools": False,
            "ipv4_private_cidrs": ["10.8.0.0/16"],
        }
    }
    assert mk8s.get("inputs", {}).get("cluster", {}) == {}
    assert mk8s["bindings"] == {
        "inputs.cluster.network_id": {
            "source_component": "vpc",
            "source_instance": "vpc",
            "source_output": "network_id",
        },
        "inputs.cluster.subnet_id": {
            "source_component": "vpc",
            "source_instance": "vpc",
            "source_output": "subnets",
            "key": "workloads",
            "attribute": "id",
        },
    }


def test_create_noninteractive_requires_scoped_vpc_flags_for_multiple_choices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    def _multiple_vpc_choices(**kwargs):  # type: ignore[no-untyped-def]
        full_path_label = kwargs["full_path_label"]
        if full_path_label.endswith(".network_id"):
            return [
                cli_module.OptionChoice(value="vpcnetwork-a", label="network a"),
                cli_module.OptionChoice(value="vpcnetwork-b", label="network b"),
            ]
        return []

    monkeypatch.setattr(
        "nebius_cxcli.cli._resolve_dynamic_field_choices",
        _multiple_vpc_choices,
    )

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "vm",
        "--app",
        "none",
        "--no-validate-config",
    )

    assert result.exit_code == 1
    assert "multiple live choices exist" in result.output
    assert "--network-id" in result.output


def test_create_accepts_bare_vpc_flags_for_single_subnet_attached_component(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "vm",
        "--app",
        "none",
        "--network-id",
        "vpcnetwork-explicit",
        "--subnet-id",
        "vpcsubnet-explicit",
        "--no-validate-config",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    vm = next(row for row in payload["infra"]["components"] if row.get("id") == "vm")
    assert vm["inputs"]["network_id"] == "vpcnetwork-explicit"
    assert vm["inputs"]["subnet_id"] == "vpcsubnet-explicit"


def test_create_accepts_scoped_vpc_flags_for_multiple_components(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "vm,ssh-jumphost",
        "--app",
        "none",
        "--network-id",
        "infra:vm=vpcnetwork-vm",
        "--subnet-id",
        "infra:vm=vpcsubnet-vm",
        "--network-id",
        "infra:ssh-jumphost=vpcnetwork-ssh",
        "--subnet-id",
        "infra:ssh-jumphost=vpcsubnet-ssh",
        "--no-validate-config",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in payload["infra"]["components"] if row.get("enabled")}
    assert by_id["vm"]["inputs"]["network_id"] == "vpcnetwork-vm"
    assert by_id["vm"]["inputs"]["subnet_id"] == "vpcsubnet-vm"
    assert by_id["ssh-jumphost"]["inputs"]["network_id"] == "vpcnetwork-ssh"
    assert by_id["ssh-jumphost"]["inputs"]["subnet_id"] == "vpcsubnet-ssh"


def test_wizard_field_prompt_describes_q_as_previous_field() -> None:
    rendered = cli_module._wizard_field_prompt_suffix("infra.components[0].inputs.name")

    assert "enter q to go back" in rendered
    assert "qq quits wizard" in rendered


def test_component_field_wizard_reports_skipped_component_phase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vm_entry = next(entry for entry in cli_module.component_entries("infra") if entry.id == "vm")
    payload = {
        "infra": {"components": [{"id": "vm", "instance_id": "vm", "enabled": True, "inputs": {}}]},
        "apps": {"charts": []},
        "version": "v2",
    }
    skipped_components: set[tuple[ComponentScope, str, str]] = set()

    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: False)

    _updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload, sort_keys=False),
        selected_infra={"vm"},
        selected_apps=set(),
        infra_entries=(vm_entry,),
        app_entries=(),
        skipped_components=skipped_components,
    )

    assert completed is True
    assert skipped_components == {("infra", "vm", "vm")}


def _apps_enabled_map(payload: dict) -> dict[str, bool]:
    rows = payload.get("apps", {}).get("charts", [])
    if not isinstance(rows, list):
        return {}
    result: dict[str, bool] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        chart_id = str(item.get("id", "")).strip().lower()
        if not chart_id:
            continue
        result[chart_id] = bool(item.get("enabled", False))
    return result


def _patch_late_mk8s_gpu_enable_wizard(
    monkeypatch: pytest.MonkeyPatch,
    *,
    infiniband_fabric: str = "",
    cluster_name: str = "",
) -> None:
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(cli_module, "_optional_email_or_prompt", lambda *_args, **_kwargs: None)

    def _fake_run_component_field_wizard(
        *,
        config_yaml: str,
        selected_infra: set[str],
        selected_apps: set[str],
        infra_entries,
        app_entries,
        provider_lookup=None,
        **_kwargs,
    ) -> tuple[str, bool]:
        _ = selected_infra, selected_apps, infra_entries, app_entries, provider_lookup
        payload = yaml.safe_load(config_yaml) or {}
        components = payload.get("infra", {}).get("components", [])
        assert isinstance(components, list)
        mk8s_row = next(
            item
            for item in components
            if isinstance(item, dict) and str(item.get("id", "")).strip().lower() == "mk8s"
        )
        inputs = mk8s_row.setdefault("inputs", {})
        assert isinstance(inputs, dict)
        if cluster_name:
            cluster = inputs.setdefault("cluster", {})
            assert isinstance(cluster, dict)
            cluster["cluster_name"] = cluster_name
        inputs["node_group_defaults"] = {
            "gpu": {
                "platform": "gpu-h100-sxm",
                "preset": "8gpu-128vcpu-1600gb",
                "gpu_stack_source": "nebius_image",
            }
        }
        gpu_group = {
            "node_count": 1,
            "gpu": True,
            "platform": "gpu-h100-sxm",
            "preset": "8gpu-128vcpu-1600gb",
            "gpu_stack_source": "nebius_image",
        }
        if infiniband_fabric:
            inputs["gpu_clusters"] = {"workers": {"infiniband_fabric": infiniband_fabric}}
            gpu_group["gpu_cluster_key"] = "workers"
        else:
            inputs.pop("gpu_clusters", None)
        inputs["node_groups"] = {"worker": gpu_group}
        return yaml.safe_dump(payload, sort_keys=False), True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _fake_run_component_field_wizard)


def _patch_late_observability_enable_wizard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(cli_module, "_optional_email_or_prompt", lambda *_args, **_kwargs: None)

    def _fake_run_component_field_wizard(
        *,
        config_yaml: str,
        selected_infra: set[str],
        selected_apps: set[str],
        infra_entries,
        app_entries,
        provider_lookup=None,
        **_kwargs,
    ) -> tuple[str, bool]:
        _ = selected_infra, selected_apps, infra_entries, app_entries, provider_lookup
        payload = yaml.safe_load(config_yaml) or {}
        assert isinstance(payload, dict)
        target = require_cluster_row(payload, "mk8s")
        observability = target.setdefault("observability", {})
        assert isinstance(observability, dict)
        observability["enabled"] = True
        return yaml.safe_dump(payload, sort_keys=False), True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _fake_run_component_field_wizard)


def test_create_target_path_help_mentions_directory_and_config_inputs() -> None:
    result = runner.invoke(app, ["create", "--help"], terminal_width=160)
    assert result.exit_code == 0
    assert "DEPLOYMENTS_ROOT" in result.output
    rendered = " ".join(re.sub(r"[\u2500-\u257f]", " ", unstyle(result.output)).split())
    assert "Deployments root directory" in rendered
    assert "for a new project" in rendered
    assert "existing canonical config.yaml" in rendered
    assert "--env" not in result.output
    assert "Environment (dev|stage|prod)" not in result.output


def test_create_existing_instance_requires_force_to_overwrite(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    second = _create_non_interactive(deployments_root)
    assert second.exit_code == 1, second.output
    normalized_output = " ".join(second.output.split())
    assert "does not add to existing configs" in normalized_output
    assert "create <config.yaml>" in normalized_output
    assert "component list/add/remove" in normalized_output
    assert "--force" in second.output


def test_create_warns_when_live_quota_is_insufficient(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        cli_module,
        "assess_live_quotas",
        lambda *_args, **_kwargs: QuotaReport(
            tenant_id="tenant-123",
            project_id="project-456",
            region_id="eu-north1",
            checked_at="2026-04-10T00:00:00+00:00",
            checks=(
                QuotaCheck(
                    component_id="ssh-jumphost",
                    instance_id="ssh-jumphost",
                    component_label="ssh-jumphost",
                    quota_name="compute.instance.count",
                    region="eu-north1",
                    required=1,
                    reason="one VM",
                    unit="",
                    available=0,
                    sufficient=False,
                    tenant_limit=0,
                    tenant_usage=0,
                    project_limit=None,
                    project_usage=0,
                    source_scope="tenant",
                    description="VM count",
                    contributors=(),
                ),
            ),
        ),
    )

    result = _create_non_interactive(deployments_root, "--infra", "ssh-jumphost")

    assert result.exit_code == 0, result.output
    assert "Create completed with quota warnings." in result.output
    assert "compute.instance.count requires 1, available 0" in result.output
    assert "nebius-cxcli quota-request" in result.output


def test_create_runs_post_write_validation_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        cli_module,
        "_run_runtime_validation",
        lambda *, config_path, strict, title="Runtime validation": captured.update(
            {
                "config_path": config_path,
                "strict": strict,
                "title": title,
            }
        ),
    )

    result = _create_non_interactive(deployments_root)

    assert result.exit_code == 0, result.output
    assert captured == {
        "config_path": _project_config_path(deployments_root),
        "strict": False,
        "title": "Post-create validation",
    }
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    assert payload["client_info"]["notifications"]["email_enabled"] is False
    assert payload["client_info"]["notifications"]["email"] is None


@pytest.mark.parametrize("failure_type", [RuntimeError, ValueError, OSError])
def test_create_preserves_config_and_guidance_when_post_write_validation_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_type: type[Exception],
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir()
    saved_config: list[bytes] = []
    quota_phases: list[str] = []
    original_quota_check = cli_module._warn_on_live_quota_issues

    def fail_validation(*, config_path: Path, **_kwargs: object) -> None:
        saved_config.append(config_path.read_bytes())
        raise failure_type(
            "Active component source validation failed: connection reset by peer "
            'Get "https://storage.example.test/blob?X-Amz-Signature=test-signature"'
        )

    def record_quota_check(*args, **kwargs):
        quota_phases.append(kwargs["phase"])
        return original_quota_check(*args, **kwargs)

    monkeypatch.setattr(cli_module, "_run_runtime_validation", fail_validation)
    monkeypatch.setattr(cli_module, "_warn_on_live_quota_issues", record_quota_check)

    result = _create_non_interactive(deployments_root)

    assert result.exit_code == 0, result.output
    assert _project_config_path(deployments_root).read_bytes() == saved_config[0]
    assert "Post-create validation incomplete" in result.output
    assert "connection reset by peer" in result.output
    assert "test-signature" not in result.output
    assert "X-Amz" not in result.output
    assert quota_phases == ["create"]
    config_arg = shlex.quote(str(_project_config_path(deployments_root).resolve()))
    assert f"nebius-cxcli validate {config_arg}" in result.output
    assert "Valid:" not in result.output


@pytest.mark.parametrize("interruption", [cli_module.typer.Abort(), cli_module.typer.Exit(130)])
def test_create_does_not_swallow_post_write_validation_interruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interruption: BaseException
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir()

    def interrupt_validation(**_kwargs: object) -> None:
        raise interruption

    monkeypatch.setattr(cli_module, "_run_runtime_validation", interrupt_validation)
    monkeypatch.setattr(
        cli_module,
        "_warn_on_live_quota_issues",
        lambda *_args, **_kwargs: pytest.fail("quota must not run after interruption"),
    )
    result = _create_non_interactive(deployments_root)

    assert result.exit_code in {1, 130}
    assert "Post-create validation incomplete" not in result.output
    assert "Next steps:" not in result.output


def test_validate_still_fails_when_active_sources_cannot_be_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir()
    assert _create_non_interactive(deployments_root, "--no-validate-config").exit_code == 0

    def fail_sources(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Active component source validation failed: connection reset by peer")

    monkeypatch.setattr(cli_module, "_validate_active_component_sources", fail_sources)
    result = runner.invoke(app, ["validate", str(_project_config_path(deployments_root))])

    assert result.exit_code != 0
    assert "Active component source validation failed" in result.output
    assert "Valid:" not in result.output


def test_create_prints_next_step_commands_one_per_line(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root, "--no-validate-config")

    assert result.exit_code == 0, result.output
    config_arg = shlex.quote(str(_project_config_path(deployments_root).resolve()))
    lines = result.output.splitlines()
    next_steps_index = lines.index("Next steps:")
    assert lines[next_steps_index + 1 : next_steps_index + 6] == [
        f"nebius-cxcli validate {config_arg}",
        f"nebius-cxcli render {config_arg}",
        f"nebius-cxcli deploy {config_arg}",
        "Optional CI bootstrap:",
        f"nebius-cxcli bootstrap-ci {config_arg}",
    ]
    assert "then deploy from the rendered bundle" not in result.output


def test_create_uses_name_based_project_folders(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root, "--no-validate-config")

    assert result.exit_code == 0, result.output
    assert _project_config_path(deployments_root).exists()
    assert not (deployments_root / "tenant-123" / "project-456" / "config.yaml").exists()


def test_create_can_skip_post_write_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        cli_module,
        "_run_runtime_validation",
        lambda *, config_path, strict, title="Runtime validation": captured.update(
            {
                "config_path": config_path,
                "strict": strict,
                "title": title,
            }
        ),
    )

    result = _create_non_interactive(deployments_root, "--no-validate-config")

    assert result.exit_code == 0, result.output
    assert captured == {}


def test_create_no_validate_config_still_prints_mk8s_gpu_validation_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        cli_module,
        "mk8s_gpu_validation_warnings",
        lambda _payload: (
            "infra.components[].deployment_testing.mk8s_gpu.gpu_visibility.max_nodes is high for deploy-time testing.",
        ),
    )

    result = _create_non_interactive(deployments_root, "--no-validate-config")

    assert result.exit_code == 0, result.output
    assert "Deploy validation warning:" in result.output
    assert "deployment_testing.mk8s_gpu.gpu_visibility.max_nodes" in result.output


def test_create_interactive_existing_project_requires_confirmation(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    original = config_path.read_text(encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-456\n\n\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "Tenant ID" in result.output
    assert "Project ID" in result.output
    assert "Tenant ID [tenant-123]" not in result.output
    assert "Project ID [project-456]" not in result.output
    assert "Existing project detected." in result.output
    assert "Continue and overwrite the existing project folder from scratch?" in result.output
    assert (
        result.output.count("Continue and overwrite the existing project folder from scratch?") == 3
    )
    assert "(y/n, q/qq=stop wizard) [n]" not in result.output
    assert "Existing deployments root detected." not in result.output
    assert "Continue and enter project identity?" not in result.output
    assert "Client name [client-a]" not in result.output
    assert "No changes applied." in result.output
    assert config_path.read_text(encoding="utf-8") == original


def test_create_existing_project_validates_sources_before_overwrite_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    original = config_path.read_text(encoding="utf-8")

    def _fail_source_validation(**_kwargs: object) -> None:
        raise RuntimeError("source validation failed")

    monkeypatch.setattr(
        cli_module,
        "_validate_component_sources_or_raise",
        _fail_source_validation,
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
        ],
        input="tenant-123\nproject-456\n",
    )

    assert result.exit_code == 1, result.output
    assert "source validation failed" in result.output
    assert "Continue and overwrite the existing project folder from scratch?" not in result.output
    assert config_path.read_text(encoding="utf-8") == original


def test_create_interactive_existing_root_new_project_skips_overwrite_warning(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    original = config_path.read_text(encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--infra",
            "none",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-789\nclient-b\n\n\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "Tenant ID" in result.output
    assert "Project ID" in result.output
    assert "Tenant ID [tenant-123]" not in result.output
    assert "Project ID [project-456]" not in result.output
    assert "Existing deployments root detected." not in result.output
    assert "Continue and enter project identity?" not in result.output
    assert "Existing project detected." not in result.output
    assert "Continue and overwrite the existing project folder from scratch?" not in result.output
    assert "Client name [client-a]" not in result.output
    assert "Created project:" in result.output
    assert config_path.read_text(encoding="utf-8") == original
    assert (
        _project_dir(
            deployments_root,
            tenant_id="tenant-123",
            project_id="project-789",
        )
        .joinpath("config.yaml")
        .exists()
    )


def test_create_non_interactive_existing_tenant_new_project_creates_config(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    original_config_path = _project_config_path(deployments_root)
    original = original_config_path.read_text(encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-b",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-789",
            "--no-validate-sources",
        ],
        input="y\n",
    )

    assert result.exit_code == 0, result.output
    assert "Existing project found:" not in result.output
    assert "Existing project detected." not in result.output
    assert "Created project:" in result.output
    assert original_config_path.read_text(encoding="utf-8") == original
    assert (
        _project_dir(
            deployments_root,
            tenant_id="tenant-123",
            project_id="project-789",
        )
        .joinpath("config.yaml")
        .exists()
    )


def test_create_refuses_name_based_path_collision_with_different_project_ids(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        cli_module,
        "_resolve_create_target_folders",
        lambda **_kwargs: ("shared-tenant-name", "shared-project-name"),
    )

    first = _create_named_non_interactive(
        deployments_root,
        client_name="client-a",
        tenant_id="tenant-123",
        project_id="project-456",
    )
    assert first.exit_code == 0, first.output

    second = _create_named_non_interactive(
        deployments_root,
        client_name="client-a",
        tenant_id="tenant-123",
        project_id="project-789",
    )

    assert second.exit_code == 1
    assert "Resolved name-based project path collision:" in second.output


def test_create_writes_deployments_gitignore_when_target_is_in_git_repo(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root)
    assert result.exit_code == 0, result.output
    assert "keep this customer repository private" in result.output

    gitignore_path = deployments_root / ".gitignore"
    assert gitignore_path.exists()
    content = gitignore_path.read_text(encoding="utf-8")
    assert "*/*/generated/" not in content.splitlines()
    assert "*/*/config.yaml" not in content
    assert "Managed by `nebius-cxcli`" in content
    assert "Keep config.yaml and generated/nebius-cxcli-manifest.json versioned" in content
    assert "tfvars duplicates recreated from the generated manifest" in content
    assert "local cxcli operational checkpoints" in content
    assert "*/*/.nebius-cxcli/" in content
    assert "*/*/wireguard-clients/" in content
    assert "*/*/generated/ssh_known_hosts" in content
    assert "*/*/generated/infra/.terraform/" in content
    assert "*/*/generated/infra/crash.*.log" in content
    assert "*/*/generated/infra/terraform.auto.tfvars.json" in content
    assert ".coverage" not in content
    assert "*.tgz" not in content

    second = _create_non_interactive(deployments_root, "--force")
    assert second.exit_code == 0, second.output
    second_content = gitignore_path.read_text(encoding="utf-8")
    assert second_content.count("# >>> nebius-cxcli managed ignores >>>") == 1
    assert second_content == content


def test_create_skips_deployments_gitignore_when_target_not_in_git_repo(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    local_gitignore = deployments_root / ".gitignore"
    local_gitignore.write_text("# local ignores\n", encoding="utf-8")

    result = _create_non_interactive(deployments_root)
    assert result.exit_code == 0, result.output
    assert "keep this customer repository private" not in result.output

    assert local_gitignore.read_text(encoding="utf-8") == "# local ignores\n"


def test_create_rejects_nested_deployments_root_with_managed_parent_gitignore(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployment-examples"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_root = _create_non_interactive(deployments_root)
    assert create_root.exit_code == 0, create_root.output

    nested_root = deployments_root / "post-sales"
    nested_root.mkdir(parents=True, exist_ok=True)
    result = _create_non_interactive(nested_root)

    assert result.exit_code == 1, result.output
    normalized = _normalized_cli_output(result.output)
    assert "nested under existing cxcli-managed deployments root" in normalized
    assert "Use '" in normalized
    assert "deployment-examples' as the deployments root" in normalized
    assert not (nested_root / ".gitignore").exists()
    assert not _project_config_path(nested_root).exists()


def test_create_rejects_missing_nested_deployments_root_with_managed_parent_gitignore(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployment-examples"
    create_root = _create_non_interactive(
        deployments_root,
        "--infra",
        "none",
        "--app",
        "none",
        "--no-validate-config",
    )
    assert create_root.exit_code == 0, create_root.output

    nested_root = deployments_root / "post-sales"
    result = _create_non_interactive(nested_root)

    assert result.exit_code == 1, result.output
    normalized = _normalized_cli_output(result.output)
    assert "nested under existing cxcli-managed deployments root" in normalized
    assert not nested_root.exists()
    assert not _project_config_path(nested_root).exists()


def test_render_recreates_deployments_gitignore_in_git_repo(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert create_result.exit_code == 0, create_result.output

    gitignore_path = deployments_root / ".gitignore"
    assert gitignore_path.exists()
    gitignore_path.unlink()
    assert not gitignore_path.exists()

    config_path = _project_config_path(deployments_root)
    render_result = runner.invoke(app, ["render", "--force", str(config_path)])
    assert render_result.exit_code == 0, render_result.output
    assert "Published render:" not in render_result.output
    assert gitignore_path.exists()
    content = gitignore_path.read_text(encoding="utf-8")
    assert "*/*/generated/" not in content.splitlines()
    assert "*/*/config.yaml" not in content
    assert "Managed by `nebius-cxcli`" in content
    assert "Keep config.yaml and generated/nebius-cxcli-manifest.json versioned" in content
    assert "tfvars duplicates recreated from the generated manifest" in content
    assert "local cxcli operational checkpoints" in content
    assert "*/*/.nebius-cxcli/" in content
    assert "*/*/wireguard-clients/" in content
    assert "*/*/generated/ssh_known_hosts" in content
    assert "*/*/generated/infra/.terraform/" in content
    assert "*/*/generated/infra/crash.*.log" in content
    assert "*/*/generated/infra/terraform.auto.tfvars.json" in content
    assert ".coverage" not in content
    assert "*.tgz" not in content


def test_render_rejects_config_under_nested_deployments_root_with_managed_parent_gitignore(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployment-examples"
    nested_root = deployments_root / "post-sales"
    nested_root.mkdir(parents=True, exist_ok=True)
    create_nested = _create_non_interactive(nested_root)
    assert create_nested.exit_code == 0, create_nested.output

    deployments_root.mkdir(parents=True, exist_ok=True)
    create_root = _create_non_interactive(deployments_root)
    assert create_root.exit_code == 0, create_root.output

    config_path = _project_config_path(nested_root)
    result = runner.invoke(app, ["render", "--force", str(config_path)])

    assert result.exit_code == 1, result.output
    assert "nested under existing cxcli-managed deployments root" in " ".join(result.output.split())


@pytest.mark.parametrize(
    ("component_id", "instance_name", "extra_inputs"),
    [
        ("wireguard-gw", "wg-gw", {"local_subnets": ["10.0.0.0/8"]}),
        ("ssh-jumphost", "ssh-jumphost", {"allowed_cidrs": ["203.0.113.10/32"]}),
    ],
)
def test_render_handles_personal_ssh_keys_without_rewriting_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    component_id: str,
    instance_name: str,
    extra_inputs: dict[str, object],
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert create_result.exit_code == 0, create_result.output

    key_path = tmp_path / "id_ed25519.pub"
    key_path.write_text(_VALID_ED25519_PUBLIC_KEY + "\n", encoding="utf-8")

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    jumphost = {"id": component_id, "instance_id": instance_name, "enabled": True}
    payload["infra"]["components"].append(jumphost)
    if component_id == "wireguard-gw":
        jumphost["access"] = {"operator_group_id": "group-test-admins"}
    jumphost["inputs"] = {
        "parent_id": "project-456",
        "subnet_id": "subnet-123",
        "name": instance_name,
        "platform": "cpu-d3",
        "preset": "4vcpu-16gb",
        "source_image_family": "ubuntu24.04-driverless",
        "ssh_user_name": "ubuntu",
        "ssh_public_key": str(key_path),
        **extra_inputs,
    }
    from nebius_cxcli.wireguard_dependencies import materialize_wireguard_dependencies

    materialize_wireguard_dependencies(payload)
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    source_before = config_path.read_bytes()
    rendered_configs = []

    def render_infra(config, paths, *, source_profile):
        rendered_configs.append(cli_module.to_plain_data(config))
        return [tmp_path / "main.tf"]

    monkeypatch.setattr(
        cli_module,
        "_confirm_render_overwrite",
        lambda _paths, *, force: True,
    )
    monkeypatch.setattr(
        cli_module,
        "render_terraform_artifacts",
        render_infra,
    )
    monkeypatch.setattr(
        cli_module, "_runtime_component_output_values", lambda _config, _paths, **_kwargs: {}
    )
    monkeypatch.setattr(
        cli_module,
        "render_flux",
        lambda _config, _paths, *, component_output_values=None: [],
    )
    monkeypatch.setattr(
        cli_module,
        "_write_generated_runtime_manifest",
        lambda _config, paths, *, source_profile, **kwargs: paths.generated_dir / "manifest.json",
    )
    monkeypatch.setattr(
        cli_module,
        "_try_generate_terraform_lock_file",
        lambda _config, _paths, **_kwargs: False,
    )

    result = runner.invoke(app, ["render", "--force", str(config_path)])

    assert config_path.read_bytes() == source_before
    if component_id == "wireguard-gw":
        assert result.exit_code == 1, result.output
        assert "WireGuard SSH keys/bootstrap are lifecycle-owned" in result.output
        assert rendered_configs == []
        return
    assert result.exit_code == 0, result.output
    refreshed = rendered_configs[0]
    refreshed_jumphost = next(
        item
        for item in refreshed["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == component_id
    )
    assert refreshed_jumphost["inputs"]["ssh_public_key"] == _VALID_ED25519_PUBLIC_KEY


def test_load_context_rejects_missing_materialized_shared_admin_ssh_username(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "ssh-jumphost")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    ssh_jumphost = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "ssh-jumphost"
    )
    ssh_jumphost_inputs = ssh_jumphost.get("inputs", {})
    assert isinstance(ssh_jumphost_inputs, dict)
    ssh_jumphost_inputs.pop("ssh_user_name", None)
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    with pytest.raises(
        ValueError,
        match=(
            r"infra\.components\[id=ssh-jumphost\]\.inputs\.ssh_user_name is required; "
            r"shared-derived defaults must be materialized into config\.yaml"
        ),
    ):
        _load_context(config_path)


def test_validate_rejects_enabled_ssh_component_missing_public_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "ssh-jumphost")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    ssh_jumphost = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "ssh-jumphost"
    )
    ssh_jumphost["inputs"] = {
        "parent_id": "project-456",
        "subnet_id": "subnet-123",
        "name": "ssh-jumphost",
        "platform": "cpu-d3",
        "preset": "4vcpu-16gb",
        "source_image_family": "ubuntu24.04-driverless",
        "ssh_user_name": "ubuntu",
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: (
            "parent_id",
            "subnet_id",
            "name",
            "platform",
            "preset",
            "source_image_family",
            "ssh_public_key",
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_variable_names",
        lambda _source: (
            "parent_id",
            "subnet_id",
            "name",
            "platform",
            "preset",
            "source_image_family",
            "ssh_user_name",
            "ssh_public_key",
        ),
    )

    result = runner.invoke(app, ["validate", str(config_path)])

    assert result.exit_code == 1, result.output
    normalized = _normalized_cli_output(result.output)
    assert "Strict validation failed" in normalized
    assert "infra.components[ssh-jumphost].inputs.ssh_public_key is required" in normalized


def test_first_render_from_create_scaffold_does_not_require_force(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert create_result.exit_code == 0, create_result.output

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(app, ["render", str(config_path)])

    assert result.exit_code == 0, result.output
    normalized = " ".join(result.output.split())
    assert "Render will overwrite existing generated artifacts under" not in normalized
    assert "Render will replace existing generated artifacts under" not in normalized
    assert "Continue and replace the existing generated artifacts?" not in normalized


def test_first_render_with_only_lifecycle_reports_does_not_require_force(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert create_result.exit_code == 0, create_result.output

    config_path = _project_config_path(deployments_root)
    discovery_manifest = (
        config_path.parent
        / "generated"
        / "reports"
        / "soperator-clusters"
        / "external-cluster"
        / "discovery"
        / "manifest.json"
    )
    discovery_manifest.parent.mkdir(parents=True, exist_ok=True)
    discovery_manifest.write_text('{"schema": "discovery"}\n', encoding="utf-8")

    result = runner.invoke(app, ["render", str(config_path)])

    assert result.exit_code == 0, result.output
    normalized = " ".join(result.output.split())
    assert "Render will replace existing generated artifacts under" not in normalized
    assert "Continue and replace the existing generated artifacts?" not in normalized
    assert discovery_manifest.read_text(encoding="utf-8") == '{"schema": "discovery"}\n'


def test_render_overwrite_warning_mentions_preserved_lifecycle_reports(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    config_path = _project_config_path(deployments_root)
    generated_file = config_path.parent / "generated" / "flux" / "stale.yaml"
    generated_file.parent.mkdir(parents=True, exist_ok=True)
    generated_file.write_text("apiVersion: v1\nkind: ConfigMap\n", encoding="utf-8")

    result = runner.invoke(app, ["render", str(config_path)])

    assert result.exit_code == 1, result.output
    normalized = " ".join(result.output.split())
    assert "Render will replace existing generated artifacts under" in normalized
    assert (
        "Render would replace existing generated artifacts in a non-interactive session."
        in normalized
    )
    assert "Render would overwrite existing generated artifacts" not in normalized
    assert "keep lifecycle reports under `generated/reports/`" in normalized
    assert "referenced JSON detail files" in normalized
    assert "Re-run with `--force` to confirm the replacement." in normalized


def test_render_rejects_generated_directory_when_config_yaml_is_required(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    generated_dir = _project_config_path(deployments_root).parent / "generated"
    result = runner.invoke(app, ["render", str(generated_dir)])

    assert result.exit_code == 1, result.output
    normalized = " ".join(result.output.split())
    assert "Expected a project config.yaml file path, but got a directory:" in normalized
    assert "Pass <tenant-folder>/<project-folder>/config.yaml." in normalized


def test_create_force_overwrites_from_scratch_without_reusing_client_info_defaults(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "n8n")
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["client_info"]["nebius"]["region_id"] = "me-west1"
    payload["client_info"]["notifications"]["email_enabled"] = True
    payload["client_info"]["notifications"]["email"] = "ops@example.com"
    components = payload.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    mk8s_row = next(
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip().lower() == "mk8s"
    )
    inputs = mk8s_row.setdefault("inputs", {})
    assert isinstance(inputs, dict)
    mk8s_row["instance_id"] = "custom-cluster"
    inputs.setdefault("cluster", {})["cluster_name"] = "custom-cluster"
    for chart in payload.get("apps", {}).get("charts", []):
        if isinstance(chart, dict) and chart.get("instance_id") == "mk8s":
            chart["instance_id"] = "custom-cluster"
    for target in cluster_rows(payload):
        if isinstance(target, dict) and target.get("instance_id") == "mk8s":
            target["instance_id"] = "custom-cluster"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    forced = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "none",
        "--app",
        "none",
    )
    assert forced.exit_code == 0, forced.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert "Overwritten project:" in forced.output
    assert refreshed["client_info"]["client_name"] == "client-a"
    assert refreshed["client_info"]["nebius"]["region_id"] == "eu-north1"
    assert refreshed["client_info"]["notifications"]["email_enabled"] is False
    assert refreshed["client_info"]["notifications"]["email"] is None
    assert refreshed.get("infra", {}).get("components", []) == []
    assert refreshed.get("apps", {}).get("charts", []) == []


def test_create_force_noninteractive_warns_before_overwrite(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    forced = _create_non_interactive(deployments_root, "--force")
    assert forced.exit_code == 0, forced.output
    assert "Existing project detected." in forced.output
    assert "`--force` confirms the overwrite in non-interactive mode." in forced.output
    assert "normal create defaults" in " ".join(forced.output.split())
    assert "component list/add/remove" in forced.output


def test_create_force_overwrite_recreates_project_folder_and_removes_stale_files(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    project_dir = _project_dir(deployments_root)
    stale_note = project_dir / "notes.txt"
    stale_manifest = project_dir / "generated" / "nebius-cxcli-manifest.json"
    stale_flux_file = project_dir / "generated" / "flux" / "stale-release.yaml"
    stale_note.write_text("delete me", encoding="utf-8")
    stale_manifest.write_text("{}", encoding="utf-8")
    stale_flux_file.write_text("kind: HelmRelease\n", encoding="utf-8")

    forced = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "none",
        "--app",
        "none",
    )
    assert forced.exit_code == 0, forced.output

    assert "Overwritten project:" in forced.output
    assert not stale_note.exists()
    assert not stale_manifest.exists()
    assert not stale_flux_file.exists()
    assert (project_dir / "config.yaml").exists()
    assert (project_dir / "generated" / "infra").is_dir()
    assert (project_dir / "generated" / "flux").is_dir()
    assert not (project_dir / "generated" / "reports" / "deploy-report.md").exists()


def test_create_force_overwrite_does_not_touch_other_projects(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output
    second = _create_named_non_interactive(
        deployments_root,
        client_name="client-b",
        tenant_id="tenant-999",
        project_id="project-999",
    )
    assert second.exit_code == 0, second.output

    other_project_dir = _project_dir(
        deployments_root,
        tenant_id="tenant-999",
        project_id="project-999",
    )
    other_marker = other_project_dir / "keep.txt"
    other_marker.write_text("keep me", encoding="utf-8")

    forced = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "none",
        "--app",
        "none",
    )
    assert forced.exit_code == 0, forced.output

    assert other_marker.exists()
    assert other_marker.read_text(encoding="utf-8") == "keep me"
    assert (other_project_dir / "config.yaml").exists()


def test_create_interactive_force_existing_project_skips_confirmation(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--force",
            "--infra",
            "none",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-456\nclient-forced\neu-north1\n\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "Existing project detected." in result.output
    assert "Continue and overwrite the existing project folder from scratch?" not in result.output
    assert "`--force` confirms the overwrite." in result.output
    assert "(y/n, q/qq=stop wizard) [n]" not in result.output
    assert "Existing deployments root detected." not in result.output
    assert "No changes applied." not in result.output
    assert "Overwritten project:" in result.output
    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert refreshed["client_info"]["client_name"] == "client-forced"


def test_create_interactive_overwrite_restarts_client_info_prompts_from_fresh_defaults(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root)
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["client_info"]["client_name"] = "proserv1"
    payload["client_info"]["nebius"]["region_id"] = "me-west1"
    payload["client_info"]["notifications"]["email_enabled"] = True
    payload["client_info"]["notifications"]["email"] = "ops@example.com"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--infra",
            "none",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-456\ny\nclient-b\n\n\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "Client name [proserv1]" not in result.output
    assert (
        "Notifications email (optional; leave blank to keep email disabled) [ops@example.com]"
        not in result.output
    )

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert refreshed["client_info"]["client_name"] == "client-b"
    assert refreshed["client_info"]["nebius"]["region_id"] == "eu-north1"
    assert refreshed["client_info"]["notifications"]["email_enabled"] is False
    assert refreshed["client_info"]["notifications"]["email"] is None


def test_create_uses_defaults_when_no_component_flags(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root)
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    infra_enabled = _infra_enabled_map(payload)
    apps_enabled = _apps_enabled_map(payload)
    assert infra_enabled["mk8s"] is True
    assert "object-storage" not in infra_enabled
    assert "n8n" not in apps_enabled


def test_create_component_flags_override_defaults(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "none",
        "--app",
        "none",
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    infra_enabled = _infra_enabled_map(payload)
    apps_enabled = _apps_enabled_map(payload)
    assert infra_enabled == {}
    assert apps_enabled == {}


def test_create_auto_enables_gpu_operator_when_wizard_turns_on_mk8s_gpu(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    _patch_late_mk8s_gpu_enable_wizard(monkeypatch)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Adjusted component selection:" in result.output
    assert "'apps:nvidia-gpu-operator'" in result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    apps_enabled = _apps_enabled_map(payload)
    assert apps_enabled["nvidia-gpu-operator"] is True
    assert "nvidia-network-operator" not in apps_enabled


def test_create_auto_enables_nfs_csi_driver_when_nfs_and_mk8s_selected(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--infra",
            "nfs",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Adjusted component selection:" in result.output
    assert "'apps:csi-driver-nfs@mk8s'" in result.output
    assert "VM-backed NFS for MK8s requires the NFS CSI driver" in result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    csi_rows = [
        row for row in charts if isinstance(row, dict) and row.get("id") == "csi-driver-nfs"
    ]
    assert len(csi_rows) == 1
    assert csi_rows[0]["instance_id"] == "mk8s"
    assert csi_rows[0]["enabled"] is True
    assert "target_ref" not in csi_rows[0]


def test_read_kube_system_namespace_uid_uses_read_only_query_and_parses_uid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}

    def _kubectl_cluster(
        args: list[str],
        *,
        kube_context: str,
        extra_env: Mapping[str, str] | None = None,
        check: bool = True,
    ) -> cli_module._SoperatorUpgradeCommandResult:
        assert check is False
        observed["args"] = args
        observed["kube_context"] = kube_context
        observed["extra_env"] = extra_env
        return cli_module._SoperatorUpgradeCommandResult(
            args=("kubectl",),
            returncode=0,
            stdout=json.dumps(
                {"metadata": {"name": "kube-system", "uid": "immutable-kubernetes-uid"}}
            ),
            stderr="",
        )

    monkeypatch.setattr(cli_module, "_run_soperator_upgrade_kubectl_cluster", _kubectl_cluster)

    uid = cli_module._read_kube_system_namespace_uid(kube_context="active-context")

    assert uid == "immutable-kubernetes-uid"
    assert observed == {
        "args": ["get", "namespace", "kube-system", "-o", "json"],
        "kube_context": "active-context",
        "extra_env": None,
    }


def test_provider_generated_mk8s_kubernetes_uid_uses_temporary_sdk_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}
    monkeypatch.setattr(cli_module, "_runtime_auth_env_available", lambda: False)

    def _cache_load(**kwargs: object) -> bool:
        observed["cache_load"] = kwargs
        return True

    def _handoff_spec(**kwargs: object) -> cli_module._Mk8sKubeconfigSpec:
        observed["handoff"] = kwargs
        return cli_module._Mk8sKubeconfigSpec(
            cluster_entry_name="provider-cluster",
            user_entry_name="provider-user",
            context_name="provider-generated-context",
            server="https://mk8s.example.test",
            ca_pem="ca",
            exec_command="nebius-cxcli",
            exec_args=("mk8s-token",),
        )

    def _kubectl_cluster(
        args: list[str],
        *,
        kube_context: str,
        extra_env: dict[str, str],
        check: bool = True,
    ) -> cli_module._SoperatorUpgradeCommandResult:
        assert check is False
        kubeconfig_path = Path(extra_env["KUBECONFIG"])
        observed["kubectl"] = {
            "args": args,
            "kube_context": kube_context,
            "kubeconfig_path": kubeconfig_path,
            "kubeconfig_exists": kubeconfig_path.exists(),
        }
        return cli_module._SoperatorUpgradeCommandResult(
            args=("kubectl",),
            returncode=0,
            stdout=json.dumps(
                {"metadata": {"name": "kube-system", "uid": "provider-kubernetes-uid"}}
            ),
            stderr="",
        )

    monkeypatch.setattr(cli_module, "_runtime_auth_cache_load", _cache_load)
    monkeypatch.setattr(cli_module, "_mk8s_cluster_handoff_spec_for_identity", _handoff_spec)
    monkeypatch.setattr(cli_module, "_run_soperator_upgrade_kubectl_cluster", _kubectl_cluster)

    uid = cli_module._provider_generated_mk8s_kubernetes_uid(
        _registration_identity_payload(),
        cluster_id="mk8scluster-training",
        access="internal",
    )

    assert uid == "provider-kubernetes-uid"
    assert observed["cache_load"] == {
        "project_id": "project-456",
        "client_name": "client-a",
    }
    assert observed["handoff"] == {
        "project_id": "project-456",
        "client_name": "client-a",
        "cluster_id": "mk8scluster-training",
        "access": "internal",
    }
    kubectl = observed["kubectl"]
    assert isinstance(kubectl, dict)
    assert kubectl["args"] == ["get", "namespace", "kube-system", "-o", "json"]
    assert kubectl["kube_context"] == "provider-generated-context"
    assert kubectl["kubeconfig_exists"] is True
    assert not Path(kubectl["kubeconfig_path"]).exists()


def test_create_validates_late_auto_enabled_nfs_csi_driver_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    source_validation_calls: list[dict[str, object]] = []

    def _capture_source_validation(**kwargs: object) -> None:
        selected_app_ids = kwargs.get("selected_app_ids")
        if isinstance(selected_app_ids, set):
            kwargs = {**kwargs, "selected_app_ids": set(selected_app_ids)}
        source_validation_calls.append(dict(kwargs))

    monkeypatch.setattr(
        cli_module,
        "_validate_component_sources_or_raise",
        _capture_source_validation,
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--infra",
            "nfs",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    assert source_validation_calls[0] == {"selected_app_ids": set()}
    assert {
        "selected_app_ids": {"csi-driver-nfs", "nebius-observability-agent"},
        "include_infra": False,
    } in source_validation_calls


def test_create_mysterybox_with_mk8s_keeps_eso_user_selected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(cli_module, "_optional_email_or_prompt", lambda *_args, **_kwargs: None)

    captured_selected_apps: list[set[str]] = []

    def _fake_run_component_field_wizard(
        *,
        config_yaml: str,
        selected_infra: set[str],
        selected_apps: set[str],
        infra_entries,
        app_entries,
        provider_lookup=None,
        **_kwargs,
    ) -> tuple[str, bool]:
        _ = selected_infra, infra_entries, app_entries, provider_lookup
        captured_selected_apps.append(set(selected_apps))
        payload = yaml.safe_load(config_yaml) or {}
        charts = payload.get("apps", {}).get("charts", [])
        assert not any(row.get("id") == "external-secrets" and row.get("enabled") for row in charts)
        return config_yaml, True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _fake_run_component_field_wizard)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--infra",
            "mysterybox",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "'apps:external-secrets@mk8s'" not in result.output
    assert captured_selected_apps == [set()]


def test_create_auto_enables_network_operator_only_for_gpu_cluster_shapes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    _patch_late_mk8s_gpu_enable_wizard(monkeypatch, infiniband_fabric="fabric-1")

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Adjusted component selection:" in result.output
    assert "'apps:nvidia-gpu-operator'" in result.output
    assert "'apps:nvidia-network-operator'" in result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    apps_enabled = _apps_enabled_map(payload)
    assert apps_enabled["nvidia-gpu-operator"] is True
    assert apps_enabled["nvidia-network-operator"] is True


def test_create_names_new_mk8s_target_from_cluster_name_and_retargets_apps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    _patch_late_mk8s_gpu_enable_wizard(
        monkeypatch,
        infiniband_fabric="fabric-1",
        cluster_name="cluster1",
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    mk8s_row = next(
        row
        for row in payload["infra"]["components"]
        if isinstance(row, dict) and row.get("id") == "mk8s"
    )
    assert mk8s_row["instance_id"] == "cluster1"
    assert mk8s_row["inputs"]["cluster"]["cluster_name"] == "cluster1"

    charts = {
        str(row["id"]): row
        for row in payload["apps"]["charts"]
        if isinstance(row, dict) and bool(row.get("enabled"))
    }
    assert charts["nvidia-gpu-operator"]["instance_id"] == "cluster1"
    assert charts["nvidia-network-operator"]["instance_id"] == "cluster1"
    assert "target_ref" not in charts["nvidia-gpu-operator"]
    assert "target_ref" not in charts["nvidia-network-operator"]


def test_align_new_mk8s_target_name_repairs_existing_app_target_refs() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "mk8s",
                    "instance_id": "mk8s",
                    "enabled": True,
                    "inputs": {"cluster": {"cluster_name": "soperator-cluster1"}},
                    "component_id": "mk8s",
                }
            ]
        },
        "apps": {
            "charts": [
                {
                    "id": "soperator",
                    "instance_id": "mk8s",
                    "target_ref": "mk8s",
                    "enabled": True,
                    "values": {"clusterName": "mk8s"},
                },
                {
                    "id": "cert-manager",
                    "instance_id": "mk8s",
                    "target_ref": "mk8s",
                    "enabled": True,
                    "values": {},
                },
            ]
        },
        "version": "v2",
    }

    assert cli_module._align_new_infra_instance_ids_with_resource_names(
        payload,
        selected_instance_ids={"mk8s"},
    ) == {"mk8s": "soperator-cluster1"}

    mk8s = payload["infra"]["components"][0]
    assert mk8s["instance_id"] == "soperator-cluster1"
    assert cluster_rows(payload)[0]["instance_id"] == "soperator-cluster1"

    charts = {row["id"]: row for row in payload["apps"]["charts"]}
    assert charts["soperator"]["instance_id"] == "soperator-cluster1"
    assert charts["soperator"]["target_ref"] == "soperator-cluster1"
    assert charts["soperator"]["values"]["clusterName"] == "soperator-cluster1"
    assert charts["cert-manager"]["instance_id"] == "soperator-cluster1"
    assert charts["cert-manager"]["target_ref"] == "soperator-cluster1"


def test_create_auto_enables_observability_agent_when_wizard_turns_on_observability(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    _patch_late_observability_enable_wizard(monkeypatch)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--no-validate-sources",
            "--no-validate-config",
            "--infra",
            "mk8s",
            "--app",
            "none",
        ],
    )

    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    assert "deploy" not in payload
    assert cluster_rows(payload)[0]["observability"]["enabled"] is True
    apps_enabled = _apps_enabled_map(payload)
    assert apps_enabled["nebius-observability-agent"] is True


def test_create_vm_only_omits_kubernetes_observability_defaults(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--region-id",
            "eu-north1",
            "--infra",
            "vm",
            "--app",
            "none",
            "--no-interactive",
            "--no-validate-sources",
            "--no-validate-config",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    observability = next(row for row in payload["infra"]["components"] if row["id"] == "vm")[
        "observability"
    ]
    assert "kubernetes" not in observability
    assert observability["vm"]["logs"]["enabled"] is True
    assert "deploy" not in payload


def test_prune_redundant_app_chart_default_values_skips_chart_lookup_without_scalar_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "apps": {
            "charts": [
                {
                    "id": "demo-app",
                    "instance_id": "demo-empty",
                    "enabled": True,
                    "repo": "oci://example.com/charts/demo-app",
                    "version": "1.0.0",
                    "values": {},
                },
                {
                    "id": "demo-app",
                    "instance_id": "demo-nested",
                    "enabled": True,
                    "repo": "oci://example.com/charts/demo-app",
                    "version": "1.0.0",
                    "values": {"nested": {}},
                },
                {
                    "id": "demo-app",
                    "instance_id": "demo-list",
                    "enabled": True,
                    "repo": "oci://example.com/charts/demo-app",
                    "version": "1.0.0",
                    "values": {"items": [{"name": "keep"}]},
                },
            ]
        }
    }
    app_entry = ComponentEntry(
        id="demo-app",
        scope="apps",
        config_path="apps.platform.demo-app",
        description="Demo app",
        chart_name="demo-app",
    )

    def _unexpected_chart_defaults(**_kwargs: object) -> dict[str, object]:
        pytest.fail("chart defaults should not be loaded when there are no scalar values")

    monkeypatch.setattr(cli_module, "_app_chart_default_values", _unexpected_chart_defaults)

    cli_module._prune_redundant_app_chart_default_values(
        payload=payload,
        app_entries=(app_entry,),
    )

    charts = payload["apps"]["charts"]
    assert charts[0]["values"] == {}
    assert charts[1]["values"] == {"nested": {}}
    assert charts[2]["values"] == {"items": [{"name": "keep"}]}


def test_create_prunes_redundant_live_chart_default_values_from_existing_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        "nebius_cxcli.cli.helm_chart_default_values",
        lambda **_kwargs: {
            "certgen": {
                "job": {
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                    }
                }
            }
        },
    )

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    gateway_row = next(item for item in charts if item.get("id") == "gateway-helm")
    gateway_row["values"] = {
        "certgen": {
            "job": {
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                }
            }
        }
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    refreshed = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert refreshed.exit_code == 0, refreshed.output
    assert "Overwritten project:" in refreshed.output

    cleaned = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    cleaned_gateway = next(
        item for item in cleaned["apps"]["charts"] if item.get("id") == "gateway-helm"
    )
    assert "securityContext" not in cleaned_gateway["values"]["certgen"]["job"]
    assert (
        cleaned_gateway["values"]["certgen"]["job"]["affinity"]
        == cleaned_gateway["values"]["deployment"]["pod"]["affinity"]
    )
    assert cleaned_gateway["values"]["config"]["envoyGateway"]["provider"]["type"] == "Kubernetes"


def test_create_does_not_write_when_early_exit_leaves_required_fields_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: ("name", "parent_id", "network_id"),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--infra",
            "managed-postgresql",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-456\nclient-a\n\n\nqq\n",
    )

    assert result.exit_code == 1, result.output
    normalized = _normalized_cli_output(result.output)
    assert "Wizard stopped before all required fields were filled." in normalized
    assert "No project config or generated output was written." in normalized
    assert "infra.components[managed-postgresql].inputs.name is required" in result.output
    assert "Ensured generated skeleton:" not in result.output
    assert not _project_config_path(deployments_root).exists()
    assert not (_project_dir(deployments_root) / "generated").exists()


def test_create_preserves_existing_project_when_quit_leaves_required_fields_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    original_config = config_path.read_text(encoding="utf-8")
    stale_note = config_path.parent / "generated" / "keep.txt"
    stale_note.write_text("preserve me", encoding="utf-8")

    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: ("name",),
    )

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--client-name",
            "client-b",
            "--region-id",
            "eu-north1",
            "--infra",
            "managed-postgresql",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="y\nops@example.com\n\nqq\n",
    )

    assert result.exit_code == 1, result.output
    assert "Existing project preserved:" in result.output
    assert "Overwritten project:" not in result.output
    assert config_path.read_text(encoding="utf-8") == original_config
    assert stale_note.read_text(encoding="utf-8") == "preserve me"


def test_create_does_not_warn_when_early_exit_leaves_only_optional_fields(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--infra",
            "none",
            "--app",
            "none",
            "--no-validate-sources",
        ],
        input="tenant-123\nproject-456\nclient-a\n\n\nq\n",
    )

    assert result.exit_code == 0, result.output
    assert "Wizard stopped before all required fields were filled." not in result.output
    assert "Wizard optional phases skipped." not in result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    apps_enabled = _apps_enabled_map(payload)
    assert apps_enabled == {}


def test_create_non_interactive_no_subnet_option(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
        ],
    )
    assert result.exit_code == 0, result.output


def test_create_aborts_cleanly_on_component_selection_cancel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    def _abort_component_resolution(**_kwargs):  # type: ignore[no-untyped-def]
        raise cli_module.typer.Abort()

    monkeypatch.setattr("nebius_cxcli.cli._resolve_component_ids", _abort_component_resolution)

    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
        ],
    )

    assert result.exit_code == 130
    assert "Cancelled by user" in result.output


def test_load_context_uses_component_sources_override_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("nebius_cxcli.mk8s_node_group_defaults.module_variables", lambda _: ())
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = _create_non_interactive(deployments_root)
    assert result.exit_code == 0, result.output

    config_path = _project_config_path(deployments_root)

    payload = yaml.safe_load(config_path.read_text())
    for row in cluster_rows(payload):
        row["observability"] = {"enabled": False}
    payload["apps"]["charts"] = []
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False))

    external_sources = tmp_path / "external-component-sources.yaml"
    external_sources.write_text(
        yaml.safe_dump(
            _catalog(
                infra={
                    "mk8s": {
                        "source": {
                            "portable": (
                                "git::https://github.com/example/infra.git//modules/mk8s?ref=v1.2.3"
                            ),
                        },
                        "status": {
                            "kind": "nebius.mk8s.cluster",
                            "name_input": "cluster_name",
                        },
                    }
                },
                apps={
                    "nginx": {
                        "source": _portable_chart_source(
                            repo="https://charts.bitnami.com/bitnami",
                            chart="nginx",
                        ),
                        "release": {
                            "namespace": "default",
                            "name": "external-app",
                        },
                        "ui": {
                            "group": "Workloads",
                            "enabled": False,
                        },
                    }
                },
            ),
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    set_component_sources_file_override(external_sources)
    reset_component_sources_cache()
    reset_component_entry_cache()

    _config, _paths = _load_context(config_path)
    app_ids = {entry.id for entry in component_entries("apps")}
    assert "nginx" in app_ids


def test_load_context_does_not_require_embedded_component_sources(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = _create_non_interactive(deployments_root)
    assert result.exit_code == 0, result.output

    config_path = _project_config_path(deployments_root)
    _config, _paths = _load_context(config_path)


def test_load_context_materializes_compute_boot_disk_defaults_for_existing_config(
    tmp_path: Path,
) -> None:
    sources_file = tmp_path / "component_sources.yaml"
    _write_compute_boot_disk_sources_file(
        sources_file,
        module_dir=tmp_path / "modules" / "mk8s",
    )
    source_payload = yaml.safe_load(sources_file.read_text(encoding="utf-8"))
    source_payload["components"]["apps"]["demo-app"] = {
        "source": _portable_chart_source(
            repo="https://example.invalid/charts",
            chart="demo-app",
            version="1.0.0",
        ),
        "ui": {
            "group": "Workloads",
        },
        "release": {
            "namespace": "demo",
            "name": "demo-app",
        },
    }
    sources_file.write_text(yaml.safe_dump(source_payload, sort_keys=False), encoding="utf-8")
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    created = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
            "--infra",
            "mk8s",
        ],
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    persisted = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    mk8s = next(
        item
        for item in persisted["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "mk8s"
    )
    mk8s["inputs"].setdefault("node_group_defaults", {}).setdefault("cpu", {}).pop(
        "boot_disk",
        None,
    )
    persisted["apps"]["charts"] = [
        {
            "id": "demo-app",
            "instance_id": "mk8s",
            "group": "workloads",
            "enabled": True,
            "repo": "https://example.invalid/charts",
            "version": "1.0.0",
            "namespace": "demo",
            "release-name": "demo-app",
            "values": {},
        }
    ]
    config_path.write_text(yaml.safe_dump(persisted, sort_keys=False), encoding="utf-8")

    set_component_sources_file_override(sources_file)
    reset_component_sources_cache()
    reset_component_entry_cache()
    config, _paths = _load_context(config_path)
    loaded = to_plain_data(config)
    loaded_mk8s = next(
        item
        for item in loaded["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "mk8s"
    )
    loaded_cpu_group = loaded_mk8s["inputs"]["node_groups"]["cpu"]
    assert loaded_cpu_group["boot_disk"]["size_gibibytes"] == 93
    assert loaded_cpu_group["boot_disk"]["type"] == "NETWORK_SSD"
    loaded_app = loaded["apps"]["charts"][0]
    assert loaded_app["target_ref"] == "mk8s"

    assert config_path.read_text(encoding="utf-8") == yaml.safe_dump(persisted, sort_keys=False)


def test_load_context_rejects_missing_materialized_shared_app_defaults(tmp_path: Path) -> None:
    mk8s_module_dir = tmp_path / "modules" / "mk8s"
    mk8s_module_dir.mkdir(parents=True, exist_ok=True)
    (mk8s_module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    sources_file = tmp_path / "component_sources.yaml"
    sources_file.write_text(
        yaml.safe_dump(
            {
                "shared": {"admin_ssh": {"user_name": "adminuser"}},
                "components": {
                    "infra": {
                        "mk8s": {
                            "source": {
                                "portable": "git::https://github.com/example/infra.git//modules/mk8s?ref=v1.2.3",
                                "local": str(mk8s_module_dir),
                            },
                            "ui": {"enabled": True},
                        }
                    },
                    "apps": {
                        "demo-app": {
                            "source": _portable_chart_source(
                                repo="https://example.invalid/charts",
                                chart="demo-app",
                                version="1.0.0",
                            ),
                            "release": {"namespace": "demo", "name": "demo-app"},
                            "ui": {"group": "Workloads", "enabled": False},
                            "defaults": {"values.admin.sshUser": "shared.admin_ssh.user_name"},
                        }
                    },
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    set_component_sources_file_override(sources_file)
    reset_component_sources_cache()
    reset_component_entry_cache()

    deployments_root = tmp_path / "deployments"
    config_path = _project_config_path(deployments_root)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": "v2",
        "client_info": {
            "client_name": "client-a",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-456",
                "region_id": "eu-north1",
            },
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {
            "components": [
                {
                    "id": "mk8s",
                    "instance_id": "mk8s",
                    "enabled": True,
                    "inputs": {},
                }
            ]
        },
        "apps": {
            "charts": [
                {
                    "id": "demo-app",
                    "instance_id": "mk8s",
                    "group": "workloads",
                    "enabled": True,
                    "repo": "https://example.invalid/charts",
                    "version": "1.0.0",
                    "namespace": "demo",
                    "release-name": "demo-app",
                    "values": {},
                }
            ]
        },
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    with pytest.raises(
        ValueError,
        match=(
            r"apps\.charts\[id=demo-app,instance_id=mk8s\]\.values\.admin\.sshUser "
            r"is required; shared-derived defaults must be materialized into config\.yaml "
            r"during create/component add"
        ),
    ):
        _load_context(config_path)


def test_load_runtime_context_runs_full_non_strict_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_paths = SimpleNamespace(config_path=tmp_path / "config.yaml")
    captured: dict[str, object] = {}

    monkeypatch.setattr(cli_module, "_load_context", lambda _path: ("cfg", fake_paths))
    monkeypatch.setattr(
        cli_module,
        "_validate_active_component_sources",
        lambda config, *, chart_meta_cache=None: captured.update(
            {
                "active_config": config,
                "active_cache": chart_meta_cache,
            }
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "_validate_component_dependencies",
        lambda config, *, chart_meta_cache=None: (
            captured.update(
                {
                    "dependency_config": config,
                    "dependency_cache": chart_meta_cache,
                }
            )
            or []
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "rendered_module_sources",
        lambda config, *, source_profile: (
            captured.update(
                {
                    "module_config": config,
                    "source_profile": source_profile,
                }
            )
            or ()
        ),
    )

    config, paths = _load_runtime_context(tmp_path / "config.yaml")

    assert config == "cfg"
    assert paths is fake_paths
    assert captured["active_config"] == "cfg"
    assert captured["dependency_config"] == "cfg"
    assert captured["module_config"] == "cfg"
    assert captured["source_profile"] == SourceProfile.PORTABLE
    assert isinstance(captured["active_cache"], dict)
    assert captured["active_cache"] is captured["dependency_cache"]


def test_load_runtime_context_fails_on_dependency_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_paths = SimpleNamespace(config_path=tmp_path / "config.yaml")

    monkeypatch.setattr(cli_module, "_load_context", lambda _path: ("cfg", fake_paths))
    monkeypatch.setattr(
        cli_module,
        "_validate_active_component_sources",
        lambda _cfg, *, chart_meta_cache=None: None,
    )
    monkeypatch.setattr(
        cli_module,
        "_validate_component_dependencies",
        lambda _cfg, *, chart_meta_cache=None: ["apps:n8n requires apps:redis"],
    )
    monkeypatch.setattr(
        cli_module,
        "rendered_module_sources",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("module schema validation should not run after dependency failure")
        ),
    )

    with pytest.raises(
        RuntimeError,
        match=r"Runtime validation failed:\n  - apps:n8n requires apps:redis",
    ):
        _load_runtime_context(tmp_path / "config.yaml")


def test_create_does_not_embed_component_sources_block(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert result.exit_code == 0, result.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert "component_sources" not in payload


def test_create_seeds_component_source_defaults_into_config(tmp_path: Path) -> None:
    module_dir = tmp_path / "modules" / "mk8s"
    module_dir.mkdir(parents=True, exist_ok=True)
    (module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    (module_dir / "variables.tf").write_text(
        'variable "cluster_name" { type = string }\nvariable "cpu_nodes_count" { type = number }\n',
        encoding="utf-8",
    )
    sources_file = tmp_path / "component_sources.yaml"
    sources_file.write_text(
        yaml.safe_dump(
            _catalog(
                infra={
                    "mk8s": {
                        "source": {
                            "portable": "git::https://github.com/example/infra.git//modules/demo-module?ref=v1.2.3",
                            "local": str(module_dir),
                        },
                        "ui": {
                            "enabled": True,
                        },
                        "defaults": {
                            "inputs.cluster_name": "demo-cluster",
                            "inputs.cpu_nodes_count": 3,
                        },
                    }
                },
                apps={
                    "demo-app": {
                        "source": _portable_chart_source(
                            repo="https://example.invalid/charts",
                            chart="demo-app",
                            version="1.0.0",
                        ),
                        "release": {
                            "namespace": "demo",
                            "name": "demo-app",
                        },
                        "ui": {
                            "enabled": True,
                        },
                        "defaults": {
                            "values.replicaCount": 2,
                            "values.image.tag": "stable",
                        },
                    }
                },
            ),
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "--source-profile",
            "local",
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    demo_module = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "mk8s"
    )
    assert demo_module["inputs"]["cluster_name"] == "demo-cluster"
    assert demo_module["inputs"]["cpu_nodes_count"] == 3

    demo_app = next(
        item
        for item in payload["apps"]["charts"]
        if isinstance(item, dict) and item.get("id") == "demo-app"
    )
    assert demo_app["values"]["replicaCount"] == 2
    assert demo_app["values"]["image"]["tag"] == "stable"


def test_create_does_not_seed_legacy_mk8s_cpu_shortcut_inputs(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    mk8s = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "mk8s"
    )
    assert "cpu_nodes_count" not in mk8s["inputs"]
    # A headless cluster gets the default system node group, so it validates as written.
    assert list(mk8s["inputs"]["node_groups"]) == ["system"]
    system = mk8s["inputs"]["node_groups"]["system"]
    assert (system["node_count"], system["gpu"]) == (2, False)
    assert (system["platform"], system["preset"]) == ("cpu-d3", "4vcpu-16gb")
    assert system["boot_disk"] == {"size_gibibytes": 64, "type": "NETWORK_SSD"}


def test_create_materializes_catalog_owned_compute_boot_disk_defaults_into_config(
    tmp_path: Path,
) -> None:
    sources_file = tmp_path / "component_sources.yaml"
    _write_compute_boot_disk_sources_file(
        sources_file,
        module_dir=tmp_path / "modules" / "mk8s",
    )
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
            "--infra",
            "mk8s",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    mk8s = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "mk8s"
    )
    cpu_group = mk8s["inputs"]["node_groups"]["cpu"]
    assert cpu_group["boot_disk"]["size_gibibytes"] == 93
    assert cpu_group["boot_disk"]["type"] == "NETWORK_SSD"


def test_create_materializes_shared_admin_ssh_username_into_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        lambda **kwargs: (_select_wireguard_operator_group(kwargs["config_yaml"]), True),
    )
    result = runner.invoke(
        app,
        [
            "create",
            str(deployments_root),
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
            "--infra",
            "wireguard-gw",
            "--infra",
            "ssh-jumphost",
            "--app",
            "none",
        ],
        input="\n\n\n",
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    public_access_components = {
        item["id"]: item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") in {"wireguard-gw", "ssh-jumphost"}
    }

    assert public_access_components["wireguard-gw"]["inputs"]["ssh_user_name"] == "ubuntu"
    assert (
        public_access_components["wireguard-gw"]["access"]["operator_group_id"]
        == "group-test-admins"
    )
    assert public_access_components["ssh-jumphost"]["inputs"]["ssh_user_name"] == "ubuntu"


def test_create_materializes_shared_app_defaults_into_config(tmp_path: Path) -> None:
    mk8s_module_dir = tmp_path / "modules" / "mk8s"
    mk8s_module_dir.mkdir(parents=True, exist_ok=True)
    (mk8s_module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    sources_file = tmp_path / "component_sources.yaml"
    sources_file.write_text(
        yaml.safe_dump(
            {
                "shared": {"admin_ssh": {"user_name": "adminuser"}},
                "components": {
                    "infra": {
                        "mk8s": {
                            "source": {
                                "portable": "git::https://github.com/example/infra.git//modules/mk8s?ref=v1.2.3",
                                "local": str(mk8s_module_dir),
                            },
                            "ui": {"enabled": True},
                        }
                    },
                    "apps": {
                        "demo-app": {
                            "source": _portable_chart_source(
                                repo="https://example.invalid/charts",
                                chart="demo-app",
                                version="1.0.0",
                            ),
                            "release": {"namespace": "demo", "name": "demo-app"},
                            "ui": {"enabled": True},
                            "defaults": {"values.admin.sshUser": "shared.admin_ssh.user_name"},
                        }
                    },
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "--source-profile",
            "local",
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
            "--infra",
            "mk8s",
            "--app",
            "demo-app",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    demo_app = next(
        item
        for item in payload["apps"]["charts"]
        if isinstance(item, dict) and item.get("id") == "demo-app"
    )
    assert demo_app["values"]["admin"]["sshUser"] == "adminuser"


def test_create_seeds_private_shared_admin_ssh_public_key_into_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module_dir = tmp_path / "modules" / "demo-jumphost"
    module_dir.mkdir(parents=True, exist_ok=True)
    (module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_variable_names",
        lambda _source: ("parent_id", "ssh_public_key"),
    )

    sources_file = tmp_path / "component_sources.yaml"
    sources_file.write_text(
        yaml.safe_dump(
            {
                "shared": {
                    "admin_ssh": {"user_name": "ubuntu", "public_key": _VALID_ED25519_PUBLIC_KEY}
                },
                "components": {
                    "infra": {
                        "demo-jumphost": {
                            "source": {
                                "portable": "git::https://github.com/example/infra.git//modules/demo-jumphost?ref=v1.2.3",
                                "local": str(module_dir),
                            },
                            "ui": {"enabled": True},
                        }
                    },
                    "apps": {},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "--source-profile",
            "local",
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    demo_jumphost = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "demo-jumphost"
    )
    assert demo_jumphost["inputs"]["parent_id"] == "project-456"
    assert demo_jumphost["inputs"]["ssh_public_key"] == _VALID_ED25519_PUBLIC_KEY


def test_component_add_seeds_private_shared_admin_ssh_public_key_into_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module_dir = tmp_path / "modules" / "demo-jumphost"
    module_dir.mkdir(parents=True, exist_ok=True)
    (module_dir / "main.tf").write_text("terraform {}\n", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_variable_names",
        lambda _source: ("parent_id", "ssh_public_key"),
    )

    sources_file = tmp_path / "component_sources.yaml"
    sources_file.write_text(
        yaml.safe_dump(
            {
                "shared": {
                    "admin_ssh": {"user_name": "ubuntu", "public_key": _VALID_ED25519_PUBLIC_KEY}
                },
                "components": {
                    "infra": {
                        "demo-jumphost": {
                            "source": {
                                "portable": "git::https://github.com/example/infra.git//modules/demo-jumphost?ref=v1.2.3",
                                "local": str(module_dir),
                            },
                            "ui": {"enabled": False},
                        }
                    },
                    "apps": {},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    created = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "--source-profile",
            "local",
            "create",
            str(deployments_root),
            "--no-interactive",
            "--client-name",
            "client-a",
            "--tenant-id",
            "tenant-123",
            "--project-id",
            "project-456",
            "--no-validate-sources",
        ],
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "--component-sources-file",
            str(sources_file),
            "--source-profile",
            "local",
            "component",
            "add",
            "demo-jumphost",
            "--config",
            str(config_path),
            "--no-validate-sources",
            "--no-interactive",
        ],
    )
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    demo_jumphost = next(
        item
        for item in payload["infra"]["components"]
        if isinstance(item, dict) and item.get("id") == "demo-jumphost"
    )
    assert demo_jumphost["inputs"]["parent_id"] == "project-456"
    assert demo_jumphost["inputs"]["ssh_public_key"] == _VALID_ED25519_PUBLIC_KEY


def test_create_app_namespace_and_releasename_overrides(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "n8n",
        "--app-namespace",
        "n8n=automation",
        "--app-releasename",
        "n8n=workflow-core",
    )
    assert result.exit_code == 0, result.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    n8n_row = None
    for row in charts:
        if not isinstance(row, dict):
            continue
        if str(row.get("id", "")).strip().lower() == "n8n":
            n8n_row = row
            break
    assert isinstance(n8n_row, dict)
    assert n8n_row.get("namespace") == "automation"
    assert n8n_row.get("release-name") == "workflow-core"


@pytest.mark.usefixtures("standard_deployment_choice")
def test_app_field_wizard_prompts_for_chart_version(monkeypatch: pytest.MonkeyPatch) -> None:
    app_entry = cli_module.ComponentEntry(
        id="soperator",
        scope="apps",
        config_path="apps.charts.soperator",
        description="Soperator",
        chart_name="soperator",
        version="4.0.2-ps.1",
        default_namespace="soperator",
        default_release_name="soperator",
    )
    payload = {
        "version": "v2",
        "infra": {"components": []},
        "apps": {
            "charts": [
                {
                    "id": "soperator",
                    "instance_id": "soperator",
                    "enabled": True,
                    "repo": "oci://example.invalid/charts/soperator",
                    "version": "4.0.2-ps.1",
                    "namespace": "soperator",
                    "release-name": "soperator",
                    "values": {},
                }
            ]
        },
    }
    prompted_paths: list[str] = []

    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)

    def _prompt_scalar(path_label: str, current: object, **_kwargs) -> tuple[object, bool]:
        prompted_paths.append(path_label)
        if path_label.endswith(".version"):
            return "4.0.1-ps.2", False
        return current, False

    monkeypatch.setattr(cli_module, "_prompt_scalar_override", _prompt_scalar)

    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload, sort_keys=False),
        selected_infra=set(),
        selected_apps={"soperator"},
        infra_entries=(),
        app_entries=(app_entry,),
        prompt_app_version_before_app_config=True,
    )

    updated = yaml.safe_load(updated_yaml)
    assert completed is True
    assert "apps.charts[0].version" in prompted_paths
    assert updated["apps"]["charts"][0]["version"] == "4.0.1-ps.2"


@pytest.mark.usefixtures("standard_deployment_choice")
def test_app_wizard_prompts_for_chart_version_before_full_app_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_entry = cli_module.ComponentEntry(
        id="soperator",
        scope="apps",
        config_path="apps.charts.soperator",
        description="Soperator",
        chart_name="soperator",
        version="4.0.2-ps.1",
        default_namespace="soperator",
        default_release_name="soperator",
    )
    payload = {
        "version": "v2",
        "infra": {"components": []},
        "apps": {
            "charts": [
                {
                    "id": "soperator",
                    "instance_id": "soperator",
                    "enabled": True,
                    "repo": "oci://example.invalid/charts/soperator",
                    "version": "4.0.2-ps.1",
                    "namespace": "soperator",
                    "release-name": "soperator",
                    "values": {},
                }
            ]
        },
    }
    prompted_paths: list[str] = []

    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: False)

    def _prompt_scalar(path_label: str, current: object, **_kwargs) -> tuple[object, bool]:
        prompted_paths.append(path_label)
        if path_label.endswith(".version"):
            return "4.0.1-ps.2", False
        return current, False

    monkeypatch.setattr(cli_module, "_prompt_scalar_override", _prompt_scalar)

    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload, sort_keys=False),
        selected_infra=set(),
        selected_apps={"soperator"},
        infra_entries=(),
        app_entries=(app_entry,),
        prompt_app_version_before_app_config=True,
    )

    updated = yaml.safe_load(updated_yaml)
    assert completed is True
    assert prompted_paths == ["apps.charts[0].version"]
    assert updated["apps"]["charts"][0]["version"] == "4.0.1-ps.2"


def test_changed_app_chart_version_detection_uses_exact_helm_version() -> None:
    app_entry = cli_module.ComponentEntry(
        id="soperator",
        scope="apps",
        config_path="apps.charts.soperator",
        description="Soperator",
        chart_name="soperator",
        version="4.0.2-ps.1",
        default_namespace="soperator",
        default_release_name="soperator",
    )
    payload = {
        "infra": {
            "components": [{"id": "mk8s", "instance_id": "mk8s", "enabled": True, "inputs": {}}]
        },
        "apps": {
            "charts": [
                {
                    "id": "soperator",
                    "instance_id": "mk8s",
                    "enabled": True,
                    "repo": "oci://example.invalid/charts/soperator",
                    "version": "v4.0.2-ps.1",
                    "namespace": "soperator",
                    "release-name": "soperator",
                    "values": {},
                }
            ]
        },
        "version": "v2",
    }

    assert cli_module._app_chart_ids_with_non_catalog_versions(
        payload=payload,
        app_entries=(app_entry,),
    ) == {"soperator"}


def test_create_rejects_enabled_app_without_mk8s_target(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root, "--infra", "none", "--app", "n8n")

    assert result.exit_code == 1, result.output
    assert "Apps are Helm charts and require an enabled MK8s target" in result.output
    assert not _project_config_path(deployments_root).exists()


def test_create_rejects_internal_nccl_test_app_with_validation_guidance(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    result = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "nccl-test")

    assert result.exit_code == 1, result.output
    assert "transient runtime chart" in result.output
    assert "not a selectable persistent app" in result.output
    assert "nebius-cxcli acceptance-test benchmark" in result.output
    assert "--app" in result.output
    assert not _project_config_path(deployments_root).exists()


def test_create_force_treats_components_as_new_selection(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "n8n",
    )
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = payload.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    mk8s_row = next(
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "mk8s"
    )
    inputs = mk8s_row.setdefault("inputs", {})
    assert isinstance(inputs, dict)
    mk8s_row["instance_id"] = "custom-cluster"
    inputs.setdefault("cluster", {})["cluster_name"] = "custom-cluster"
    for chart in payload.get("apps", {}).get("charts", []):
        if isinstance(chart, dict) and chart.get("instance_id") == "mk8s":
            chart["instance_id"] = "custom-cluster"
    for target in cluster_rows(payload):
        if isinstance(target, dict) and target.get("instance_id") == "mk8s":
            target["instance_id"] = "custom-cluster"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    second = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "mk8s",
        "--app",
        "n8n",
    )
    assert second.exit_code == 0, second.output
    assert "Overwritten project:" in second.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    infra_enabled = _infra_enabled_map(refreshed)
    apps_enabled = _apps_enabled_map(refreshed)
    refreshed_components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(refreshed_components, list)
    assert len(refreshed_components) == 1
    assert refreshed_components[0]["id"] == "mk8s"
    assert "object-storage" not in infra_enabled
    assert apps_enabled["n8n"] is True
    assert "component_sources" not in refreshed


def test_create_existing_config_selection_uses_full_component_registry(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert first.exit_code == 0, first.output

    second = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "mk8s",
        "--app",
        "n8n",
    )
    assert second.exit_code == 0, second.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    apps_enabled = _apps_enabled_map(payload)
    assert apps_enabled["n8n"] is True


def test_component_list_reports_enabled_and_available_components(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "gateway-helm")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    before_list = config_path.read_text(encoding="utf-8")
    result = runner.invoke(app, ["component", "list", "--config", str(config_path)])
    assert result.exit_code == 0, result.output
    assert config_path.read_text(encoding="utf-8") == before_list
    assert "Enabled infra component instances:" in result.output
    assert "mk8s" in result.output
    assert "Enabled apps component instances:" in result.output
    assert "gateway-helm" in result.output
    assert "Available infra components:" in result.output
    assert "managed-postgresql" in result.output
    assert "Available apps components:" in result.output
    assert "n8n" in result.output
    assert "Available infra components:" in result.output
    assert "mk8s" in result.output
    repeat = runner.invoke(app, ["component", "list", "--config", str(config_path)])
    assert repeat.exit_code == 0, repeat.output
    assert config_path.read_text(encoding="utf-8") == before_list


def test_component_add_uses_selector_first_config_option(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "component",
            "add",
            "infra:vm",
            "--config",
            str(config_path),
            "--no-validate-sources",
            "--no-interactive",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Config file not found: infra:vm" not in result.output
    assert "Added infra components: vm" in result.output


def test_component_add_accepts_scoped_vpc_flags_for_multiple_components(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(
        config_path,
        "infra:vm@worker-vm",
        "infra:ssh-jumphost@jump",
        "--no-interactive",
        "--network-id",
        "infra:vm@worker-vm=vpcnetwork-vm",
        "--subnet-id",
        "infra:vm@worker-vm=vpcsubnet-vm",
        "--network-id",
        "infra:ssh-jumphost@jump=vpcnetwork-ssh",
        "--subnet-id",
        "infra:ssh-jumphost@jump=vpcsubnet-ssh",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    by_instance = {
        row["instance_id"]: row for row in payload["infra"]["components"] if row.get("enabled")
    }
    assert by_instance["worker-vm"]["inputs"]["network_id"] == "vpcnetwork-vm"
    assert by_instance["worker-vm"]["inputs"]["subnet_id"] == "vpcsubnet-vm"
    assert by_instance["jump"]["inputs"]["network_id"] == "vpcnetwork-ssh"
    assert by_instance["jump"]["inputs"]["subnet_id"] == "vpcsubnet-ssh"


def test_component_add_requires_config_option_instead_of_treating_selector_as_path(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "component",
            "add",
            "infra:vm",
            str(config_path),
            "--no-interactive",
        ],
    )
    assert result.exit_code != 0
    assert "Missing option" in result.output
    assert "--config" in result.output
    assert "Config file not found: infra:vm" not in result.output


def test_component_add_noninteractive_preserves_existing_values(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = payload.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    mk8s_row = next(
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "mk8s"
    )
    inputs = mk8s_row.setdefault("inputs", {})
    assert isinstance(inputs, dict)
    mk8s_row["instance_id"] = "custom-cluster"
    inputs.setdefault("cluster", {})["cluster_name"] = "custom-cluster"
    for chart in payload.get("apps", {}).get("charts", []):
        if isinstance(chart, dict) and chart.get("instance_id") == "mk8s":
            chart["instance_id"] = "custom-cluster"
    for target in cluster_rows(payload):
        if isinstance(target, dict) and target.get("instance_id") == "mk8s":
            target["instance_id"] = "custom-cluster"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    result = _component_add(config_path, "managed-postgresql", "--no-interactive")
    assert result.exit_code == 0, result.output
    assert "Added infra components: managed-postgresql" in result.output
    normalized_output = " ".join(result.output.split())
    assert (
        "Only config.yaml was updated. Existing generated/ artifacts and live resources are "
        "unchanged until you run render and then deploy/destroy as needed."
    ) in normalized_output
    config_arg = shlex.quote(str(config_path.resolve()))
    lines = result.output.splitlines()
    assert "Next steps:" in lines
    assert f"nebius-cxcli validate {config_arg}" in lines
    assert f"nebius-cxcli render {config_arg}" in lines

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    refreshed_components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(refreshed_components, list)
    mk8s_refreshed = next(
        row
        for row in refreshed_components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "mk8s"
    )
    managed_pg = next(
        row
        for row in refreshed_components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "managed-postgresql"
    )
    assert mk8s_refreshed["inputs"]["cluster"]["cluster_name"] == "custom-cluster"
    assert mk8s_refreshed["instance_id"] == "custom-cluster"
    assert managed_pg["enabled"] is True


def test_component_add_is_idempotent_and_explicit_resource_names_create_more_rows(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    first = _component_add(config_path, "managed-postgresql", "--no-interactive")
    repeat = _component_add(config_path, "managed-postgresql", "--no-interactive")
    explicit = _component_add(
        config_path,
        "managed-postgresql@analytics-pg",
        "--no-interactive",
    )
    repeat_explicit = _component_add(
        config_path,
        "managed-postgresql@analytics-pg",
        "--no-interactive",
    )

    assert first.exit_code == 0, first.output
    assert repeat.exit_code == 0, repeat.output
    assert explicit.exit_code == 0, explicit.output
    assert repeat_explicit.exit_code == 0, repeat_explicit.output
    assert "Skipped already-enabled components: managed-postgresql" in repeat.output
    assert "Added infra components: managed-postgresql@analytics-pg" in explicit.output
    assert (
        "Skipped already-enabled components: managed-postgresql@analytics-pg"
        in repeat_explicit.output
    )

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    postgres_rows = [
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "managed-postgresql"
    ]
    assert [row.get("instance_id") for row in postgres_rows] == [
        "managed-postgresql",
        "analytics-pg",
    ]


def test_component_add_interactive_repeated_infra_selector_prompts_with_next_instance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "vm")
    assert created.exit_code == 0, created.output

    captured_selected_infra: list[set[str]] = []

    def _fake_run_component_field_wizard(**kwargs):  # type: ignore[no-untyped-def]
        captured_selected_infra.append(set(kwargs["selected_infra"]))
        return kwargs["config_yaml"], True

    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        _fake_run_component_field_wizard,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm", input_text="\ny\n")

    assert result.exit_code == 0, result.output
    assert "VM name for new infra:vm" in result.output
    assert captured_selected_infra == [{"vm-2"}]
    assert "Added infra components:" not in result.output
    assert "Added apps components:" not in result.output
    assert "Skipped already-enabled components: vm" not in result.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    vm_rows = [
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "vm"
    ]
    assert [row.get("instance_id") for row in vm_rows] == ["vm", "vm-2"]
    assert [row.get("inputs", {}).get("name") for row in vm_rows] == ["vm", "vm-2"]


def test_component_add_interactive_skipped_new_infra_fields_do_not_persist_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "vm")
    assert created.exit_code == 0, created.output

    def _fake_run_component_field_wizard(**kwargs):  # type: ignore[no-untyped-def]
        skipped_components = kwargs["skipped_components"]
        skipped_components.add(("infra", "vm", "vm-2"))
        return kwargs["config_yaml"], True

    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        _fake_run_component_field_wizard,
    )

    config_path = _project_config_path(deployments_root)
    original_config = config_path.read_text(encoding="utf-8")
    result = _component_add(config_path, "infra:vm", input_text="\ny\n")

    assert result.exit_code == 0, result.output
    assert "Skipped newly added infra components: vm@vm-2" in result.output
    assert "No component changes applied." in result.output
    assert "Updated:" not in result.output
    assert config_path.read_text(encoding="utf-8") == original_config


def test_component_add_interactive_repeated_infra_selector_uses_prompted_instance_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "vm")
    assert created.exit_code == 0, created.output

    captured_selected_infra: list[set[str]] = []

    def _fake_run_component_field_wizard(**kwargs):  # type: ignore[no-untyped-def]
        captured_selected_infra.append(set(kwargs["selected_infra"]))
        return kwargs["config_yaml"], True

    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        _fake_run_component_field_wizard,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm", input_text="worker-vm\ny\n")

    assert result.exit_code == 0, result.output
    assert captured_selected_infra == [{"worker-vm"}]
    assert "Added infra components:" not in result.output
    assert "Added apps components:" not in result.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    vm_rows = [
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "vm"
    ]
    assert [row.get("instance_id") for row in vm_rows] == ["vm", "worker-vm"]
    assert [row.get("inputs", {}).get("name") for row in vm_rows] == ["vm", "worker-vm"]


def test_component_add_interactive_prompts_name_before_scope_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "vm")
    assert created.exit_code == 0, created.output

    captured: list[tuple[str, str, bool]] = []

    def _fail_scope_validation(
        *,
        tenant_id: str,
        project_id: str,
        interactive: bool,
        provider_lookup,
    ):
        _ = provider_lookup
        captured.append((tenant_id, project_id, interactive))
        raise RuntimeError("scope validation unavailable")

    monkeypatch.setattr(
        "nebius_cxcli.cli._validate_tenant_project_ids_or_prompt",
        _fail_scope_validation,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm", input_text="worker-vm\ny\n")

    assert result.exit_code == 1, result.output
    assert "VM name for new infra:vm" in result.output
    assert result.output.index("VM name for new infra:vm") < result.output.index(
        "Validating Nebius tenant/project scope"
    )
    assert "scope validation unavailable" in result.output
    assert captured == [("tenant-123", "project-456", False)]


def test_component_add_infra_only_does_not_resolve_existing_app_chart_dependencies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert created.exit_code == 0, created.output

    def _fail_chart_dependency_lookup(**_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("infra-only add must not resolve existing app chart dependencies")

    def _fake_run_component_field_wizard(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs["config_yaml"], True

    monkeypatch.setattr(cli_module, "_helm_chart_dependency_names", _fail_chart_dependency_lookup)
    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        _fake_run_component_field_wizard,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm", input_text="worker-vm\ny\n")

    assert result.exit_code == 0, result.output
    assert "Added infra components:" not in result.output
    assert "Added apps components:" not in result.output


def test_component_add_noop_duplicate_skips_provider_scope_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "vm")
    assert created.exit_code == 0, created.output

    def _fail_scope_validation(**_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("no-op duplicate add must not validate provider scope")

    monkeypatch.setattr(
        "nebius_cxcli.cli._validate_tenant_project_ids_or_prompt",
        _fail_scope_validation,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm", "--no-interactive")

    assert result.exit_code == 0, result.output
    assert "Added infra components:" not in result.output
    assert "Added apps components:" not in result.output
    assert "Skipped already-enabled components: vm" in result.output


def test_component_add_non_interactive_infra_selector_suffix_seeds_resource_name(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "infra:vm@worker-vm", "--no-interactive")

    assert result.exit_code == 0, result.output
    assert "Added infra components: vm@worker-vm" in result.output
    assert "Added apps components:" not in result.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    vm_rows = [
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "vm"
    ]
    assert len(vm_rows) == 1
    assert vm_rows[0]["instance_id"] == "worker-vm"
    assert vm_rows[0]["inputs"]["name"] == "worker-vm"


def test_all_infra_components_can_allocate_additional_instances() -> None:
    for entry in component_entries("infra"):
        payload = {
            "infra": {
                "components": [
                    {"id": entry.id, "instance_id": entry.id, "enabled": True, "inputs": {}}
                ]
            },
            "apps": {"charts": []},
            "version": "v2",
        }

        row = cli_module._append_component_instance_row(
            payload=payload,
            entry=entry,
        )

        assert row["id"] == entry.id
        assert row["instance_id"] == f"{entry.id}-2"
        name_input = cli_module._entry_scalar_resource_name_input(entry)
        if name_input:
            assert soperator_config._mapping_path_value(row.get("inputs", {}), name_input) == (
                f"{entry.id}-2"
            )


def test_runtime_validation_rejects_duplicate_infra_instance_id() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vm",
                    "instance_id": "worker-vm",
                    "enabled": True,
                    "inputs": {"name": "worker-vm"},
                },
                {
                    "id": "nfs",
                    "instance_id": "worker-vm",
                    "enabled": True,
                    "inputs": {"name": "worker-vm"},
                },
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="instance_id 'worker-vm' is duplicated"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_mismatched_scalar_name_and_instance_id() -> None:
    payload = {
        "client_info": {
            "client_name": "client",
            "nebius": {"project_id": "project", "region_id": "eu-north1"},
            "notifications": {"email_enabled": False},
        },
        "infra": {
            "components": [
                {
                    "id": "vm",
                    "instance_id": "vm-2",
                    "enabled": True,
                    "inputs": {"name": "worker-vm", "ssh_user_name": "ubuntu"},
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(
        ValueError,
        match=r"instance_id 'vm-2' must match normalized inputs\.name 'worker-vm'",
    ):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_duplicate_scalar_names_for_same_infra_type() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vm",
                    "instance_id": "worker-vm",
                    "enabled": True,
                    "inputs": {"name": "worker-vm"},
                },
                {
                    "id": "vm",
                    "instance_id": "worker-vm-2",
                    "enabled": True,
                    "inputs": {"name": "worker-vm"},
                },
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match=r"inputs\.name 'worker-vm' duplicates"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_unsupported_region_id() -> None:
    payload = {
        "client_info": {
            "client_name": "client-a",
            "nebius": {"project_id": "project-1", "region_id": "eu-north"},
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {"components": []},
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(
        ValueError,
        match=r"client_info\.nebius\.region_id must be one of: eu-north1",
    ):
        validate_runtime_payload(payload)


def test_runtime_validation_does_not_force_collection_identity_to_scalar_name() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "mysterybox",
                    "instance_id": "secretstore-alpha",
                    "enabled": True,
                    "inputs": {
                        "secrets": [
                            {"name": "db-credentials", "payload": {"USERNAME": {"text": "app"}}}
                        ]
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)

    scalar_collection_payload = {
        "infra": {
            "components": [
                {
                    "id": "mysterybox",
                    "instance_id": "secretstore-alpha",
                    "enabled": True,
                    "inputs": {"secrets": "db-credentials"},
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }
    validate_dynamic_payload_structure(scalar_collection_payload)


def test_runtime_validation_rejects_overlapping_planned_vpc_private_cidrs() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker-a": {
                                "name": "worker-a",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/12"],
                            },
                            "worker-b": {
                                "name": "worker-b",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/13"],
                            },
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="Nebius requires subnet CIDR blocks"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_new_planned_vpc_without_network_private_cidr() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {"name": "worker-network"},
                        "subnets": {"worker": {"name": "worker"}},
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="network\\.ipv4_private_cidrs"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_vpc_subnet_network_private_pool_inheritance() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker": {"name": "worker", "use_network_private_pools": True}
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="use_network_private_pools must be false"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_non_mapping_vpc_subnet() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {"worker": "worker-subnet"},
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="subnets\\.worker must be a mapping"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_accepts_new_planned_vpc_with_network_private_pool_id() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_pool_ids": ["vpcpool-private"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["10.1.0.0/16"],
                            }
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)


def test_runtime_validation_accepts_new_planned_vpc_with_pool_id_and_extended_cidr() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_pool_ids": ["vpcpool-private"],
                            "ipv4_private_cidrs": ["192.168.0.0/16"],
                        },
                        "subnets": {
                            "existing-pool-child": {
                                "name": "existing-pool-child",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["10.1.0.0/16"],
                            },
                            "extended-pool-child": {
                                "name": "extended-pool-child",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["192.168.1.0/24"],
                            },
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)


def test_runtime_validation_accepts_new_planned_vpc_with_public_pool_id() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                            "ipv4_public_pool_ids": ["vpcpool-public"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/16"],
                                "use_network_public_pools": True,
                            }
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)


def test_runtime_validation_accepts_new_planned_vpc_with_private_source_pool_id() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_source_pool_id": "vpcpool-source",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/16"],
                            }
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_private_source_pool_without_network_cidr() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_source_pool_id": "vpcpool-source",
                            "ipv4_private_pool_ids": ["vpcpool-private"],
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="ipv4_private_source_pool_id"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_planned_subnet_outside_new_vpc_network_range() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["192.168.0.0/16"],
                            }
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="must fit inside the VPC network private CIDR range"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_network_private_cidrs_for_existing_vpc_network() -> None:
    payload = {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "existing_id": "vpcnetwork-live",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                    },
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="cannot be set when network\\.existing_id is set"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_overlapping_planned_vpc_cidrs_for_same_live_network() -> None:
    payload = {
        "client_info": {
            "client_name": "demo",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-123",
                "region_id": "eu-north1",
            },
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "vpc-a",
                    "enabled": True,
                    "inputs": {
                        "network": {"existing_id": "vpcnetwork-live"},
                        "subnets": {
                            "worker-a": {
                                "name": "worker-a",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/12"],
                            }
                        },
                    },
                },
                {
                    "id": "vpc",
                    "instance_id": "vpc-b",
                    "enabled": True,
                    "inputs": {
                        "network": {"existing_id": "vpcnetwork-live"},
                        "subnets": {
                            "worker-b": {
                                "name": "worker-b",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/13"],
                            }
                        },
                    },
                },
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    with pytest.raises(ValueError, match="same VPC network"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_allows_overlapping_planned_vpc_cidrs_for_different_live_networks() -> (
    None
):
    payload = {
        "client_info": {
            "client_name": "demo",
            "nebius": {
                "tenant_id": "tenant-123",
                "project_id": "project-123",
                "region_id": "eu-north1",
            },
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "vpc-a",
                    "enabled": True,
                    "inputs": {
                        "network": {"existing_id": "vpcnetwork-a"},
                        "subnets": {
                            "worker-a": {
                                "name": "worker-a",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/12"],
                            }
                        },
                    },
                },
                {
                    "id": "vpc",
                    "instance_id": "vpc-b",
                    "enabled": True,
                    "inputs": {
                        "network": {"existing_id": "vpcnetwork-b"},
                        "subnets": {
                            "worker-b": {
                                "name": "worker-b",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/13"],
                            }
                        },
                    },
                },
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }

    validate_dynamic_payload_structure(payload)


def _vpc_binding_payload() -> dict:
    return {
        "infra": {
            "components": [
                {
                    "id": "vpc",
                    "instance_id": "worker-vpc",
                    "enabled": True,
                    "source": "../../platform-infra/modules/vpc",
                    "inputs": {
                        "parent_id": "project-123",
                        "network": {
                            "name": "worker-network",
                            "ipv4_private_cidrs": ["172.16.0.0/12"],
                        },
                        "subnets": {
                            "worker": {
                                "name": "worker",
                                "use_network_private_pools": False,
                                "ipv4_private_cidrs": ["172.16.0.0/16"],
                            }
                        },
                    },
                },
                {
                    "id": "vm",
                    "instance_id": "worker",
                    "enabled": True,
                    "source": "../../platform-infra/modules/vm",
                    "inputs": {"parent_id": "project-123", "name": "worker"},
                    "bindings": {
                        "inputs.network_id": {
                            "source_component": "vpc",
                            "source_instance": "worker-vpc",
                            "source_output": "network_id",
                        },
                        "inputs.subnet_id": {
                            "source_component": "vpc",
                            "source_instance": "worker-vpc",
                            "source_output": "subnets",
                            "key": "worker",
                            "attribute": "id",
                        },
                    },
                },
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }


def _install_vpc_binding_output_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        component_sources,
        "_discover_terraform_outputs",
        lambda _source: (
            ComponentOutput(
                name="network_id",
                kind="terraform_output",
                source_path="network_id",
                sensitive=False,
            ),
            ComponentOutput(
                name="subnets",
                kind="terraform_output",
                source_path="subnets",
                sensitive=False,
            ),
        ),
    )
    reset_component_sources_cache()
    reset_component_entry_cache()


def test_runtime_validation_accepts_row_level_vpc_bindings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_vpc_binding_output_discovery(monkeypatch)

    validate_dynamic_payload_structure(_vpc_binding_payload())


def test_runtime_validation_rejects_row_binding_literal_conflict() -> None:
    payload = _vpc_binding_payload()
    payload["infra"]["components"][1]["inputs"]["subnet_id"] = "vpcsubnet-live"

    with pytest.raises(ValueError, match=r"bindings\.inputs\.subnet_id conflicts"):
        validate_dynamic_payload_structure(payload)


def test_runtime_validation_rejects_invalid_row_binding_attribute() -> None:
    payload = _vpc_binding_payload()
    payload["infra"]["components"][1]["bindings"]["inputs.subnet_id"]["attribute"] = "0id"

    with pytest.raises(ValueError, match="attribute must be a simple attribute name"):
        validate_dynamic_payload_structure(payload)


def test_component_add_allows_multiple_mk8s_instances(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "mk8s@training-cluster", "--no-interactive")
    repeat = _component_add(config_path, "mk8s@training-cluster", "--no-interactive")

    assert result.exit_code == 0, result.output
    assert "Added infra components: mk8s@training-cluster" in result.output
    assert repeat.exit_code == 0, repeat.output
    assert "Skipped already-enabled components: mk8s@training-cluster" in repeat.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    mk8s_rows = [
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "mk8s"
    ]
    assert [row.get("instance_id") for row in mk8s_rows] == ["mk8s", "training-cluster"]
    assert [row.get("inputs", {}).get("cluster", {}).get("cluster_name") for row in mk8s_rows] == [
        "mk8s",
        "training-cluster",
    ]


def test_component_add_mk8s_public_endpoint_false_generates_internal_handoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "none",
        "--app",
        "none",
        "--no-validate-config",
    )
    assert created.exit_code == 0, created.output

    captured: dict[str, object] = {}

    def _field_wizard(**kwargs: object) -> tuple[str, bool]:
        captured["selected_infra"] = set(kwargs["selected_infra"])  # type: ignore[arg-type]
        captured["selected_apps"] = set(kwargs["selected_apps"])  # type: ignore[arg-type]
        return _set_mk8s_public_endpoint_false(str(kwargs["config_yaml"])), True

    monkeypatch.setattr(
        cli_module,
        "_wizard_continue_phase",
        lambda *_args, **_kwargs: cli_module._WizardPhaseDecision(proceed=True),
    )
    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _field_wizard)

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "mk8s", input_text="\n")

    assert result.exit_code == 0, result.output
    assert captured == {"selected_infra": {"mk8s"}, "selected_apps": set()}
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    _assert_private_mk8s_handoff(payload, config_path)


def test_component_add_rejects_singular_app_scope_with_plural_hint(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(
        config_path,
        "app:external-secrets@mk8s",
        "--no-interactive",
    )

    assert result.exit_code != 0
    assert "Invalid component selector 'app:external-secrets@mk8s'" in result.output
    assert "plural apps:, not app:" in result.output


def test_component_add_list_remove_bind_app_instance_to_explicit_mk8s_target(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    add_cluster = _component_add(config_path, "mk8s@mk8s-2", "--no-interactive")
    assert add_cluster.exit_code == 0, add_cluster.output

    missing_target = _component_add(config_path, "n8n", "--no-interactive")
    assert missing_target.exit_code != 0
    assert "must be added for an explicit cluster target" in missing_target.output
    assert "n8n@<target-id>" in missing_target.output

    add_app = _component_add(config_path, "n8n@mk8s-2", "--no-interactive")
    assert add_app.exit_code == 0, add_app.output
    assert "Added apps components: n8n@mk8s-2" in add_app.output

    duplicate_app = _component_add(config_path, "n8n@mk8s-2", "--no-interactive")
    assert duplicate_app.exit_code == 0, duplicate_app.output
    assert "Skipped already-enabled components: n8n@mk8s-2" in duplicate_app.output

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    n8n_rows = [row for row in charts if isinstance(row, dict) and row.get("id") == "n8n"]
    assert len(n8n_rows) == 1
    n8n_row = n8n_rows[0]
    assert n8n_row["instance_id"] == "mk8s-2"
    assert "target_ref" not in n8n_row
    assert n8n_row["release-name"] == "n8n"

    listed = runner.invoke(app, ["component", "list", "--config", str(config_path)])
    assert listed.exit_code == 0, listed.output
    assert "n8n @ mk8s-2 on mk8s-2" in listed.output

    removed = _component_remove(config_path, "n8n@mk8s-2", "--no-interactive")
    assert removed.exit_code == 0, removed.output
    assert "Removed apps components: n8n@mk8s-2" in removed.output


@pytest.mark.parametrize("via_create", [False, True])
def test_component_add_rejects_app_without_mk8s_target(
    tmp_path: Path,
    via_create: bool,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = (
        runner.invoke(
            app,
            [
                "create",
                str(config_path),
                "--app",
                "n8n",
                "--no-interactive",
                "--no-validate-sources",
            ],
        )
        if via_create
        else _component_add(config_path, "n8n", "--no-interactive")
    )
    assert result.exit_code == 1, result.output
    assert "Apps are Helm charts and require an enabled MK8s target" in result.output


def test_component_add_can_add_first_mk8s_target_and_app_together(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "mk8s", "n8n", "--no-interactive")
    assert result.exit_code == 0, result.output

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    n8n_row = next(row for row in charts if isinstance(row, dict) and row.get("id") == "n8n")
    assert n8n_row["instance_id"] == "mk8s"
    assert "target_ref" not in n8n_row
    assert n8n_row["release-name"] == "n8n"
    _load_context(config_path)


def test_component_add_auto_enables_nfs_csi_driver_when_nfs_meets_mk8s(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
        "--no-validate-config",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "nfs", "--no-interactive")

    assert result.exit_code == 0, result.output
    assert "Adjusted component selection:" in result.output
    assert "'apps:csi-driver-nfs@mk8s'" in result.output
    assert "Added apps components: csi-driver-nfs@mk8s" in result.output

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    csi_rows = [
        row for row in charts if isinstance(row, dict) and row.get("id") == "csi-driver-nfs"
    ]
    assert len(csi_rows) == 1
    assert csi_rows[0]["instance_id"] == "mk8s"
    assert csi_rows[0]["enabled"] is True
    assert "target_ref" not in csi_rows[0]


def test_component_add_added_app_labels_prefer_target_scoped_rows() -> None:
    payload = {
        "apps": {
            "charts": [
                {"id": "nvidia-gpu-operator", "instance_id": "cluster2", "enabled": True},
                {"id": "nvidia-network-operator", "instance_id": "cluster2", "enabled": True},
            ]
        },
        "infra": {
            "components": [{"id": "mk8s", "instance_id": "cluster2", "enabled": True, "inputs": {}}]
        },
        "version": "v2",
    }

    assert cli_module._target_aware_added_app_labels(
        payload,
        ["nvidia-gpu-operator", "nvidia-network-operator"],
    ) == [
        "nvidia-gpu-operator@cluster2",
        "nvidia-network-operator@cluster2",
    ]


def test_mk8s_node_group_shape_prompt_refreshes_boot_disk_size() -> None:
    previous_inputs = {
        "node_groups": {
            "system": {
                "node_count": 1,
                "gpu": False,
                "platform": "cpu-d3",
                "preset": "4vcpu-16gb",
                "boot_disk": {
                    "type": "NETWORK_SSD",
                    "size_gibibytes": 64,
                },
            }
        }
    }
    payload = {
        "client_info": {
            "nebius": {"project_id": "project-456"},
            "notifications": {"email_enabled": False, "email": None},
        },
        "infra": {
            "components": [
                {
                    "id": "mk8s",
                    "instance_id": "cluster1",
                    "enabled": True,
                    "inputs": yaml.safe_load(yaml.safe_dump(previous_inputs)),
                }
            ]
        },
        "apps": {"charts": []},
        "version": "v2",
    }
    payload["infra"]["components"][0]["inputs"]["node_groups"]["system"]["preset"] = "32vcpu-128gb"
    entry = cli_module.ComponentEntry(
        id="mk8s",
        scope="infra",
        config_path="infra.components.mk8s",
        description="Managed Kubernetes",
        source="../../platform-infra/modules/mk8s",
    )

    cli_module._maybe_refresh_compute_boot_disk_defaults_after_shape_change(
        payload=payload,
        entry=entry,
        full_path_label="infra.components[0].inputs.node_groups.system.preset",
        previous_component_inputs=previous_inputs,
        provider_lookup=None,
    )

    boot_disk = payload["infra"]["components"][0]["inputs"]["node_groups"]["system"]["boot_disk"]
    assert boot_disk["type"] == "NETWORK_SSD"
    assert boot_disk["size_gibibytes"] == 93


def test_component_add_validates_late_auto_enabled_nfs_csi_driver_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
        "--no-validate-config",
    )
    assert created.exit_code == 0, created.output

    source_validation_calls: list[dict[str, object]] = []

    def _capture_source_validation(**kwargs: object) -> None:
        selected_app_ids = kwargs.get("selected_app_ids")
        if isinstance(selected_app_ids, set):
            kwargs = {**kwargs, "selected_app_ids": set(selected_app_ids)}
        source_validation_calls.append(dict(kwargs))

    monkeypatch.setattr(
        cli_module,
        "_validate_component_sources_or_raise",
        _capture_source_validation,
    )

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "component",
            "add",
            "nfs",
            "--config",
            str(config_path),
            "--no-interactive",
        ],
    )

    assert result.exit_code == 0, result.output
    assert source_validation_calls[0] == {"selected_app_ids": set()}
    assert {
        "selected_app_ids": {"csi-driver-nfs"},
        "include_infra": False,
    } in source_validation_calls


def test_component_remove_cluster_target_cascades_target_bound_apps(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "n8n")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_remove(config_path, "mk8s", "--no-interactive")
    assert result.exit_code == 0, result.output
    assert "Removed infra components: mk8s" in result.output
    assert "Removed apps components:" in result.output
    assert "n8n@mk8s" in result.output
    assert "nebius-observability-agent@mk8s" in _normalized_cli_output(result.output)

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert payload["infra"]["components"] == []
    assert payload["apps"]["charts"] == []
    assert cluster_rows(payload) == []
    _load_context(config_path)


@pytest.mark.parametrize("state", ["disabled-app", "registration-marker"])
def test_component_remove_rejects_all_soperator_lifecycle_state_before_auth_or_config_writes(
    state: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if state == "disabled-app":
        payload.setdefault("apps", {}).setdefault("charts", []).append(
            {
                "id": "soperator",
                "instance_id": "mk8s",
                "enabled": False,
            }
        )
    else:
        payload["apps"]["charts"].append(
            {"id": "soperator", "instance_id": "mk8s", "enabled": False, "registration": None}
        )
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    expected_bytes = config_path.read_bytes()
    monkeypatch.setattr(
        cli_module,
        "_load_context",
        lambda *_args, **_kwargs: pytest.fail("component remove reached context loading"),
    )
    monkeypatch.setattr(
        cli_module,
        "_ensure_project_auth_identity",
        lambda *_args, **_kwargs: pytest.fail("component remove reached authentication"),
    )

    result = _component_remove(config_path, "mk8s", "--no-interactive")

    assert result.exit_code == 1, result.output
    assert "destroy CONFIG --target CLUSTER_ID" in _normalized_cli_output(result.output)
    assert config_path.read_bytes() == expected_bytes


def test_component_remove_cluster_instance_cascades_only_that_target(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "none")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    add_cluster = _component_add(config_path, "mk8s@mk8s-2", "--no-interactive")
    assert add_cluster.exit_code == 0, add_cluster.output
    add_app = _component_add(config_path, "n8n@mk8s-2", "--no-interactive")
    assert add_app.exit_code == 0, add_app.output

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    result = _component_remove(config_path, "infra:mk8s-2", "--no-interactive")
    assert result.exit_code == 0, result.output
    assert "Removed infra components: mk8s@mk8s-2" in result.output
    assert "Removed apps components:" in result.output
    assert "n8n@mk8s-2" in result.output
    assert "nebius-observability-agent@mk8s-2" in _normalized_cli_output(result.output)

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    mk8s_rows = [
        row
        for row in refreshed["infra"]["components"]
        if isinstance(row, dict) and row.get("id") == "mk8s"
    ]
    assert [row["instance_id"] for row in mk8s_rows] == ["mk8s"]
    assert all(
        not (isinstance(row, dict) and row.get("instance_id") == "mk8s-2")
        for row in refreshed["apps"]["charts"]
    )
    assert [row["instance_id"] for row in cluster_rows(refreshed)] == ["mk8s"]
    _load_context(config_path)


def test_component_add_wizard_tracks_target_bound_app_by_chart_and_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert created.exit_code == 0, created.output

    captured_selected_apps: list[set[str]] = []
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)

    def _fake_run_component_field_wizard(
        *,
        config_yaml: str,
        selected_infra: set[str],
        selected_apps: set[str],
        infra_entries,
        app_entries,
        provider_lookup=None,
        **_kwargs,
    ) -> tuple[str, bool]:
        _ = selected_infra, infra_entries, app_entries, provider_lookup
        captured_selected_apps.append(set(selected_apps))
        return config_yaml, True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", _fake_run_component_field_wizard)

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "n8n")
    assert result.exit_code == 0, result.output
    assert captured_selected_apps == [{"n8n@mk8s"}]
    assert "Added infra components:" not in result.output
    assert "Added apps components:" not in result.output


@pytest.mark.usefixtures("remote_observability_choices")
def test_component_add_interactive_mk8s_target_scopes_auto_enabled_apps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_ids = ("nebius-observability-agent", "grafana", "gateway-helm", "grafana-postgresql")
    infra_entries = (
        cli_module.ComponentEntry(
            id="mk8s",
            scope="infra",
            config_path="infra.components.mk8s",
            description="Managed Kubernetes",
            source="../../platform-infra/modules/mk8s",
            handoff=Handoff(
                cluster_id_output_name="cluster_id",
                access_kind="input",
                access_source_path="inputs.cluster.public_endpoint",
            ),
            wizard_fields={
                "infra.components[].observability.enabled": {"type_hint": "bool"},
                "infra.components[].observability.kubernetes.logs.enabled": {"type_hint": "bool"},
            },
        ),
    )
    app_entries = tuple(
        cli_module.ComponentEntry(
            id=app_id,
            scope="apps",
            config_path=f"apps.charts.{app_id}",
            description=app_id,
            chart_name=app_id,
            default_namespace="observability",
            default_release_name=app_id,
        )
        for app_id in app_ids
    )

    def _component_entries(scope: str, **_kwargs):  # type: ignore[no-untyped-def]
        return infra_entries if scope == "infra" else app_entries

    monkeypatch.setattr(cli_module, "component_entries", _component_entries)
    monkeypatch.setattr(deploy_targets_module, "component_entries", _component_entries)

    phase_prompts: list[str] = []

    def _wizard_phase(label: str, *, default: bool = True, allow_back: bool = False) -> bool:
        _ = default, allow_back
        phase_prompts.append(label)
        return label in {
            "Add selected components to config.yaml now?",
            "Configure 'mk8s@cluster2' component fields now?",
        }

    monkeypatch.setattr(cli_module, "_wizard_continue_phase", _wizard_phase)

    telemetry_targets = []

    def choose_telemetry(**kwargs):
        telemetry_targets.append(kwargs["target"])
        return {"enabled": True, "local": False}, False

    monkeypatch.setattr("nebius_cxcli.wizard_defaults.prompt_telemetry_mode", choose_telemetry)
    prompted_paths: list[str] = []

    def _prompt_scalar(path_label: str, current: object, **_kwargs) -> tuple[object, bool]:
        prompted_paths.append(path_label)
        if path_label == "infra.components[1].observability.enabled":
            return True, False
        if path_label == "infra.components[1].observability.kubernetes.logs.enabled":
            return True, False
        return current, False

    monkeypatch.setattr(cli_module, "_prompt_scalar_override", _prompt_scalar)

    source_validation_calls: list[tuple[set[str] | None, bool]] = []

    def _capture_source_validation(
        *,
        selected_app_ids: set[str] | None = None,
        include_infra: bool = True,
    ) -> None:
        source_validation_calls.append(
            (set(selected_app_ids) if selected_app_ids is not None else None, include_infra)
        )

    monkeypatch.setattr(
        cli_module,
        "_validate_component_sources_or_raise",
        _capture_source_validation,
    )

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": "v2",
                "client_info": {
                    "client_name": "client-a",
                    "nebius": {
                        "tenant_id": "tenant-123",
                        "project_id": "project-456",
                        "region_id": "eu-north1",
                    },
                    "notifications": {"email_enabled": False, "email": None},
                },
                "infra": {
                    "components": [
                        {
                            "id": "mk8s",
                            "instance_id": "cluster1",
                            "enabled": True,
                            "inputs": {"cluster": {"cluster_name": "cluster1"}},
                            "observability": {
                                "enabled": True,
                                "kubernetes": {"logs": {"enabled": True}},
                            },
                        }
                    ]
                },
                "apps": {
                    "charts": [
                        {
                            "id": app_id,
                            "instance_id": "cluster1",
                            "enabled": True,
                            "namespace": "observability",
                            "release-name": app_id,
                            "values": {},
                        }
                        for app_id in app_ids
                    ]
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    result = runner.invoke(
        app,
        [
            "component",
            "add",
            "mk8s@cluster2",
            "--config",
            str(config_path),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "list index out of range" not in result.output
    assert "mk8s@cluster2" in result.output
    assert telemetry_targets == ["cluster2"]
    assert prompted_paths == [
        "infra.components[1].observability.kubernetes.logs.enabled",
        "apps.charts[4].version",
    ]
    assert not any(" on cluster1" in label for label in phase_prompts)
    assert source_validation_calls == [
        (set(), True),
        ({"nebius-observability-agent"}, False),
    ]

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    app_targets = sorted(
        (row["id"], row["instance_id"])
        for row in refreshed["apps"]["charts"]
        if isinstance(row, dict) and row.get("id") in app_ids and row.get("enabled") is True
    )
    assert app_targets == sorted(
        [(app_id, "cluster1") for app_id in app_ids] + [("nebius-observability-agent", "cluster2")]
    )
    added_observability = cluster_rows(refreshed)[1]["observability"]
    assert added_observability["enabled"] is True
    assert all(
        added_observability["routing"][signal]["storage"] == "remote"
        for signal in ("metrics", "logs", "traces")
    )


def test_component_add_interactive_prompts_for_new_component_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none")
    assert created.exit_code == 0, created.output

    monkeypatch.setattr(
        "nebius_cxcli.cli.module_variables",
        lambda _source: (),
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: ("name",),
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(
        config_path,
        input_text="managed-postgresql\nnone\ndemo-pg\ny\n\n",
    )
    assert result.exit_code == 0, result.output
    assert "Select apps components to add too?" not in result.output
    assert "Select apps components (comma-separated ids or indexes" in result.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    managed_pg = next(
        row
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "managed-postgresql"
    )
    assert managed_pg["inputs"]["name"] == "demo-pg"


@pytest.mark.parametrize(
    ("infra_selection", "resource_answers", "expected_infra"),
    [
        ("managed-postgresql,object-storage", "\n\n", {"managed-postgresql", "object-storage"}),
        ("none", "", set()),
    ],
)
def test_component_add_full_wizard_adds_multiple_infra_and_apps(
    tmp_path, monkeypatch, infra_selection, resource_answers, expected_infra
):
    created = _create_non_interactive(tmp_path, "--infra", "mk8s", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = yaml.safe_load(config_path.read_text())
    wizard_selections = []

    def configure_additions(**kwargs):
        wizard_selections.append((kwargs["selected_infra"], kwargs["selected_apps"]))
        return kwargs["config_yaml"], True

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", configure_additions)
    result = _component_add(
        config_path,
        input_text=f"{infra_selection}\nn8n,external-dns\n{resource_answers}y\n",
    )

    assert result.exit_code == 0, result.output
    assert "Select apps components to add too?" not in result.output
    assert wizard_selections == [(expected_infra, {"n8n@mk8s", "external-dns@mk8s"})]
    updated = yaml.safe_load(config_path.read_text())
    assert {row["id"] for row in updated["infra"]["components"]} == {"mk8s"} | expected_infra
    assert {row["id"] for row in updated["apps"]["charts"]} == {
        "n8n",
        "external-dns",
        "nebius-observability-agent",
    }
    assert updated["infra"]["components"][0] == original["infra"]["components"][0]


@pytest.mark.parametrize("answers", ["none\nnone\n", "qq\n", "vm\nqq\n", "vm\nq\nnone\nnone\n"])
def test_component_add_full_wizard_empty_or_cancel_preserves_config(tmp_path, answers):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = config_path.read_bytes()

    result = _component_add(config_path, input_text=answers)

    assert result.exit_code == 0, result.output
    assert config_path.read_bytes() == original
    if answers != "qq\n":
        assert "Select apps components (comma-separated ids or indexes" in result.output


def test_component_add_full_wizard_retains_infra_on_back(tmp_path, monkeypatch):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    original = config_path.read_bytes()
    answers = iter((["vm"], cli_module._WizardBackRequested(), [], []))
    prompts = []

    def select(**kwargs):
        prompts.append((kwargs["scope"], set(kwargs["defaults"])))
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cli_module, "_prompt_component_with_checkboxes", select)
    result = _component_add(config_path)

    assert result.exit_code == 0, result.output
    assert prompts == [("infra", set()), ("apps", set()), ("infra", {"vm"}), ("apps", set())]
    assert config_path.read_bytes() == original


def test_component_add_full_wizard_retains_apps_after_missing_target(tmp_path, monkeypatch):
    created = _create_non_interactive(tmp_path, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output
    config_path = _project_config_path(tmp_path)
    answers = iter(([], ["n8n"], ["mk8s"], ["n8n"]))
    prompts = []

    def select(**kwargs):
        prompts.append((kwargs["scope"], set(kwargs["defaults"])))
        return next(answers)

    monkeypatch.setattr(cli_module, "_prompt_component_with_checkboxes", select)
    monkeypatch.setattr(
        cli_module, "_run_component_field_wizard", lambda **kwargs: (kwargs["config_yaml"], True)
    )
    result = _component_add(config_path, input_text="\ny\n")

    assert result.exit_code == 0, result.output
    assert "Invalid app selection:" in result.output
    assert prompts == [("infra", set()), ("apps", set()), ("infra", set()), ("apps", {"n8n"})]
    updated = yaml.safe_load(config_path.read_text())
    assert {row["id"] for row in updated["infra"]["components"]} == {"mk8s"}
    assert [(row["id"], row["instance_id"]) for row in updated["apps"]["charts"]] == [
        ("n8n", "mk8s"),
        ("nebius-observability-agent", "mk8s"),
    ]


def test_component_add_does_not_write_when_quit_leaves_required_fields_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "none", "--app", "none")
    assert created.exit_code == 0, created.output

    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: ("name", "parent_id", "network_id"),
    )

    def _fake_run_component_field_wizard(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs["config_yaml"], False

    monkeypatch.setattr(
        cli_module,
        "_run_component_field_wizard",
        _fake_run_component_field_wizard,
    )

    config_path = _project_config_path(deployments_root)
    original_config = config_path.read_text(encoding="utf-8")
    result = _component_add(config_path, "managed-postgresql", input_text="\ny\n")

    assert result.exit_code == 1, result.output
    normalized = _normalized_cli_output(result.output)
    assert "Wizard stopped before all required fields were filled." in normalized
    assert "No config.yaml changes were written." in normalized
    assert "Existing project preserved:" in result.output
    assert config_path.read_text(encoding="utf-8") == original_config


@pytest.mark.parametrize("resource_name", ["", "wg-gw"])
def test_component_add_requeues_provider_dependent_module_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resource_name: str,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    config_path = deployments_root / "tenant-123" / "project-456" / "config.yaml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(_discover_config_payload(), encoding="utf-8")

    module_specs = (
        SimpleNamespace(
            name="client_default_persistent_keepalive",
            required=False,
            type_hint="number",
            has_default=True,
            default=25,
        ),
        SimpleNamespace(
            name="name",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
        SimpleNamespace(
            name="parent_id",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
        SimpleNamespace(
            name="network_id",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
        SimpleNamespace(
            name="subnet_id",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
        SimpleNamespace(
            name="platform",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
        SimpleNamespace(
            name="preset",
            required=True,
            type_hint="string",
            has_default=False,
            default=None,
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_variables",
        lambda _source: () if "mysterybox" in _source else module_specs,
    )
    monkeypatch.setattr(
        "nebius_cxcli.cli.module_required_variables",
        lambda _source: (
            ()
            if "mysterybox" in _source
            else tuple(item.name for item in module_specs if item.required)
        ),
    )

    def _fake_dynamic_choices(
        *,
        payload,
        entry,
        full_path_label,
        provider_lookup,
    ):
        _ = entry, provider_lookup
        if full_path_label.endswith(".access.operator_group_id"):
            return [cli_module.OptionChoice(value="group-admins", label="Admin group")]
        if full_path_label.endswith(".inputs.network_id"):
            return [cli_module.OptionChoice(value="vpcnetwork-1", label="default network")]
        if full_path_label.endswith(".inputs.subnet_id"):
            assert cli_module._read_payload_field(payload, "infra.components[0].inputs.network_id")
            return [cli_module.OptionChoice(value="vpcsubnet-1", label="default subnet")]
        if full_path_label.endswith(".inputs.platform"):
            return [cli_module.OptionChoice(value="cpu-d3", label="cpu-d3")]
        if full_path_label.endswith(".inputs.preset"):
            assert cli_module._read_payload_field(payload, "infra.components[0].inputs.platform")
            return [cli_module.OptionChoice(value="4vcpu-16gb", label="4vcpu-16gb")]
        return []

    def _fake_allowed_values(
        *,
        payload,
        entry,
        full_path_label,
        provider_lookup,
    ):
        _ = payload, entry, provider_lookup
        if full_path_label.endswith(".access.operator_group_id"):
            return {"group-admins"}, ("wireguard_operator_groups",)
        if full_path_label.endswith(".inputs.network_id"):
            return {"vpcnetwork-1"}, ("project_networks",)
        if full_path_label.endswith(".inputs.subnet_id"):
            return {"vpcsubnet-1"}, ("project_subnets",)
        if full_path_label.endswith(".inputs.platform"):
            return {"cpu-d3"}, ("compute_platforms",)
        if full_path_label.endswith(".inputs.preset"):
            return {"4vcpu-16gb"}, ("compute_platform_presets",)
        return set(), ()

    monkeypatch.setattr(cli_module, "_resolve_dynamic_field_choices", _fake_dynamic_choices)
    monkeypatch.setattr(cli_module, "_provider_allowed_values_for_field", _fake_allowed_values)

    result = _component_add(
        config_path,
        "wireguard-gw",
        input_text=f"{resource_name}\ny\ny\n" + "\n" * 40,
    )

    assert result.exit_code == 0, result.output
    assert "Wizard stopped" not in result.output
    assert "infra.components[0].inputs.preset" in result.output
    assert result.output.count("WireGuard VPN gateway name for new infra:wireguard-gw") == 1
    assert "infra.components[0].inputs.name" not in result.output
    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    wireguard = next(
        item for item in components if isinstance(item, dict) and item.get("id") == "wireguard-gw"
    )
    assert wireguard["instance_id"] == (resource_name or "wireguard-gw")
    assert wireguard["inputs"]["name"] == (resource_name or "wireguard-gw")
    assert wireguard["inputs"]["network_id"] == "vpcnetwork-1"
    assert wireguard["inputs"]["subnet_id"] == "vpcsubnet-1"
    assert wireguard["inputs"]["platform"] == "cpu-d3"
    assert wireguard["inputs"]["preset"] == "4vcpu-16gb"


@pytest.mark.parametrize(
    ("selected_eso", "sync_enabled", "with_wireguard", "sync_answer"),
    [
        (False, None, False, ""),
        (False, None, True, ""),
        (True, None, False, ""),
        (True, True, False, ""),
        (True, False, False, ""),
        (False, None, False, "y"),
        (True, None, False, "n"),
        (True, False, False, "y"),
    ],
)
def test_component_add_mysterybox_interactive_preserves_existing_mk8s_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    selected_eso: bool,
    sync_enabled: bool | None,
    with_wireguard: bool,
    sync_answer: str,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root, "--infra", "mk8s", "--app", "external-secrets" if selected_eso else "none"
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = payload["infra"]["components"]
    mk8s = next(row for row in components if row["id"] == "mk8s")
    mk8s["instance_id"] = "cluster1"
    mk8s.pop("secrets", None)
    if sync_enabled is not None:
        mk8s["secrets"] = {"mysterybox": {"enabled": sync_enabled}}
        if sync_enabled:
            mk8s["secrets"]["mysterybox"]["sync_namespaces"] = ["default"]
            components.append(
                {
                    "id": "mysterybox",
                    "instance_id": "existing-secrets",
                    "enabled": True,
                    "inputs": {
                        "parent_id": "project-456",
                        "secrets": [
                            {
                                "name": "existing",
                                "version_id": "mbsecver-existing",
                                "payload": {"KEY": {"type": "text"}},
                            }
                        ],
                    },
                }
            )
    mk8s_inputs = mk8s.setdefault("inputs", {})
    mk8s_inputs.update(
        {
            "cluster": {"cluster_name": "cluster1"},
            "node_groups": {
                "worker": {
                    "node_count": 1,
                    "gpu": False,
                    "platform": "cpu-d3",
                    "preset": "4vcpu-16gb",
                }
            },
        }
    )
    for chart in payload.get("apps", {}).get("charts", []):
        if isinstance(chart, dict) and chart.get("instance_id") == "mk8s":
            chart["instance_id"] = "cluster1"
    for target in cluster_rows(payload):
        if isinstance(target, dict) and target.get("instance_id") == "mk8s":
            target["instance_id"] = "cluster1"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    secret_type = "list(object({ name = string payload = map(object({ type = string })) }))"
    monkeypatch.setattr(
        cli_module,
        "module_variables",
        lambda source: (
            (
                SimpleNamespace(
                    name="secrets",
                    required=True,
                    type_hint=secret_type,
                    has_default=False,
                    default=None,
                ),
            )
            if "mysterybox" in source
            else ()
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "module_required_variables",
        lambda source: ("secrets",) if "mysterybox" in source else (),
    )
    if with_wireguard:
        resolve_choices = cli_module._resolve_dynamic_field_choices

        def wireguard_choices(**kwargs):
            if kwargs["full_path_label"].endswith(".access.operator_group_id"):
                return [cli_module.OptionChoice(value="group-admins", label="Admin group")]
            if kwargs["full_path_label"].endswith(".inputs.platform"):
                return [cli_module.OptionChoice(value="cpu-d3", label="CPU")]
            if kwargs["full_path_label"].endswith(".inputs.preset"):
                return [cli_module.OptionChoice(value="4vcpu-16gb", label="CPU preset")]
            return resolve_choices(**kwargs)

        monkeypatch.setattr(cli_module, "_resolve_dynamic_field_choices", wireguard_choices)
        prompt = cli_module.typer.prompt

        def wireguard_prompt(message, **kwargs):
            if message.startswith("infra.components[2]."):
                return kwargs.get("default", "")
            return prompt(message, **kwargs)

        monkeypatch.setattr(cli_module.typer, "prompt", wireguard_prompt)
        monkeypatch.setattr(
            "nebius_cxcli.wizard_defaults.prompt_wireguard_input",
            lambda _field, current, *_args: (current, False),
        )
    syncing = sync_answer == "y" or (
        sync_answer == "" and selected_eso and sync_enabled is not False
    )
    secrets = [
        {
            "name": "app-runtime",
            "version_id": "n/a",
            "payload": {
                "MESSAGE": {"type": "text"},
                "COLOR": {"type": "text"},
            },
        }
    ]
    result = _component_add(
        config_path,
        "mysterybox@mysterybox" if sync_enabled else "mysterybox",
        *(["wireguard-gw"] if with_wireguard else []),
        input_text=(
            ("wg\n" if with_wireguard else "")
            + "y\ny\n"
            + sync_answer
            + "\n"
            + ("y\n" if syncing and not selected_eso else "")
            + ("\n" if syncing else "")
            + "app-runtime\n"
            + ("\n\n" if syncing else "")
            + "message\n\ncolor\n\n\n\n\nn\n"
        ),
    )

    assert result.exit_code == 0, result.output
    assert "Sync SecretBox secrets to Kubernetes secrets using ESO?" in result.output
    assert result.output.index("Sync SecretBox secrets") < result.output.index(
        "MysteryBox Secret name"
    )
    assert "Invalid value" not in result.output
    assert ("Kubernetes Secret name for app-runtime" in result.output) is syncing
    assert ("ESO version policy for app-runtime" in result.output) is syncing
    assert ("configured to sync" in result.output) is syncing
    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    infra_ids = {
        row["id"]
        for row in refreshed.get("infra", {}).get("components", [])
        if isinstance(row, dict)
    }
    assert {"mk8s", "mysterybox"} <= infra_ids
    assert any(
        row.get("id") == "external-secrets" and row.get("enabled")
        for row in refreshed.get("apps", {}).get("charts", [])
    ) is (selected_eso or syncing)
    if syncing:
        secrets[0].update(
            kubernetes_secret_name="app-runtime", eso_version_policy="auto-primary-version-pinning"
        )
    mysterybox = next(
        row for row in refreshed["infra"]["components"] if row["instance_id"] == "mysterybox"
    )
    assert mysterybox["inputs"]["secrets"] == secrets
    if with_wireguard:
        assert "wireguard-gw" in infra_ids
        assert any(
            row["id"] == "mysterybox" and row["inputs"].get("create_initial_versions") is False
            for row in refreshed["infra"]["components"]
        )
    assert cluster_rows(refreshed)[0]["secrets"]["mysterybox"]["enabled"] is syncing
    if syncing:
        assert cluster_rows(refreshed)[0]["secrets"]["mysterybox"]["sync_namespaces"] == ["default"]
    if syncing and not selected_eso:
        assert "--- Apps wizard section ---" in result.output
        assert "Added apps components:" in result.output
        assert "external-secrets@cluster1" in result.output.split("Added apps components:")[-1]


@pytest.mark.parametrize("via_create", [False, True])
def test_component_add_noninteractive_adds_app_chart_and_preserves_existing_values(
    tmp_path: Path,
    via_create: bool,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    gateway_row = next(
        row
        for row in charts
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "gateway-helm"
    )
    gateway_row["namespace"] = "edge"
    gateway_row["release-name"] = "edge-gateway"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    result = (
        runner.invoke(
            app,
            [
                "create",
                str(config_path),
                "--app",
                "n8n@mk8s",
                "--no-interactive",
                "--no-validate-sources",
            ],
        )
        if via_create
        else _component_add(config_path, "n8n", "--no-interactive")
    )
    assert result.exit_code == 0, result.output
    assert "Added apps components: n8n@mk8s" in result.output
    assert "Added infra components:" not in result.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    refreshed_charts = refreshed.get("apps", {}).get("charts", [])
    assert isinstance(refreshed_charts, list)
    gateway_refreshed = next(
        row
        for row in refreshed_charts
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "gateway-helm"
    )
    n8n_row = next(
        row
        for row in refreshed_charts
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "n8n"
    )
    assert gateway_refreshed["namespace"] == "edge"
    assert gateway_refreshed["release-name"] == "edge-gateway"
    assert n8n_row["enabled"] is True


@pytest.mark.parametrize("via_create", [False, True])
def test_component_add_app_release_overrides_apply_to_added_chart(
    tmp_path: Path, via_create: bool
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    flags = [
        "--no-interactive",
        "--app-namespace",
        "n8n=automation",
        "--app-releasename",
        "n8n=workflow-core",
        "--app-version",
        "n8n=1.2.3-test.1",
    ]
    result = (
        runner.invoke(
            app, ["create", str(config_path), "--app", "n8n@mk8s", "--no-validate-sources", *flags]
        )
        if via_create
        else _component_add(config_path, "n8n", *flags)
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    n8n_row = next(row for row in charts if isinstance(row, dict) and row.get("id") == "n8n")
    assert n8n_row["namespace"] == "automation"
    assert n8n_row["release-name"] == "workflow-core"
    assert n8n_row["version"] == "1.2.3-test.1"


def test_component_add_app_release_overrides_apply_to_each_added_target(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    add_cluster = _component_add(config_path, "mk8s@mk8s-2", "--no-interactive")
    assert add_cluster.exit_code == 0, add_cluster.output

    result = _component_add(
        config_path,
        "n8n@mk8s",
        "n8n@mk8s-2",
        "--no-interactive",
        "--app-version",
        "n8n=1.2.3-test.1",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    n8n_rows = [row for row in charts if isinstance(row, dict) and row.get("id") == "n8n"]
    assert {(row.get("instance_id"), row.get("version")) for row in n8n_rows} == {
        ("mk8s", "1.2.3-test.1"),
        ("mk8s-2", "1.2.3-test.1"),
    }


@pytest.mark.parametrize("via_create", [False, True])
def test_component_add_app_version_override_validates_requested_chart_before_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    via_create: bool,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert created.exit_code == 0, created.output

    monkeypatch.setattr(cli_module, "_validate_component_sources_or_raise", lambda **_kwargs: None)

    def _chart_issues(
        *,
        chart_name: str,
        chart_repo: str,
        chart_version: str,
        chart_meta_cache=None,
    ) -> tuple[str, ...]:
        _ = chart_name, chart_repo, chart_meta_cache
        if chart_version == "9.9.9-test.9":
            return ("could not be resolved by helm (n8n): not found",)
        return ()

    monkeypatch.setattr(cli_module, "_resolve_helm_chart_validation_issues", _chart_issues)

    config_path = _project_config_path(deployments_root)
    original_config = config_path.read_text(encoding="utf-8")
    result = runner.invoke(
        app,
        [
            *(
                ["create", str(config_path), "--app", "n8n@mk8s"]
                if via_create
                else ["component", "add", "n8n", "--config", str(config_path)]
            ),
            "--no-interactive",
            "--validate-sources",
            "--app-version",
            "n8n=9.9.9-test.9",
        ],
    )

    assert result.exit_code == 1, result.output
    assert "Requested app chart version validation failed" in result.output
    assert "apps.charts[n8n@mk8s]" in result.output
    assert "9.9.9-test.9" in result.output
    assert config_path.read_text(encoding="utf-8") == original_config


def test_component_add_wizard_prompts_for_chart_version_before_full_app_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "none",
    )
    assert created.exit_code == 0, created.output

    def _wizard_phase(label: str, *, default: bool = True, allow_back: bool = False) -> bool:
        _ = default, allow_back
        return label == "Add selected components to config.yaml now?"

    monkeypatch.setattr(cli_module, "_wizard_continue_phase", _wizard_phase)

    prompted_paths: list[str] = []

    def _prompt_scalar(path_label: str, current: object, **_kwargs) -> tuple[object, bool]:
        prompted_paths.append(path_label)
        if path_label.endswith(".version"):
            return "1.2.3-test.1", False
        return current, False

    monkeypatch.setattr(cli_module, "_prompt_scalar_override", _prompt_scalar)

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "n8n")

    assert result.exit_code == 0, result.output
    assert prompted_paths == ["apps.charts[1].version"]
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    n8n_row = next(row for row in charts if isinstance(row, dict) and row.get("id") == "n8n")
    assert n8n_row["version"] == "1.2.3-test.1"


def test_component_add_reuses_noninteractive_scope_validation_for_existing_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert created.exit_code == 0, created.output

    captured: list[tuple[str, str, bool]] = []

    def _record_scope_validation(
        *,
        tenant_id: str,
        project_id: str,
        interactive: bool,
        provider_lookup,
    ):
        _ = provider_lookup
        captured.append((tenant_id, project_id, interactive))
        return tenant_id, project_id

    monkeypatch.setattr(
        "nebius_cxcli.cli._validate_tenant_project_ids_or_prompt",
        _record_scope_validation,
    )

    config_path = _project_config_path(deployments_root)
    result = _component_add(config_path, "managed-postgresql", "--no-interactive")
    assert result.exit_code == 0, result.output
    assert captured == [("tenant-123", "project-456", False)]


def test_component_remove_blocks_chart_dependency_breakage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
        "--app",
        "n8n",
    )
    assert created.exit_code == 0, created.output

    def _fake_chart_metadata(
        *,
        chart_name_or_ref: str,
        chart_repo: str,
        chart_version: str,
        cache=None,
    ):
        _ = (chart_repo, chart_version, cache)
        if chart_name_or_ref == "n8n":
            return chart_name_or_ref, None, {"gateway-helm"}, None
        return chart_name_or_ref, None, set(), None

    monkeypatch.setattr("nebius_cxcli.cli._helm_chart_metadata", _fake_chart_metadata)

    config_path = _project_config_path(deployments_root)
    result = _component_remove(config_path, "gateway-helm", "--no-interactive")
    assert result.exit_code == 1, result.output
    assert "app chart dependency requires 'apps:gateway-helm'" in result.output


def test_component_remove_noninteractive_removes_app_chart_when_no_dependency_breakage(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(
        deployments_root,
        "--infra",
        "mk8s",
        "--app",
        "gateway-helm",
    )
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    result = _component_remove(config_path, "gateway-helm", "--no-interactive")
    assert result.exit_code == 0, result.output
    assert "Removed apps components: gateway-helm@mk8s" in result.output
    normalized_output = " ".join(result.output.split())
    assert (
        "Only config.yaml was updated. Existing generated/ artifacts and live resources are "
        "unchanged until you run render and then deploy/destroy as needed."
    ) in normalized_output
    config_arg = shlex.quote(str(config_path.resolve()))
    lines = result.output.splitlines()
    assert "Next steps:" in lines
    assert f"nebius-cxcli validate {config_arg}" in lines
    assert f"nebius-cxcli render {config_arg}" in lines

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = refreshed.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    assert all(
        not (isinstance(row, dict) and str(row.get("id", "")).strip().lower() == "gateway-helm")
        for row in charts
    )

    repeat = _component_remove(config_path, "gateway-helm", "--no-interactive")
    assert repeat.exit_code == 0, repeat.output
    assert "Skipped already-absent component: gateway-helm" in repeat.output
    assert "No components selected for remove." in repeat.output
    repeat_lines = repeat.output.splitlines()
    assert "Next steps:" in repeat_lines
    assert f"nebius-cxcli validate {config_arg}" in repeat_lines


def test_component_remove_requires_row_id_when_multiple_instances_match(
    tmp_path: Path,
) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    created = _create_non_interactive(deployments_root, "--infra", "mk8s")
    assert created.exit_code == 0, created.output

    config_path = _project_config_path(deployments_root)
    assert _component_add(config_path, "managed-postgresql", "--no-interactive").exit_code == 0
    assert (
        _component_add(
            config_path,
            "managed-postgresql@analytics-pg",
            "--no-interactive",
        ).exit_code
        == 0
    )

    ambiguous = _component_remove(config_path, "managed-postgresql", "--no-interactive")
    assert ambiguous.exit_code == 1, ambiguous.output
    normalized_output = " ".join(ambiguous.output.split())
    assert "matches multiple enabled instances" in normalized_output
    assert "Available rows:" in normalized_output

    targeted = _component_remove(config_path, "analytics-pg", "--no-interactive")
    assert targeted.exit_code == 0, targeted.output
    assert "managed-postgresql@analytics-pg" in targeted.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    components = refreshed.get("infra", {}).get("components", [])
    assert isinstance(components, list)
    remaining_instance_ids = [
        str(row.get("instance_id"))
        for row in components
        if isinstance(row, dict) and str(row.get("id", "")).strip() == "managed-postgresql"
    ]
    assert remaining_instance_ids == ["managed-postgresql"]


def test_create_force_does_not_reuse_existing_chart_overrides(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)

    first = _create_non_interactive(deployments_root, "--infra", "mk8s", "--app", "n8n")
    assert first.exit_code == 0, first.output

    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    charts = payload.get("apps", {}).get("charts", [])
    assert isinstance(charts, list)
    original_repo = ""
    for row in charts:
        if not isinstance(row, dict):
            continue
        if str(row.get("id", "")).strip().lower() != "n8n":
            continue
        original_repo = str(row.get("repo", "")).strip()
        row["repo"] = "https://example.invalid/custom-charts"
        break
    assert original_repo
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    second = _create_non_interactive(
        deployments_root,
        "--force",
        "--infra",
        "mk8s",
        "--app",
        "n8n",
    )
    assert second.exit_code == 0, second.output

    refreshed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    refreshed_charts = refreshed.get("apps", {}).get("charts", [])
    assert isinstance(refreshed_charts, list)
    n8n_row = next(
        row
        for row in refreshed_charts
        if isinstance(row, dict) and str(row.get("id", "")).strip().lower() == "n8n"
    )
    assert str(n8n_row.get("repo", "")).strip() == original_repo


def test_bootstrap_ci_writes_workflow_in_repo_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert bootstrap.exit_code == 0, bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    assert workflow.exists()

    content = workflow.read_text(encoding="utf-8")
    assert "defaults:" in content
    assert "shell: bash" in content
    # setup-python's pip cache needs a requirements or pyproject file, which a
    # customer deployments repository does not have; the step fails with it.
    assert "cache: pip" not in content
    assert "workflow_dispatch:" in content
    assert "has_changes" in content
    assert 'NEBIUS_CXCLI_PYTHON_VERSION: "3.12"' in content
    assert "Install kubectl" in content
    # A fresh runner has no ~/.local/bin; the install step must create it.
    assert content.index('mkdir -p "${HOME}/.local/bin"') < content.index(
        'install -m 0755 "${tmpdir}/kubectl"'
    )
    assert "https://dl.k8s.io/release/stable.txt" in content
    assert 'echo "${HOME}/.local/bin" >> "$GITHUB_PATH"' in content
    assert "kubectl version --client=true" in content
    assert "azure/setup-kubectl@v4" not in content
    assert 'echo "NEBIUS_SA_ID=${NEBIUS_SA_ID}"' in content
    assert 'echo "NEBIUS_AUTH_PUBLIC_KEY_ID=${NEBIUS_AUTH_PUBLIC_KEY_ID}"' in content
    assert 'echo "NEBIUS_AUTH_PRIVATE_KEY_FILE=${KEY_PATH}"' in content
    assert (
        'echo "NEBIUS_CXCLI_RUNTIME_AUTH_PROJECT_ID=${NEBIUS_CXCLI_RUNTIME_AUTH_PROJECT_ID}"'
        in content
    )
    assert "NEBIUS_DISCOVER_TARGET: customer/deployments-root" in content
    assert "customer/deployments-root" in content
    assert 'if [[ "${GITHUB_EVENT_NAME}" == "workflow_dispatch" ]]; then' in content
    assert (
        'nebius-cxcli discover --all "${{ env.NEBIUS_DISCOVER_TARGET }}" > discover.json' in content
    )
    assert "name: ${{ matrix.github_environment }}" in content
    assert "**/customer/deployments-root/*/*/generated/**" in content
    assert "**/customer/deployments-root/**/config.yaml" not in content
    # Flux's own bootstrap commits must not start a deployment run.
    assert (
        content.count(
            '- "!**/customer/deployments-root/*/*/generated/flux/targets/*/flux-system/**"'
        )
        == 2
    )
    # cxcli is installed from a sparse clone, not a whole-repository pip Git install.
    assert 'pip install "git+' not in content
    assert content.count('git -C "$src" sparse-checkout set services/nebius-cxcli') == 3
    assert content.count('git -C "$src" checkout --quiet "$NEBIUS_CXCLI_REF"') == 3
    assert "Validate source contract changes" not in content
    assert 'nebius-cxcli validate-generated --portable "${{ matrix.generated }}"' in content
    assert "Restore generated Terraform inputs" not in content
    assert "generated manifest is missing render.terraform_tfvars" not in content
    assert "print(f\"discovery={json.dumps(payload, separators=(',', ':'))}\")" in content
    assert "Install Nebius CLI" not in content
    assert "curl -sSL https://storage.eu-north1.nebius.cloud/cli/install.sh | bash" not in content
    assert "NEBIUS_API_ENDPOINT" not in content
    assert "Inventory outputs" not in content
    assert "Bootstrap/reconcile Flux" not in content
    assert 'nebius-cxcli deploy "${{ matrix.config }}"' in content
    assert "cancel-in-progress: false" in content
    assert 'nebius-cxcli flux bootstrap "${{ matrix.generated }}"' not in content
    assert 'nebius-cxcli deploy "${{ matrix.generated }}"' not in content
    assert "Send deploy report email" in content
    assert "vars.SMTP_HOST != ''" not in content
    assert "SMTP_HOST: ${{ vars.SMTP_HOST }}" in content
    assert "SMTP_USERNAME: ${{ secrets.SMTP_USERNAME }}" in content
    assert 'nebius-cxcli email "${{ matrix.config }}"' in content
    assert 'nebius-cxcli email "${{ matrix.generated }}"' not in content
    assert (
        f"NEBIUS_CXCLI_REF: ${{{{ vars.NEBIUS_CXCLI_REF || '{cli_module.default_cli_ref()}' }}}}"
        in content
    )


def test_bootstrap_ci_repo_root_deployments_uses_clean_generated_glob(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    create_result = _create_non_interactive(repo_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(repo_root)
    bootstrap = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert bootstrap.exit_code == 0, bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    content = workflow.read_text(encoding="utf-8")

    assert "NEBIUS_DISCOVER_TARGET: ." in content
    assert '- "*/*/generated/**"' in content
    assert "**/./*/*/generated/**" not in content


def test_bootstrap_ci_is_idempotent_without_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    first = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert first.exit_code == 0, first.output
    assert "Created:" in first.output

    second = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert second.exit_code == 0, second.output
    assert "Workflow already aligned:" in second.output
    assert "Canonical Nebius auth secrets synced: 1 secret(s)" in second.output


def test_bootstrap_ci_reconciles_workflow_drift_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    first = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert first.exit_code == 0, first.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    workflow.write_text("name: Drifted Customer Workflow\n", encoding="utf-8")

    second = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert second.exit_code == 0, second.output
    assert "Updated:" in second.output
    content = workflow.read_text(encoding="utf-8")
    assert "name: Nebius Deployments" in content
    assert "name: Drifted Customer Workflow" not in content


def test_bootstrap_ci_recreates_deployments_gitignore_in_git_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    gitignore_path = deployments_root / ".gitignore"
    gitignore_path.unlink()
    assert not gitignore_path.exists()

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert bootstrap.exit_code == 0, bootstrap.output
    assert "Ensured deployments .gitignore:" in bootstrap.output
    assert gitignore_path.exists()

    content = gitignore_path.read_text(encoding="utf-8")
    assert "Managed by `nebius-cxcli`" in content
    assert "Keep config.yaml and generated/nebius-cxcli-manifest.json versioned" in content
    assert "tfvars duplicates recreated from the generated manifest" in content
    assert "*/*/wireguard-clients/" in content
    assert "*/*/generated/ssh_known_hosts" in content
    assert "*/*/generated/infra/.terraform/" in content
    assert "*/*/generated/infra/crash.*.log" in content
    assert "*/*/generated/infra/terraform.auto.tfvars.json" in content
    assert ".coverage" not in content
    assert "*.tgz" not in content


def test_bootstrap_ci_rejects_config_under_nested_deployments_root_with_managed_parent_gitignore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployment-examples"
    nested_root = deployments_root / "post-sales"
    nested_root.mkdir(parents=True, exist_ok=True)
    create_nested = _create_non_interactive(nested_root)
    assert create_nested.exit_code == 0, create_nested.output

    deployments_root.mkdir(parents=True, exist_ok=True)
    create_root = _create_non_interactive(deployments_root)
    assert create_root.exit_code == 0, create_root.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(nested_root)
    result = runner.invoke(app, ["bootstrap-ci", str(config_path)])

    assert result.exit_code == 1, result.output
    assert "nested under existing cxcli-managed deployments root" in " ".join(result.output.split())
    assert not (repo_root / ".github" / "workflows" / "nebius-deployments.yml").exists()


def test_bootstrap_ci_cli_ref_overrides_generated_workflow_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(
        app,
        [
            "bootstrap-ci",
            str(config_path),
            "--cli-ref",
            "feature/test-portable-catalog",
        ],
    )
    assert bootstrap.exit_code == 0, bootstrap.output
    assert "Workflow CLI ref: feature/test-portable-catalog" in bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    content = workflow.read_text(encoding="utf-8")
    assert (
        "NEBIUS_CXCLI_REF: ${{ vars.NEBIUS_CXCLI_REF || 'feature/test-portable-catalog' }}"
        in content
    )


def test_bootstrap_ci_uses_release_tag_default_for_stable_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    monkeypatch.setattr(templates_module, "__version__", "1.2.3")
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert bootstrap.exit_code == 0, bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    content = workflow.read_text(encoding="utf-8")
    assert "NEBIUS_CXCLI_REF: ${{ vars.NEBIUS_CXCLI_REF || 'nebius-cxcli-v1.2.3' }}" in content


def test_bootstrap_ci_fails_before_writing_workflow_when_repo_unresolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(app, ["bootstrap-ci", str(config_path)])
    assert bootstrap.exit_code == 1, bootstrap.output
    assert "Failed to resolve git origin remote under" in bootstrap.output
    assert "Set --github-repo" in bootstrap.output
    assert "owner/repo" in bootstrap.output
    assert "explicitly." in bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    assert not workflow.exists()


def test_bootstrap_ci_accepts_explicit_github_repo_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)

    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    bootstrap = runner.invoke(
        app,
        [
            "bootstrap-ci",
            str(config_path),
            "--github-repo",
            "owner/repo",
        ],
    )
    assert bootstrap.exit_code == 0, bootstrap.output
    assert "GitHub repository: owner/repo" in bootstrap.output

    workflow = repo_root / ".github" / "workflows" / "nebius-deployments.yml"
    assert workflow.exists()


def test_bootstrap_ci_accepts_github_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _mock_bootstrap_ci_github_sync(monkeypatch)

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "bootstrap-ci",
            str(config_path),
            "--github-repo",
            "owner/repo",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "GitHub repository: owner/repo" in result.output


def test_bootstrap_ci_requires_github_token_for_email_reconcile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "bootstrap-ci",
            str(config_path),
            "--github-repo",
            "owner/repo",
        ],
    )
    assert result.exit_code == 1
    assert "GitHub bootstrap reconciliation requires a GitHub token." in result.output


def _enable_project_email(deployments_root: Path) -> None:
    config_path = _project_config_path(deployments_root)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["client_info"]["notifications"] = {
        "email_enabled": True,
        "email": "ops@example.com",
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def test_bootstrap_ci_withholds_local_smtp_settings_when_project_email_is_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)
    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output

    _mock_bootstrap_ci_github_sync(monkeypatch, github_token="token-123")
    monkeypatch.setattr(
        cli_module,
        "_load_local_email_settings",
        lambda *args, **kwargs: pytest.fail("local SMTP settings must not be read"),
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        cli_module,
        "_sync_github_email_settings",
        lambda *, repo_slug, github_environment, github_token, settings: (
            captured.update({"settings": settings})
            or cli_module.GitHubEmailSyncResult(
                updated_vars=[],
                updated_secrets=[],
                removed_vars=["SMTP_HOST"],
                removed_secrets=["SMTP_PASSWORD"],
            )
        ),
    )

    result = runner.invoke(app, ["bootstrap-ci", str(_project_config_path(deployments_root))])

    assert result.exit_code == 0, result.output
    assert captured["settings"] == EmailSettings()
    flat = " ".join(result.output.split())
    assert "Deploy report email is disabled in config.yaml" in flat
    assert "cleared GitHub email settings: 1 environment variable(s), 1 secret(s)" in flat


def test_bootstrap_ci_syncs_local_email_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _enable_project_email(deployments_root)

    _mock_bootstrap_ci_github_sync(monkeypatch, github_token="token-123")
    monkeypatch.setattr(
        cli_module,
        "_load_local_email_settings",
        lambda *args, **kwargs: EmailSettings(
            host="smtp.example.com",
            port=587,
            starttls=True,
            from_addr="deployments@example.com",
            username="mailer",
            password="secret",
        ),
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        cli_module,
        "_sync_github_email_settings",
        lambda *, repo_slug, github_environment, github_token, settings: (
            captured.update(
                {
                    "repo_slug": repo_slug,
                    "github_environment": github_environment,
                    "github_token": github_token,
                    "settings": settings,
                }
            )
            or cli_module.GitHubEmailSyncResult(
                updated_vars=["SMTP_HOST", "SMTP_PORT", "SMTP_STARTTLS", "SMTP_FROM"],
                updated_secrets=["SMTP_USERNAME", "SMTP_PASSWORD"],
                removed_vars=[],
                removed_secrets=[],
            )
        ),
    )

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(
        app,
        [
            "bootstrap-ci",
            str(config_path),
            "--github-repo",
            "owner/repo",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Email settings synced: 4 environment variable(s), 2 secret(s)" in result.output
    assert captured["repo_slug"] == "owner/repo"
    assert captured["github_environment"] == "client-a-project-456"
    assert captured["github_token"] == "token-123"
    assert captured["settings"] == EmailSettings(
        host="smtp.example.com",
        port=587,
        starttls=True,
        from_addr="deployments@example.com",
        username="mailer",
        password="secret",
    )


def test_bootstrap_ci_reports_skipped_email_sync_when_local_email_enabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _enable_project_email(deployments_root)
    _mock_bootstrap_ci_github_sync(
        monkeypatch,
        email_sync_result=cli_module.GitHubEmailSyncResult(
            updated_vars=["SMTP_HOST", "SMTP_PORT", "SMTP_STARTTLS"],
            updated_secrets=[],
            removed_vars=[],
            removed_secrets=[],
        ),
    )

    monkeypatch.setattr(
        cli_module,
        "_load_local_email_settings",
        lambda *args, **kwargs: EmailSettings(host="smtp.example.com", port=587),
    )

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(app, ["bootstrap-ci", str(config_path)])

    assert result.exit_code == 0, result.output
    assert "Email settings synced: 3 environment variable(s), 0 secret(s)" in result.output
    assert "Canonical Nebius auth secrets synced: 1 secret(s)" in result.output


def test_bootstrap_ci_clears_github_email_settings_when_local_email_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = tmp_path / "customer-repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "customer" / "deployments-root"
    deployments_root.mkdir(parents=True, exist_ok=True)
    create_result = _create_non_interactive(deployments_root)
    assert create_result.exit_code == 0, create_result.output
    _enable_project_email(deployments_root)

    _mock_bootstrap_ci_github_sync(
        monkeypatch,
        email_sync_result=cli_module.GitHubEmailSyncResult(
            updated_vars=[],
            updated_secrets=[],
            removed_vars=["SMTP_HOST", "SMTP_PORT", "SMTP_STARTTLS", "SMTP_FROM"],
            removed_secrets=["SMTP_USERNAME", "SMTP_PASSWORD"],
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "_load_local_email_settings",
        lambda *args, **kwargs: EmailSettings(),
    )

    config_path = _project_config_path(deployments_root)
    result = runner.invoke(app, ["bootstrap-ci", str(config_path)])

    assert result.exit_code == 0, result.output
    assert "cleared GitHub email settings: 4 environment variable(s), 2 secret(s)" in " ".join(
        result.output.split()
    )


def test_sync_github_email_settings_reconciles_upserts_and_deletes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    deleted_vars: list[str] = []
    deleted_secrets: list[str] = []

    monkeypatch.setattr(
        cli_module,
        "ensure_github_environment",
        lambda *, repo_slug, token, environment_name: captured.update(
            {
                "ensure": (repo_slug, token, environment_name),
            }
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "upsert_environment_variables",
        lambda *, repo_slug, token, environment_name, variables: (
            captured.update({"vars": variables}) or list(variables)
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "upsert_environment_secrets",
        lambda *, repo_slug, token, environment_name, secrets: (
            captured.update({"secrets": secrets}) or list(secrets)
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "delete_environment_variable",
        lambda *, repo_slug, token, environment_name, variable_name: (
            deleted_vars.append(variable_name) or True
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "delete_environment_secret",
        lambda *, repo_slug, token, environment_name, secret_name: (
            deleted_secrets.append(secret_name) or True
        ),
    )

    result = cli_module._sync_github_email_settings(
        repo_slug="owner/repo",
        github_environment="client-a-project-456",
        github_token="gh-token",
        settings=EmailSettings(
            host="smtp.example.com",
            port=587,
            starttls=True,
            from_addr="",
            username="mailer",
            password="secret",
        ),
    )

    assert result == cli_module.GitHubEmailSyncResult(
        updated_vars=["SMTP_HOST", "SMTP_PORT", "SMTP_STARTTLS"],
        updated_secrets=["SMTP_USERNAME", "SMTP_PASSWORD"],
        removed_vars=["SMTP_FROM"],
        removed_secrets=[],
    )
    assert captured["vars"] == {
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_STARTTLS": "true",
    }
    assert captured["secrets"] == {
        "SMTP_USERNAME": "mailer",
        "SMTP_PASSWORD": "secret",
    }
    assert deleted_vars == ["SMTP_FROM"]
    assert deleted_secrets == []


def test_auth_rejects_github_flags_when_no_bootstrap_ci() -> None:
    result = runner.invoke(
        app,
        [
            "auth",
            "--project-id",
            "project-456",
            "--github-repo",
            "owner/repo",
        ],
    )
    assert result.exit_code == 1
    assert (
        "--github-repo and --github-token-env are valid only with --bootstrap-ci" in result.output
    )


def test_discover_accepts_non_git_directory(tmp_path: Path) -> None:
    deployments_root = tmp_path / "deployments"
    config_path = _project_config_path(deployments_root)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(_discover_config_payload(), encoding="utf-8")

    result = runner.invoke(app, ["discover", str(deployments_root), "--all"])
    assert result.exit_code == 0, result.output

    payload = json.loads(result.stdout)
    assert payload == {
        "include": [
            {
                "config": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/config.yaml"
                ),
                "generated": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/generated"
                ),
                "config_changed": False,
                "generated_changed": False,
                "github_environment": "client-a-project-456",
            }
        ]
    }


def test_discover_in_git_repo_outputs_repo_relative_paths(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    config_path = _project_config_path(deployments_root)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(_discover_config_payload(), encoding="utf-8")

    result = runner.invoke(app, ["discover", str(deployments_root), "--all"])
    assert result.exit_code == 0, result.output

    payload = json.loads(result.stdout)
    assert payload == {
        "include": [
            {
                "config": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/config.yaml"
                ),
                "generated": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/generated"
                ),
                "config_changed": False,
                "generated_changed": False,
                "github_environment": "client-a-project-456",
            }
        ]
    }


def test_discover_accepts_repo_root_deployment_scope(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    config_path = _project_config_path(repo_root)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(_discover_config_payload(), encoding="utf-8")

    result = runner.invoke(app, ["discover", str(repo_root), "--all"])
    assert result.exit_code == 0, result.output

    payload = json.loads(result.stdout)
    assert payload == {
        "include": [
            {
                "config": f"{_tenant_folder_name()}/{_project_folder_name()}/config.yaml",
                "generated": f"{_tenant_folder_name()}/{_project_folder_name()}/generated",
                "config_changed": False,
                "generated_changed": False,
                "github_environment": "client-a-project-456",
            }
        ]
    }


def test_discover_accepts_generated_subdirectory_scope(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    _git_init(repo_root)

    deployments_root = repo_root / "deployments"
    generated_dir = _project_dir(deployments_root) / "generated"
    config_path = generated_dir.parent / "config.yaml"
    generated_dir.mkdir(parents=True, exist_ok=True)
    config_path.write_text(_discover_config_payload(), encoding="utf-8")

    result = runner.invoke(app, ["discover", str(generated_dir), "--all"])
    assert result.exit_code == 0, result.output

    payload = json.loads(result.stdout)
    assert payload == {
        "include": [
            {
                "config": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/config.yaml"
                ),
                "generated": (
                    f"deployments/{_tenant_folder_name()}/{_project_folder_name()}/generated"
                ),
                "config_changed": False,
                "generated_changed": False,
                "github_environment": "client-a-project-456",
            }
        ]
    }


def test_reconcile_observability_gpu_node_labels_uses_catalog_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli_module,
        "observability_gpu_node_label_reconciliation",
        lambda _config: SimpleNamespace(
            enabled=True,
            selector=(("nebius.com/gpu", "true"),),
            labels=(
                ("nvidia.com/gpu.deploy.operands", "true"),
                ("nvidia.com/gpu.deploy.dcgm-exporter", "true"),
                ("nvidia.com/gpu.deploy.operator-validator", "true"),
                ("nvidia.com/gpu.deploy.device-plugin", "false"),
            ),
        ),
    )
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="node/gpu-a labeled\n", stderr="")

    monkeypatch.setattr(cli_module.kubernetes_process, "run", fake_run)

    cli_module._reconcile_observability_gpu_node_labels(
        {
            "infra": {
                "components": [
                    {
                        "id": "mk8s",
                        "instance_id": "mk8s",
                        "enabled": True,
                        "observability": {"enabled": True},
                    }
                ]
            }
        },
        extra_env={"KUBECONFIG": "/tmp/kubeconfig", "NEBIUS_IAM_TOKEN": "token-123"},
    )

    assert len(calls) == 1
    command, kwargs = calls[0]
    assert command == [
        "kubectl",
        "label",
        "nodes",
        "-l",
        "nebius.com/gpu=true",
        "nvidia.com/gpu.deploy.operands=true",
        "nvidia.com/gpu.deploy.dcgm-exporter=true",
        "nvidia.com/gpu.deploy.operator-validator=true",
        "nvidia.com/gpu.deploy.device-plugin=false",
        "--overwrite",
    ]
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["timeout"] == 120
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["KUBECONFIG"] == "/tmp/kubeconfig"
    assert env["NEBIUS_IAM_TOKEN"] == "token-123"


def test_reconcile_observability_gpu_node_labels_noops_without_enabled_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli_module,
        "observability_gpu_node_label_reconciliation",
        lambda _config: SimpleNamespace(enabled=False, selector=(), labels=()),
    )
    monkeypatch.setattr(
        cli_module.kubernetes_process,
        "run",
        lambda *_args, **_kwargs: pytest.fail("kubectl should not be called"),
    )

    cli_module._reconcile_observability_gpu_node_labels(
        {
            "infra": {
                "components": [
                    {
                        "id": "mk8s",
                        "instance_id": "mk8s",
                        "enabled": True,
                        "observability": {"enabled": False},
                    }
                ]
            }
        },
        extra_env={"KUBECONFIG": "/tmp/kubeconfig"},
    )


@pytest.mark.parametrize(
    "profile,network", [("cpu", False), ("gpu", False), ("gpu", True), ("mixed", True)]
)
@pytest.mark.parametrize("interactive", [False, True])
def test_soperator_create_real_creation_preserves_fields_and_frozen_release(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    profile: str,
    network: bool,
    interactive: bool,
    notifier: bool = False,
    root_keys_selected: bool = True,
    wizard_completed: bool = True,
    invalid_source: bool = False,
    verify_render: bool = False,
    reused_roles: tuple[str, ...] = (),
    real_field_wizard: bool = False,
    wizard_input: str = "",
    supplied_root_keys: list[str] | None = None,
    registry: str = "oci://cr.eu-north1.nebius.cloud/soperator",
    mode_answer: str = "\n",
    profile_chain: str | None = None,
    preserved_files: dict[Path, bytes] | None = None,
) -> None:
    from test_ssh_public_keys import _VALID_ED25519_PUBLIC_KEY

    monkeypatch.setenv("HOME", str(tmp_path))
    ssh = tmp_path / ".ssh"
    ssh.mkdir(exist_ok=True)
    (ssh / "id_ed25519.pub").write_text(_VALID_ED25519_PUBLIC_KEY)
    monkeypatch.setattr(cli_module, "_preflight_soperator_install_checks", lambda *_args: None)
    from dataclasses import replace

    snapshot = replace(sample_snapshot(), registry=registry, snapshot_sha256="")
    if profile_chain is not None:
        snapshot = replace(sample_snapshot(release="4.1.11"), registry=registry, snapshot_sha256="")
    source_root = tmp_path / "creation-source"
    umbrella = source_root / snapshot.umbrella.source_path
    umbrella.mkdir(parents=True, exist_ok=True)
    (umbrella / "values.yaml").write_text(
        yaml.safe_dump(
            {
                "observability": {
                    "enabled": True,
                    "publicEndpointEnabled": True,
                    "publicEndpointTokenKind": "secret",
                    "dcgmExporter": {"enabled": True, "values": {"validateToolkit": True}},
                    "vmLogs": {"enabled": True},
                    "vmStack": {"enabled": True, "tsaToken": {"writer": {"enabled": True}}},
                    "opentelemetry": {"enabled": True},
                }
            }
        )
    )
    frozen = SimpleNamespace(
        snapshot=snapshot,
        source=SimpleNamespace(source_dir=str(source_root)),
        source_context=SimpleNamespace(
            source=SimpleNamespace(source_dir=str(source_root)),
            umbrella=snapshot.umbrella,
            charts=snapshot.charts,
        ),
    )
    captured: list[dict] = []
    wizard_calls: list[dict] = []
    wizard_finished = False
    materialize_soperator_defaults = cli_module._materialize_soperator_component_defaults
    run_field_wizard = cli_module._run_component_field_wizard
    continue_phase = cli_module._wizard_continue_phase

    def field_phase(label, **kwargs):
        if label == "Configure upstream Soperator settings now?" or label.startswith("Customize '"):
            return continue_phase(label, **kwargs)
        # Infrastructure defaults are supplied by this offline creation fixture.
        assert label.startswith("Configure '")
        return cli_module._WizardPhaseDecision(False)

    def guarded_materialization(*args, **kwargs):
        if wizard_finished and not wizard_completed:
            pytest.fail("materialization after cancelled install wizard")
        return materialize_soperator_defaults(*args, **kwargs)

    monkeypatch.setattr(
        cli_module, "_materialize_soperator_component_defaults", guarded_materialization
    )
    source = SimpleNamespace(
        release=snapshot.release,
        source=frozen.source,
        umbrella=snapshot.umbrella,
        charts=snapshot.charts,
        chart_oci_url=snapshot.chart_oci_url,
    )
    monkeypatch.setattr(cli_module, "resolve_soperator_source", lambda *_args, **_kwargs: source)
    admissions = []

    def admit(*args, **kwargs):
        assert not interactive or wizard_finished
        admissions.append(kwargs["request"])
        from nebius_cxcli.soperator_adapter import compile_upstream_soperator_values
        from nebius_cxcli.soperator_values import with_source_observability

        compile_upstream_soperator_values(
            with_source_observability(kwargs["request"].values, source), release=snapshot
        )
        return frozen

    monkeypatch.setattr("nebius_cxcli.soperator_release_resolver.freeze_soperator_release", admit)
    monkeypatch.setattr(cli_module, "_validate_component_sources_or_raise", lambda **_kwargs: None)
    monkeypatch.setattr(
        cli_module, "_validate_final_enabled_app_sources_or_raise", lambda **_kwargs: set()
    )
    monkeypatch.setattr(
        cli_module, "_validate_requested_app_chart_versions_or_raise", lambda **_kwargs: None
    )
    monkeypatch.setattr(cli_module, "_run_runtime_validation", lambda **_kwargs: None)
    monkeypatch.setattr(
        cli_module, "_require_vpc_networking_for_noninteractive", lambda **_kwargs: None
    )
    monkeypatch.setattr(cli_module, "_optional_email_or_prompt", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        cli_module,
        "_wizard_continue_phase",
        field_phase
        if real_field_wizard
        else lambda *_args, **_kwargs: pytest.fail("install must not offer component selection"),
    )
    if real_field_wizard:
        monkeypatch.setattr(cli_module, "_is_tty_session", lambda: False)
    monkeypatch.setattr(
        cli_module, "_prompt_soperator_profile", lambda: pytest.fail("duplicate profile prompt")
    )
    for name in (
        "_materialize_singleton_provider_defaults",
        "_materialize_mk8s_image_defaults",
        "_materialize_vm_image_defaults",
    ):
        monkeypatch.setattr(cli_module, name, lambda **_kwargs: None)
    monkeypatch.setattr(
        cli_module, "materialize_compute_boot_disk_defaults", lambda *_args, **_kwargs: None
    )

    apply_profile = cli_module._apply_soperator_profile_to_payload

    def configure(payload: dict, *, profile: str) -> None:
        apply_profile(payload, profile=profile)
        if supplied_root_keys is not None:
            from nebius_cxcli.soperator_values import seed_soperator_values

            seed_soperator_values(
                payload, {"slurmNodes": {"login": {"sshRootPublicKeys": supplied_root_keys}}}
            )
        if invalid_source:
            row = next(row for row in payload["apps"]["charts"] if row["id"] == "soperator")
            row["values"]["volumeSources"] = [{"name": "jail", "emptyDir": {}}]
        mk8s = next(row for row in payload["infra"]["components"] if row["id"] == "mk8s")
        inputs = mk8s["inputs"]
        inputs["cluster"]["cluster_name"] = "configured-cluster"
        gpu_platform = "gpu-h100-sxm"
        gpu_preset = "8gpu-128vcpu-1600gb" if network else "1gpu-16vcpu-200gb"
        inputs.setdefault("node_group_defaults", {}).setdefault("gpu", {}).update(
            platform=gpu_platform, preset=gpu_preset, gpu_stack_source="nebius_image"
        )
        for group in inputs.get("node_groups", {}).values():
            if group.get("gpu"):
                group.update(
                    platform=gpu_platform,
                    preset=gpu_preset,
                    gpu_stack_source="nebius_image",
                )
                if network:
                    group["gpu_cluster_key"] = "workers"
                else:
                    group.pop("gpu_cluster_key", None)
        if network:
            inputs["gpu_clusters"] = {"workers": {"infiniband_fabric": "fabric-test"}}
        else:
            inputs.pop("gpu_clusters", None)

    monkeypatch.setattr(cli_module, "_apply_soperator_profile_to_payload", configure)

    def wizard(**kwargs):
        nonlocal wizard_finished
        wizard_calls.append(kwargs)
        assert kwargs["selected_infra"] == {"mk8s", "sfs"}
        assert kwargs["prompt_app_version_before_app_config"] is False
        assert kwargs["skip_soperator_profile_prompt"] is True
        assert kwargs["soperator_install"] is True
        if real_field_wizard:
            outcome = run_field_wizard(**kwargs)
            wizard_finished = True
            return outcome
        payload = yaml.safe_load(kwargs["config_yaml"])
        row = next(row for row in payload["apps"]["charts"] if row["id"] == "soperator")
        row["values"]["slurmConfig"]["clusterName"] = "configured-slurm"
        if invalid_source:
            row["values"]["volumeSources"] = [{"name": "jail", "emptyDir": {}}]
        sfs = next(item for item in payload["infra"]["components"] if item["id"] == "sfs")
        for role in reused_roles:
            sfs["inputs"]["filesystems"][role]["existing_id"] = f"filesystem-{role}"
        if notifier:
            target_ref = cluster_rows(payload)[0]["instance_id"]
            payload["apps"]["charts"].append(
                {
                    "id": "external-secrets",
                    "instance_id": target_ref,
                    "target_ref": target_ref,
                    "enabled": True,
                    "values": {},
                }
            )
            row["values"]["soperator-notifier"].update(
                enabled=True,
                slack={
                    "mode": "existing-webhook",
                    "webhookSource": "mysterybox",
                    "existingSecret": "soperator-notifier-slack-webhook",
                    "existingSecretKey": "url",
                    "mysterybox": {"secretId": "mbsec-example", "property": "url"},
                },
            )
        if root_keys_selected:
            from nebius_cxcli.soperator_values import seed_soperator_values

            seed_soperator_values(payload, {"slurmNodes": {"login": {"sshRootPublicKeys": []}}})
        wizard_finished = True
        return yaml.safe_dump(payload), root_keys_selected and wizard_completed

    monkeypatch.setattr(cli_module, "_run_component_field_wizard", wizard)
    scaffold = cli_module._scaffold_instance

    def capture(**kwargs):
        captured.append(yaml.safe_load(kwargs["config_yaml"]))
        return scaffold(**kwargs)

    monkeypatch.setattr(cli_module, "_scaffold_instance", capture)
    monkeypatch.setattr(cli_module, "render_command", lambda **_kwargs: None)
    config_path = (
        tmp_path
        / _tenant_folder_name("tenant-123")
        / _project_folder_name("project-456")
        / "config.yaml"
    )
    paths = cli_module.resolve_project_paths(config_path)
    monkeypatch.setattr(cli_module, "_load_deploy_context", lambda _path: (captured[-1], paths, {}))
    args = [
        "soperator",
        "create",
        str(tmp_path),
        "--client-name",
        "example",
        "--tenant-id",
        "tenant-123",
        "--project-id",
        "project-456",
        "--region-id",
        "eu-north1",
        "--profile",
        profile,
        "--release",
        snapshot.release,
    ]
    if verify_render:
        args.append("--fast-deploy" if profile_chain == "fast-dev-test" else "--no-fast-deploy")
    elif interactive:
        # The mandatory mode prompt accepts or overrides this initial selection.
        args.append("--fast-deploy")
    if not interactive:
        args.append("--no-interactive")
    if preserved_files is not None:
        args.append("--force")
    result = runner.invoke(app, args, input=(mode_answer if interactive else "") + wizard_input)
    assert result.output.count("Use fast deploy (Dev/Test only)?") == int(interactive)
    if interactive and (not root_keys_selected or not wizard_completed):
        assert result.exit_code != 0, "Interrupted creation must not publish configuration"
        assert "Soperator installation wizard was not completed" in result.output
        assert not admissions
        assert not captured
        assert not config_path.exists()
        assert not paths.generated_dir.exists()
        assert "Soperator install plan:" not in result.output
        return
    if invalid_source:
        assert result.exit_code != 0
        assert "cannot render" in result.output
        assert "volumeSources collide with adapter-owned names: jail" in result.output
        assert not captured
        assert not config_path.exists()
        assert not paths.generated_dir.exists()
        assert "Soperator install plan:" not in result.output
        return
    if profile == "gpu" and not network and (not interactive or mode_answer == "n\n"):
        assert result.exit_code != 0
        assert "One-GPU workers require deploymentProfile" in result.output
        assert "revise its GPU sizing" in result.output
        assert not captured
        if preserved_files is None:
            assert not config_path.exists()
            assert not paths.generated_dir.exists()
        else:
            assert {
                p: p.read_bytes() for p in config_path.parent.rglob("*") if p.is_file()
            } == preserved_files
        assert "Saved configuration" not in result.output
        return
    assert result.exit_code == 0, result.output
    assert len(admissions) == 1
    assert len(captured) == 1
    payload = yaml.safe_load(config_path.read_text())
    assert {row["id"] for row in payload["infra"]["components"] if row.get("enabled")} == {
        "mk8s",
        "sfs",
    }
    charts = {row["id"]: row for row in payload["apps"]["charts"] if row.get("enabled")}
    assert charts["soperator"]["version"] == snapshot.release
    assert charts["soperator"]["repo"] == snapshot.chart_oci_url("umbrella")
    expected_mode = (
        "fast-dev-test"
        if profile_chain == "fast-dev-test"
        or interactive
        and not verify_render
        and mode_answer != "n\n"
        else "standard"
    )
    assert charts["soperator"]["values"]["deploymentProfile"] == expected_mode
    assert "Saved configuration (not rendered)" in result.output
    assert "/deploymentProfile" in charts["soperator"]["values-explicit-paths"]
    for node in charts["soperator"]["values"]["nodesets"]:
        recorded = charts["soperator"]["worker-defaults"][node["name"]]
        assert recorded["cpu"] == node["slurmd"]["resources"]["cpu"]
        assert recorded["memory"] == node["slurmd"]["resources"]["memory"]
        assert recorded["static"] == node["nodeConfig"]["static"]
    assert not {"grafana", "gateway-helm", "nebius-observability-agent"} & charts.keys()
    assert ("external-secrets" in charts) == notifier
    assert "cert-manager" not in charts
    assert ("nvidia-gpu-operator" in charts) == (profile != "cpu")
    assert ("nvidia-network-operator" in charts) == network
    mounts = {
        row["mountPath"]: row["localPath"]
        for row in charts["soperator"]["values"]["jailPersistentMounts"]
    }
    assert mounts["/opt/soperator-home"] == "/mnt/jail-store/shared/opt/soperator-home"
    if not interactive or real_field_wizard:
        expected_keys = (
            [_VALID_ED25519_PUBLIC_KEY] if supplied_root_keys is None else supplied_root_keys
        )
        assert (
            charts["soperator"]["values"]["slurmNodes"]["login"]["sshRootPublicKeys"]
            == expected_keys
        )
        assert "/slurmNodes/login/sshRootPublicKeys" in charts["soperator"]["values-explicit-paths"]
    assert len(wizard_calls) == int(interactive)
    if interactive and not real_field_wizard:
        assert charts["soperator"]["values"]["slurmNodes"]["login"]["sshRootPublicKeys"] == []
        assert "/slurmNodes/login/sshRootPublicKeys" in charts["soperator"]["values-explicit-paths"]
        assert charts["soperator"]["values"]["slurmConfig"]["clusterName"] == "configured-slurm"
    if real_field_wizard:
        assert "Configure upstream Soperator settings now?" in result.output
        if supplied_root_keys is None:
            assert result.output.count("These keys authorize root on login pods.") == (
                2 if wizard_input.startswith("q\n") else 1
            )
        else:
            assert "These keys authorize root on login pods." not in result.output
    assert "Continue with optional wizard phases" not in result.output
    assert "Selected infra components" not in result.output
    assert "Invalid --app-version" not in result.output
    assert "Soperator configuration:" in result.output
    assert not list(paths.generated_dir.rglob("*.tf"))
    assert not list(paths.generated_dir.rglob("*.yaml"))
    dependency_issues = cli_module._component_dependency_issues_from_payload(payload)
    assert not [issue for issue in dependency_issues if "release.install_after" in issue]
    assert "volumeSources" not in charts["soperator"]["values"]
    if verify_render:
        from nebius_cxcli.config_loader import load_config
        from nebius_cxcli.render import render_project
        from test_render import (
            _freeze_soperator_release_for_render_tests,
            _load_soperator_upstream_values,
        )

        # Only official-source retrieval is stubbed. Exercise saved input through
        # real loading, normalization, adapter compilation and artifact rendering.
        _freeze_soperator_release_for_render_tests.__wrapped__(monkeypatch, tmp_path)
        if profile_chain is not None:
            from nebius_cxcli import flux_render
            from test_soperator_configuration_render import frozen_charts_for

            _, _, checked_source = frozen_charts_for(tmp_path / "checked-profile", snapshot.release)
            freeze = flux_render.freeze_soperator_release
            monkeypatch.setattr(
                flux_render,
                "freeze_soperator_release",
                lambda version, **kwargs: SimpleNamespace(
                    snapshot=freeze(version, **kwargs).snapshot,
                    source=SimpleNamespace(source_dir=str(checked_source)),
                    source_context=SimpleNamespace(
                        source=SimpleNamespace(source_dir=str(checked_source)),
                        umbrella=snapshot.umbrella,
                    ),
                ),
            )
        before = config_path.read_bytes()
        for _ in range(2):
            render_project(load_config(config_path), paths, source_profile=SourceProfile.LOCAL)
            compiled = _load_soperator_upstream_values(paths, "configured-cluster")
            from nebius_cxcli.soperator_deployment_profile import rendered_deployment_profile
            from nebius_cxcli.soperator_release_reconciler import (
                soperator_reconcile_stage_plan_sha256,
            )

            frozen_profile = rendered_deployment_profile(
                SimpleNamespace(flux_dir=cli_module.flux_target_dir(paths, "configured-cluster"))
            )
            assert frozen_profile == expected_mode
            assert soperator_reconcile_stage_plan_sha256(
                strategy="install",
                rendered_graph_sha256="sha256:" + "a" * 64,
                deployment_profile=frozen_profile,
            ) == soperator_reconcile_stage_plan_sha256(
                strategy="install",
                rendered_graph_sha256="sha256:" + "a" * 64,
                deployment_profile=expected_mode,
            )
            slurm = compiled["slurmCluster"]["overrideValues"]
            sources = slurm["volumeSources"]
            by_name = {source["name"]: source for source in sources}
            assert len(by_name) == len(sources)
            assert {
                "jail",
                "controller-spool",
                "jail-rootfs-slot-a",
                "jail-rootfs-slot-b",
            } <= by_name.keys()
            assert by_name["jail"]["persistentVolumeClaim"]["claimName"] == "jail-rootfs-slot-a-pvc"
            assert (
                by_name["controller-spool"]["persistentVolumeClaim"]["claimName"]
                == "controller-spool-pvc"
            )
            assert slurm["slurmNodes"]["login"]["sshRootPublicKeys"] == []
            assert config_path.read_bytes() == before
            sfs = next(
                item
                for item in yaml.safe_load(before)["infra"]["components"]
                if item["id"] == "sfs"
            )
            assert {
                role
                for role, spec in sfs["inputs"]["filesystems"].items()
                if spec.get("existing_id")
            } == set(reused_roles)


def test_soperator_create_saves_interactive_override_of_fast_flag(monkeypatch, tmp_path):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, True, mode_answer="n\n"
    )


@pytest.mark.parametrize("mode", ["standard", "fast-dev-test"])
def test_create_saved_profile_controls_real_render_and_frozen_selection(
    monkeypatch, tmp_path, mode
):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "gpu", True, True, verify_render=True, profile_chain=mode
    )


def test_soperator_create_rejects_interactive_standard_one_gpu_before_save(monkeypatch, tmp_path):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "gpu", False, True, mode_answer="n\n"
    )


def test_rejected_standard_one_gpu_preserves_existing_project_under_force(monkeypatch, tmp_path):
    with monkeypatch.context() as first:
        test_soperator_create_real_creation_preserves_fields_and_frozen_release(
            first, tmp_path, "cpu", False, False
        )
    project = tmp_path / _tenant_folder_name("tenant-123") / _project_folder_name("project-456")
    generated = project / "generated" / "preserved.txt"
    generated.parent.mkdir(exist_ok=True)
    generated.write_text("existing generated artifact\n")
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    with monkeypatch.context() as second:
        test_soperator_create_real_creation_preserves_fields_and_frozen_release(
            second, tmp_path, "gpu", False, False, preserved_files=before
        )


@pytest.mark.parametrize(
    "reused_roles", [(), ("jail",), ("accounting", "controller-spool", "jail")]
)
def test_install_saved_creation_renders_canonical_storage(monkeypatch, tmp_path, reused_roles):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "gpu", True, True, verify_render=True, reused_roles=reused_roles
    )


@pytest.mark.parametrize("interactive", [True, False])
def test_install_compilation_failure_prevents_project_publication(
    monkeypatch, tmp_path, interactive
):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, interactive, invalid_source=True
    )


@pytest.mark.parametrize("profile,network", [("cpu", False), ("gpu", True), ("mixed", True)])
def test_install_default_customization_collects_root_key_before_saving(
    monkeypatch, tmp_path, profile, network
):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch,
        tmp_path,
        profile,
        network,
        True,
        real_field_wizard=True,
        wizard_input="\n\n\n\n",
    )


@pytest.mark.parametrize("wizard_input", ["\nn\n", "q\n\n\n", "\nq\n\n"])
def test_install_root_key_selection_preserves_no_and_back_navigation(
    monkeypatch, tmp_path, wizard_input
):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch,
        tmp_path,
        "cpu",
        False,
        True,
        real_field_wizard=True,
        wizard_input=wizard_input,
    )


@pytest.mark.parametrize("wizard_input", ["qq\n", "\nqq\n"])
def test_install_root_key_selection_quit_does_not_publish(monkeypatch, tmp_path, wizard_input):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch,
        tmp_path,
        "cpu",
        False,
        True,
        real_field_wizard=True,
        wizard_input=wizard_input,
        wizard_completed=False,
    )


@pytest.mark.parametrize("empty", [False, True])
def test_install_skipped_customization_preserves_explicit_root_keys(monkeypatch, tmp_path, empty):
    from test_ssh_public_keys import _VALID_ED25519_PUBLIC_KEY, _VALID_RSA_PUBLIC_KEY

    keys = [] if empty else [_VALID_RSA_PUBLIC_KEY, _VALID_ED25519_PUBLIC_KEY]
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch,
        tmp_path,
        "cpu",
        False,
        True,
        real_field_wizard=True,
        wizard_input="\n",
        supplied_root_keys=keys,
    )


def test_install_does_not_write_or_plan_after_skipping_root_key_selection(monkeypatch, tmp_path):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, True, root_keys_selected=False
    )


def test_install_sfs_cancellation_does_not_publish_complete_defaults(monkeypatch, tmp_path):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, True, wizard_completed=False
    )


def test_install_preserves_user_selected_eso_for_upstream_notifier_configuration(
    monkeypatch, tmp_path
):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, True, notifier=True
    )


@pytest.mark.usefixtures("standard_deployment_choice")
def test_install_full_app_wizard_preserves_frozen_version_and_upstream_fields(monkeypatch, capsys):
    from nebius_cxcli.soperator_adapter import compile_upstream_soperator_values

    release = sample_snapshot()
    entry = cli_module.soperator_install_entry(
        release.release,
        chart_repo="oci://cr.eu-north1.nebius.cloud/soperator/helm-soperator-fluxcd",
    )
    payload = cli_module._starter_component_payload(
        client_name="example",
        tenant_id="tenant-123",
        project_id="project-456",
        region_id="eu-north1",
        email=None,
        selected_infra={"mk8s", "sfs"},
        selected_apps={"soperator"},
        infra_entries=component_entries("infra"),
        app_entries=(entry,),
        soperator_profile="nebius-cpu-v1",
    )
    chart = next(row for row in payload["apps"]["charts"] if row["id"] == "soperator")
    chart["values"]["controllerManager"] = {"replicas": 1}
    prompted = []

    def prompt(path_label, current, **_kwargs):
        prompted.append(path_label)
        if path_label.endswith(".values.slurmNodes.login.sshRootPublicKeys"):
            assert current is None
            return [], False
        return current, False

    monkeypatch.setattr(cli_module, "_prompt_scalar_override", prompt)
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_args, **_kwargs: True)
    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload),
        selected_infra=set(),
        selected_apps={"soperator"},
        infra_entries=(),
        app_entries=(entry,),
        skip_soperator_profile_prompt=True,
        prompt_app_version_before_app_config=False,
        soperator_install=True,
    )
    assert completed
    output = capsys.readouterr().out
    assert "Soperator configuration wizard section" in output
    assert "Apps wizard section" not in output
    assert "namespace=flux-system" not in output
    assert "frozen release 4.1.7" in output
    updated = yaml.safe_load(updated_yaml)
    result = next(row for row in updated["apps"]["charts"] if row["id"] == "soperator")
    assert result["values"]["slurmNodes"]["login"]["sshRootPublicKeys"] == []
    assert (
        sum(path.endswith(".values.slurmNodes.login.sshRootPublicKeys") for path in prompted) == 1
    )
    assert "/slurmNodes/login/sshRootPublicKeys" in result["values-explicit-paths"]
    assert result["version"] == release.release
    assert not any(re.fullmatch(r"apps\.charts\[\d+\]\.version", path) for path in prompted)
    assert result["values"]["soperator-checks"]["enabled"] is True
    assert result["values"]["soperator-activechecks"]["enabled"] is True
    assert not any(
        any(
            field in path
            for field in (
                ".soperator-checks.enabled",
                ".soperator-activechecks.enabled",
                "waitForChecks",
                "srunReadyPartition",
            )
        )
        for path in prompted
    )
    assert "waitForChecks" not in result["values"]["soperator-activechecks"]
    assert "srunReadyPartition" not in result["values"]["soperator-activechecks"]
    umbrella, _contract = compile_upstream_soperator_values(result["values"], release=release)
    assert umbrella["soperator"]["overrideValues"]["controllerManager"]["replicas"] == 1
    assert umbrella["soperator"]["soperatorChecks"]["enabled"] is True


@pytest.mark.parametrize("profile", ["cpu", "gpu"])
@pytest.mark.parametrize(
    "autoscaling,ephemeral,minimum",
    [(False, False, 0), (True, False, 0), (True, True, 0), (True, True, 2)],
)
@pytest.mark.usefixtures("standard_deployment_choice")
def test_install_worker_wizard_reaches_upstream_nodesets_and_storage(
    monkeypatch, profile, autoscaling, ephemeral, minimum
):
    from nebius_cxcli.soperator_adapter import compile_upstream_soperator_values

    release = sample_snapshot()
    entry = cli_module.soperator_install_entry(
        release.release,
        chart_repo="oci://cr.eu-north1.nebius.cloud/soperator/helm-soperator-fluxcd",
    )
    payload = cli_module._starter_component_payload(
        client_name="example",
        tenant_id="tenant-123",
        project_id="project-456",
        region_id="eu-north1",
        email=None,
        selected_infra={"mk8s", "sfs"},
        selected_apps={"soperator"},
        infra_entries=component_entries("infra"),
        app_entries=(entry,),
        soperator_profile=f"nebius-{profile}-v1",
    )
    inputs = next(row for row in payload["infra"]["components"] if row["id"] == "mk8s")["inputs"]
    inputs["soperator"][f"worker_{profile}_total_nodes"] = 4
    cli_module._materialize_soperator_component_defaults(payload)
    worker = next(iter(inputs["soperator"]["worker_node_groups"]))
    base = f"inputs.soperator.worker_node_groups.{worker}"
    answers = {
        f"{base}.autoscaling.enabled": autoscaling,
        f"{base}.autoscaling.min_node_count": minimum,
        f"{base}.autoscaling.max_node_count": 3,
        f"{base}.ephemeral_nodes.enabled": ephemeral,
    }
    prompted = set()

    def prompt(label, current, **_kwargs):
        for suffix, value in answers.items():
            if label.endswith(suffix):
                prompted.add(suffix)
                return value, False
        return current, False

    mk8s = replace(
        next(item for item in component_entries("infra") if item.id == "mk8s"),
        wizard_fields={
            key: {"type_hint": "bool" if key.endswith("enabled") else "number"} for key in answers
        },
    )
    monkeypatch.setattr(cli_module, "_prompt_scalar_override", prompt)
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *_a, **_k: True)
    monkeypatch.setattr(ProviderOptionLookup, "_sdk_or_none", lambda self: None)
    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload),
        selected_infra={"mk8s"},
        selected_apps=set(),
        infra_entries=(mk8s,),
        app_entries=(entry,),
        skip_soperator_profile_prompt=True,
        soperator_install=True,
    )
    assert completed
    assert f"{base}.autoscaling.enabled" in prompted
    if ephemeral:
        assert f"{base}.ephemeral_nodes.enabled" in prompted
    updated = yaml.safe_load(updated_yaml)
    group = next(row for row in updated["infra"]["components"] if row["id"] == "mk8s")["inputs"][
        "node_groups"
    ][worker]
    if autoscaling:
        assert group.get("node_count") is None
        assert group["autoscaling"] == {"min_node_count": minimum, "max_node_count": 3}
    else:
        assert group["node_count"] == 4
        assert not group.get("autoscaling")
    values = next(row for row in updated["apps"]["charts"] if row["id"] == "soperator")["values"]
    umbrella, contract = compile_upstream_soperator_values(values, release=release)
    nodeset = umbrella["nodesets"]["overrideValues"]["nodesets"][0]
    assert nodeset["replicas"] == (3 if autoscaling else 4)
    if profile == "gpu":
        assert nodeset["slurmd"]["resources"]["cpu"] == "125950m"
        assert nodeset["slurmd"]["resources"]["memory"] == "1436Gi"
        assert (
            "SocketsPerBoard=2 CoresPerSocket=32 ThreadsPerCore=2"
            in nodeset["nodeConfig"]["static"]
        )
    if ephemeral:
        assert nodeset["ephemeralNodes"] is True
        assert nodeset["initialNumberEphemeralNodes"] == max(minimum, 1 if profile == "gpu" else 0)
    else:
        assert "ephemeralNodes" not in nodeset
        assert "initialNumberEphemeralNodes" not in nodeset
    assert nodeset["nodeSelector"]["nebius.com/node-group"] == worker
    assert (
        nodeset["slurmd"]["volumes"]["jail"]["persistentVolumeClaim"]["claimName"]
        == "jail-rootfs-slot-a-pvc"
    )
    assert contract["active_pvc"] == "jail-rootfs-slot-a-pvc"
    assert umbrella["slurmCluster"]["slurmClusterStorage"]["enabled"] is False


@pytest.mark.parametrize(("scope", "selected"), [("cpu", "cpu-e2"), ("gpu", "gpu-h200-sxm")])
@pytest.mark.usefixtures("standard_deployment_choice")
def test_install_shape_wizard_propagates_groups_before_refreshing_disks(
    monkeypatch, scope, selected
):
    entry = cli_module.soperator_install_entry(
        sample_snapshot().release,
        chart_repo="oci://cr.eu-north1.nebius.cloud/soperator/helm-soperator-fluxcd",
    )
    payload = cli_module._starter_component_payload(
        client_name="example",
        tenant_id="tenant-123",
        project_id="project-456",
        region_id="eu-north1",
        email=None,
        selected_infra={"mk8s", "sfs"},
        selected_apps={"soperator"},
        infra_entries=component_entries("infra"),
        app_entries=(entry,),
        soperator_profile="nebius-gpu-v1",
    )
    mk8s_row = next(row for row in payload["infra"]["components"] if row["id"] == "mk8s")
    custom_disk = {"type": "NETWORK_SSD_IO_M3", "size_gibibytes": 2048}
    mk8s_row["inputs"]["node_group_defaults"][scope]["boot_disk"] = dict(custom_disk)
    cli_module._materialize_soperator_component_defaults(payload)
    previous_platform = mk8s_row["inputs"]["node_group_defaults"][scope]["platform"]
    refreshed = []
    original_refresh = cli_module.refresh_compute_boot_disk_defaults

    def refresh(inputs, previous_inputs, **kwargs):
        if (
            inputs.get("node_group_defaults", {}).get(scope, {}).get("platform") == selected
            and previous_inputs.get("node_group_defaults", {}).get(scope, {}).get("platform")
            == previous_platform
        ):
            current_groups = [
                group
                for group in inputs["node_groups"].values()
                if bool(group.get("gpu")) == (scope == "gpu")
            ]
            old_groups = [
                group
                for group in previous_inputs["node_groups"].values()
                if bool(group.get("gpu")) == (scope == "gpu")
            ]
            assert current_groups
            assert all(group["platform"] == selected for group in current_groups)
            assert all(group["platform"] == previous_platform for group in old_groups)
            refreshed.append(selected)
        return original_refresh(inputs, previous_inputs, **kwargs)

    def prompt(path_label, current, **kwargs):
        if path_label.endswith(f".node_group_defaults.{scope}.platform"):
            return selected, False
        return current, False

    mk8s_entry = next(item for item in component_entries("infra") if item.id == "mk8s")
    mk8s_entry = replace(
        mk8s_entry,
        wizard_fields={
            f"inputs.node_group_defaults.{scope}.platform": {
                "type_hint": "string",
                "required": True,
            }
        },
    )
    monkeypatch.setattr(cli_module, "refresh_compute_boot_disk_defaults", refresh)
    monkeypatch.setattr(cli_module, "_prompt_scalar_override", prompt)
    monkeypatch.setattr(cli_module, "_wizard_continue_phase", lambda *args, **kwargs: True)
    monkeypatch.setattr(ProviderOptionLookup, "_sdk_or_none", lambda self: None)
    updated_yaml, completed = cli_module._run_component_field_wizard(
        config_yaml=yaml.safe_dump(payload),
        selected_infra={"mk8s"},
        selected_apps=set(),
        infra_entries=(mk8s_entry,),
        app_entries=(entry,),
        skip_soperator_profile_prompt=True,
    )
    assert completed and refreshed
    updated = yaml.safe_load(updated_yaml)
    inputs = next(row for row in updated["infra"]["components"] if row["id"] == "mk8s")["inputs"]
    assert inputs["node_group_defaults"][scope]["platform"] == selected
    assert inputs["node_group_defaults"][scope]["boot_disk"] == custom_disk
    for group in inputs["node_groups"].values():
        if bool(group.get("gpu")) == (scope == "gpu"):
            assert group["platform"] == selected
            assert group["boot_disk"]["type"] == custom_disk["type"]
            assert group["boot_disk"]["size_gibibytes"] == 2048


def test_soperator_real_component_add_remove_preserves_accepted_infrastructure(
    monkeypatch, tmp_path
):
    from nebius_cxcli import ordinary_apps
    from nebius_cxcli.deploy_targets import enabled_cluster_target_refs, flux_target_dir

    # Application editing uses a synthetic render; artifact admission is tested separately.
    monkeypatch.setattr(cli_module, "freeze_compatibility", lambda *_a, **_k: {"chart_inputs": {}})
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch, tmp_path, "cpu", False, False
    )
    # Supply the native service metadata consumed by Grafana's real routing owner.
    # This test's Soperator source is synthetic and never comes from the network.
    snapshot = sample_snapshot()
    source_root = tmp_path / "creation-source"
    values_path = source_root / snapshot.umbrella.source_path / "values.yaml"
    defaults = yaml.safe_load(values_path.read_text())
    native = defaults["observability"]
    native["vmStack"].update(
        releaseName="metrics",
        namespace="monitoring",
        values={
            "vmagent": {
                "spec": {
                    "remoteWrite": [
                        {
                            "url": "http://vmsingle-metrics-victoria-metrics-k8s-stack.monitoring.svc:8429/api/v1/write"
                        }
                    ]
                }
            }
        },
    )
    native["vmLogs"].update(releaseName="logs", namespace="monitoring")
    native["opentelemetry"].update(namespace="monitoring")
    values_path.write_text(yaml.safe_dump(defaults))
    frozen = SimpleNamespace(
        snapshot=snapshot,
        source=SimpleNamespace(source_dir=str(source_root)),
        source_context=SimpleNamespace(
            source=SimpleNamespace(source_dir=str(source_root)),
            umbrella=snapshot.umbrella,
            charts=snapshot.charts,
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.soperator_release_resolver.current_frozen_soperator_release",
        lambda version, **kwargs: frozen if version == snapshot.release else None,
    )
    config_path = (
        tmp_path
        / _tenant_folder_name("tenant-123")
        / _project_folder_name("project-456")
        / "config.yaml"
    )
    paths = cli_module.resolve_project_paths(config_path)
    payload = yaml.safe_load(config_path.read_text())
    target = enabled_cluster_target_refs(payload)[0]
    # Native routing must already be accepted before this ordinary-app-only trial.
    # Adding Grafana may author new routing, but applying that needs full deployment.
    from nebius_cxcli.grafana_install import configure

    configured = configure(payload, target)
    require_cluster_row(payload, target)["observability"] = require_cluster_row(configured, target)[
        "observability"
    ]
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False))
    paths.infra_dir.mkdir(parents=True, exist_ok=True)
    paths.reports_dir.mkdir(parents=True, exist_ok=True)
    (paths.infra_dir / "main.tf").write_text("terraform {}\n")
    (paths.infra_dir / "terraform.auto.tfvars.json").write_text("{}\n")
    root = flux_target_dir(paths, target)
    root.mkdir(parents=True, exist_ok=True)
    (root / "kustomization.yaml").write_text("resources: []\n")
    cli_module._write_generated_runtime_manifest(payload, paths, source_profile=SourceProfile.LOCAL)
    ordinary_apps.accept_ordinary_app_baseline(
        paths, identities={target: {"cluster_id": "cluster-test", "kubernetes_uid": "uid-test"}}
    )
    protected = ordinary_apps.protected_config_digest(payload)

    monkeypatch.setattr(cli_module, "_validate_enabled_chart_sources", lambda *_a, **_k: [])
    for app_id in ("grafana", "nebius-observability-agent", "n8n"):
        added = _component_add(config_path, f"{app_id}@{target}", "--no-interactive")
        assert added.exit_code == 0, added.output
        saved = yaml.safe_load(config_path.read_text())
        assert ordinary_apps.protected_config_digest(saved) == protected
        selected = {row["id"] for row in saved["apps"]["charts"] if row.get("enabled")}
        assert "soperator" in selected
        if app_id == "grafana":
            assert "gateway-helm" in selected
            assert "nebius-observability-agent" not in selected
    removed = _component_remove(
        config_path, f"nebius-observability-agent@{target}", "--no-interactive"
    )
    assert removed.exit_code == 0, removed.output
    saved = yaml.safe_load(config_path.read_text())
    # Removing the standalone agent preserves accepted native collector routing.
    assert cluster_rows(saved)[0]["observability"]["enabled"] is True
    assert ordinary_apps.protected_config_digest(saved) == protected

    rendered_payloads = []
    render_apps = cli_module.render_flux

    def render_current(config, staged, **kwargs):
        assert not kwargs.get("ordinary_only")
        rendered_payloads.append(to_plain_data(config))
        return render_apps(config, staged, **kwargs)

    def render_infra(config, staged, **kwargs):
        # Terraform generation is synthetic in this app-editing trial.
        (staged.infra_dir / "main.tf").write_text("terraform {}\n")
        (staged.infra_dir / "terraform.auto.tfvars.json").write_text("{}\n")
        return list(staged.infra_dir.iterdir())

    from test_render import _freeze_soperator_release_for_render_tests

    _freeze_soperator_release_for_render_tests.__wrapped__(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "nebius_cxcli.compatibility_artifacts.bind_flux_artifacts", lambda *a, **kw: None
    )
    monkeypatch.setattr(cli_module, "render_flux", render_current)
    monkeypatch.setattr(cli_module, "render_terraform_artifacts", render_infra)
    for _ in range(2):
        rendered = runner.invoke(app, ["render", str(config_path), "--force"])
        assert rendered.exit_code == 0, rendered.output
        assert (
            ordinary_apps.protected_config_digest(yaml.safe_load(config_path.read_text()))
            == protected
        )
        config, _ = cli_module._load_context_readonly(config_path)
        selected = {
            row["id"] for row in to_plain_data(config)["apps"]["charts"] if row.get("enabled")
        }
        assert {"grafana", "gateway-helm", "n8n", "soperator"} <= selected
        assert "nebius-observability-agent" not in selected
    assert len(rendered_payloads) == 2
    releases = {
        document["metadata"]["name"]
        for path in (root / "ordinary").glob("*.yaml")
        for document in yaml.safe_load_all(path.read_text())
        if isinstance(document, dict) and document.get("kind") == "HelmRelease"
    }
    assert {"grafana", "n8n"} <= releases
    for row in rendered_payloads:
        assert {chart["id"] for chart in row["apps"]["charts"] if chart.get("enabled")} >= {
            "soperator",
            "grafana",
            "n8n",
        }
        assert row["client_info"] == saved["client_info"]
    ordinary_apps.accept_ordinary_app_baseline(
        paths, identities={target: {"cluster_id": "cluster-test", "kubernetes_uid": "uid-test"}}
    )


@pytest.mark.parametrize("resume", [False, True])
@pytest.mark.parametrize("force_color", [False, True])
def test_soperator_create_rejects_removed_app_option_before_side_effects(
    monkeypatch, tmp_path, resume, force_color
):
    monkeypatch.setattr("typer.rich_utils.FORCE_TERMINAL", force_color)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(
        cli_module, "freeze_soperator_release", lambda *_a, **_k: pytest.fail("release read")
    )
    monkeypatch.setattr(cli_module, "_create_project", lambda **_k: pytest.fail("creation"))
    result = runner.invoke(
        app,
        [
            "soperator",
            "create",
            str(tmp_path),
            "--app",
            "grafana",
            *(["--resume"] if resume else []),
        ],
        color=force_color,
    )
    assert result.exit_code == 2
    assert "No such option: --app" in _normalized_cli_output(result.output)
    assert ("\x1b[" in result.output) is force_color
    assert not list(tmp_path.iterdir())


def test_ordinary_component_filter_preserves_exact_protected_soperator_row():
    protected = {
        "id": "soperator",
        "enabled": True,
        "version": "4.1.7",
        "values": {"clusterName": "example"},
    }
    payload = {
        "infra": {
            "components": [{"id": "mk8s", "instance_id": "example", "enabled": True, "inputs": {}}]
        },
        "apps": {"charts": [protected, {"id": "unknown", "enabled": True}]},
        "version": "v2",
    }
    require_cluster_row(payload, "example").update({"id": "mk8s", "enabled": True})
    result = cli_module._filter_runtime_payload_for_selected_components(
        payload=payload,
        selected_infra={"mk8s"},
        selected_apps=set(),
        infra_entries=(
            ComponentEntry(
                id="mk8s",
                scope="infra",
                config_path="infra.mk8s",
                description="mk8s",
                source="example",
            ),
        ),
        app_entries=(),
    )
    assert result["infra"]["components"][0]["instance_id"] == "example"
    assert result["apps"]["charts"] == [protected]
    assert result["apps"]["charts"][0] is not protected


def test_soperator_ordinary_helm_upgrade_delegates_without_early_publication(monkeypatch, tmp_path):
    from typer.main import get_command

    from nebius_cxcli import ordinary_apps
    from nebius_cxcli.deploy_targets import enabled_cluster_target_refs
    from nebius_cxcli.generated_manifest import load_generated_manifest

    test_soperator_real_component_add_remove_preserves_accepted_infrastructure(
        monkeypatch, tmp_path
    )
    config_path = (
        tmp_path
        / _tenant_folder_name("tenant-123")
        / _project_folder_name("project-456")
        / "config.yaml"
    )
    paths = cli_module.resolve_project_paths(config_path)
    payload = yaml.safe_load(config_path.read_text())
    target = enabled_cluster_target_refs(payload)[0]
    protected = {p: p.read_bytes() for p in ordinary_apps._protected_files(paths)}
    applied = []
    monkeypatch.setattr(
        cli_module, "render_command", get_command(app).commands["render"].callback.__wrapped__
    )
    monkeypatch.setattr(
        cli_module,
        "_create_or_recreate_runtime_auth_profile",
        lambda **_kwargs: pytest.fail("ordinary Helm upgrade bootstrapped IAM"),
    )
    monkeypatch.setattr(cli_module, "_verify_helm_chart_upgrade_ready", lambda *_a, **_k: None)

    def apply(config, **kwargs):
        assert config == config_path
        assert kwargs["target_ref"] == target
        manifest = load_generated_manifest(paths.generated_dir)
        applied.append(manifest)

    monkeypatch.setattr(cli_module, "deploy_command", apply)
    delegated = []
    monkeypatch.setattr(
        "nebius_cxcli.application_upgrade.run_chart_upgrade",
        lambda _cli, source, preimage, config, paths, manifest, plan, *, dry_run: delegated.append(
            (paths, plan, dry_run)
        ),
    )
    cli_module._run_helm_chart_upgrade_command(
        config_path=config_path,
        target_selector=f"apps:n8n@{target}",
        to_version="9.9.9",
        dry_run=False,
        interactive=False,
    )
    assert delegated[0][0] == paths
    assert delegated[0][1].target.target_ref == target
    assert delegated[0][1].target_version == "9.9.9"
    assert not delegated[0][2]
    assert not applied
    assert {p: p.read_bytes() for p in protected} == protected


def test_soperator_create_propagates_source_selected_registry(monkeypatch, tmp_path):
    test_soperator_create_real_creation_preserves_fields_and_frozen_release(
        monkeypatch,
        tmp_path,
        profile="gpu",
        network=False,
        interactive=False,
        registry="oci://cr.nebius.cloud/soperator",
    )


def test_headless_wireguard_create_writes_deployable_sizing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import nullcontext

    from nebius_cxcli import wireguard_secret_api

    class Api:
        def validate_group(self, group_id: str, tenant: str, project: str) -> None:
            return None

    monkeypatch.setattr(wireguard_secret_api, "wireguard_api", lambda **_kw: nullcontext(Api()))
    deployments_root = tmp_path / "deployments"
    deployments_root.mkdir()

    result = _create_non_interactive(
        deployments_root,
        "--infra",
        "wireguard-gw",
        "--network-id",
        "vpcnetwork-e00test",
        "--subnet-id",
        "vpcsubnet-e00test",
        "--wireguard-operator-group",
        "group-e00test",
    )

    assert result.exit_code == 0, result.output
    payload = yaml.safe_load(_project_config_path(deployments_root).read_text(encoding="utf-8"))
    (row,) = [item for item in payload["infra"]["components"] if item.get("id") == "wireguard-gw"]
    assert row["access"]["operator_group_id"] == "group-e00test"
    assert row["inputs"]["platform"] == "cpu-d3"
    assert row["inputs"]["preset"] == "4vcpu-16gb"
    assert row["inputs"]["boot_disk_size_gib"] == 40
    assert row["inputs"]["source_image_family"] == "ubuntu24.04-driverless"
    assert row["inputs"]["local_subnets"] == []
