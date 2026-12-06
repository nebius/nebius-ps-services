"""Synthetic publisher statements; never evidence of actual workload qualification."""

import copy
import hashlib

from ai_support.contracts import canonical_json


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def install_identity(profile, registry, manifest):
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"project": {"type": "string", "maxLength": 128}},
        "required": ["project"],
        "additionalProperties": False,
    }
    configuration = {"project": "fixture-cloud-project"}
    adapter = {
        "profile_id": "fixture-adapter",
        "revision": 1,
        "consumer_id": "fixture-reader",
        "destination_kind": "site",
        "purpose": "read",
        "configuration_schema_artifact_id": "workload-schema",
        "configuration_schema_digest": sha(canonical_json(schema)),
        "qualification_evidence_ids": ["workload-qualification"],
        "release_status": "qualified",
    }
    adapter["digest"] = sha(canonical_json(adapter))
    reference = {k: adapter[k] for k in ("profile_id", "revision", "digest")}
    registry["workload_identity_adapters"] = [adapter]
    registry["workload_identity_consumers"] = [
        {
            "consumer_id": "fixture-reader",
            "destination_kind": "site",
            "purpose": "read",
            "scope_profile_id": "fixture-read-scope",
            "capability_profile_id": "nebius-iam-v1",
        }
    ]
    evidence = {
        "schema_version": 1,
        "kind": "workload-identity-adapter-qualification",
        "adapter_profile": reference,
        "configuration_schema_digest": adapter["configuration_schema_digest"],
        "consumer_id": "fixture-reader",
        "destination_kind": "site",
        "purpose": "read",
        "scope": "adapter_contract",
        "result": "passed",
    }
    profile["spec"]["workload_identity_bindings"] = [
        {
            "binding_id": "fixture-workload",
            "adapter_profile": copy.deepcopy(reference),
            "issuer": "https://example.invalid",
            "subject": "fixture-subject",
            "audience": "fixture-audience",
            "purpose": "read",
            "consumer_id": "fixture-reader",
            "environment_id": profile["spec"]["configuration_repositories"][0]["environment_id"],
            "configuration_artifact_id": "workload-configuration",
            "configuration_schema_digest": adapter["configuration_schema_digest"],
            "configuration_digest": sha(canonical_json(configuration)),
            "revocation_validation": "offline_expiry",
            "qualification_evidence_ids": ["workload-qualification"],
        }
    ]
    profile["spec"]["services"].append(
        {
            "binding_id": "fixture-workload-service",
            "kind": "site",
            "endpoint": "https://example.invalid",
            "secret_refs": [],
            "scope_profile_id": "fixture-read-scope",
            "capability_profile_id": "nebius-iam-v1",
            "residency": "fixture-region",
            "workload_identity_binding_id": "fixture-workload",
        }
    )
    contents = {
        "workload-schema": canonical_json(schema),
        "workload-configuration": canonical_json(configuration),
        "workload-qualification": canonical_json(evidence),
    }
    for version, (identity, raw) in enumerate(contents.items(), 101):
        kind = "schema" if identity == "workload-schema" else "policy"
        row = copy.deepcopy(next(r for r in manifest["artifacts"] if r["kind"] == kind))
        row.update(
            artifact_id=identity,
            catalog_id="schema:aep-schema" if kind == "schema" else "policy:aep-policy",
            digest=sha(raw),
            version=f"0.0.{version}",
        )
        for item in row["evidence"]:
            item["subject_digest"] = row["digest"]
        manifest["artifacts"].append(row)
    return contents
