"""Unsigned current declarations test selection only, never plan admission."""

import copy
import importlib
import json
import os
import socket
import subprocess
from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path

import psycopg
import pytest
import rfc8785
from tests.unit.installation_fixtures import fixture


def encoded(value):
    return json.dumps(value).encode()


def digest(value):
    return sha256(value).hexdigest()


@pytest.fixture(scope="module")
def declared():
    # Reuse the selected current control unit, keeping deterministic local IDs.
    # Values compilation and runtime authority remain outside this pure fixture.
    request = fixture(compile_values=False)
    profile, plan = request["profile"], request["plan"]
    manifest = json.loads(request["raw_manifest"])
    imported = next(s for s in plan["steps"] if s["unit_id"] == "configuration-import")
    step = next(s for s in plan["steps"] if s["unit_id"] == "protected-control")
    release = next(
        r for r in plan["releases"] if r["release_instance_id"] == step["release_instance_id"]
    )
    release.update(
        release_instance_id="protected-control-release",
        release_name="protected-control-release",
        operation_id="protected-control-operation",
        attempt_id="protected-control-attempt",
        delivery_needs=[
            dict(
                kind="postcondition",
                step_id=imported["step_id"],
                postcondition_id="candidate-revision-imported",
            )
        ],
        artifact_bindings={"chart:aep": "chart:aep", "image:aep-backend": "image:aep-backend"},
    )
    step.update(
        step_id="protected-control-step",
        unit_id="protected-control",
        phase=9,
        needs=[imported["step_id"]],
        postcondition_ids=["protected-control-ready"],
        release_instance_id=release["release_instance_id"],
        workload_ids=["protected-control"],
        site_binding_id=None,
        operation_id=release["operation_id"],
        attempt_id=release["attempt_id"],
        build_id=None,
    )
    return profile, manifest, plan


def request_for(values):
    profile, manifest, plan = copy.deepcopy(values)
    raw = encoded(manifest)
    profile["spec"]["release_manifest_digest"] = digest(raw)
    plan["release_manifest_digest"] = digest(raw)
    return dict(
        profile_bytes=encoded(profile),
        release_manifest_bytes=raw,
        plan_bytes=encoded(plan),
        step_id="protected-control-step",
    )


def compile_request(request):
    return importlib.import_module("aep_deployment.control_selection").compile_control_selection(
        **request
    )


def test_deterministic_closed_selection_and_distinct_digest_semantics(declared):
    request = request_for(declared)
    original = copy.deepcopy(request)
    result = compile_request(request)
    assert request == original
    assert compile_request(request) == result
    assert result.sha256 == digest(result.canonical_bytes)
    assert result.qualified_for_runtime is False
    value = json.loads(result.canonical_bytes)
    assert rfc8785.dumps(value) == result.canonical_bytes
    assert value["qualified_for_runtime"] is False
    assert value["inputs"]["profile_bytes_sha256"] == digest(request["profile_bytes"])
    assert value["inputs"]["profile_sha256"] == digest(
        rfc8785.dumps(json.loads(request["profile_bytes"]))
    )
    assert value["inputs"]["configuration_digest"] == declared[0]["spec"]["configuration_digest"]
    assert value["inputs"]["profile_sha256"] != value["inputs"]["configuration_digest"]
    assert value["inputs"]["plan_bytes_sha256"] == digest(request["plan_bytes"])
    assert value["inputs"]["release_manifest_sha256"] == digest(request["release_manifest_bytes"])
    assert value["delivery"]["storage"] == "Secret"
    assert value["command"] == [
        "/opt/aep/venv/bin/python",
        "-I",
        "-B",
        "-m",
        "ai_support.deployment_control.control_supervisor",
        "serve",
    ]
    assert value["listener"] == {"host": "0.0.0.0", "port": 8443, "mtls_required": True}
    assert value["service"]["kind"] == "ClusterIP"
    assert value["filesystem"]["writable"] == {
        "path": "/run/aep-control",
        "medium": "Memory",
        "size_bytes": 8 * 1024 * 1024,
        "private": True,
    }
    assert value["filesystem"]["bootstrap"]["path"] == "/run/aep-bootstrap"
    assert value["filesystem"]["bootstrap"]["read_only"] is True
    assert "actual-helm-secret-custody" in value["unresolved_obligations"]
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True


