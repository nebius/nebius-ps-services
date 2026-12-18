"""Actual chart output against existing worker predicates; no Kubernetes qualification."""

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest
from tests.unit.test_kubernetes_worker_ownership import expectations

from ai_support.contracts import canonical_json
from ai_support.deployment_control import kubernetes_worker_enrollment as enrollment
from ai_support.deployment_control import kubernetes_worker_ownership as ownership
from ai_support.deployment_control.worker_inputs import parse_worker_inputs


@pytest.fixture(scope="module")
def rendered_worker(tmp_path_factory):
    executable = os.environ.get("AEP_TEST_HELM")
    python = os.environ.get("AEP_TEST_DEPLOYMENT_PYTHON")
    if not executable or not python:
        pytest.skip("Set explicit AEP_TEST_HELM and AEP_TEST_DEPLOYMENT_PYTHON for chart handoff")
    assert all(Path(path).is_absolute() and Path(path).is_file() for path in (executable, python))
    root = Path(__file__).resolve().parents[2]
    code = """from tests.unit.installation_fixtures import fixture
from tests.unit.product_chart_fixtures import product_request
from aep_deployment.product_chart import compile_product_values
import sys
sys.stdout.buffer.write(compile_product_values(**product_request(fixture())).canonical_bytes)
"""
    values_bytes = subprocess.run(
        [python, "-B", "-c", code],
        cwd=root / "deployment",
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    values = json.loads(values_bytes)
    value_file = tmp_path_factory.mktemp("product-worker-handoff") / "values.json"
    value_file.write_bytes(values_bytes)
    rendered = subprocess.run(
        [
            executable,
            "template",
            values["release_name"],
            str(root / "deployment/src/aep_deployment/data/charts/aep"),
            "--namespace",
            values["release_namespace"],
            "--values",
            str(value_file),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    objects = [
        json.loads("\n".join(line for line in part.splitlines() if not line.startswith("#")))
        for part in rendered.stdout.decode().split("---")
        if "{" in part
    ]
    worker = next(row for row in values["workloads"] if row["workload_id"] == "workers")
    obj = next(
        row
        for row in objects
        if row["kind"] == "Deployment" and row["metadata"]["name"] == worker["object_name"]
    )
    inputs = expectations()
    inputs.update(
        deployment_id=values["deployment_id"],
        environment_id=worker["runtime"]["environment_id"],
        cluster_binding=values["cluster_binding"],
        release_manifest_digest=worker["release_manifest_digest"],
    )
    inputs["pod"].update(
        container_name="case-worker",
        service_account_name=worker["runtime"]["service_account_name"],
        image=worker["image"],
    )
    return obj, parse_worker_inputs(canonical_json(inputs))


def test_actual_worker_render_satisfies_existing_ownership_and_mount_contract(rendered_worker):
    obj, expected = rendered_worker
    pod = obj["spec"]["template"]
    ownership._annotations(obj["metadata"], expected)
    ownership._annotations(pod["metadata"], expected)
    ownership._container(pod["spec"], expected)
    enrollment._mount_profile(pod["spec"], expected)
    spec = pod["spec"]
    assert "fsGroup" not in spec["securityContext"]
    assert "initContainers" not in spec and len(spec["containers"]) == 1
    container = spec["containers"][0]
    assert container["command"][-1] == "run"
    assert container["readinessProbe"]["exec"]["command"][-1] == "ready"
    assert container["livenessProbe"]["exec"]["command"][-1] == "live"
    assert not container["ports"]
    trust = next(row for row in spec["volumes"] if row["name"] == "aep-worker-trust")
    assert trust["configMap"]["defaultMode"] == 292
    assert trust["configMap"]["items"] == [dict(key="issuer.pem", path="issuer.pem")]
    mount = next(row for row in container["volumeMounts"] if row["name"] == "aep-worker-trust")
    assert mount["subPath"] == "issuer.pem" and mount["readOnly"]


@pytest.mark.parametrize("case", ["quantity", "annotation", "uid", "subpath"])
def test_actual_render_cannot_mask_enrollment_mismatch(rendered_worker, case):
    original, expected = rendered_worker
    obj = copy.deepcopy(original)
    spec = obj["spec"]["template"]["spec"]
    if case == "annotation":
        obj["metadata"]["annotations"]["aep.nebius.com/release-manifest-digest"] = (
            expected.release_manifest_digest
        )
        with pytest.raises(ValueError):
            ownership._annotations(obj["metadata"], expected)
        return
    if case == "quantity":
        spec["volumes"][0]["emptyDir"]["sizeLimit"] = "1048576"
    elif case == "uid":
        spec["securityContext"]["runAsUser"] = 1
    else:
        spec["containers"][0]["volumeMounts"][1]["subPath"] = "other.pem"
    with pytest.raises(enrollment.WorkerEnrollmentError):
        enrollment._mount_profile(spec, expected)
