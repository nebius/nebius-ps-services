"""Combined chart inputs and actual Helm rendering; no image or cluster qualification."""

import copy
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
from tests.unit.installation_fixtures import fixture

from aep_deployment.product_chart import CHART, compile_product_values


def request(release_id="product", *, sites=False):
    from tests.unit.product_chart_fixtures import product_request

    return product_request(fixture(sites=sites), release_id)


@pytest.mark.parametrize(
    "release_id,sites",
    [
        ("product", False),
        ("application-schema-release", False),
        ("installation-reservation-release", False),
        ("site-connector:site-1-release", True),
    ],
)
def test_values_are_closed_detached_and_bind_selected_profile(release_id, sites):
    supplied = request(release_id, sites=sites)
    before = copy.deepcopy(supplied)
    result = compile_product_values(**supplied)
    assert supplied == before
    assert result.sha256 == hashlib.sha256(result.canonical_bytes).hexdigest()
    assert not result.qualified_for_runtime
    values = result.values
    assert values["release_instance_id"] == release_id
    assert values["source"]["artifact_id"] == "chart:aep"
    values["workloads"].clear()
    assert result.values["workloads"]


@pytest.mark.parametrize(
    "case,code",
    [
        ("missing", "product_runtime_inventory"),
        ("extra", "product_runtime_inventory"),
        ("host_path", "product_runtime_shape"),
        ("root", "product_runtime_shape"),
        ("absent_readiness", "product_runtime_lifecycle"),
        ("wrong_image", "product_image"),
        ("shared_identity", "product_workload_identity"),
        ("unknown_resources", "product_resource_profile"),
        ("mounted_root", "product_mount"),
        ("writable_secret", "product_mount"),
    ],
)
def test_rejects_incomplete_or_expanded_runtime_contracts(case, code):
    supplied = request()
    rows = list(supplied["runtime_inputs"].values())
    row = rows[0]
    runtime = row["runtime"]
    if case == "missing":
        supplied["runtime_inputs"].pop(next(iter(supplied["runtime_inputs"])))
    elif case == "extra":
        supplied["runtime_inputs"]["unselected/component"] = copy.deepcopy(row)
    elif case == "host_path":
        runtime["host_path"] = "/"
    elif case == "root":
        runtime["uid"] = 0
    elif case == "absent_readiness":
        runtime["readiness"] = None
    elif case == "wrong_image":
        row["image_artifact_id"] = "unknown"
    elif case == "shared_identity":
        # Two core workloads share the same namespace.
        core = [
            value["runtime"]
            for key, value in supplied["runtime_inputs"].items()
            if key.startswith("core/")
        ]
        core[1]["service_account_name"] = core[0]["service_account_name"]
    elif case == "unknown_resources":
        runtime["resource_profile_id"] = "unknown"
    else:
        runtime["volumes"] = [
            dict(name="data", kind="secret", source_name="existing", size_bytes=None)
        ]
        runtime["volume_mounts"] = [
            dict(
                name="data",
                mount_path="/" if case == "mounted_root" else "/private",
                read_only=case != "writable_secret",
            )
        ]
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_product_values(**supplied)


def helm():
    executable = os.environ.get("AEP_TEST_HELM")
    if not executable:
        pytest.skip("AEP_TEST_HELM must identify an explicit local Helm executable")
    path = Path(executable)
    assert path.is_absolute() and path.is_file()
    return str(path)