def selected(values):
    profile, manifest, plan = values
    step = next(s for s in plan["steps"] if s["unit_id"] == "protected-control")
    release = next(
        r for r in plan["releases"] if r["release_instance_id"] == step["release_instance_id"]
    )
    image = next(a for a in manifest["artifacts"] if a["catalog_id"] == "image:aep-backend")
    return profile, manifest, plan, step, release, image


@pytest.mark.parametrize(
    "field,value",
    [
        ("phase", 8),
        ("phase", True),
        ("phase", 9.0),
        ("unit_id", "activation"),
        ("workload_ids", ["lifecycle"]),
        ("needs", []),
        ("needs", ["activation"]),
        ("operation_id", None),
        ("attempt_id", "other"),
        ("release_instance_id", "product"),
        ("site_binding_id", "site"),
        ("build_id", "candidate-build"),
    ],
)
def test_selected_step_mutations(declared, field, value):
    values = copy.deepcopy(declared)
    selected(values)[3][field] = value
    with pytest.raises(ValueError):
        compile_request(request_for(values))


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "other"),
        ("namespace", "other"),
        ("cluster_binding", "other"),
        ("chart_id", "chart:other"),
        ("profile", "central"),
        ("delivery_owner", "flux"),
        ("mode", "reuse"),
        ("ownership_evidence_ref", "claim"),
        ("site_binding_id", "site"),
        ("operation_id", "other"),
        ("attempt_id", None),
        ("source", {"kind": "release", "artifact_id": "image:aep-backend"}),
        ("artifact_bindings", {"chart:aep": "chart:aep"}),
        ("delivery_needs", []),
        ("storage", "ConfigMap"),
    ],
)
def test_selected_release_mutations(declared, field, value):
    values = copy.deepcopy(declared)
    selected(values)[4][field] = value
    with pytest.raises(ValueError):
        compile_request(request_for(values))


@pytest.mark.parametrize(
    "field,value",
    [
        ("origin", "upstream_vendor"),
        ("kind", "tool"),
        ("platforms", []),
        ("platforms", ["linux/arm64"]),
        ("repository", "example.invalid/aep:latest"),
        ("repository", "example.invalid/aep@sha256:" + "a" * 64),
        ("transport", "https"),
        ("digest_kind", "blob"),
        ("catalog_id", "image:other"),
        ("dependencies", ["missing-artifact"]),
        ("dependencies", ["image:aep-backend"]),
    ],
)
def test_selected_image_mutations(declared, field, value):
    values = copy.deepcopy(declared)
    selected(values)[5][field] = value
    with pytest.raises(ValueError):
        compile_request(request_for(values))


@pytest.mark.parametrize(
    "field,value",
    [
        ("deployment_id", "other"),
        ("owner_id", "other"),
        ("cluster_binding", "other"),
        ("configuration_digest", "f" * 64),
        ("deployment_catalog_digest", "b" * 64),
        ("schema_version", True),
        ("schema_version", 1.0),
        ("enabled_workload_ids", ["lifecycle"]),
    ],
)
def test_plan_binding_mutations(declared, field, value):
    values = copy.deepcopy(declared)
    values[2][field] = value
    with pytest.raises(ValueError):
        compile_request(request_for(values))


