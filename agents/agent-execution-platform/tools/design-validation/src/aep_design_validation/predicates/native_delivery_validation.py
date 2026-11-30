"""Offline native-delivery predicates over synthetic records; no provider execution."""

from copy import deepcopy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def scope(record):
    """Project/environment identity is independent of upstream account identity."""
    return tuple(record[key] for key in ("tenant_id", "application_project_id", "environment_id"))


def connection_errors(state, adapters):
    """Resolve a native binding against its explicit credential and auth profile."""
    errors = set()
    connection, profile, auth = (state[key] for key in ("connection", "profile", "auth"))
    adapter = next(
        (row for row in adapters if row["profile_id"] == profile["target"]["definition_id"]), None
    )
    if (
        adapter is None
        or adapter["target_kind"] != profile["target"]["kind"]
        or adapter["transport"] != profile["transport"]
        or not set(profile["operations"]) <= set(adapter["operations"])
    ):
        errors.add("GRA_ADAPTER")
    if not (connection["target"] == profile["target"] == auth["target"]):
        errors.add("GRA_TARGET")
    if (
        connection["integration_profile_id"] != profile["profile_id"]
        or profile["connection_id"] != connection["connection_id"]
        or connection["authentication_profile_id"] != auth["profile_id"]
        or profile["authentication_profile_id"] != auth["profile_id"]
        or connection["auth_profile"] != auth["auth_profile"]
    ):
        errors.add("GRA_PROFILE")
    repository = state["repository"]
    if len({scope(record) for record in (connection, profile, repository)}) != 1:
        errors.add("GRA_SCOPE")
    if repository["connection_id"] != connection["connection_id"]:
        errors.add("GRA_PROFILE")
    endpoint = profile["endpoint_policy"]["destination_binding_id"]
    if (
        connection["destination_binding_id"] != endpoint
        or endpoint not in auth["allowed_destination_binding_ids"]
    ):
        errors.add("GRA_DESTINATION")
    if (
        repository["repository_resource_id"] not in profile["resource_allowlist"]
        or repository["repository_resource_id"] not in auth["allowed_resource_ids"]
    ):
        errors.add("GRA_RESOURCE")
    if (
        connection["state"] != "active"
        or profile["state"] != "active"
        or repository["state"] != "active"
        or state["observed_authorization_generation"] != connection["authorization_generation"]
    ):
        errors.add("GRA_CONNECTION_FENCE")
    if not set(connection["granted_scopes"]) <= set(auth["scope_ceiling"]):
        errors.add("GRA_SCOPE_CEILING")
    if connection["auth_profile"] == "ssh_key" and (
        profile["transport"] != "ssh" or not profile["endpoint_policy"]["ssh_host_key_fingerprints"]
    ):
        errors.add("GRA_SSH_HOST")
    if state["requested_operation"] not in profile["operations"]:
        errors.add("GRA_OPERATION")
    return sorted(errors)


