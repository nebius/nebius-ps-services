"""Pending-worker compiler and actual local Helm; no cluster or enrollment proof."""

import copy
import dataclasses
import hashlib
import io
import json
import os
import re
import runpy
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import rfc8785

from aep_deployment.worker_chart import CHART, compile_worker_values

PROJECT = Path(__file__).resolve().parents[3]
MEMBERS = {
    "Chart.yaml",
    "values.yaml",
    "values.schema.json",
    "README.md",
    "templates/_helpers.tpl",
    "templates/NOTES.txt",
    "templates/deployment.yaml",
    "templates/serviceaccount.yaml",
}


def inputs():
    rows = json.loads((PROJECT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    profile = copy.deepcopy(
        next(r["value"] for r in rows if r["name"] == "DeploymentProfile-valid")
    )
    profile["spec"]["namespace_bindings"] = {
        role: "fixture-" + role for role in profile["spec"]["namespace_bindings"]
    }
    manifest = copy.deepcopy(next(r["value"] for r in rows if r["name"] == "ReleaseManifest-valid"))
    image = next(a for a in manifest["artifacts"] if a["kind"] == "image")
    image.update(
        name="aep-backend",
        artifact_id="artifact:backend-one",
        catalog_id="image:aep-backend",
        repository="registry.example.invalid/product/aep-backend",
    )
    manifest["artifacts"] = [image]
    raw = json.dumps(manifest).encode()
    profile["spec"]["release_manifest_digest"] = hashlib.sha256(raw).hexdigest()
    instance = dict(
        instance_id="worker-one",
        unit_id="workers",
        mode="install",
        cluster_binding=profile["spec"]["cluster_binding"],
        namespace=profile["spec"]["namespace_bindings"]["control"],
        release_name="fixture-workers",
        owner_id=profile["metadata"]["owner"],
        ownership_evidence_ref=None,
        release_manifest_digest=profile["spec"]["release_manifest_digest"],
        artifact_bindings={"image:aep-backend": image["artifact_id"]},
        values_digest=None,
        needs=[],
        postcondition_ids=[],
        site_binding_id=None,
        configuration_digest=profile["spec"]["configuration_digest"],
        build_id="build-one",
    )
    return dict(
        profile=profile,
        deployment_id=profile["metadata"]["name"],
        instance=instance,
        release_manifest_bytes=raw,
        environment_id="fixture-only",
        resource_profile_id="control-test",
        service_account_name="case-worker",
        issuer_config_map="approved-worker-issuer",
    )


def change_manifest(supplied, edit):
    manifest = json.loads(supplied["release_manifest_bytes"])
    edit(manifest)
    raw = json.dumps(manifest).encode()
    supplied["release_manifest_bytes"] = raw
    digest = hashlib.sha256(raw).hexdigest()
    supplied["profile"]["spec"]["release_manifest_digest"] = digest
    supplied["instance"]["release_manifest_digest"] = digest


def test_exact_bindings_detached_inputs_and_unqualified_environment_intent():
    supplied = inputs()
    before = copy.deepcopy(supplied)
    result = compile_worker_values(**supplied)
    assert supplied == before and result.qualified_for_runtime is False
    assert result == compile_worker_values(**supplied)
    assert result.sha256 == hashlib.sha256(result.canonical_bytes).hexdigest()
    assert rfc8785.dumps(result.values) == result.canonical_bytes
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    value = result.values
    profile = supplied["profile"]
    resource = next(
        r
        for r in profile["spec"]["resource_management"]["workload_profiles"]
        if r["profile_id"] == "control-test"
    )
    assert value["inputs"] == {
        "profile_sha256": hashlib.sha256(rfc8785.dumps(profile)).hexdigest(),
        "resource_profile_id": "control-test",
        "resource_profile_sha256": hashlib.sha256(rfc8785.dumps(resource)).hexdigest(),
        "resource_policy_sha256": hashlib.sha256(
            rfc8785.dumps(profile["spec"]["resource_management"])
        ).hexdigest(),
        "release_manifest_sha256": hashlib.sha256(supplied["release_manifest_bytes"]).hexdigest(),
        "configuration_digest": profile["spec"]["configuration_digest"],
        "artifact_id": "artifact:backend-one",
        "image_digest": json.loads(supplied["release_manifest_bytes"])["artifacts"][0]["digest"],
    }
    assert value["resources"] == {
        "requests": {"cpu": "500m", "memory": "2147483648", "ephemeral-storage": "4294967296"},
        "limits": {"cpu": "2000m", "memory": "2147483648", "ephemeral-storage": "4294967296"},
    }
    value["image"] = "changed"
    assert result.values["image"] != "changed"
    supplied["environment_id"] = "another-declared-environment"
    other = compile_worker_values(**supplied)
    assert other.sha256 != result.sha256 and other.qualified_for_runtime is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "other"),
        ("cluster_binding", "other"),
        ("namespace", "other"),
        ("mode", "reuse"),
        ("unit_id", "foundation"),
        ("site_binding_id", "site"),
        ("build_id", None),
        ("build_id", ""),
        ("build_id", "x" * 129),
        ("configuration_digest", "b" * 64),
        ("release_manifest_digest", "b" * 64),
        ("release_name", "UPPER"),
        ("release_name", "bad\n"),
        ("artifact_bindings", {"image:aep-backend": "image:aep-backend"}),
    ],
)
def test_plan_scope_and_actual_artifact_id_are_required(field, value):
    supplied = inputs()
    supplied["instance"][field] = value
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)