@pytest.mark.parametrize(
    "case",
    [
        "duplicate-step",
        "duplicate-release",
        "duplicate-coordinate",
        "duplicate-artifact-id",
        "duplicate-image-family",
        "duplicate-chart-family",
        "duplicate-control-unit",
        "other-control-workload",
        "duplicate-import-unit",
        "import-phase",
        "import-workload",
        "import-postcondition",
        "import-owner",
        "import-namespace",
        "import-operation",
        "import-release-sharing",
        "missing-import",
        "dependency-missing",
        "dependency-cycle",
        "dependency-late",
        "delivery-step",
        "delivery-postcondition",
        "delivery-release-only",
        "delivery-extra",
        "extra-binding",
        "substituted-binding",
        "chart-source-kind",
        "chart-origin",
        "chart-kind",
        "dependency-family-substitution",
        "transitive-cycle",
        "manifest-selection",
        "schema-digest",
        "profile-owner",
        "profile-namespace",
        "profile-configuration",
        "profile-namespace-collision",
        "unsafe-integer",
        "data-version-order",
        "control-character",
    ],
)
def test_security_sensitive_reference_mutations(declared, case):
    values = copy.deepcopy(declared)
    profile, manifest, plan, step, release, image = selected(values)
    imported = next(s for s in plan["steps"] if s["unit_id"] == "configuration-import")
    import_release = next(
        r for r in plan["releases"] if r["release_instance_id"] == imported["release_instance_id"]
    )
    chart = next(a for a in manifest["artifacts"] if a["catalog_id"] == "chart:aep")
    if case == "duplicate-step":
        plan["steps"].append(dict(step, phase=8))
    elif case == "duplicate-release":
        plan["releases"].append(dict(release, owner_id="other"))
    elif case == "duplicate-coordinate":
        plan["releases"].append(dict(release, release_instance_id="other"))
    elif case == "duplicate-artifact-id":
        manifest["artifacts"].append(dict(image, name="other"))
    elif case in {"duplicate-image-family", "duplicate-chart-family"}:
        manifest["artifacts"].append(dict(image if "image" in case else chart, artifact_id="other"))
    elif case in {"duplicate-control-unit", "other-control-workload"}:
        plan["steps"].append(
            dict(
                step,
                step_id="other",
                unit_id="other" if case == "other-control-workload" else "protected-control",
            )
        )
    elif case == "duplicate-import-unit":
        plan["steps"].append(dict(imported, step_id="other-import"))
    elif case == "import-phase":
        imported["phase"] = 8
    elif case == "import-workload":
        imported["workload_ids"] = ["protected-control"]
    elif case == "import-postcondition":
        imported["postcondition_ids"].remove("candidate-revision-imported")
    elif case == "import-owner":
        import_release["owner_id"] = "other"
    elif case == "import-namespace":
        import_release["namespace"] = "other"
    elif case == "import-operation":
        imported["operation_id"] = "other"
    elif case == "import-release-sharing":
        imported["release_instance_id"] = release["release_instance_id"]
    elif case == "missing-import":
        plan["steps"].remove(imported)
    elif case == "dependency-missing":
        imported["needs"] = ["missing"]
    elif case == "dependency-cycle":
        imported["needs"] = [imported["step_id"]]
    elif case == "dependency-late":
        imported["needs"] = [step["step_id"]]
    elif case == "delivery-step":
        release["delivery_needs"][0]["step_id"] = "activation"
    elif case == "delivery-postcondition":
        release["delivery_needs"][0]["postcondition_id"] = "no-activation"
    elif case == "delivery-release-only":
        release["delivery_needs"] = [
            dict(
                kind="objects_delivered", release_instance_id=import_release["release_instance_id"]
            )
        ]
    elif case == "delivery-extra":
        release["delivery_needs"].append(
            dict(kind="objects_delivered", release_instance_id="product")
        )
    elif case == "extra-binding":
        release["artifact_bindings"]["wheel:aep-python"] = "wheel:aep-python"
    elif case == "substituted-binding":
        release["artifact_bindings"]["image:aep-backend"] = "wheel:aep-python"
    elif case == "chart-source-kind":
        release["source"].update(
            kind="git", repository_binding_id="repo", commit="a" * 40, chart_path="chart"
        )
    elif case == "chart-origin":
        chart["origin"] = "upstream_vendor"
    elif case == "chart-kind":
        chart["kind"] = "tool"
    elif case == "dependency-family-substitution":
        dependency = next(
            a for a in manifest["artifacts"] if a["artifact_id"] == image["dependencies"][0]
        )
        manifest["artifacts"].append(dict(dependency, artifact_id="substitute"))
        image["dependencies"].append("substitute")
    elif case == "transitive-cycle":
        dependency = next(
            a for a in manifest["artifacts"] if a["artifact_id"] == image["dependencies"][0]
        )
        dependency["dependencies"] = [image["artifact_id"]]
    elif case == "manifest-selection":
        manifest["selected_workload_ids"].remove("protected-control")
    elif case == "schema-digest":
        manifest["configuration_schema_digest"] = "a" * 64
    elif case == "profile-owner":
        profile["metadata"]["owner"] = "other"
    elif case == "profile-namespace":
        profile["spec"]["namespace_bindings"]["control"] = "other"
    elif case == "profile-configuration":
        profile["spec"]["configuration_digest"] = "f" * 64
    elif case == "profile-namespace-collision":
        profile["spec"]["namespace_bindings"]["data"] = profile["spec"]["namespace_bindings"][
            "control"
        ]
    elif case == "unsafe-integer":
        manifest["maximum_supported_data_version"] = 2**53
    elif case == "data-version-order":
        manifest["minimum_supported_data_version"] = manifest["maximum_supported_data_version"] + 1
    elif case == "control-character":
        release["delivery_owner_ref"] = "private\nmarker"
    with pytest.raises(ValueError, match="^control_selection_invalid$") as caught:
        compile_request(request_for(values))
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("target", ["profile_bytes", "release_manifest_bytes", "plan_bytes"])
@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"[]",
        b"null",
        b"true",
        b"{} trailing",
        b'"\xff"',
        b'{"private":"marker","private":0}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":-Infinity}',
        b'{"x":1e999}',
        rb'{"x":"\ud800"}',
        b'{"x":' * 66 + b"0" + b"}" * 66,
    ],
)
def test_malformed_inputs_fail_sanitized_before_schema_reads(declared, monkeypatch, target, bad):
    request = request_for(declared)
    module = importlib.import_module("aep_deployment.control_selection")
    request[target] = bad

    def no_read(*_args, **_kwargs):
        pytest.fail("Malformed input reached schema IO")

    monkeypatch.setattr(Path, "open", no_read)
    with pytest.raises(ValueError, match="^control_selection_invalid$") as caught:
        module.compile_control_selection(**request)
    assert caught.value.__suppress_context__
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("target", ["profile_bytes", "release_manifest_bytes", "plan_bytes"])
@pytest.mark.parametrize("kind", ["subclass", "bytearray", "bool", "node-limit", "byte-limit"])
def test_concrete_type_and_resource_bounds(declared, target, kind):
    request = request_for(declared)

    class Bytes(bytes):
        pass

    limits = {
        "profile_bytes": 1024 * 1024,
        "release_manifest_bytes": 16 * 1024 * 1024,
        "plan_bytes": 16 * 1024 * 1024,
    }
    request[target] = {
        "subclass": lambda: Bytes(request[target]),
        "bytearray": lambda: bytearray(request[target]),
        "bool": lambda: True,
        "node-limit": lambda: b'{"x":[' + b"0," * 100_000 + b"0]}",
        "byte-limit": lambda: b" " * (limits[target] + 1),
    }[kind]()
    with pytest.raises(ValueError, match="^control_selection_invalid$"):
        compile_request(request)