def publication_errors(state):
    """Check supplied authority and result bindings; never infer a successful write."""
    errors = set()
    build, result, destination, publication = (
        state[key] for key in ("build", "result", "destination", "publication")
    )
    intent, request = publication["intent"], build["request"]
    if len({scope(record) for record in (build, result, destination, publication)}) != 1:
        errors.add("GRA_SCOPE")
    if (
        intent["destination_id"] != destination["destination_id"]
        or intent["destination_revision"] != destination["revision"]
    ):
        errors.add("GRA_DESTINATION_REVISION")
    if (
        intent["build_result_id"] != result["result_id"]
        or result["build_id"] != build["build_id"]
        or build["result_id"] != result["result_id"]
        or result["run_id"] != request["run_id"]
        or result["repository_id"] != request["repository_id"]
    ):
        errors.add("GRA_RESULT_BINDING")
    if (
        len(
            {
                intent["source_commit"],
                result["source_commit"],
                request["source_commit"],
                state["current_release_commit"],
            }
        )
        != 1
    ):
        errors.add("GRA_SOURCE_CHANGED")
    if (
        result["input_manifest_digest"] != request["input_manifest_digest"]
        or result["skill_revision_digest"] != request["skill_revision_digest"]
        or result["policy_digest"] != state["current_policy_digest"]
        or result["policy_digest"] != build["policy_digest"]
        or result["request_digest"] != build["request_digest"]
        or result["toolchain_digest"] != build["toolchain_digest"]
        or result["hosted_skill_manifest_digest"] != build["hosted_skill_manifest_digest"]
    ):
        errors.add("GRA_BUILD_INPUT_CHANGED")
    artifacts = [a for a in result["artifacts"] if a["artifact_id"] == intent["artifact_id"]]
    if (
        len(artifacts) != 1
        or artifacts[0]["digest"] != intent["artifact_digest"]
        or artifacts[0]["artifact_kind"] != destination["artifact_kind"]
        or artifacts[0]["artifact_kind"] != request["artifact_kind"]
    ):
        errors.add("GRA_ARTIFACT")
    if intent["version"] in {"latest", "stable", "edge"}:
        errors.add("GRA_MUTABLE_ALIAS")
    required = {"project.artifacts.publish"}
    if destination["artifact_kind"] == "release_asset":
        required.add("project.releases.publish")
    if not required <= set(state["permissions"]) or not state["action_authorized"]:
        errors.add("GRA_AUTHORITY")
    if intent["action_id"] != state["authorized_action_id"] or not state["action_arguments_match"]:
        errors.add("GRA_ACTION_BINDING")
    if (
        build["state"] != "verified"
        or not state["independent_verification"]
        or not state["builder_qualified"]
        or not state["writer_quiescent"]
    ):
        errors.add("GRA_BUILD_UNVERIFIED")
    if (
        destination["state"] != "active"
        or destination["conflict_control"] == "unqualified"
        or not state["server_conflict_protection"]
        or state["competing_automatic_publisher"]
    ):
        errors.add("GRA_CONFLICT_CONTROL")
    if destination["visibility"] == "public" and (
        not intent["disclosure_evidence_ref"] or not state["complete_output_disclosure"]
    ):
        errors.add("GRA_DISCLOSURE")
    if state["retry_requested"] and not state["prior_effect_reconciled"]:
        errors.add("GRA_UNKNOWN_EFFECT")
    if publication["state"] == "verified" and (
        publication["verified_digest"] != intent["artifact_digest"]
        or not state["authoritative_remote_readback"]
    ):
        errors.add("GRA_READBACK")
    if state["upstream_credentials_in_workspace"] or state["build_network_enabled"]:
        errors.add("GRA_BUILD_BOUNDARY")
    return sorted(errors)


def activation_errors(state):
    """Existing configuration review must cover this exact native revision."""
    errors = set()
    binding, reviewed = state["binding"], state["reviewed_binding"]
    if binding != reviewed:
        errors.add("GRA_REVIEW_BINDING")
    review_scope = state["review_scope"]
    if review_scope["kind"] != "project" or any(
        binding[key] != review_scope[key] for key in ("tenant_id", "application_project_id")
    ):
        errors.add("GRA_SCOPE")
    if (
        state["review_status"] != "approved"
        or not state["independent_review"]
        or state["review_evidence_ref"] != state["current_review_evidence_ref"]
    ):
        errors.add("GRA_REVIEW")
    if state["credential_generation"] != state["verified_credential_generation"]:
        errors.add("GRA_CONNECTION_FENCE")
    return sorted(errors)


