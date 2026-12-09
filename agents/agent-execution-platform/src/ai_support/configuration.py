"""Pure, unqualified configuration compilation and exact signed artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from pathlib import PurePosixPath

from jsonschema import Draft202012Validator, ValidationError

from ai_support import _protected_key
from ai_support.configuration_native_resources import _check_native_resource_reviews
from ai_support.configuration_project_models import _check_project_model_publications
from ai_support.contracts import DATA, ContractRegistry, canonical_json, strict_json
from ai_support.release_manifest import verify_release_manifest


def compile_tenant_budget(policy):
    ContractRegistry().validate("TenantBudgetPolicy", policy)
    _tenant_budget_policy(policy)
    return {
        "revision": policy["revision"],
        "policy_sha256": hashlib.sha256(canonical_json(policy)).hexdigest(),
        "policy": json.loads(canonical_json(policy)),
        "qualified_for_runtime": False,
    }


def _tenant_budget_policy(policy) -> None:
    """Shared semantics after the owning entry point validates its schema."""
    if type(policy["revision"]) is not int or not 1 <= policy["revision"] <= 2**53 - 1:
        raise ValueError("Exact positive safe integer budget revision required")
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
            or not 0 <= row["tenant_limit"] <= 2**53 - 1
            or any(type(v) is not int or not 0 <= v <= 2**53 - 1 for v in allocations.values())
        ):
            raise ValueError("Finite integer allocations required")
        if sum(allocations.values()) > row["tenant_limit"]:
            raise ValueError("Budget overallocated")
        if row["dimension"].startswith("execution_") and any(
            allocations[d] != 0 for d in ("knowledge_db", "memory_db")
        ):
            raise ValueError("Execution budget belongs to application")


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
    _tool_definition_identities(definitions)
    return {"tools": json.loads(canonical_json(definitions)), "qualified_for_runtime": False}


def _tool_definition_identities(definitions):
    """Shared identity policy after the owning caller's schema validation."""
    identities = unique(definitions, "tool_id")
    names = {(definition["server_id"], definition["name"]) for definition in definitions}
    if len(names) != len(definitions):
        raise ValueError("Duplicate tool name within a server namespace")
    return identities