@pytest.mark.parametrize("step_id", [None, True, 1, "", "x" * 513, "missing", "private\nmarker"])
def test_exact_step_identifier(declared, step_id):
    request = request_for(declared)
    request["step_id"] = step_id
    with pytest.raises(ValueError, match="^control_selection_invalid$"):
        compile_request(request)


@pytest.mark.parametrize("target", ["profile_bytes", "plan_bytes"])
def test_manifest_wire_digest_must_match_both_inputs(declared, target):
    request = request_for(declared)
    value = json.loads(request[target])
    (value["spec"] if target == "profile_bytes" else value)["release_manifest_digest"] = "a" * 64
    request[target] = encoded(value)
    with pytest.raises(ValueError):
        compile_request(request)


def test_reserializing_manifest_requires_exact_rebinding(declared):
    request = request_for(declared)
    before = compile_request(request)
    request["release_manifest_bytes"] += b"\n"
    with pytest.raises(ValueError):
        compile_request(request)
    for key in ("profile_bytes", "plan_bytes"):
        value = json.loads(request[key])
        (value["spec"] if key == "profile_bytes" else value)["release_manifest_digest"] = digest(
            request["release_manifest_bytes"]
        )
        request[key] = encoded(value)
    after = compile_request(request)
    assert after.sha256 != before.sha256
    assert json.loads(after.canonical_bytes)["image"] == json.loads(before.canonical_bytes)["image"]


