"""Read-only capability predicates on synthetic metadata; not a runtime compiler."""

from collections import Counter
from copy import deepcopy
from datetime import datetime
from pathlib import PurePosixPath

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def safe_path(value):
    """A canonical, relative portable path, without encoded separators or traversal."""
    path = PurePosixPath(value)
    return (
        bool(value)
        and not path.is_absolute()
        and "\\" not in value
        and "%" not in value
        and ":" not in value
        and all(part not in {"", ".", ".."} for part in value.split("/"))
    )


def application_input_path(value, environment):
    """Canonical configuration input; separate from compiled-bundle member policy."""
    path = PurePosixPath(value)
    parts = path.parts
    top_level = {
        "release",
        "infrastructure",
        "application",
        "integrations",
        "policies",
        "secret-references",
        "target-binding",
    }
    subtrees = {
        "values",
        "tenants",
        "sites",
        "repositories",
        "knowledge-sources",
        "model-profiles",
        "role-bindings",
        "evaluation",
    }
    return (
        safe_path(value)
        and parts[:3] == ("clusters", environment, "application")
        and len(parts) >= 4
        and not any(part.startswith(".") for part in parts)
        and path.suffix in {".json", ".yaml", ".yml"}
        and (
            (len(parts) == 4 and path.stem in top_level)
            or (len(parts) >= 5 and parts[3] in subtrees)
        )
    )


def closure(roots, graph):
    """Resolve a bounded graph iteratively; report missing references and cycles."""
    reached, pending = set(), list(roots)
    missing = False
    while pending:
        node = pending.pop()
        if node in reached:
            continue
        reached.add(node)
        if node not in graph:
            missing = True
        else:
            pending.extend(graph[node] - reached)
    remaining = {key: graph[key] & graph.keys() for key in reached if key in graph}
    while remaining:
        ready = {key for key, deps in remaining.items() if not deps}
        if not ready:
            return reached, missing, True
        remaining = {key: deps - ready for key, deps in remaining.items() if key not in ready}
    return reached, missing, False