@pytest.mark.parametrize(
    "field,value",
    [
        ("deployment_id", "other"),
        ("environment_id", ""),
        ("environment_id", "bad\n"),
        ("environment_id", "x" * 129),
        ("resource_profile_id", "runtime-test"),
        ("resource_profile_id", "missing"),
        ("service_account_name", "default"),
        ("service_account_name", "x\x7f"),
        ("issuer_config_map", ""),
        ("release_manifest_bytes", b"{}"),
        ("release_manifest_bytes", b'{"x":1,"x":2}'),
    ],
)
def test_explicit_inputs_have_no_defaults_or_discovery(field, value):
    supplied = inputs()
    supplied[field] = value
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)


@pytest.mark.parametrize(
    "field,value",
    [
        ("origin", "third_party"),
        ("digest_kind", "blob"),
        ("platforms", ["linux/arm64"]),
        ("platforms", ["linux/amd64", "linux/arm64"]),
        ("repository", "registry.example/x:latest"),
        ("repository", "registry.example:99999/x"),
        ("catalog_id", "image:other"),
    ],
)
def test_manifest_identity_and_immutable_platform_selection(field, value):
    supplied = inputs()
    change_manifest(supplied, lambda m: m["artifacts"][0].update({field: value}))
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)


@pytest.mark.parametrize(
    "mutation",
    [
        "raw_hash",
        "duplicate_artifact",
        "duplicate_catalog",
        "duplicate_profile",
        "extra_instance",
        "missing_instance",
    ],
)
def test_exact_raw_manifest_and_unique_closed_joins(mutation):
    supplied = inputs()
    if mutation == "raw_hash":
        supplied["release_manifest_bytes"] += b" "
    elif mutation.startswith("duplicate_artifact") or mutation == "duplicate_catalog":

        def edit(m):
            other = copy.deepcopy(m["artifacts"][0])
            if mutation == "duplicate_catalog":
                other["artifact_id"] = "artifact:second"
            m["artifacts"].append(other)

        change_manifest(supplied, edit)
    elif mutation == "duplicate_profile":
        profiles = supplied["profile"]["spec"]["resource_management"]["workload_profiles"]
        profiles.append(copy.deepcopy(profiles[0]))
    elif mutation == "extra_instance":
        supplied["instance"]["unqualified_override"] = True
    else:
        del supplied["instance"]["needs"]
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)


@pytest.mark.parametrize(
    "side,field,value",
    [
        ("requests", "cpu_millicores", 0),
        ("requests", "cpu_millicores", True),
        ("requests", "cpu_millicores", 1.0),
        ("limits", "cpu_millicores", 2**53),
        ("limits", "cpu_millicores", 499),
        ("limits", "ephemeral_bytes", 1),
        ("limits", "memory_bytes", 2147483649),
    ],
)
def test_consumed_quantities_keep_local_c21_bounds(side, field, value):
    supplied = inputs()
    rows = supplied["profile"]["spec"]["resource_management"]["workload_profiles"]
    next(r for r in rows if r["profile_id"] == "control-test")[side][field] = value
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)


def test_identity_memory_floor_and_boundary():
    supplied = inputs()
    resource = next(
        r
        for r in supplied["profile"]["spec"]["resource_management"]["workload_profiles"]
        if r["profile_id"] == "control-test"
    )
    for side in ("requests", "limits"):
        resource[side]["memory_bytes"] = 1048575
    with pytest.raises(ValueError, match="^worker_chart_inputs$"):
        compile_worker_values(**supplied)
    for side in ("requests", "limits"):
        resource[side]["memory_bytes"] = 1048576
    assert compile_worker_values(**supplied).values["resources"]["limits"]["memory"] == "1048576"


