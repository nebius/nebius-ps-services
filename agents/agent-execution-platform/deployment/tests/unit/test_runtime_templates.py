"""Local rendering and file/CLI boundaries; no runtime or image qualification."""

import copy
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import rfc8785

from aep_deployment.runtime_templates import (
    MAX_INPUT_BYTES,
    MAX_SAFE_INTEGER,
    compile_runtime_content,
    parse_input,
    publish_runtime_content,
    read_input,
)

CONTRACTS = Path(__file__).resolve().parents[3] / "docs/contracts"


def candidates():
    rows = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    profile = copy.deepcopy(
        next(x["value"] for x in rows if x["name"] == "DeploymentProfile-valid")
    )
    profile["spec"]["namespace_bindings"] = {
        name: "fixture-" + name for name in profile["spec"]["namespace_bindings"]
    }
    manifest = copy.deepcopy(next(x["value"] for x in rows if x["name"] == "ReleaseManifest-valid"))
    image = next(x for x in manifest["artifacts"] if x["kind"] == "image")
    image.update(
        name="aep-agent-runner",
        artifact_id="image:aep-agent-runner",
        catalog_id="image:aep-agent-runner",
        repository="registry.example.invalid/product/aep-agent-runner",
    )
    manifest["artifacts"] = [image]
    return profile, manifest


def encode(profile, manifest):
    raw = json.dumps(manifest).encode()
    profile["spec"]["release_manifest_digest"] = hashlib.sha256(raw).hexdigest()
    return json.dumps(profile).encode(), raw


def render(profile, manifest, selected="runtime-test"):
    profile_bytes, release_manifest_bytes = encode(profile, manifest)
    return compile_runtime_content(
        profile_bytes=profile_bytes,
        release_manifest_bytes=release_manifest_bytes,
        resource_profile_id=selected,
    )


def test_exact_template_and_input_identities_are_immutable_and_unqualified():
    profile, manifest = candidates()
    profile_bytes, manifest_bytes = encode(profile, manifest)
    before = copy.deepcopy((profile, manifest))
    result = compile_runtime_content(
        profile_bytes=profile_bytes,
        release_manifest_bytes=manifest_bytes,
        resource_profile_id="runtime-test",
    )
    assert (profile, manifest) == before
    assert result.qualified_for_runtime is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.sha256 = "changed"
    value = json.loads(result.canonical_bytes)
    assert rfc8785.dumps(value) == result.canonical_bytes
    assert hashlib.sha256(result.canonical_bytes).hexdigest() == result.sha256
    policy = profile["spec"]["resource_management"]
    resource = policy["workload_profiles"][0]
    assert value["inputs"] == {
        "profile_sha256": hashlib.sha256(rfc8785.dumps(profile)).hexdigest(),
        "resource_policy_sha256": hashlib.sha256(rfc8785.dumps(policy)).hexdigest(),
        "resource_profile_id": "runtime-test",
        "resource_profile_sha256": hashlib.sha256(rfc8785.dumps(resource)).hexdigest(),
        "release_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "artifact_id": "image:aep-agent-runner",
        "image_digest": manifest["artifacts"][0]["digest"],
    }
    expected = {
        "metadata": {},
        "spec": {
            "os": {"name": "linux"},
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "nodeSelector": {
                "kubernetes.io/os": "linux",
                "kubernetes.io/arch": "amd64",
                "scheduling.agent-execution-platform.io/pool": "core",
            },
            "securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [
                {
                    "name": "coordinator",
                    "image": "registry.example.invalid/product/aep-agent-runner@sha256:"
                    + manifest["artifacts"][0]["digest"],
                    "securityContext": {
                        "readOnlyRootFilesystem": True,
                        "allowPrivilegeEscalation": False,
                        "privileged": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                    "resources": {
                        "requests": {
                            "cpu": "500m",
                            "memory": "2147483648",
                            "ephemeral-storage": "4294967296",
                        },
                        "limits": {
                            "cpu": "2000m",
                            "memory": "2147483648",
                            "ephemeral-storage": "4294967296",
                        },
                    },
                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                }
            ],
            "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "4160749568"}}],
        },
    }
    assert value["pod_template"] == expected
    assert value["template_sha256"] == hashlib.sha256(rfc8785.dumps(expected)).hexdigest()
    assert value["qualified_for_runtime"] is False
    assert "dedicated_coordinator_service_account_never_default" in value["unresolved_obligations"]
    assert render(profile, manifest) == result


