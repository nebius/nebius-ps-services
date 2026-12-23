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


def test_current_complete_unsigned_plan_compiles_control_selection():
    from aep_deployment.control_selection import compile_control_selection

    source = fixture()
    supplied = request("protected-control-release")
    result = compile_product_values(**supplied)
    values = result.values
    step = next(s for s in source["plan"]["steps"] if s["unit_id"] == "protected-control")
    selected = json.loads(
        compile_control_selection(
            profile_bytes=json.dumps(source["profile"]).encode(),
            release_manifest_bytes=source["raw_manifest"],
            plan_bytes=json.dumps(source["plan"]).encode(),
            step_id=step["step_id"],
        ).canonical_bytes
    )
    (row,) = values["workloads"]
    assert row["service_name"] == selected["service"]["name"]
    expected = (
        "aep-protected-control-"
        + hashlib.sha256(
            (values["release_instance_id"] + "/" + row["step_id"] + "/protected-control").encode()
        ).hexdigest()[:12]
    )
    assert row["object_name"] == expected
    assert row["runtime"]["volumes"][1]["source_name"] == expected + "-launch"
    assert values["qualified_for_runtime"] is False


@pytest.fixture(scope="module")
def control_request():
    return request("protected-control-release")


def rendered_control(tmp_path, supplied):
    result = compile_product_values(**supplied)
    values = result.values
    path = tmp_path / "values.json"
    path.write_bytes(result.canonical_bytes)
    completed = subprocess.run(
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
        check=True,
        timeout=20,
    )
    objects = [
        json.loads("\n".join(line for line in part.splitlines() if not line.startswith("#")))
        for part in completed.stdout.decode().split("---")
        if "{" in part
    ]
    return values, objects


def test_native_control_renders_closed_job_and_operation_service(tmp_path, control_request):
    values, objects = rendered_control(tmp_path, control_request)
    assert sorted(row["kind"] for row in objects) == ["Job", "Service"]
    job = next(row for row in objects if row["kind"] == "Job")
    service = next(row for row in objects if row["kind"] == "Service")
    (row,) = values["workloads"]
    assert job["metadata"]["name"] == row["object_name"]
    assert service["metadata"]["name"] == row["service_name"] != row["object_name"]
    assert (
        job["metadata"]["namespace"]
        == service["metadata"]["namespace"]
        == values["namespaces"]["control"]["name"]
    )
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["restartPolicy"] == "Never"
    assert all(
        pod[key] is False for key in ("hostPID", "hostIPC", "hostNetwork", "shareProcessNamespace")
    )
    assert not any(key in pod for key in ("initContainers", "ephemeralContainers", "hostAliases"))
    assert pod["securityContext"] == dict(
        runAsNonRoot=True,
        runAsUser=65532,
        runAsGroup=65532,
        fsGroup=65532,
        seccompProfile=dict(type="RuntimeDefault"),
    )
    (container,) = pod["containers"]
    assert container["name"] == "protected-control"
    assert container["command"] == [
        "/opt/aep/venv/bin/python",
        "-I",
        "-B",
        "-m",
        "ai_support.deployment_control.control_supervisor",
        "serve",
    ]
    assert container["args"] == [] and container["env"] == []
    assert container["securityContext"] == dict(
        readOnlyRootFilesystem=True,
        allowPrivilegeEscalation=False,
        privileged=False,
        capabilities=dict(drop=["ALL"]),
    )
    assert container["ports"] == [dict(name="control-mtls", containerPort=8443, protocol="TCP")]
    assert pod["volumes"] == [
        dict(name="aep-control", emptyDir=dict(medium="Memory", sizeLimit="8388608")),
        dict(
            name="aep-control-launch",
            secret=dict(
                secretName=row["object_name"] + "-launch",
                defaultMode=288,
                optional=False,
                items=[
                    dict(key=key, path=key)
                    for key in (
                        "control-attempt-authority.json",
                        "kubernetes-ca.pem",
                        "launch-observer-token",
                    )
                ],
            ),
        ),
    ]
    assert container["volumeMounts"] == [
        dict(name="aep-control", mountPath="/run/aep-control", readOnly=False)
    ] + [
        dict(
            name="aep-control-launch",
            mountPath="/run/aep-bootstrap/" + key,
            readOnly=True,
            subPath=key,
        )
        for key in ("control-attempt-authority.json", "kubernetes-ca.pem", "launch-observer-token")
    ]
    assert service["spec"] == dict(
        type="ClusterIP",
        selector={
            "app.kubernetes.io/instance": values["release_name"],
            "aep.nebius.com/workload-instance": row["object_name"],
        },
        ports=[dict(name="control-mtls", port=8443, targetPort="control-mtls", protocol="TCP")],
    )
    for obj in objects:
        assert (
            obj["metadata"]["annotations"]["aep.nebius.com/operation-id"] == values["operation_id"]
        )
        assert obj["metadata"]["annotations"]["aep.nebius.com/attempt-id"] == values["attempt_id"]