def test_profile_wire_and_canonical_digests_remain_distinct(declared):
    request = request_for(declared)
    before = json.loads(compile_request(request).canonical_bytes)
    request["profile_bytes"] = json.dumps(
        json.loads(request["profile_bytes"]), sort_keys=True
    ).encode()
    after = json.loads(compile_request(request).canonical_bytes)
    assert before["inputs"]["profile_sha256"] == after["inputs"]["profile_sha256"]
    assert before["inputs"]["profile_bytes_sha256"] != after["inputs"]["profile_bytes_sha256"]


def test_selection_has_no_target_io_or_environment_selection(declared, monkeypatch):
    request = request_for(declared)
    expected = compile_request(request)
    module = importlib.import_module("aep_deployment.control_selection")
    allowed = {module.DATA / "domain.schema.json", module.DATA / "deployment-plan.schema.json"}
    opened = []
    original_open = Path.open

    def schema_only(path, mode="r", *args, **kwargs):
        assert path in allowed
        assert mode in {"r", "rb"}
        opened.append(path)
        return original_open(path, mode, *args, **kwargs)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Selector attempted target IO")

    monkeypatch.setattr(Path, "open", schema_only)
    for owner, name in (
        (psycopg, "connect"),
        (socket, "socket"),
        (subprocess, "Popen"),
        (os, "system"),
        (os, "open"),
    ):
        monkeypatch.setattr(owner, name, forbidden)
    for name in ("KUBECONFIG", "HELM_DRIVER", "AEP_CONTROL_COMMAND", "AEP_CONTROL_PORT"):
        monkeypatch.setenv(name, "private-marker-must-not-be-used")
    assert compile_request(request) == expected
    assert opened and set(opened) == allowed
    assert b"private-marker" not in expected.canonical_bytes


def test_closed_output_and_operation_specific_service(declared):
    request = request_for(declared)
    before = json.loads(compile_request(request).canonical_bytes)
    assert set(before) == {
        "schema_version",
        "scope",
        "qualified_for_runtime",
        "inputs",
        "selection",
        "delivery",
        "image",
        "command",
        "listener",
        "service",
        "filesystem",
        "unresolved_obligations",
    }
    assert before["filesystem"]["root_read_only"] is True
    assert before["filesystem"]["spill_allowed"] is False
    assert before["service"]["public_route"] is False
    values = copy.deepcopy(declared)
    _, _, _, step, release, _ = selected(values)
    step["attempt_id"] = release["attempt_id"] = "new-attempt"
    after = json.loads(compile_request(request_for(values)).canonical_bytes)
    assert before["service"]["name"] != after["service"]["name"]
    assert before["command"] == after["command"]
    assert before["filesystem"] == after["filesystem"]