def test_complete_inputs_and_exact_raw_manifest_are_bound():
    profile, manifest = candidates()
    first = json.loads(render(profile, manifest).canonical_bytes)
    profile["spec"]["resource_management"]["workload_profiles"][1]["max_queue_items"] += 1
    second = json.loads(render(profile, manifest).canonical_bytes)
    assert first["pod_template"] == second["pod_template"]
    assert first["inputs"]["profile_sha256"] != second["inputs"]["profile_sha256"]
    assert first["inputs"]["resource_policy_sha256"] != second["inputs"]["resource_policy_sha256"]
    raw_profile, raw_manifest = encode(profile, manifest)
    with pytest.raises(ValueError, match="manifest_digest"):
        compile_runtime_content(
            profile_bytes=raw_profile,
            release_manifest_bytes=raw_manifest + b" ",
            resource_profile_id="runtime-test",
        )


@pytest.mark.parametrize(
    "case",
    [
        "missing_profile",
        "foreign_class",
        "duplicate_profile",
        "missing_image",
        "duplicate_image",
        "duplicate_artifact_id",
        "foreign_origin",
        "wrong_transport",
        "wrong_digest_kind",
        "wrong_platform",
        "extra_command",
        "extra_container",
        "zero_cpu",
        "boolean_memory",
        "float_cpu",
        "unsafe_integer",
        "cpu_request_over",
        "storage_request_over",
        "memory_unequal",
        "scratch_zero",
        "scratch_negative",
        "boolean_reserve",
        "profile_patch",
    ],
)
def test_invalid_bindings_resources_and_patches_fail_closed(case):
    profile, manifest = candidates()
    resource = profile["spec"]["resource_management"]["workload_profiles"][0]
    image = manifest["artifacts"][0]
    selected = "runtime-test"
    if case == "missing_profile":
        selected = "absent"
    elif case == "foreign_class":
        selected = "workspace-test"
    elif case == "duplicate_profile":
        duplicate = copy.deepcopy(resource)
        duplicate["max_queue_items"] += 1
        profile["spec"]["resource_management"]["workload_profiles"].append(duplicate)
    elif case == "missing_image":
        image["catalog_id"] = "image:other"
    elif case in ("duplicate_image", "duplicate_artifact_id"):
        duplicate = copy.deepcopy(image)
        if case == "duplicate_image":
            duplicate["artifact_id"] = "image:other"
        else:
            duplicate["catalog_id"] = "image:other"
        manifest["artifacts"].append(duplicate)
    elif case == "foreign_origin":
        image["origin"] = "upstream"
    elif case == "wrong_transport":
        image["transport"] = "https"
    elif case == "wrong_digest_kind":
        image["digest_kind"] = "blob"
    elif case == "wrong_platform":
        image["platforms"] = ["linux/arm64"]
    elif case == "extra_command":
        image["command"] = ["sh"]
    elif case == "extra_container":
        resource["containers"] = []
    elif case == "zero_cpu":
        resource["requests"]["cpu_millicores"] = 0
    elif case == "boolean_memory":
        resource["limits"]["memory_bytes"] = True
    elif case == "float_cpu":
        resource["requests"]["cpu_millicores"] = 500.0
    elif case == "unsafe_integer":
        resource["limits"]["cpu_millicores"] = MAX_SAFE_INTEGER + 1
    elif case == "cpu_request_over":
        resource["requests"]["cpu_millicores"] = 2001
    elif case == "storage_request_over":
        resource["requests"]["ephemeral_bytes"] += 1
    elif case == "memory_unequal":
        resource["requests"]["memory_bytes"] -= 1
    elif case == "scratch_zero":
        resource["storage_reserve_bytes"] = resource["limits"]["ephemeral_bytes"]
    elif case == "scratch_negative":
        resource["storage_reserve_bytes"] = resource["limits"]["ephemeral_bytes"] + 1
    elif case == "boolean_reserve":
        resource["storage_reserve_bytes"] = True
    else:
        profile["spec"]["pod_patch"] = {}
    with pytest.raises(ValueError):
        render(profile, manifest, selected)


