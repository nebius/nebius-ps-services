"""Declared signed originals and same-origin TLS coordination fixture inputs.

The peer models Kubernetes CAS only. It issues no product lease/import result.
Namespace annotations are setup before the declared product trial; the original
namespace UID, endpoint, token and CA survive unchanged.
"""

import copy
import uuid
from dataclasses import fields
from datetime import UTC, datetime, timedelta

import httpx
from tests.fixtures.installation_target import protected
from tests.unit.test_deployment_coordination import Server

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    ConfigurationOriginalInputs,
    digest,
)
from ai_support.deployment_control.coordination import _PREFIX, _STABLE, _name_for


def original_inputs(trial, *, original=None, review_inputs=None):
    original = trial.journal.original if original is None else original
    review_inputs = trial.journal.review_inputs if review_inputs is None else review_inputs
    assembly = {key: getattr(original, key) for key in LOADER_BYTES + LOADER_PUBLIC}
    for key in ("configuration_trust_policy", "release_trust_policy", "release_signature"):
        assembly[key] = strict_json(assembly[key])
    # These four references belong to ConfigurationOriginalInputs, not assembly.
    for key in (
        "raw_registry",
        "raw_permission_catalog",
        "raw_tenant_budget_policy",
        "raw_global_budget_policy",
    ):
        del assembly[key]
    assembly["cosign_executable"] = trial.journal.verifier.cosign_path
    review = {
        field.name: getattr(review_inputs, field.name)
        for field in fields(review_inputs)
        if field.name != "review_evidence_id"
    }
    review["raw_manifest"] = original.raw_manifest
    return ConfigurationOriginalInputs(
        assembly,
        review,
        original.raw_registry,
        original.artifact_bytes_by_id,
        original.raw_permission_catalog,
        original.raw_tenant_budget_policy,
        original.raw_global_budget_policy,
        original.artifact_root,
        original.payload_paths,
    )


class ImportPeer:
    def __init__(self, trial, monkeypatch):
        journal = trial.journal
        self.target = journal.target
        self.original = original_inputs(trial)
        self.operation_id = "desired-import-" + uuid.uuid4().hex
        self.expected_prior_generation = None
        original = journal.original
        profile = strict_json(original.raw_payload)
        profile["spec"]["configuration_digest"] = digest(original.raw_payload)
        profile["spec"]["release_manifest_digest"] = digest(original.raw_manifest)
        plan = strict_json(original.raw_plan)
        release = next(
            row
            for row in plan["releases"]
            if row["release_instance_id"] == journal.selection.release_instance_id
        )
        chart_id = release["artifact_bindings"]["chart:aep"]
        chart = next(
            row
            for row in strict_json(original.raw_manifest)["artifacts"]
            if row["artifact_id"] == chart_id
        )
        services = {row["binding_id"]: row for row in profile["spec"]["services"]}
        model = next(
            row
            for row in profile["spec"]["model_profiles"]
            if row["protocol"] == "responses"
            and not services[row["binding_id"]]["secret_refs"]
            and services[row["binding_id"]].get("workload_identity_binding_id") is None
        )
        self.model_profile_id = model["profile_id"]
        self.intent = {
            "schema_version": 1,
            "deployment_id": original.expected_deployment_id,
            "environment_id": original.expected_environment_id,
            "owner_id": profile["metadata"]["owner"],
            "cluster_binding": profile["spec"]["cluster_binding"],
            "operation_id": self.operation_id,
            "attempt_id": "attempt-" + uuid.uuid4().hex,
            "instance_id": release["release_instance_id"],
            "chart_artifact_id": chart_id,
            "control_namespace": self.target.runtime.namespace,
            "api_origin": self.target.api_origin,
            "ca_sha256": self.target.ca_sha256,
            "release_manifest_sha256": digest(original.raw_manifest),
            "configuration_manifest_sha256": digest(original.raw_revision),
            "configuration_sha256": digest(original.raw_payload),
            "profile_sha256": digest(canonical_json(profile)),
            "plan_sha256": digest(original.raw_plan),
            "chart_sha256": chart["digest"],
            "values_sha256": release["values_digest"],
            "tool_sha256": journal.verifier.cosign_sha256,
        }
        self.server = Server()
        namespace_path = "/api/v1/namespaces/" + self.target.runtime.namespace
        namespace = self.target.objects[namespace_path]
        namespace["metadata"]["annotations"] = {
            _PREFIX + key.replace("_", "-"): self.intent[key] for key in _STABLE
        }
        namespace["metadata"]["annotations"][_PREFIX + "deployment-lock-id"] = _name_for(
            "aep-lock-", self.intent["deployment_id"]
        )
        self.server.objects[namespace_path] = copy.deepcopy(namespace)
        existing = self.target.serve_extension
        prefixes = (
            "/apis/coordination.k8s.io/v1/namespaces/" + self.target.runtime.namespace + "/leases",
            namespace_path + "/configmaps",
        )

        def serve(handler):
            if not any(
                handler.path == prefix or handler.path.startswith(prefix + "/")
                for prefix in prefixes
            ):
                return existing(handler)
            assert handler.command in {"GET", "POST", "PUT"}
            length = int(handler.headers.get("Content-Length", "0"))
            assert 0 <= length <= 32768
            raw = handler.rfile.read(length)
            response = self.server.handle(
                httpx.Request(handler.command, self.target.api_origin + handler.path, content=raw)
            )
            handler.send(response.status_code, response.content)
            return True

        monkeypatch.setattr(self.target, "serve_extension", serve)

    def successor(self, trial):
        """Advance declared source inputs; product import must advance SQL state."""
        previous = strict_json(self.original.assembly_inputs["raw_revision"])
        original, review = trial.journal.review.successor_source(
            trial.journal.git,
            generation=previous["generation"] + 1,
            prior_commit_sha=previous["commit_sha"],
        )
        self.original = original_inputs(trial, original=original, review_inputs=review)
        profile = strict_json(original.raw_payload)
        profile["spec"]["configuration_digest"] = digest(original.raw_payload)
        profile["spec"]["release_manifest_digest"] = digest(original.raw_manifest)
        self.expected_prior_generation = previous["generation"]
        self.operation_id = "desired-import-" + uuid.uuid4().hex
        self.intent = {
            **self.intent,
            "operation_id": self.operation_id,
            "attempt_id": "attempt-" + uuid.uuid4().hex,
            "configuration_manifest_sha256": digest(original.raw_revision),
            "configuration_sha256": digest(original.raw_payload),
            "profile_sha256": digest(canonical_json(profile)),
        }
        namespace = self.server.objects["/api/v1/namespaces/" + self.target.runtime.namespace]
        annotations = namespace["metadata"]["annotations"]
        assert all(
            annotations[_PREFIX + key.replace("_", "-")] == self.intent[key] for key in _STABLE
        )
        return self

    def intent_file(self, directory, **changes):
        value = {**self.intent, **changes}
        value["expires_at"] = (datetime.now(UTC) + timedelta(seconds=50)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        path = directory / "configuration-coordination.json"
        protected(path, canonical_json(value))
        return path

    def arguments(self, coordinator, **changes):
        return {
            "operation_id": self.operation_id,
            "review_evidence_id": strict_json(self.original.assembly_inputs["raw_revision"])[
                "review_evidence_id"
            ],
            "evidence_artifact_id": self.intent["operation_id"] + "-evidence",
            "original": self.original,
            "model_profile_id": self.model_profile_id,
            "expected_prior_generation": self.expected_prior_generation,
            "coordination_owner": coordinator,
            **changes,
        }
