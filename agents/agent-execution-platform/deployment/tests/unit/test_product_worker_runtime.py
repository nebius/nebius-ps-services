"""The pending worker handoff stays fixed within the combined chart."""

import copy
import json
import subprocess

import pytest
from tests.unit.test_product_chart import helm, request

from aep_deployment.product_chart import CHART, compile_product_values


@pytest.fixture(scope="module")
def worker_request():
    return request()


@pytest.mark.parametrize(
    "case", ["command", "uid", "pod_uid", "subpath", "issuer_keys", "size", "probes", "memory"]
)
def test_pending_worker_rejects_changed_process_or_custody(worker_request, case):
    supplied = copy.deepcopy(worker_request)
    runtime = supplied["runtime_inputs"]["workers/workers"]["runtime"]
    if case == "command":
        runtime["command"][-1] = "other"
    elif case == "uid":
        runtime["uid"] = 1
    elif case == "pod_uid":
        runtime["env"] = [dict(name="AEP_POD_UID", value="invented")]
    elif case == "subpath":
        runtime["volume_mounts"][1].pop("sub_path")
    elif case == "issuer_keys":
        runtime["volumes"][1]["items"].append(dict(key="other", path="other"))
    elif case == "size":
        runtime["volumes"][0]["size_bytes"] *= 2
    elif case == "probes":
        runtime["readiness"]["command"][-1] = "live"
    else:
        profile = next(
            row
            for row in supplied["profile"]["spec"]["resource_management"]["workload_profiles"]
            if row["profile_id"] == runtime["resource_profile_id"]
        )
        profile["requests"]["memory_bytes"] //= 2
    with pytest.raises(ValueError, match="^product_pending_worker"):
        compile_product_values(**supplied)


@pytest.mark.parametrize("case", ["command", "subpath", "issuer_keys", "memory"])
def test_native_helm_rejects_worker_contract_bypass(tmp_path, worker_request, case):
    values = compile_product_values(**worker_request).values
    row = next(row for row in values["workloads"] if row["workload_id"] == "workers")
    if case == "command":
        row["runtime"]["command"][-1] = "other"
    elif case == "subpath":
        row["runtime"]["volume_mounts"][1].pop("sub_path")
    elif case == "issuer_keys":
        row["runtime"]["volumes"][1]["items"].append(dict(key="other", path="other"))
    else:
        row["resources"]["requests"]["memory"] = "1048576"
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
