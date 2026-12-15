"""Disposable ordinary-M70 setup and detached records; never a private issuer."""

import base64
import copy

from tests.integration.backend.test_agent_invocations import InvocationDatabase
from tests.unit.test_agent_invocations import original_value
from tests.unit.test_model_defaults import selection
from tests.unit.test_model_qualification import qualification_record

from ai_support.agents.invocation_records import AgentInvocationOriginal, sha
from ai_support.contracts import canonical_json
from ai_support.model_configurations.consumer_access_schema import (
    create_model_consumer_access_schema,
)


class ConsumerDatabase(InvocationDatabase):
    def _start(self):
        super()._start()
        assert self.predecessor == 70
        with self.connect() as db:
            # InvocationDatabase adds two disposable observer grants. Remove
            # just those fixture grants before the exact ordinary catalog check.
            db.execute(
                "REVOKE SELECT ON aep.agent_invocation_originals,aep.agent_invocation_heads FROM aep_fixture_observer"
            )
            db.execute("SET LOCAL search_path=pg_catalog")
            create_model_consumer_access_schema(db, self.bindings["application"])
        self.observe_custody("consumer-access-unnumbered-preparation", ordinary_version=70)
        return self


def detached_snapshot():
    original = AgentInvocationOriginal.create(original_value())
    record = original.record
    slots = []
    for role, purpose in (
        ("root", "investigation"),
        ("reviewer", "review"),
        ("verifier", "verification"),
    ):
        slots.append(
            {
                "slot": role,
                "definition": record[role],
                "parent_agent_definition_id": None if role == "root" else "root",
                "purpose": purpose,
                "selection_source": "configured",
                "selection": selection(),
                "default_provenance": {
                    "state": "unconsulted",
                    "purpose": purpose,
                    "revision": None,
                    "record_sha256": None,
                    "member": None,
                },
                "active": {"state": "unavailable", "code": "no_active_revision"},
            }
        )
    return {
        "schema_version": 1,
        "kind": "activation_model_access_inputs",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "invocation_id": "invocation",
        "invocation_original_sha256": record["original_sha256"],
        "invocation_bytes_sha256": sha(original.canonical_bytes),
        "server_contract_identity_sha256": record["server_contract_identity_sha256"],
        "invocation_head_revision": 1,
        "cancellation_generation": 0,
        "backend_pid": 123,
        "transaction_id": "321",
        "human": record["human"],
        "idle_expires_at": record["expires_at"],
        "expires_at": record["expires_at"],
        "slots": slots,
    }


def retained_snapshot():
    """Synthetic detached original correspondence; no authority or live qualification."""
    snapshot = detached_snapshot()
    q = qualification_record()
    raw = canonical_json(q)
    project, connection = q["project_revision"], q["connection_revision"]
    declaration = {
        **{
            k: project[k]
            for k in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "configuration_id",
                "settings",
                "source_pins",
                "candidate_digest",
            )
        },
        "configuration_revision": project["revision"],
        "connection_owner_scope": "project",
        "credential_connection_id": connection["credential_connection_id"],
        **{
            k: q["selected"][k]
            for k in (
                "model_profile_digest",
                "provider_binding_digest",
                "authentication_profile_id",
                "authentication_profile_digest",
                "auth_profile",
                "credential_generation",
                "connection_grant_revision",
            )
        },
        "qualification_record_id": q["qualification_id"],
        "qualification_digest": sha(raw),
    }
    declaration["publication_id"] = "pmp:" + sha(canonical_json(declaration))
    gateway = {
        "registration_id": "registration",
        "registration_revision": 1,
        "certificate_sha256": "a" * 64,
        "certificate_not_before": "2026-12-13T09:00:00.000000Z",
        "certificate_not_after": "2030-01-01T01:00:00.000000Z",
        "registration_expires_at": "2030-01-01T01:00:00.000000Z",
        "designation_revision": 1,
        "boot_id": "boot",
        "boot_epoch": 1,
        "load_id": "load",
        "load_generation": 1,
        "load_sha256": "b" * 64,
        "issued_at": "2026-12-13T09:00:00.000000Z",
        "expires_at": "2030-01-01T01:00:00.000000Z",
        "acknowledgement_sha256": "c" * 64,
        "acknowledged_at": "2026-12-13T09:00:01.000000Z",
        "declared_runtime_digest": "d" * 64,
    }
    active = {
        "state": "retained_inputs",
        "configuration": {
            **{
                k: project[k]
                for k in (
                    "configuration_id",
                    "environment_id",
                    "settings",
                    "source_pins",
                    "candidate_digest",
                    "requires_credentials_manage",
                )
            },
            "desired_revision": 2,
            "active_revision": 1,
            "state": "draft",
            "credential_generation": None,
        },
        "connection": {
            **{
                k: connection[k]
                for k in (
                    "connection_id",
                    "revision",
                    "candidate_digest",
                    "credential_connection_id",
                )
            },
            "owner_scope": "project",
            "active_revision": None,
            "state": "draft",
            "credential_generation": None,
        },
        "declaration": declaration,
        "publication": {
            "deployment_id": "deployment",
            "environment_id": "environment",
            "active_generation": 1,
            "publication_id": "publication",
            "configuration_digest": "e" * 64,
            "release_manifest_digest": "e" * 64,
            "import_record_sha256": "e" * 64,
            "original_inputs_sha256": "e" * 64,
            "activation_record_sha256": "e" * 64,
        },
        "qualification": {
            "qualification_id": q["qualification_id"],
            "operation_id": q["operation_id"],
            "canonical_bytes": {
                "encoding": "base64",
                "data": base64.b64encode(raw).decode(),
                "sha256": sha(raw),
            },
            "completion_sha256": q["completion"]["receipt_sha256"],
            "valid_until": "2030-01-01T01:00:00.000000Z",
            "approval_sha256": project["source_pins"]["approval_policy_sha256"],
            "request_sha256": "f" * 64,
            "response_sha256": "f" * 64,
            "transcript_sha256": q["executor_transcript_sha256"],
            "observation_sha256": q["independent_observations_sha256"],
        },
        "gateway": gateway,
    }
    for slot in snapshot["slots"]:
        slot["selection"]["configuration_id"] = project["configuration_id"]
        slot["active"] = copy.deepcopy(active)
    return snapshot