def registry_errors(case):
    """Evaluate declared identities/closure. Artifact authenticity is a caller obligation."""
    errors = set()
    registry = case["registry"]
    maps = {}
    for family, key in [
        ("skills", "skill_id"),
        ("mcp_servers", "server_id"),
        ("tools", "tool_id"),
        ("tool_profiles", "profile_id"),
        ("authentication_profiles", "profile_id"),
    ]:
        maps[family] = {item[key]: item for item in registry[family]}
        if len(maps[family]) != len(registry[family]):
            errors.add("CAP_DUPLICATE_ID")
    skills, servers, tools, profiles = [
        maps[k] for k in ("skills", "mcp_servers", "tools", "tool_profiles")
    ]
    graph = {key: set(skill["depends_on_skill_ids"]) for key, skill in skills.items()}
    _, missing, cyclic = closure(graph, graph)
    if missing:
        errors.add("CAP_DEPENDENCY_MISSING")
    if cyclic:
        errors.add("CAP_DEPENDENCY_CYCLE")
    artifacts = case["artifacts"]

    def artifact(item, id_field, digest_field):
        if artifacts.get(item[id_field]) != item[digest_field]:
            errors.add("CAP_ARTIFACT_CLOSURE")

    names = []
    for skill in skills.values():
        artifact(skill, "artifact_id", "artifact_digest")
        names.append(PurePosixPath(skill["entrypoint"]).parent.name)
        paths = [f["path"] for f in skill["files"]]
        if (
            skill["entrypoint"] not in paths
            or not skill["entrypoint"].endswith("/SKILL.md")
            or len(paths) != len(set(paths))
        ):
            errors.add("CAP_FILE_MANIFEST")
        for path in paths + [skill["entrypoint"]]:
            if not safe_path(path):
                errors.add("CAP_PATH")
            if PurePosixPath(path).suffix.lower() not in {
                ".md",
                ".txt",
                ".json",
                ".yaml",
                ".yml",
                ".png",
                ".jpg",
                ".svg",
            }:
                errors.add("CAP_EXECUTABLE_CONTENT")
        if not set(skill["required_tool_profile_ids"]) <= profiles.keys():
            errors.add("CAP_PROFILE_REFERENCE")
    if len(names) != len(set(names)):
        errors.add("CAP_DUPLICATE_NAME")
    for server in servers.values():
        artifact(server, "configuration_schema_artifact_id", "configuration_schema_digest")
        if server["deployment"] == "managed_stdio":
            artifact(server, "executable_artifact_id", "executable_artifact_digest")
    identities = [(t["server_id"], t["name"]) for t in tools.values() if t["kind"] == "mcp"]
    if len(identities) != len(set(identities)):
        errors.add("CAP_TOOL_IDENTITY")
    for tool in tools.values():
        if tool["kind"] == "mcp" and tool["server_id"] not in servers:
            errors.add("CAP_SERVER_REFERENCE")
        for prefix in ["input", "output"]:
            artifact(tool, prefix + "_schema_artifact_id", prefix + "_schema_digest")
        artifact(tool, "model_metadata_artifact_id", "model_metadata_digest")
        if "*" in tool["name"] or "?" in tool["name"]:
            errors.add("CAP_WILDCARD")
        if tool["effect_class"] in {"active_read", "effect"} and tool["action_template_id"] is None:
            errors.add("CAP_EFFECT_ROUTE")
    for profile in profiles.values():
        if not set(profile["tool_ids"]) <= tools.keys():
            errors.add("CAP_TOOL_REFERENCE")
    role = case["role"]
    required, missing, _ = closure(role["required_skills"], graph)
    if missing:
        errors.add("CAP_REQUIRED_SKILL")
    if set(role["required_skills"]) & set(role["optional_skills"]):
        errors.add("CAP_ROLE_OVERLAP")
    if not set(role["optional_skills"]) <= skills.keys():
        errors.add("CAP_OPTIONAL_REFERENCE")
    allowed_profiles = set(role["tool_profiles"])
    if not allowed_profiles <= profiles.keys():
        errors.add("CAP_ROLE_PROFILE")
    optional, _, _ = closure(role["optional_skills"], graph)
    for key in (required | optional) & skills.keys():
        if not set(skills[key]["required_tool_profile_ids"]) <= allowed_profiles:
            errors.add("CAP_ROLE_GRANT")
    binding = case["integration"]
    authentication = maps["authentication_profiles"]
    if any(
        profile["target"]["kind"] == "mcp" and profile["target"]["definition_id"] not in servers
        for profile in authentication.values()
    ):
        errors.add("CAP_AUTH_SERVER_REFERENCE")
    auth_profile = authentication.get(binding["authentication_profile_id"])
    if (
        auth_profile is None
        or auth_profile["target"] != {"kind": "mcp", "definition_id": binding["mcp_server_id"]}
        or auth_profile["auth_profile"] != binding["auth_profile"]
    ):
        errors.add("CAP_AUTH_PROFILE")
    selected = [tools[t] for t in binding["tool_definition_ids"] if t in tools]
    if len(selected) != len(binding["tool_definition_ids"]):
        errors.add("CAP_BINDING_TOOL")
    if binding["mcp_server_id"] not in servers:
        errors.add("CAP_BINDING_SERVER")
    else:
        server = servers[binding["mcp_server_id"]]
        if (
            server["transport"] != binding["transport"]
            or server["protocol_revision"] != binding["protocol_revision"]
            or binding["auth_profile"] not in server["auth_profiles"]
        ):
            errors.add("CAP_PROTOCOL_AUTH")
    if any(t["kind"] != "mcp" or t["server_id"] != binding["mcp_server_id"] for t in selected):
        errors.add("CAP_BINDING_IDENTITY")
    expected_reads = {t["name"] for t in selected if t["effect_class"] == "passive_read"}
    if set(binding["allowed_read_tools"]) != expected_reads:
        errors.add("CAP_READ_ALLOWLIST")
    if (
        any(t["effect_class"] in {"active_read", "effect"} for t in selected)
        and not binding["writer_route_id"]
    ):
        errors.add("CAP_EFFECT_ROUTE")
    return sorted(errors)


