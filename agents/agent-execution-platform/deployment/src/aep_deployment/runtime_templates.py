"""Local, unqualified C-21 template compilation. No deployment or image execution."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
from dataclasses import dataclass, field
from pathlib import Path

import rfc8785
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from aep_deployment.foundation import DATA, compile_profile

MAX_INPUT_BYTES = 1024 * 1024
MAX_SAFE_INTEGER = 2**53 - 1
_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*"
_REPOSITORY = re.compile(
    rf"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
    rf"(?::[0-9]{{1,5}})?/{_COMPONENT}(?:/{_COMPONENT})*"
)


@dataclass(frozen=True, slots=True, repr=False)
class RuntimeContent:
    canonical_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("runtime_content_json")
        result[key] = value
    return result


def parse_input(raw: bytes) -> dict:
    """Parse concrete bounded input bytes without accepting lossy Unicode or JSON."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_INPUT_BYTES:
        raise ValueError("runtime_content_input")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
        if type(value) is not dict:
            raise ValueError
        # RFC8785 rejects non-finite numbers, lone surrogates and unsafe integers.
        rfc8785.dumps(value)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError("runtime_content_json") from None


def _digest(value) -> str:
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


def _positive(value) -> int:
    if type(value) is not int or not 0 < value <= MAX_SAFE_INTEGER:
        raise ValueError("runtime_content_resources")
    return value


def compile_runtime_content(
    *, profile_bytes: bytes, release_manifest_bytes: bytes, resource_profile_id: str
) -> RuntimeContent:
    """Bind supplied bytes and render one fixed template; signatures are not verified."""
    profile = parse_input(profile_bytes)
    manifest = parse_input(release_manifest_bytes)
    try:
        compiled = compile_profile(profile)
        schema = json.loads((DATA / "domain.schema.json").read_text())
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/ReleaseManifest"}, format_checker=FormatChecker()
        ).validate(manifest)
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise ValueError("runtime_content_schema") from None
    manifest_digest = hashlib.sha256(release_manifest_bytes).hexdigest()
    if profile["spec"]["release_manifest_digest"] != manifest_digest:
        raise ValueError("runtime_content_manifest_digest")
    policy = profile["spec"]["resource_management"]
    profiles = policy["workload_profiles"]
    if len({p["profile_id"] for p in profiles}) != len(profiles):
        raise ValueError("runtime_content_profile_identity")
    selected = [p for p in profiles if p["profile_id"] == resource_profile_id]
    if len(selected) != 1 or selected[0]["workload_class"] != "runtime":
        raise ValueError("runtime_content_profile_identity")
    resource = selected[0]
    artifacts = manifest["artifacts"]
    if len({a["artifact_id"] for a in artifacts}) != len(artifacts):
        raise ValueError("runtime_content_artifact_identity")
    images = [a for a in artifacts if a["catalog_id"] == "image:aep-agent-runner"]
    if len(images) != 1:
        raise ValueError("runtime_content_artifact_identity")
    image = images[0]
    if (
        image["kind"] != "image"
        or image["origin"] != "first_party"
        or image["transport"] != "oci"
        or image["digest_kind"] != "oci_manifest"
        or image["platforms"] != ["linux/amd64"]
        or _REPOSITORY.fullmatch(image["repository"]) is None
    ):
        raise ValueError("runtime_content_image")
    registry = image["repository"].split("/", 1)[0]
    if ":" in registry and not 0 < int(registry.rsplit(":", 1)[1]) <= 65535:
        raise ValueError("runtime_content_image")
    resources = {}
    for side in ("requests", "limits"):
        quantities = resource[side]
        resources[side] = {
            "cpu": f"{_positive(quantities['cpu_millicores'])}m",
            "memory": str(_positive(quantities["memory_bytes"])),
            "ephemeral-storage": str(_positive(quantities["ephemeral_bytes"])),
        }
    for name in ("cpu_millicores", "memory_bytes", "ephemeral_bytes"):
        if resource["requests"][name] > resource["limits"][name]:
            raise ValueError("runtime_content_resources")
    if resource["requests"]["memory_bytes"] != resource["limits"]["memory_bytes"]:
        raise ValueError("runtime_content_resources")
    scratch = resource["limits"]["ephemeral_bytes"] - _positive(resource["storage_reserve_bytes"])
    _positive(scratch)
    template = {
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
            "securityContext": {
                "runAsNonRoot": True,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": "coordinator",
                    "image": image["repository"] + "@sha256:" + image["digest"],
                    "securityContext": {
                        "readOnlyRootFilesystem": True,
                        "allowPrivilegeEscalation": False,
                        "privileged": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                    "resources": resources,
                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                }
            ],
            "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": str(scratch)}}],
        },
    }
    content = rfc8785.dumps(
        {
            "format": "aep-c21-runtime-content-v1",
            "qualified_for_runtime": False,
            "inputs": {
                "profile_sha256": compiled["profile_sha256"],
                "resource_profile_id": resource_profile_id,
                "resource_profile_sha256": _digest(resource),
                "resource_policy_sha256": _digest(policy),
                "release_manifest_sha256": manifest_digest,
                "artifact_id": image["artifact_id"],
                "image_digest": image["digest"],
            },
            "template_sha256": _digest(template),
            "pod_template": template,
            "unresolved_obligations": [
                "authenticated_release_and_configuration_provenance",
                "current_full_resource_policy_admission",
                "ready_project_execution_binding_and_namespace",
                "dedicated_coordinator_service_account_never_default",
                "current_task_epoch_lease_and_capabilities",
                "image_entrypoint_nonroot_user_group_and_writable_volume_qualification",
                "core_node_default_runtime_seccomp_and_namespace_pod_security_qualification",
                "measured_response_reserve_storage_pid_inode_and_node_capacity",
            ],
        }
    )
    return RuntimeContent(content, hashlib.sha256(content).hexdigest())