CONTROL_MUTATIONS = [
    (("uid",), 65531),
    (("gid",), 65531),
    (("fs_group",), 65531),
    (("container_name",), "other"),
    (("command",), ["/bin/sh"]),
    (("args",), ["extra"]),
    (("working_directory",), "/tmp"),
    (("env",), [dict(name="PYTHONPATH", value="/tmp")]),
    (("containers",), [{}]),
    (("init_containers",), [{}]),
    (("ephemeral_containers",), [{}]),
    (("host_pid",), True),
    (("host_ipc",), True),
    (("host_network",), True),
    (("share_process_namespace",), True),
    (("privileged",), True),
    (("capabilities",), dict(add=["SYS_ADMIN"])),
    (("read_only_root",), False),
    (("volumes", 0, "size_bytes"), 8388609),
    (("volumes", 0, "kind"), "persistent_volume_claim"),
    (("volumes", 1, "source_name"), "aep-protected-control-000000000000-launch"),
    (("volumes", 1, "optional"), True),
    (("volumes", 1, "default_mode"), 420),
    (("volumes", 1, "items"), []),
    (("volumes", 1, "items", 0, "key"), "different"),
    (("volume_mounts", 0, "mount_path"), "/tmp"),
    (("volume_mounts", 0, "read_only"), True),
    (("volume_mounts", 1, "mount_path"), "/run/aep-bootstrap"),
    (("volume_mounts", 1, "read_only"), False),
    (("volume_mounts", 1, "sub_path"), "different"),
    (("ports",), []),
    (("ports", 0, "port"), 443),
    (("ports", 0, "protocol"), "UDP"),
    (("ports", 0, "service"), False),
    (("ports", 0, "host_port"), 8443),
    (("service_account_name",), "default"),
    (("replicas",), 1),
    (("active_deadline_seconds",), None),
    (("fs_group",), None),
]


def mutate_runtime(runtime, path, value):
    for key in path[:-1]:
        runtime = runtime[key]
    runtime[path[-1]] = copy.deepcopy(value)


@pytest.mark.parametrize("path,value", CONTROL_MUTATIONS, ids=lambda value: str(value))
def test_control_compiler_rejects_changed_runtime_without_repair(control_request, path, value):
    supplied = copy.deepcopy(control_request)
    runtime = next(iter(supplied["runtime_inputs"].values()))["runtime"]
    mutate_runtime(runtime, path, value)
    before = copy.deepcopy(supplied)
    with pytest.raises(ValueError):
        compile_product_values(**supplied)
    assert supplied == before