def test_exact_byte_bounds_are_inclusive(declared):
    request = request_for(declared)
    request["release_manifest_bytes"] += b" " * (
        16 * 1024 * 1024 - len(request["release_manifest_bytes"])
    )
    for key, limit in (("profile_bytes", 1024 * 1024), ("plan_bytes", 16 * 1024 * 1024)):
        value = json.loads(request[key])
        (value["spec"] if key == "profile_bytes" else value)["release_manifest_digest"] = digest(
            request["release_manifest_bytes"]
        )
        raw = encoded(value)
        request[key] = raw + b" " * (limit - len(raw))
    assert compile_request(request).qualified_for_runtime is False


def test_configuration_import_workload_must_be_enabled(declared):
    values = copy.deepcopy(declared)
    values[2]["enabled_workload_ids"].remove("lifecycle")
    with pytest.raises(ValueError, match="^control_selection_invalid$"):
        compile_request(request_for(values))


@pytest.mark.parametrize("case", ["operation-collision", "import-chart", "import-image"])
def test_selected_dependency_retains_original_identity(declared, case):
    values = copy.deepcopy(declared)
    _, _, plan, step, release, _ = selected(values)
    imported = next(s for s in plan["steps"] if s["unit_id"] == "configuration-import")
    import_release = next(
        r for r in plan["releases"] if r["release_instance_id"] == imported["release_instance_id"]
    )
    if case == "operation-collision":
        for key in ("operation_id", "attempt_id"):
            step[key] = release[key] = imported[key]
    elif case == "import-chart":
        import_release["source"]["artifact_id"] = "image:aep-backend"
    else:
        import_release["artifact_bindings"]["image:aep-backend"] = "wheel:aep-python"
    with pytest.raises(ValueError, match="^control_selection_invalid$"):
        compile_request(request_for(values))


def test_artifact_ids_are_joined_without_equating_them_to_catalog_ids(declared):
    values = copy.deepcopy(declared)
    _, manifest, plan, _, _, _ = selected(values)
    aliases = {"image:aep-backend": "backend-build-one", "chart:aep": "chart-build-one"}
    for artifact in manifest["artifacts"]:
        artifact["artifact_id"] = aliases.get(artifact["artifact_id"], artifact["artifact_id"])
        artifact["dependencies"] = [aliases.get(key, key) for key in artifact["dependencies"]]
    for release in plan["releases"]:
        release["artifact_bindings"] = {
            family: aliases.get(key, key) for family, key in release["artifact_bindings"].items()
        }
        release["source"]["artifact_id"] = aliases.get(
            release["source"]["artifact_id"], release["source"]["artifact_id"]
        )
    for build in plan["worker_builds"]:
        build["image_artifact_id"] = aliases.get(
            build["image_artifact_id"], build["image_artifact_id"]
        )
    value = json.loads(compile_request(request_for(values)).canonical_bytes)
    assert value["image"]["artifact_id"] == "backend-build-one"
    assert value["image"]["catalog_id"] == "image:aep-backend"
    assert value["delivery"]["chart_artifact_id"] == "chart-build-one"


@pytest.mark.parametrize("field", ["canonical_bytes", "sha256", "qualified_for_runtime"])
def test_all_result_fields_are_immutable(declared, field):
    result = compile_request(request_for(declared))
    with pytest.raises(FrozenInstanceError):
        setattr(result, field, "changed")
    with pytest.raises(TypeError):
        type(result)(result.canonical_bytes, result.sha256, qualified_for_runtime=True)


@pytest.mark.parametrize("value", [True, 2.0])
def test_manifest_requires_concrete_integer_fields(declared, value):
    values = copy.deepcopy(declared)
    values[1]["maximum_supported_data_version"] = value
    with pytest.raises(ValueError, match="^control_selection_invalid$"):
        compile_request(request_for(values))