@pytest.fixture
def helm(tmp_path):
    executable = os.environ.get("AEP_HELM_EXECUTABLE")
    if executable is None:
        pytest.skip("Explicit Helm is required for local rendering proof")
    assert Path(executable).is_absolute() and Path(executable).is_file()
    env = {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "HELM_CONFIG_HOME": str(tmp_path / "config"),
        "HELM_CACHE_HOME": str(tmp_path / "cache"),
        "HELM_DATA_HOME": str(tmp_path / "data"),
        "KUBECONFIG": str(tmp_path / "no-cluster"),
    }
    return lambda *args: subprocess.run(
        [executable, *map(str, args)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def render(helm, tmp_path, value):
    path = tmp_path / "values.json"
    path.write_text(json.dumps(value))
    return helm(
        "template",
        value["release_name"],
        CHART,
        "--namespace",
        value["release_namespace"],
        "-f",
        path,
    )


def objects(raw):
    return [
        json.loads("\n".join(line for line in doc.splitlines() if not line.startswith("#")))
        for doc in re.split(r"(?m)^---\s*$", raw)
        if doc.strip()
    ]


def test_helm_strict_lint_with_explicit_lint_release(helm, tmp_path):
    supplied = inputs()
    supplied["instance"]["release_name"] = "test-release"
    path = tmp_path / "lint-values.json"
    path.write_bytes(compile_worker_values(**supplied).canonical_bytes)
    result = helm(
        "lint", CHART, "--strict", "--namespace", supplied["instance"]["namespace"], "-f", path
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _backend_enrollment():
    # The observer lives in the backend package, which this deployment-only
    # environment does not install; these proofs need a combined environment.
    return pytest.importorskip(
        "ai_support.deployment_control.kubernetes_worker_enrollment",
        reason="Backend package is required for the existing mount observer proof",
    )


def test_actual_helm_two_objects_security_resources_and_existing_mount_observer(helm, tmp_path):
    _mount_profile = _backend_enrollment()._mount_profile

    value = compile_worker_values(**inputs()).values
    run = render(helm, tmp_path, value)
    assert run.returncode == 0, run.stderr
    rendered = objects(run.stdout)
    assert len(rendered) == 2
    assert {r["kind"] for r in rendered} == {"Deployment", "ServiceAccount"}
    deployment = next(r for r in rendered if r["kind"] == "Deployment")
    sa = next(r for r in rendered if r["kind"] == "ServiceAccount")
    assert (
        sa["metadata"]["name"] == value["service_account_name"]
        and sa["automountServiceAccountToken"] is False
    )
    assert (
        deployment["metadata"]["name"] == value["release_name"]
        and deployment["spec"]["replicas"] == 1
    )
    pod = deployment["spec"]["template"]["spec"]
    assert len(pod["containers"]) == 1
    assert set(pod) == {
        "serviceAccountName",
        "automountServiceAccountToken",
        "terminationGracePeriodSeconds",
        "nodeSelector",
        "securityContext",
        "containers",
        "volumes",
    }
    assert (
        pod["serviceAccountName"] == sa["metadata"]["name"]
        and pod["automountServiceAccountToken"] is False
    )
    assert pod["terminationGracePeriodSeconds"] == 10
    assert pod["securityContext"] == {
        "runAsNonRoot": True,
        "runAsUser": 65532,
        "runAsGroup": 65532,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    container = pod["containers"][0]
    assert container["name"] == "case-worker" and container["image"] == value["image"]
    assert container["resources"] == value["resources"]
    assert container["securityContext"] == {
        "readOnlyRootFilesystem": True,
        "allowPrivilegeEscalation": False,
        "privileged": False,
        "capabilities": {"drop": ["ALL"]},
    }
    base = ["/opt/aep/venv/bin/python", "-I", "-B", "-m", "ai_support.case_worker"]
    assert container["command"] == base + ["run"]
    for key, action in [("livenessProbe", "live"), ("readinessProbe", "ready")]:
        assert container[key] == {"exec": {"command": base + [action]}, "timeoutSeconds": 2}
    assert pod["volumes"] == [
        {"name": "aep-worker-identity", "emptyDir": {"medium": "Memory", "sizeLimit": "1Mi"}},
        {
            "name": "aep-worker-trust",
            "configMap": {
                "name": value["issuer_config_map"],
                "defaultMode": 0o444,
                "items": [{"key": "issuer.pem", "path": "issuer.pem"}],
            },
        },
    ]
    assert container["volumeMounts"][1] == {
        "name": "aep-worker-trust",
        "mountPath": "/run/aep/worker-trust/issuer.pem",
        "readOnly": True,
        "subPath": "issuer.pem",
    }
    _mount_profile(pod, SimpleNamespace(container_name="case-worker"))
    assert render(helm, tmp_path, value).stdout == run.stdout


@pytest.mark.parametrize(
    "mutation",
    [
        "mutable_image",
        "default_sa",
        "injected_mount",
        "resource_mismatch",
        "identity_memory",
        "wrong_release",
        "wrong_digest",
    ],
)
def test_actual_helm_refuses_unlisted_or_inconsistent_values(helm, tmp_path, mutation):
    value = compile_worker_values(**inputs()).values
    if mutation == "mutable_image":
        value["image"] = "registry.example/x:latest"
    elif mutation == "default_sa":
        value["service_account_name"] = "default"
    elif mutation == "injected_mount":
        value["volumeMounts"] = [{"name": "injected"}]
    elif mutation == "resource_mismatch":
        value["resources"]["requests"]["cpu"] = "2001m"
    elif mutation == "identity_memory":
        for side in ("requests", "limits"):
            value["resources"][side]["memory"] = "100"
    elif mutation == "wrong_digest":
        value["inputs"]["image_digest"] = "0" * 64
    else:
        path = tmp_path / "values.json"
        path.write_text(json.dumps(value))
        assert (
            helm(
                "template", "other", CHART, "--namespace", value["release_namespace"], "-f", path
            ).returncode
            != 0
        )
        return
    assert render(helm, tmp_path, value).returncode != 0


@pytest.mark.parametrize("mutation", ["uid", "mount", "sidecar", "trust_subpath"])
def test_existing_observer_refuses_mutated_rendered_identity(helm, tmp_path, mutation):
    enrollment = _backend_enrollment()
    WorkerEnrollmentError = enrollment.WorkerEnrollmentError
    _mount_profile = enrollment._mount_profile

    value = compile_worker_values(**inputs()).values
    run = render(helm, tmp_path, value)
    assert run.returncode == 0
    pod = next(r for r in objects(run.stdout) if r["kind"] == "Deployment")["spec"]["template"][
        "spec"
    ]
    if mutation == "uid":
        pod["securityContext"]["runAsUser"] = 1
    elif mutation == "mount":
        pod["containers"][0]["volumeMounts"].append(
            {"name": "aep-worker-trust", "mountPath": "/run/aep/worker-identity/private"}
        )
    elif mutation == "sidecar":
        pod["containers"].append(
            {"name": "sidecar", "volumeMounts": [pod["containers"][0]["volumeMounts"][0]]}
        )
    else:
        pod["containers"][0]["volumeMounts"][1]["subPath"] = "other.pem"
    with pytest.raises(WorkerEnrollmentError):
        _mount_profile(pod, SimpleNamespace(container_name="case-worker"))


@pytest.mark.parametrize("mutation", ["valid", "missing", "tampered", "duplicate", "undeclared"])
def test_explicit_eight_members_and_original_archive_rejection(tmp_path, mutation):
    assert {str(p.relative_to(CHART)) for p in CHART.rglob("*") if p.is_file()} == MEMBERS
    assert json.loads((CHART / "values.yaml").read_text()) == {}
    smoke = runpy.run_path(str(PROJECT / "deployment/scripts/smoke-wheel.py"))
    assert len(smoke["CHART_RESOURCES"]) == 9
    resources = {
        name: (PROJECT / "deployment/src/aep_deployment" / name).read_bytes()
        for name in smoke["WORKER_CHART_RESOURCES"]
    }
    assert len(resources) == 8
    for name in resources:
        assert name in (PROJECT / "deployment/pyproject.toml").read_text()
        assert "src/aep_deployment/" + name in (PROJECT / "deployment/MANIFEST.in").read_text()
    entries = list(resources.items())
    if mutation == "missing":
        entries.pop()
    if mutation == "tampered":
        entries[0] = (entries[0][0], b"wrong")
    if mutation == "duplicate":
        entries.append(entries[0])
    if mutation == "undeclared":
        entries.append(("data/charts/aep-workers/templates/rbac.yaml", b"{}"))
    archive = tmp_path / "source.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for name, raw in entries:
            item = tarfile.TarInfo("aep-deployment/src/aep_deployment/" + name)
            item.size = len(raw)
            bundle.addfile(item, io.BytesIO(raw))
    if mutation == "valid":
        smoke["verify_source_archive"](archive, "aep-deployment", resources)
    else:
        with pytest.raises(RuntimeError):
            smoke["verify_source_archive"](archive, "aep-deployment", resources)