@pytest.mark.parametrize(
    "repository",
    [
        "runner",
        "registry.example.invalid/runner:tag",
        "registry.example.invalid/runner@sha256:" + "a" * 64,
        "https://registry.example.invalid/runner",
        "user@registry.example.invalid/runner",
        "registry.example.invalid/../runner",
        "registry.example.invalid/runner?x=y",
        "registry.example.invalid/runner#x",
        "registry.example.invalid/runner\n",
        "registry.example.invalid:0/runner",
        "registry.example.invalid:65536/runner",
        "registry.example.invalid/Runner",
    ],
)
def test_no_image_reference_normalization_or_ambient_registry(repository):
    profile, manifest = candidates()
    manifest["artifacts"][0]["repository"] = repository
    with pytest.raises(ValueError):
        render(profile, manifest)


def test_exact_safe_integer_and_one_byte_scratch_boundary():
    profile, manifest = candidates()
    resource = profile["spec"]["resource_management"]["workload_profiles"][0]
    for side in ("requests", "limits"):
        for key in ("cpu_millicores", "memory_bytes", "ephemeral_bytes"):
            resource[side][key] = MAX_SAFE_INTEGER
    resource["storage_reserve_bytes"] = MAX_SAFE_INTEGER - 1
    spec = json.loads(render(profile, manifest).canonical_bytes)["pod_template"]["spec"]
    assert spec["containers"][0]["resources"]["limits"]["cpu"] == "9007199254740991m"
    assert spec["volumes"][0]["emptyDir"]["sizeLimit"] == "1"


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{} " * (MAX_INPUT_BYTES // 3 + 1),
        b'{"x":1,"x":2}',
        b'{"x":{"y":1,"y":2}}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":"\\ud800"}',
        b'{"x":"\xff"}',
        b"[]",
        b'{"x":9007199254740992}',
        b'{"x":' + b"[" * 2000 + b"0" + b"]" * 2000 + b"}",
    ],
)
def test_strict_input_bounds(raw):
    with pytest.raises(ValueError, match="runtime_content_"):
        parse_input(raw)


def test_exact_input_size_limit_and_valid_unicode():
    raw = '{"name":"\U0001f642"}'.encode()
    assert parse_input(raw + b" " * (MAX_INPUT_BYTES - len(raw))) == {"name": "\U0001f642"}


def test_atomic_output_refuses_symlinks_and_preserves_targets(tmp_path):
    result = render(*candidates())
    output = tmp_path / "result.json"
    output.write_bytes(b"original")
    publish_runtime_content(output, result)
    assert output.read_bytes() == result.canonical_bytes
    link = tmp_path / "link"
    link.symlink_to(output)
    with pytest.raises(ValueError):
        publish_runtime_content(link, result)
    assert output.read_bytes() == result.canonical_bytes
    directory = tmp_path / "directory"
    directory.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(directory, target_is_directory=True)
    with pytest.raises(OSError):
        publish_runtime_content(alias / "output", result)
    assert not list(directory.iterdir())
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "alias",
        "directory",
        "link",
        "result.json",
    ]