def verify_role_artifact(
    *,
    artifact_root,
    relative_path,
    raw_manifest,
    artifact_id,
    detached_signature,
    trust_policy,
    public_key_pem,
    bundle_bytes,
    cosign_executable,
    cancel_event: threading.Event,
):
    """Consume a local instruction blob only after canonical manifest verification."""
    _protected_key.check_cancelled(cancel_event)
    verified = verify_release_manifest(
        cancel_event=cancel_event,
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
    )
    release_manifest = strict_json(verified.manifest_bytes)
    path = safe_path(relative_path)
    artifacts = unique(release_manifest["artifacts"], "artifact_id")
    artifact = artifacts.get(artifact_id)
    if artifact is None or artifact["kind"] != "skill_bundle" or artifact["digest_kind"] != "blob":
        raise ValueError("Not an instruction artifact")
    descriptor = os.open(artifact_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[:-1]:
            _protected_key.check_cancelled(cancel_event)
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
    _protected_key.check_cancelled(cancel_event)
    return {
        "artifact_digest": digest,
        "release_id": release_manifest["release_id"],
        "manifest_sha256": verified.manifest_sha256,
        "qualified_for_runtime": False,
    }


def agent_configuration_profiles(deployment_profile, *, registry=None):
    """Validate deployment-owned choices without authenticating their source.

    This pure admission is shared by compilation and startup authoring projection.
    The complete policy is checked, including choices not selected by an agent.
    Returned indexes reference the supplied document; consumers retain detached
    canonical bytes or copies, never mutable caller-owned configuration.
    """
    selected = registry or ContractRegistry()
    selected.validate("DeploymentProfile", deployment_profile)
    return agent_configuration_profile_policy(deployment_profile, schema=selected.schema)


def agent_configuration_profile_policy(deployment_profile, *, schema=None):
    """Check shared resource/budget semantics of an already schema-valid profile.

    This pure helper neither validates schema nor authenticates configuration.
    Callers must validate against their canonical schema before using it.
    """
    _check_project_model_publications(deployment_profile, schema=schema)
    spec = deployment_profile["spec"]
    if "native_resource_reviews" in spec:
        _check_native_resource_reviews(
            deployment_profile, schema=ContractRegistry().schema if schema is None else schema
        )
    distributed = spec["distributed_execution"]
    if any(type(value) is not int for value in distributed.values()):
        raise ValueError("Finite integer distributed quantities required")
    if not (
        distributed["max_pending_runs_per_project"]
        <= distributed["max_pending_runs_per_tenant"]
        <= distributed["max_pending_runs_global"]
    ):
        raise ValueError("Distributed pending Run limits must satisfy project <= tenant <= global")
    policy = spec["resource_management"]
    resources = unique(policy["workload_profiles"], "profile_id")
    budgets = unique(spec["agent_budget_profiles"], "profile_id")
    for budget in budgets.values():
        if any(
            type(value) is not int
            for key, value in budget.items()
            if key not in {"profile_id", "currency"}
        ):
            raise ValueError("Finite integer agent budgets required")
        if budget["max_parallel_children"] > budget["max_children"]:
            raise ValueError("Parallel children exceed total child budget")
    for resource in resources.values():
        for key, value in resource.items():
            if key in {"profile_id", "workload_class"}:
                continue
            quantities = value.values() if isinstance(value, dict) else (value,)
            if any(type(quantity) is not int for quantity in quantities):
                raise ValueError("Finite integer resource quantities required")
    for key, value in policy.items():
        if (
            key
            not in {
                "policy_id",
                "platform_profile_digest",
                "workload_profiles",
                "memory_request_equals_limit",
                "unknown_reservations_held",
            }
            and type(value) is not int
        ):
            raise ValueError("Finite integer resource policy quantities required")
    if not (
        policy["node_warning_available_bytes"]
        > policy["node_shedding_available_bytes"]
        > policy["node_draining_available_bytes"]
        > 0
    ) or (
        policy["local_stale_ms"] < policy["local_sample_ms"]
        or policy["node_stale_ms"] < policy["node_sample_ms"]
    ):
        raise ValueError("Invalid resource observation policy")
    response_ms = (
        max(policy["local_stale_ms"], policy["node_stale_ms"])
        + policy["visibility_loss_ms"]
        + policy["decision_latency_ms"]
        + policy["stop_latency_ms"]
    )
    for profile in resources.values():
        requests, limits = profile["requests"], profile["limits"]
        if (
            any(requests[key] > limits[key] for key in requests)
            or requests["memory_bytes"] != limits["memory_bytes"]
            or any(
                limits[key] <= 0
                for key in (
                    "cpu_millicores",
                    "memory_bytes",
                    "ephemeral_bytes",
                    "pids",
                    "output_bytes",
                )
            )
        ):
            raise ValueError("Invalid resource request or limit")
        watermarks = profile["memory_watermarks"]
        reserve = profile["response_reserve_bytes"]
        required_millibytes = profile["max_allocation_bytes_per_second"] * response_ms + 1000 * (
            profile["max_uninterruptible_allocation_bytes"] + profile["checkpoint_guard_bytes"]
        )
        if (
            reserve < 100 * 1024 * 1024
            or required_millibytes > reserve * 1000
            or reserve >= limits["memory_bytes"]
        ):
            raise ValueError("Insufficient resource response reserve")
        stop_bytes = min(
            limits["memory_bytes"] * watermarks["draining_percent"] // 100,
            limits["memory_bytes"] - reserve,
        )
        if (
            not (
                watermarks["recovery_percent"]
                < watermarks["warning_percent"]
                < watermarks["shedding_percent"]
                < watermarks["draining_percent"]
            )
            or limits["memory_bytes"] * watermarks["shedding_percent"] // 100 >= stop_bytes
        ):
            raise ValueError("Invalid resource pressure watermarks")
        if (
            profile["inode_reserve"] >= limits["storage_inodes"]
            or profile["pid_reserve"] >= limits["pids"]
            or profile["storage_reserve_bytes"] >= limits["ephemeral_bytes"]
            or profile["max_stream_bytes"] > limits["memory_bytes"]
        ):
            raise ValueError("Invalid resource reserve range")
    return resources, budgets


def compile_agent_configuration(settings, deployment_profile):
    """Resolve exact references without authenticating or activating configuration.

    Both deployment-owned records come from the one supplied profile. The caller
    still owns signature verification, revision admission, grants, model readiness
    and activation. Canonical source digests identify content, not authority.
    """
    registry = ContractRegistry()
    registry.validate("AgentSettings", settings)
    resources, budgets = agent_configuration_profiles(deployment_profile, registry=registry)
    try:
        catalog = strict_json((DATA / "agent-templates.json").read_bytes())
        rows = catalog["templates"]
        allowed = registry.schema["$defs"]["AgentSettings"]["properties"]["template_id"]["enum"]
        if (
            type(rows) is not list
            or len(rows) != len(allowed)
            or any(type(row) is not dict for row in rows)
            or {row["template_id"] for row in rows} != set(allowed)
            or catalog["runtime_profile_id"] != "managed-sdk"
        ):
            raise ValueError("Invalid release template catalog")
        templates = unique(rows, "template_id")
        template = templates[settings["template_id"]]
        if (
            settings["runtime_profile_id"] != catalog["runtime_profile_id"]
            or settings["output_contract_id"] != template["output_contract_id"]
        ):
            raise ValueError("Release template references differ")
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Agent release catalog rejected") from None

    resource = resources.get(settings["resource_profile_id"])
    budget = budgets.get(settings["budget_profile_id"])
    if resource is None or budget is None:
        raise ValueError("Unknown agent configuration profile")
    if resource["workload_class"] != "runtime":
        raise ValueError("Agent resource profile must have runtime workload class")
    return {
        "settings_sha256": hashlib.sha256(canonical_json(settings)).hexdigest(),
        "deployment_profile_sha256": hashlib.sha256(canonical_json(deployment_profile)).hexdigest(),
        "catalog_sha256": hashlib.sha256(canonical_json(catalog)).hexdigest(),
        "template_id": settings["template_id"],
        "runtime_profile_id": settings["runtime_profile_id"],
        "output_contract_id": settings["output_contract_id"],
        "resource_profile": json.loads(canonical_json(resource)),
        "budget_profile": json.loads(canonical_json(budget)),
        "qualified_for_runtime": False,
    }
