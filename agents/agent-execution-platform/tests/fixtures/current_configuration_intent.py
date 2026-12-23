"""Declared role context before signing; no compiled-role or runtime qualification."""

import copy

from tests.fixtures import product_preview_originals

from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest


def declared_role_context(monkeypatch):
    """Change the fixture producer's inputs, never product verification or imports."""
    documents = product_preview_originals.documents

    def declared_documents():
        profile, registry, manifest = documents()
        templates = strict_json((DATA / "agent-templates.json").read_bytes())["templates"]
        role_id = next(row["role_id"] for row in templates if row["template_id"] == "managed-agent")
        models = [
            row for row in profile["spec"]["model_profiles"] if row["profile_id"] == "main-agent"
        ]
        assert len(models) == 1 and not registry["roles"] and not registry["policies"]
        model = models[0]
        assert model["protocol"] == "responses" and role_id not in model["role_ids"]
        model["role_ids"].append(role_id)
        policy = {
            "policy_id": "native-intent-declared-policy",
            "owner": "declared-fixture",
            "version": 1,
            "allowed_source_profile_ids": [],
            "allowed_role_ids": [role_id],
            "allowed_action_template_ids": [],
            "human_gated_action_ids": [],
            "prohibited_action_ids": [],
            "max_entitlement_age_seconds": 1,
            "max_approval_seconds": 1,
            "max_case_seconds": 1,
            "max_task_seconds": 1,
            "max_notification_seconds": 1,
            "max_cost_microunits": 0,
            "data_residency": [],
            "allowed_classifications": [],
            "independent_code_review_required": True,
            "independent_verification_required": True,
        }
        policy["digest"] = digest(canonical_json(policy))
        registry["policies"] = [policy]
        registry["roles"] = [
            {
                "role_id": role_id,
                # This existing catalog declaration is not compiled-catalog proof.
                "catalog_digest": profile["spec"]["role_catalog_digest"],
                "model_profile_id": model["profile_id"],
                "tool_profile_ids": [],
                "resource_scope_ids": [],
                "policy_profile_id": policy["policy_id"],
                "max_context_tokens": model["max_context_tokens"],
                "max_output_tokens": model["max_output_tokens"],
                "max_tool_calls": 1,
                "max_duration_seconds": min(model["deadline_seconds"], policy["max_task_seconds"]),
                "max_cost_microunits": 0,
                "workspace": "read-only",
            }
        ]
        # The normal producer subsequently seals registry/profile/carrier and
        # signs the originals. No product result is replaced by this setup.
        return profile, registry, manifest

    monkeypatch.setattr(product_preview_originals, "documents", declared_documents)


def intent(original, *, project_id, bindings):
    assembly = original.assembly_inputs
    desired = strict_json(assembly["raw_revision"])
    payload = strict_json(assembly["raw_payload"])
    registry = strict_json(original.raw_registry)
    assert registry["roles"]
    return canonical_json(
        {
            "application_project_id": project_id,
            "environment_id": desired["environment_id"],
            "repository_binding_id": desired["repository_binding_id"],
            "base_commit_sha": desired["commit_sha"],
            "release_manifest_digest": digest(assembly["raw_manifest"]),
            "selection": {
                "integration_profiles": payload["spec"]["integration_profiles"],
                "role_bindings": registry["roles"],
                "service_bindings": [
                    row
                    for row in payload["spec"]["services"]
                    if row["kind"]
                    in {"mcp", "telemetry", "github", "jira", "confluence", "slack", "site"}
                ],
                "native_resource_revisions": copy.deepcopy(bindings),
            },
        }
    )