def test_input_file_bounds_and_no_leaf_symlinks(tmp_path):
    path = tmp_path / "input"
    path.write_bytes(b"{}")
    assert read_input(path) == b"{}"
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    with pytest.raises(OSError):
        read_input(alias)
    path.write_bytes(b" " * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ValueError):
        read_input(path)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError):
        read_input(fifo)


def test_failed_atomic_replace_preserves_existing_output_and_removes_temporary(
    tmp_path, monkeypatch
):
    result = render(*candidates())
    output = tmp_path / "output.json"
    output.write_bytes(b"previous")

    def refused(*args, **kwargs):
        raise OSError("injected filesystem refusal")

    monkeypatch.setattr(os, "replace", refused)
    with pytest.raises(OSError, match="filesystem refusal"):
        publish_runtime_content(output, result)
    assert output.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["output.json"]


def test_real_cli_success_and_failure_preserve_output(tmp_path):
    raw_profile, raw_manifest = encode(*candidates())
    profile, manifest, output = (
        tmp_path / name for name in ("profile.json", "manifest.json", "content.json")
    )
    profile.write_bytes(raw_profile)
    manifest.write_bytes(raw_manifest)
    command = [
        sys.executable,
        "-m",
        "aep_deployment.foundation",
        str(profile),
        "--release-manifest",
        str(manifest),
        "--resource-profile-id",
        "runtime-test",
        "--runtime-content-output",
        str(output),
    ]
    good = subprocess.run(command, capture_output=True, timeout=15, check=False)
    assert good.returncode == 0, good.stderr
    expected = compile_runtime_content(
        profile_bytes=raw_profile,
        release_manifest_bytes=raw_manifest,
        resource_profile_id="runtime-test",
    )
    assert output.read_bytes() == expected.canonical_bytes
    assert json.loads(good.stdout) == {"sha256": expected.sha256, "qualified_for_runtime": False}
    manifest.write_bytes(raw_manifest + b" ")
    bad = subprocess.run(command, capture_output=True, timeout=15, check=False)
    assert bad.returncode == 2
    assert output.read_bytes() == expected.canonical_bytes
    assert b"output was not published" in bad.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "content.json",
        "manifest.json",
        "profile.json",
    ]


@pytest.mark.parametrize("aliased", ["profile", "manifest"])
def test_real_cli_input_parent_alias_never_overwrites_inputs(tmp_path, aliased):
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    profile_bytes, manifest_bytes = encode(*candidates())
    profile, manifest = real / "profile.json", real / "manifest.json"
    profile.write_bytes(profile_bytes)
    manifest.write_bytes(manifest_bytes)
    output = profile if aliased == "profile" else manifest
    command = [
        sys.executable,
        "-m",
        "aep_deployment.foundation",
        str(alias / "profile.json" if aliased == "profile" else profile),
        "--release-manifest",
        str(alias / "manifest.json" if aliased == "manifest" else manifest),
        "--resource-profile-id",
        "runtime-test",
        "--runtime-content-output",
        str(output),
    ]
    result = subprocess.run(command, capture_output=True, timeout=15, check=False)
    assert result.returncode == 2
    assert profile.read_bytes() == profile_bytes
    assert manifest.read_bytes() == manifest_bytes


def test_real_cli_physical_input_alias_preserves_both_inputs(tmp_path):
    profile_bytes, manifest_bytes = encode(*candidates())
    profile, manifest = tmp_path / "profile.json", tmp_path / "manifest.json"
    profile.write_bytes(profile_bytes)
    manifest.write_bytes(manifest_bytes)
    # Case-folded path on macOS; an explicit hardlink on case-sensitive filesystems.
    output = tmp_path / "PROFILE.json"
    if not output.exists():
        os.link(profile, output)
    assert os.path.samefile(profile, output)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "aep_deployment.foundation",
            str(profile),
            "--release-manifest",
            str(manifest),
            "--resource-profile-id",
            "runtime-test",
            "--runtime-content-output",
            str(output),
        ],
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 2
    assert profile.read_bytes() == profile_bytes
    assert manifest.read_bytes() == manifest_bytes