@pytest.mark.parametrize("path,value", CONTROL_MUTATIONS, ids=lambda value: str(value))
def test_direct_helm_rejects_changed_control_runtime(tmp_path, control_request, path, value):
    values = compile_product_values(**control_request).values
    mutate_runtime(values["workloads"][0]["runtime"], path, value)
    target = tmp_path / "invalid.json"
    target.write_text(json.dumps(values))
    result = subprocess.run(
        [
            helm(),
            "template",
            values["release_name"],
            str(CHART),
            "--namespace",
            values["release_namespace"],
            "--values",
            str(target),
        ],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0


@pytest.mark.parametrize(
    "case", ["extra-memory", "extra-secret-key", "extra-mount", "missing-mount", "missing-secret"]
)
@pytest.mark.parametrize("entry", ["compiler", "helm"])
def test_control_closed_inventory(tmp_path, control_request, case, entry):
    supplied = copy.deepcopy(control_request)
    values = compile_product_values(**supplied).values
    runtime = (
        next(iter(supplied["runtime_inputs"].values()))["runtime"]
        if entry == "compiler"
        else values["workloads"][0]["runtime"]
    )
    if case == "extra-memory":
        runtime["volumes"].append(
            dict(name="scratch", kind="memory", source_name=None, size_bytes=1)
        )
    elif case == "extra-secret-key":
        runtime["volumes"][1]["items"].append(dict(key="extra", path="extra"))
    elif case == "extra-mount":
        runtime["volume_mounts"].append(
            dict(name="aep-control", mount_path="/scratch", read_only=False)
        )
    elif case == "missing-mount":
        runtime["volume_mounts"].pop()
    else:
        runtime["volumes"].pop()
    if entry == "compiler":
        with pytest.raises(ValueError):
            compile_product_values(**supplied)
    else:
        path = tmp_path / "invalid.json"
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


@pytest.mark.parametrize("entry", ["compiler", "helm"])
def test_ordinary_jobs_cannot_receive_control_port_exception(tmp_path, entry):
    supplied = request("application-schema-release")
    values = compile_product_values(**supplied).values
    runtime = (
        next(iter(supplied["runtime_inputs"].values()))["runtime"]
        if entry == "compiler"
        else values["workloads"][0]["runtime"]
    )
    runtime["ports"] = [dict(name="control-mtls", port=8443, protocol="TCP", service=True)]
    if entry == "compiler":
        with pytest.raises(ValueError, match="product_runtime_lifecycle"):
            compile_product_values(**supplied)
    else:
        path = tmp_path / "job.json"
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


@pytest.mark.parametrize("case", ["namespace", "job-name", "mixed-workloads", "service-name"])
def test_direct_helm_rejects_control_geometry(tmp_path, control_request, case):
    values = compile_product_values(**control_request).values
    row = values["workloads"][0]
    if case == "namespace":
        row["namespace"] = values["namespaces"]["data"]["name"]
    elif case == "job-name":
        row["object_name"] = "aep-protected-control-000000000000"
    elif case == "mixed-workloads":
        values["workloads"].append(copy.deepcopy(row))
    else:
        row["service_name"] = row["object_name"]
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


@pytest.mark.parametrize(
    "case", ["phase", "missing-import", "owner", "activation-cycle", "future-step"]
)
def test_control_plan_selection_is_checked(control_request, case):
    supplied = copy.deepcopy(control_request)
    plan = supplied["plan"]
    step = next(row for row in plan["steps"] if row["unit_id"] == "protected-control")
    if case == "phase":
        step["phase"] = 8
    elif case == "missing-import":
        step["needs"] = []
    elif case == "owner":
        next(
            row
            for row in plan["releases"]
            if row["release_instance_id"] == supplied["release_instance_id"]
        )["owner_id"] = "other"
    elif case == "activation-cycle":
        step["needs"] = ["activation"]
        next(row for row in plan["steps"] if row["unit_id"] == "activation")["needs"].append(
            step["step_id"]
        )
    else:
        next(row for row in plan["steps"] if row["unit_id"] == "verification")["needs"] = [
            "absent-step"
        ]
    with pytest.raises(ValueError):
        compile_product_values(**supplied)


def test_release_binder_rejects_substituted_well_formed_control_service(control_request):
    from aep_deployment.instance_bindings import bind_candidate_release

    supplied = copy.deepcopy(control_request)
    values = compile_product_values(**supplied).values
    values["workloads"][0]["service_name"] = "aep-protected-control-" + "0" * 20
    content = json.dumps(values).encode()
    release = next(
        row
        for row in supplied["plan"]["releases"]
        if row["release_instance_id"] == supplied["release_instance_id"]
    )
    release["values_digest"] = hashlib.sha256(content).hexdigest()
    with pytest.raises(ValueError, match="binding_product_values_identity"):
        bind_candidate_release(
            **{
                key: supplied[key]
                for key in (
                    "profile",
                    "raw_manifest",
                    "packaging_catalog_bytes",
                    "deployment_catalog_bytes",
                    "retained_manifest_bytes",
                )
            },
            release=release,
            steps=[
                row
                for row in supplied["plan"]["steps"]
                if row["release_instance_id"] == supplied["release_instance_id"]
            ],
            values_bytes=content,
            worker_builds=[],
        )
