"""Pre-signing source declarations; no activation, credential or grant is issued."""

import copy

from tests.unit.test_configuration_source_capabilities import graph, seal

from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_inputs import digest


def documents():
    """A complete synthetic declaration graph, consumed by ordinary signers."""
    profile, registry, manifest, scope = graph()
    spec = profile["spec"]
    destination = {
        "binding_id": scope["destination_binding_id"],
        "kind": "github",
        "endpoint": scope["api_origin"],
        "secret_refs": [],
        "scope_profile_id": "source-fixture-scope",
        "capability_profile_id": "source-fixture",
        "residency": "local-fixture",
    }
    authentication = {
        "profile_id": scope["authentication_profile_id"],
        "auth_profile": "github_app",
        "credential_scheme": "github_installation",
        "identity_verifier_id": "unqualified",
        "issuer_binding_id": None,
        "client_registration": "none",
        "allowed_destination_binding_ids": [scope["destination_binding_id"]],
        "allowed_resource_ids": [scope["resource_id"]],
        "scope_ceiling": [],
        "refresh_policy": "none",
        "qualification_evidence_ref": "unqualified",
        "target": {"kind": "provider_api", "definition_id": scope["provider_definition_id"]},
    }
    protocol = {
        "target": copy.deepcopy(authentication["target"]),
        "transport": "rest",
        "protocol_revision": scope["api_version"],
        "purpose": "source_acquisition",
        "enabled": True,
        "auth_profiles": ["github_app"],
        "service_kinds": ["github"],
        "implementation": {
            "artifact_id": "declared-unqualified-implementation",
            "digest": "a" * 64,
        },
        "tool_bindings": [],
        "protocol_policy": {
            "allowed_ports": [443],
            "redirects": "deny",
            "credential_destination": "selected_binding_origin",
        },
    }
    integration = {
        "profile_id": scope["integration_profile_id"],
        "binding_id": scope["destination_binding_id"],
        "transport": "rest",
        "protocol_revision": scope["api_version"],
        "auth_profile": "github_app",
        "tool_schema_digest": "b" * 64,
        "allowed_read_tools": [],
        "writer_route_id": None,
        "source_allowlist": [scope["source_profile_id"]],
        "max_entitlement_age_seconds": 30,
        "max_concurrency": 1,
        "deadline_seconds": 30,
        "mcp_server_id": None,
        "tool_definition_ids": ["declared-unqualified-source"],
        "connection_id": scope["connection_id"],
        "authentication_profile_id": scope["authentication_profile_id"],
        "identity_binding": {
            "identity_id": scope["integration_identity_id"],
            "generation": 1,
            "intent_digest": "c" * 64,
        },
        "native_connection_request_sha256": digest(b"synthetic declaration; no reservation"),
    }
    spec["services"].append(destination)
    spec["integration_profiles"].append(integration)
    registry["authentication_profiles"].append(authentication)
    registry["native_protocols"].append(protocol)
    seal(profile, registry, manifest)
    return profile, registry, manifest, scope


def declared_originals(monkeypatch):
    """Feed declared source rows to the existing producer BEFORE it signs.

    This changes fixture input construction only. It never patches a verifier,
    current reader, SQL row, publication owner or permission decision.
    """
    from tests.fixtures import product_preview_originals

    captured = {}
    install_contents = product_preview_originals.install_contents

    def selected():
        profile, registry, manifest, scope = documents()
        captured.update(
            profile=profile,
            registry=registry,
            service=copy.deepcopy(
                next(
                    row
                    for row in profile["spec"]["services"]
                    if row["binding_id"] == scope["destination_binding_id"]
                )
            ),
            integration=copy.deepcopy(
                next(
                    row
                    for row in profile["spec"]["integration_profiles"]
                    if row["profile_id"] == scope["integration_profile_id"]
                )
            ),
        )
        return profile, registry, manifest

    def declared_contents(registry, manifest):
        # The ordinary fixture replaces installation services from its blueprint.
        # Restore these fixture declarations at its next fixed input-construction
        # step, before the profile is compiled or any original is signed. Neither
        # a product compiler/verifier nor its result is patched.
        assert registry is captured["registry"]
        spec = captured["profile"]["spec"]
        assert captured["service"]["binding_id"] not in {r["binding_id"] for r in spec["services"]}
        assert captured["integration"]["profile_id"] not in {
            r["profile_id"] for r in spec["integration_profiles"]
        }
        spec["services"].append(copy.deepcopy(captured["service"]))
        spec["integration_profiles"].append(copy.deepcopy(captured["integration"]))
        return install_contents(registry, manifest)

    monkeypatch.setattr(product_preview_originals, "documents", selected)
    monkeypatch.setattr(product_preview_originals, "install_contents", declared_contents)


def source_pins(original):
    """Read declared pins; no assertion of signature validity or currentness."""
    from ai_support.contracts import strict_json

    registry = strict_json(original.raw_registry)
    scopes = registry["source_capability_profiles"]
    assert len(scopes) == 1
    scope = scopes[0]
    return {
        "scope_sha256": digest(canonical_json(scope)),
        "registry_sha256": digest(original.raw_registry),
        "configuration_digest": digest(original.raw_payload),
        "release_manifest_digest": digest(original.raw_manifest),
    }