def _open_parent(path: Path) -> int:
    if not path.name or path.name in (".", "..") or ".." in path.parts:
        raise ValueError("runtime_content_path")
    directory = os.open("/" if path.is_absolute() else ".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parent.parts:
            if part in ("/", "."):
                continue
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        return directory
    except BaseException:
        os.close(directory)
        raise


def read_input(path: Path) -> bytes:
    """Bound file IO before parsing; refuse symlinks in every path component."""
    directory = _open_parent(path)
    try:
        descriptor = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
    finally:
        os.close(directory)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_INPUT_BYTES:
            raise ValueError("runtime_content_input")
        value = stream.read(MAX_INPUT_BYTES + 1)
        after = os.fstat(stream.fileno())
        if len(value) != before.st_size or (
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        ) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("runtime_content_input_changed")
        return value


def reject_output_aliases(output: Path, inputs: tuple[Path, ...]) -> None:
    """Protect input identities, including case-folded paths and hardlinks."""
    directory = _open_parent(output)
    try:
        try:
            target = os.stat(output.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        if not stat.S_ISREG(target.st_mode):
            raise ValueError("runtime_content_output")
    finally:
        os.close(directory)
    for path in inputs:
        directory = _open_parent(path)
        try:
            source = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            if (source.st_dev, source.st_ino) == (target.st_dev, target.st_ino):
                raise ValueError("runtime_content_output_is_input")
        finally:
            os.close(directory)


def publish_runtime_content(path: Path, result: RuntimeContent) -> None:
    """Atomically replace a regular output in a no-symlink directory walk."""
    directory = _open_parent(path)
    temporary = ".runtime-content-" + secrets.token_hex(16)
    created = False
    try:
        try:
            target = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            target = None
        if target is not None and not stat.S_ISREG(target.st_mode):
            raise ValueError("runtime_content_output")
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        created = True
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(result.canonical_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        created = False
    finally:
        if created:
            os.unlink(temporary, dir_fd=directory)
        os.close(directory)