@pytest.mark.parametrize(
    "release_id,sites",
    [
        ("product", False),
        ("application-schema-release", False),
        ("installation-reservation-release", False),
        ("site-connector:site-1-release", True),
    ],
)
def test_native_helm_renders_exact_profile_without_namespace_or_cross_profile_objects(
    tmp_path, release_id, sites
):
    result = compile_product_values(**request(release_id, sites=sites))
    value = result.values
    values = tmp_path / "values.json"
    values.write_bytes(result.canonical_bytes)
    command = [
        helm(),
        "template",
        value["release_name"],
        str(CHART),
        "--namespace",
        value["release_namespace"],
        "--values",
        str(values),
    ]
    completed = subprocess.run(command, capture_output=True, check=True, timeout=20)
    objects = [
        json.loads("\n".join(line for line in part.splitlines() if not line.startswith("#")))
        for part in completed.stdout.decode().split("---")
        if "{" in part
    ]
    assert not any(row["kind"] == "Namespace" for row in objects)
    workloads = [row for row in objects if row["kind"] in {"Job", "Deployment"}]
    assert len(workloads) == len(value["workloads"])
    assert {row["metadata"]["namespace"] for row in workloads} == {
        row["namespace"] for row in value["workloads"]
    }
    assert all(
        row["metadata"]["annotations"]["aep.nebius.com/release-instance-id"] == release_id
        for row in objects
    )
    assert len(objects) == len(workloads) + (10 if value["profile"] == "central" else 0)
    if value["profile"] == "lifecycle":
        assert all(row["kind"] == "Job" and row["spec"]["backoffLimit"] == 0 for row in objects)
    elif value["profile"] == "connector":
        assert len(objects) == 1
    for row in workloads:
        pod = row["spec"]["template"]["spec"]
        assert not pod["automountServiceAccountToken"]
        assert pod["securityContext"]["runAsNonRoot"]
        assert pod["containers"][0]["securityContext"]["readOnlyRootFilesystem"]
        assert "@sha256:" in pod["containers"][0]["image"]


def test_native_helm_empty_defaults_and_mixed_profiles_fail_closed(tmp_path):
    executable = helm()
    result = subprocess.run(
        [executable, "template", "missing", str(CHART)], capture_output=True, timeout=20
    )
    assert result.returncode != 0
    values = compile_product_values(**request()).values
    values["profile"] = "connector"
    path = tmp_path / "mixed.json"
    path.write_text(json.dumps(values))
    result = subprocess.run(
        [
            executable,
            "template",
            values["release_name"],
            str(CHART),
            "--namespace",
            values["release_namespace"],
            "--values",
            str(path),
        ],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0


@pytest.mark.parametrize(
    "case", ["central-job", "missing-baseline", "connector-in-central", "worker-without-build"]
)
def test_direct_helm_cannot_bypass_closed_profile_workload_contract(tmp_path, case):
    values = compile_product_values(**request()).values
    if case == "central-job":
        row = values["workloads"][0]
        row["kind"] = "Job"
        row["runtime"].update(
            replicas=None,
            active_deadline_seconds=300,
            readiness=None,
            liveness=None,
            startup=None,
            ports=[],
        )
    elif case == "missing-baseline":
        values["workloads"] = [row for row in values["workloads"] if row["workload_id"] != "api"]
    elif case == "connector-in-central":
        values["workloads"][0]["workload_id"] = "site-connector"
    else:
        next(row for row in values["workloads"] if row["workload_id"] == "workers")["build_id"] = (
            None
        )
    path = tmp_path / "values.json"
    path.write_text(json.dumps(values))
    result = subprocess.run(
        [
            helm(),
            "template",
            values["release_name"],
            str(CHART),
            "--namespace",
            values["release_namespace"],
            "--values",
            str(path),
        ],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0


def test_native_foundation_attribution_uses_selected_step_identity(tmp_path):
    supplied = request()
    step = next(row for row in supplied["plan"]["steps"] if row["unit_id"] == "foundation")
    step["step_id"] = "selected-foundation-step"
    for row in supplied["plan"]["steps"]:
        row["needs"] = [
            "selected-foundation-step" if key == "foundation" else key for key in row["needs"]
        ]
    result = compile_product_values(**supplied)
    value = result.values
    assert value["foundation_step_id"] == "selected-foundation-step"
    path = tmp_path / "values.json"
    path.write_bytes(result.canonical_bytes)
    rendered = subprocess.run(
        [
            helm(),
            "template",
            value["release_name"],
            str(CHART),
            "--namespace",
            value["release_namespace"],
            "--values",
            str(path),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout.decode()
    objects = [
        json.loads("\n".join(line for line in part.splitlines() if not line.startswith("#")))
        for part in rendered.split("---")
        if "{" in part
    ]
    foundation = [row for row in objects if row["kind"] in {"ResourceQuota", "NetworkPolicy"}]
    assert len(foundation) == 10
    assert all(
        row["metadata"]["annotations"]["aep.nebius.com/placement-step-id"]
        == "selected-foundation-step"
        for row in foundation
    )
