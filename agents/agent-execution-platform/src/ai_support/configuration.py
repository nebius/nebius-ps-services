"""Pure, unqualified configuration compilation and exact signed artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import PurePosixPath

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from jsonschema import Draft202012Validator, ValidationError

from ai_support.contracts import DATA, ContractRegistry, canonical_json


def compile_tenant_budget(policy):
    ContractRegistry().validate("TenantBudgetPolicy", policy)
    dimensions = {
        "tokens",
        "tool_calls",
        "cost_microunits",
        "execution_cpu_millicores",
        "execution_memory_bytes",
        "execution_pods",
    }
    rows = policy["dimensions"]
    if len(rows) != len(dimensions) or {x["dimension"] for x in rows} != dimensions:
        raise ValueError("Budget dimensions must be complete and unique")
    for row in rows:
        allocations = row["domain_allocations"]
        if (
            type(row["tenant_limit"]) is not int
            or row["tenant_limit"] < 0
            or any(type(v) is not int or v < 0 for v in allocations.values())
        ):
            raise ValueError("Finite integer allocations required")
        if sum(allocations.values()) > row["tenant_limit"]:
            raise ValueError("Budget overallocated")
        if row["dimension"].startswith("execution_") and any(
            allocations[d] != 0 for d in ("knowledge_db", "memory_db")
        ):
            raise ValueError("Execution budget belongs to application")
    return {
        "revision": policy["revision"],
        "policy_sha256": hashlib.sha256(canonical_json(policy)).hexdigest(),
        "policy": json.loads(canonical_json(policy)),
        "qualified_for_runtime": False,
    }


def unique(rows, field):
    result = {r[field]: r for r in rows}
    if len(result) != len(rows):
        raise ValueError("Duplicate catalog identity")
    return result


def safe_path(value):
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or any(p in (".", "..") for p in value.split("/"))
        or "\\" in value
        or "%" in value
    ):
        raise ValueError("Unsafe artifact path")
    return path


def compile_role_catalog(capabilities, catalog):
    for name, value in (("capabilities", capabilities), ("role-catalog", catalog)):
        schema = json.loads((DATA / "schemas" / (name + ".schema.json")).read_text())
        try:
            Draft202012Validator(schema).validate(value)
        except ValidationError as exc:
            raise ValueError("Invalid catalog") from exc
    skills = unique(capabilities["skills"], "skill_id")
    unique(capabilities["skills"], "entrypoint")
    roles = unique(catalog["roles"], "role_id")
    profiles = unique(capabilities["tool_profiles"], "profile_id")
    visiting: set[str] = set()
    closures: dict[str, set[str]] = {}

    def closure(name):
        if name not in skills or name in visiting:
            raise ValueError("Missing or cyclic skill dependency")
        if name not in closures:
            visiting.add(name)
            row = skills[name]
            safe_path(row["entrypoint"])
            if row["content_kind"] != "instruction_only":
                raise ValueError("Executable amplification denied")
            result = {name}
            for dependency in row["depends_on_skill_ids"]:
                result |= closure(dependency)
            closures[name] = result
            visiting.remove(name)
        return closures[name]

    for name in skills:
        closure(name)
    compiled = []
    for role in roles.values():
        required: set[str] = set()
        for name in role["required_skills"]:
            required |= closure(name)
        for reference in role["required_references"]:
            safe_path(reference)
        if any(p not in profiles for p in role["tool_profiles"]):
            raise ValueError("Unknown tool profile")
        compiled.append(
            {
                "role_id": role["role_id"],
                "required_skill_ids": sorted(required),
                "tool_profile_ids": list(role["tool_profiles"]),
                "executable_skill_ids": [],
            }
        )
    return {
        "roles": compiled,
        "qualified_for_runtime": False,
        "catalog_sha256": hashlib.sha256(canonical_json(catalog)).hexdigest(),
    }


def compile_tool_definitions(definitions):
    registry = ContractRegistry()
    for definition in definitions:
        registry.validate("ToolDefinition", definition)
    unique(definitions, "tool_id")
    unique(definitions, "name")
    return {"tools": json.loads(canonical_json(definitions)), "qualified_for_runtime": False}


def verify_role_artifact(
    *, artifact_root, relative_path, release_manifest, artifact_id, signature, public_key_pem
):
    ContractRegistry().validate("ReleaseManifest", release_manifest)
    key = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
        raise ValueError("Unsupported signing key")
    try:
        key.verify(
            signature,
            canonical_json(release_manifest),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise ValueError("Invalid release signature") from exc
    path = safe_path(relative_path)
    artifacts = unique(release_manifest["artifacts"], "artifact_id")
    artifact = artifacts.get(artifact_id)
    if artifact is None or artifact["kind"] != "skill_bundle" or artifact["digest_kind"] != "blob":
        raise ValueError("Not an instruction artifact")
    descriptor = os.open(artifact_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        with os.fdopen(leaf, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_mode & 0o111
                or before.st_size > 4 * 1024 * 1024
            ):
                raise ValueError("Unsafe instruction artifact")
            data = stream.read(4 * 1024 * 1024 + 1)
            after = os.fstat(stream.fileno())
            if len(data) > 4 * 1024 * 1024 or (
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("Artifact changed")
    except OSError as exc:
        raise ValueError("Unsafe artifact path") from exc
    finally:
        os.close(descriptor)
    digest = hashlib.sha256(data).hexdigest()
    if digest != artifact["digest"]:
        raise ValueError("Artifact digest differs")
    return {
        "artifact_digest": digest,
        "release_id": release_manifest["release_id"],
        "qualified_for_runtime": False,
    }