def lifecycle_errors(case):
    """Cross-check synthetic immutable observations, not external effects or live fencing."""
    errors = set()
    activation, desired = case["activation"], case["desired"]
    if activation["desired_revision"] != desired:
        errors.add("CAP_STALE_DESIRED")
    if activation["configuration_digest"] != desired["configuration_digest"]:
        errors.add("CAP_CONFIGURATION_DIGEST")
    if activation["expected_active_digest"] != case["active_digest"]:
        errors.add("CAP_ACTIVE_CONFLICT")
    review = case["review"]
    if (
        review["review_evidence_id"] != desired["review_evidence_id"]
        or review["candidate_digest"] != case["candidate_digest"]
        or any(
            review[key] != desired[key]
            for key in [
                "repository_binding_id",
                "environment_id",
                "commit_sha",
                "configuration_digest",
            ]
        )
    ):
        errors.add("CAP_REVIEW_BINDING")
    if review["review_status"] != "approved":
        errors.add("CAP_REVIEW_UNVERIFIED")
    if review["review_policy_digest"] != case["current_review_policy_digest"]:
        errors.add("CAP_REVIEW_POLICY")
    scope = review["review_scope"]
    if (
        scope != case["authorized_review_scope"]
        or scope["kind"] == "project"
        and any(owner != scope for owner in case["changed_owner_scopes"])
        or scope["kind"] == "deployment"
        and (
            scope["deployment_id"] != case["current_deployment_id"]
            or scope["environment_id"] != desired["environment_id"]
        )
    ):
        errors.add("CAP_REVIEW_SCOPE")
    publication = case["publication"]
    if publication is not None and (
        scope["kind"] != "project"
        or publication["application_project_id"] != scope["application_project_id"]
        or publication["candidate_digest"] != case["candidate_digest"]
        or publication["configuration_digest"] != desired["configuration_digest"]
        or publication["environment_id"] != desired["environment_id"]
        or publication["repository_binding_id"] != desired["repository_binding_id"]
    ):
        errors.add("CAP_REVIEW_BINDING")
    # The final reviewed merge commit is an independently supplied synthetic observation.
    if case["reviewed_merge_commit"] != desired["commit_sha"]:
        errors.add("CAP_REVIEWED_COMMIT")
    if publication is not None and publication["state"] != "merged":
        errors.add("CAP_REVIEW_NOT_MERGED")
    if publication is None and review["source"] != "direct_git":
        errors.add("CAP_REVIEW_BINDING")
    initial = case["previous_desired_commit"] is None
    if initial and (
        case["previous_desired_generation"] != 0
        or desired["generation"] != 1
        or case["active_digest"] is not None
    ):
        errors.add("CAP_INITIAL_STATE_CONFLICT")
    if desired["commit_sha"] != case["observed_protected_head"] or (
        not initial
        and (
            case["previous_desired_commit"] not in case["verified_head_ancestor_commits"]
            or desired["generation"] != case["previous_desired_generation"] + 1
        )
    ):
        errors.add("CAP_GIT_HISTORY_ORDER")
    # Independently resolved environment binding, not a caller-chosen path prefix.
    binding = case["environment_binding"]
    environment = binding["environment"]
    if binding["environment_id"] != desired["environment_id"] or environment not in {"dev", "prod"}:
        errors.add("CAP_ENVIRONMENT_BINDING")
    paths = case["allowed_paths"] + case["changed_paths"]
    if (
        not paths
        or any(not application_input_path(path, environment) for path in paths)
        or any(path not in case["allowed_paths"] for path in case["changed_paths"])
    ):
        errors.add("CAP_PUBLISH_PATH")
    if publication is not None and case["observed_operation_id"] != publication["operation_id"]:
        errors.add("CAP_PUBLICATION_AMBIGUOUS")
    probe, authorized = case["probe"], case["authorized_probe"]
    if (
        probe["candidate_digest"] != case["candidate_digest"]
        or probe["environment_id"] != desired["environment_id"]
    ):
        errors.add("CAP_PROBE_BINDING")
    for key in [
        "tenant_id",
        "application_project_id",
        "environment_id",
        "candidate_digest",
        "integration_profile_id",
        "server_id",
        "connection_id",
        "auth_profile",
        "credential_binding_id",
        "credential_generation",
        "authorization_decision_id",
        "destination_binding_id",
        "protocol_revision",
    ]:
        if probe[key] != authorized[key]:
            errors.add("CAP_PROBE_BINDING")

    def instant(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    grant, evidence = case["verification_grant"], case["verification_evidence"]
    if (
        grant["deployment_lock_id"] != case["current_deployment_lock_id"]
        or grant["recovery_generation"] != case["current_recovery_generation"]
    ):
        errors.add("CAP_VERIFICATION_FENCED")
    if (
        grant["deployment_id"] != case["current_deployment_id"]
        or activation["verification_id"] != grant["verification_id"]
        or any(
            evidence[key] != grant[key]
            for key in [
                "verification_id",
                "deployment_id",
                "environment_id",
                "release_manifest_digest",
                "configuration_digest",
                "desired_generation",
                "deployment_lock_id",
                "recovery_generation",
                "fixture_manifest_id",
            ]
        )
        or any(
            grant[key] != activation[key]
            for key in [
                "release_manifest_digest",
                "configuration_digest",
                "deployment_lock_id",
                "recovery_generation",
            ]
        )
        or grant["environment_id"] != desired["environment_id"]
        or grant["desired_generation"] != desired["generation"]
    ):
        errors.add("CAP_VERIFICATION_BINDING")
    if evidence["status"] != "succeeded" or evidence["cleanup_status"] != "quiescent":
        errors.add("CAP_VERIFICATION_NOT_PASSED")
    if not instant(evidence["completed_at"]) <= instant(case["now"]) < instant(grant["expires_at"]):
        errors.add("CAP_VERIFICATION_EXPIRED")
    if not set(evidence["tenant_ids"]) <= set(grant["allowed_tenant_ids"]) or not set(
        evidence["target_scope_ids"]
    ) <= set(grant["allowed_target_scope_ids"]):
        errors.add("CAP_VERIFICATION_SCOPE")
    if not instant(probe["observed_at"]) <= instant(case["now"]) < instant(probe["expires_at"]):
        errors.add("CAP_PROBE_EXPIRED")
    if probe["observed_catalog_digest"] != case["approved_catalog_digest"]:
        errors.add("CAP_CATALOG_DRIFT")
    if not set(case["current_denials"]) <= set(case["retained_denials"]):
        errors.add("CAP_DENIAL_LOST")
    if case["result_denial_generation"] != case["current_denial_generation"]:
        errors.add("CAP_RESULT_FENCED")
    boundary = case["binding_edit_boundary"]
    selected_ids = set(case["selected_binding_ids"])
    editable = set(boundary["editable_ids"])
    protected = set(boundary["protected_ids"])
    if (
        not selected_ids <= editable
        or selected_ids & protected
        or (editable - selected_ids) & set(boundary["externally_referenced_ids"])
    ):
        errors.add("CAP_BINDING_EDIT_SCOPE")
    return sorted(errors)


def validate_capabilities(root, contracts, load, check, domain):
    """Validate source inventory, domain shapes and focused semantic mutations."""
    catalog = load("capabilities.json")
    Draft202012Validator(load("schemas/capabilities.schema.json")).validate(catalog)
    check(
        catalog["agent_template_catalog"] == "agent-templates.json", "Capability platform templates"
    )
    check(
        catalog["role_catalog"] == "support-agent-skills/catalog.json", "Capability role authority"
    )
    role_catalog = load("support-agent-skills/catalog.json")
    skill_root = contracts / "support-agent-skills"
    source_skills = {s["skill_id"]: s for s in catalog["skills"]}
    check(len(source_skills) == len(catalog["skills"]), "Duplicate source skill IDs")
    actual = {p.parent.name for p in (skill_root / "skills").glob("*/SKILL.md")}
    check(actual == source_skills.keys(), "Capability source skill coverage")
    graph = {key: set(s["depends_on_skill_ids"]) for key, s in source_skills.items()}
    _, missing, cycle = closure(graph, graph)
    check(not missing and not cycle, "Capability source dependency closure")
    for skill in source_skills.values():
        path = skill_root / skill["entrypoint"]
        check(
            safe_path(skill["entrypoint"])
            and path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(skill_root.resolve()),
            "Capability source path",
        )
        if path.is_file():
            check(
                "\nname: " + skill["skill_id"] + "\n" in path.read_text(),
                "Skill native name identity",
            )
    keys = {c["key"] for c in load("components.json")["components"]}
    check(
        all(s["owner_component"] in keys for s in catalog["server_families"]),
        "Capability server owner",
    )
    server_ids = {s["server_id"] for s in catalog["server_families"]}
    for workload in load("packaging.json")["workloads"]:
        if workload["condition"] == "diagnostic_mcp" and workload["id"].endswith("-mcp"):
            check(
                workload["id"].removesuffix("-mcp") in server_ids,
                "Packaged diagnostic MCP missing from capability inventory: " + workload["id"],
            )
    for family, key in [("server_families", "server_id"), ("tool_profiles", "profile_id")]:
        check(
            len(Counter(x[key] for x in catalog[family])) == len(catalog[family]),
            "Capability source duplicate " + family,
        )
    used_profiles = {p for role in role_catalog["roles"] for p in role["tool_profiles"]}
    check(
        used_profiles
        == {
            p["profile_id"] for p in catalog["tool_profiles"] if p["consumer_class"] == "agent_role"
        },
        "Capability logical role profile coverage",
    )
    check(
        {
            p["profile_id"]
            for p in catalog["tool_profiles"]
            if p["consumer_class"] == "external_contributor"
        }
        == {"memory-submit"}
        and "memory-submit" not in used_profiles,
        "External contributor capability isolation",
    )
    for role in role_catalog["roles"]:
        required, missing, cycle = closure(role["required_skills"], graph)
        check(
            not missing and not cycle and set(role["optional_skills"]) <= actual,
            "Role capability closure",
        )
        check(not required & set(role["optional_skills"]), "Mandatory/optional role overlap")
    fixtures = load("fixtures/capabilities.json")
    for family in ["registry", "lifecycle"]:
        base = fixtures[family]["base"]
        evaluate = registry_errors if family == "registry" else lifecycle_errors
        for fixture in fixtures[family]["cases"]:
            candidate = deepcopy(base)
            for mutation in fixture.get("mutations", []):
                cursor = candidate
                for key in mutation["path"][:-1]:
                    cursor = cursor[key]
                cursor[mutation["path"][-1]] = mutation["value"]
            if family == "registry":
                definitions = [
                    ("skills", "SkillDefinition"),
                    ("mcp_servers", "MCPServerDefinition"),
                    ("tools", "ToolDefinition"),
                    ("tool_profiles", "ToolProfileDefinition"),
                    ("authentication_profiles", "ProviderAuthenticationProfile"),
                ]
                values = [
                    (name, value)
                    for key, name in definitions
                    for value in candidate["registry"][key]
                ]
                values.append(("IntegrationProfile", candidate["integration"]))
            else:
                values = [
                    ("ConfigurationActivation", candidate["activation"]),
                    ("DesiredConfigurationRevision", candidate["desired"]),
                    ("ConfigurationReviewEvidence", candidate["review"]),
                    ("ConfigurationVerificationGrant", candidate["verification_grant"]),
                    ("ConfigurationVerificationEvidence", candidate["verification_evidence"]),
                    ("CapabilityProbeEvidence", candidate["probe"]),
                ]
                if candidate["publication"] is not None:
                    values.append(("ConfigurationPublicationReceipt", candidate["publication"]))
            shape_ok = all(
                Draft202012Validator(
                    {"$defs": domain["$defs"], "$ref": "#/$defs/" + name},
                    format_checker=FormatChecker(),
                ).is_valid(value)
                for name, value in values
            )
            check(
                shape_ok == fixture.get("expected_shape_valid", True),
                "Capability shape " + fixture["name"],
            )
            check(
                evaluate(candidate) == fixture["expected_codes"],
                "Capability semantics " + fixture["name"],
            )