def release_errors(state):
    """Release templates bind all steps to one protected immutable manifest."""
    errors = set()
    manifest = state["manifest"]
    if (
        len(
            {manifest["source_commit"], state["current_release_commit"], state["tag_target_commit"]}
        )
        != 1
        or manifest["tag_object_id"] != state["observed_tag_object_id"]
    ):
        errors.add("GRA_RELEASE_SOURCE")
    if (
        manifest["release_notes_digest"] != state["verified_notes_digest"]
        or manifest["release_key"] != state["observed_release_key"]
        or state["action_manifest_digest"] != state["stored_manifest_digest"]
    ):
        errors.add("GRA_RELEASE_MANIFEST")
    assets = manifest["assets"]
    if (
        len({asset["asset_name"] for asset in assets}) != len(assets)
        or len({asset["publication_id"] for asset in assets}) != len(assets)
        or any(
            state["asset_digests"].get(asset["artifact_id"]) != asset["digest"] for asset in assets
        )
    ):
        errors.add("GRA_RELEASE_ASSET")
    if manifest["version"] in {"latest", "stable", "edge"}:
        errors.add("GRA_MUTABLE_ALIAS")
    if (
        not state["required_checks_current"]
        or manifest["authorization_generation"] != state["observed_authorization_generation"]
    ):
        errors.add("GRA_RELEASE_AUTHORITY")
    return sorted(errors)


def validate_native_delivery(load, domain, check):
    """Validate typed examples, adverse bindings, catalog ownership and route coverage."""
    catalog = load("native-integrations.json")
    check(
        catalog["execution_backend"] == "aep"
        and catalog["external_agent_runners"] == "out-of-scope",
        "Native AEP-only execution",
    )
    for name in catalog["required_definitions"]:
        check(name in domain["$defs"], "Native definition: " + name)
    fixtures = load("fixtures/native-delivery.json")
    for example in fixtures["schemas"]:
        validator = Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + example["definition"]},
            format_checker=FormatChecker(),
        )
        check(
            validator.is_valid(example["value"]) == example["valid"],
            "Native schema: " + example["name"],
        )
    for family, evaluate in [
        ("connection", lambda state: connection_errors(state, catalog["adapter_profiles"])),
        ("publication", publication_errors),
        ("activation", activation_errors),
        ("release", release_errors),
    ]:
        group = fixtures[family]
        for case in group["cases"]:
            state = deepcopy(group["base"])
            for patch in case["mutations"]:
                parent = state
                for key in patch["path"][:-1]:
                    parent = parent[key]
                parent[patch["path"][-1]] = deepcopy(patch["value"])
            check(
                evaluate(state) == sorted(case["errors"]), "Native " + family + ": " + case["name"]
            )
    api = load("openapi.json")
    operations = {
        op["operationId"]: op
        for item in api["paths"].values()
        for op in item.values()
        if isinstance(op, dict) and "operationId" in op
    }
    for name in [
        "create_native_integration_profile",
        "activate_nativeintegrationprofile",
        "activate_repositorybinding",
        "activate_artifactdestination",
        "create_repository",
        "create_artifact_destination",
        "create_build",
        "get_build_result",
        "create_artifact_publication",
        "internal_admit_build",
    ]:
        check(name in operations, "Native route: " + name)
    check(
        "project.artifacts.publish"
        in operations["create_artifact_publication"]["x-access-permissions"],
        "Publication creation requires separate publication grant",
    )
    for template in catalog["action_templates"]:
        check(
            template["manifest_definition"] in domain["$defs"],
            "Native template manifest: " + template["id"],
        )
    for operation in operations.values():
        if "x-native-command" in operation:
            check(
                operation["x-native-command"]["kind"]
                in domain["$defs"]["AdminOperation"]["properties"]["kind"]["enum"],
                "Native lifecycle receipt kind: " + operation["operationId"],
            )
    tests = {row["id"]: row for row in load("acceptance.json")["tests"]}
    check(set(catalog["acceptance_ids"]) <= tests.keys(), "Native acceptance coverage")
    check(
        all(tests[key]["status"] == "not-run" for key in catalog["acceptance_ids"]),
        "Native fixtures do not qualify runtime behavior",
    )
