"""W-01-C7 test-owned records and genuine OIDC/HTTPS setup.

The minimum SQL observation seam is an implementation interface, not a normative
physical schema or an exclusive column list. Every table has tenant_id,
application_project_id and record jsonb, plus the keys used below. Production may
add required ownership/foreign-key/uniqueness metadata. Immutable review,
approval, command and input rows are append-only to the runtime role; current
heads and authoritative entitlement observations are separate.

Fixture setup may establish prior task, registry, permission and entitlement
facts. It never inserts commands, command inputs, receipts or handoffs. Each
test's pre-request setup is a new declared trial; this is not qualification of
the upstream identity/grant writer, Temporal or a provider.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PURPOSES = ("task_authorization", "access_provisioning", "evidence_entitlement")
OUTPUT_TABLES = ("commands", "command_inputs", "command_receipts", "command_handoffs")
IMMUTABLE_TABLES = ("task_permission_records", "approvals", "commands", "command_inputs")


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, PROJECT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


foundation = load("aep_task_permission_foundation", "tests/fixtures/foundation.py")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def timestamp(seconds=0):
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def source_validate(name, value):
    from jsonschema import Draft202012Validator, FormatChecker, ValidationError

    schema = json.loads((PROJECT / "docs/contracts/schemas/domain.schema.json").read_text())
    try:
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
        ).validate(value)
    except ValidationError:
        raise AssertionError("Canonical record schema mismatch: " + name) from None


def records(
    *, tenant="tenant-synthetic", project="project-synthetic", principal="reader-synthetic"
):
    """Canonical typed synthetic records; no provider, token or execution authority."""
    token = uuid.uuid4().hex
    binding = {
        "tenant_id": tenant,
        "case_id": "case-" + token,
        "generation": 1,
        "task_id": "task-" + token,
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery-" + token,
        "principal_id": principal,
        "audience_id": "audience-" + token,
        "application_project_id": project,
        "project_authorization_revision": 1,
        "run_id": "run-" + token,
    }
    target = {
        "target_scope_id": "scope-" + token,
        "tenant_id": tenant,
        "project_id": "upstream-project-synthetic",
        "site_id": None,
        "cluster_id": None,
        "environment": "production",
        "resource_ids": ["resource-synthetic"],
        "namespace_ids": [],
        "resolution_digest": digest({"resolution": token}),
    }
    operation = {
        "operation_profile_id": "registered-read-" + token,
        "definition_digest": digest({"definition": token}),
        "target_scope_id": target["target_scope_id"],
        "effect_class": "passive_read",
        "constraint_manifest_id": "constraints-" + token,
        "constraints_digest": digest({"constraints": token}),
        "authority_fields_digest": digest({"fields": token}),
        "max_calls": 5,
        "action_ids": [],
    }
    manifest = {
        "schema_version": 1,
        "manifest_id": "manifest-" + token,
        "revision": 1,
        "binding": binding,
        "agent_instance_id": "agent-" + token,
        "task_mode": "read_only",
        "objective": "Inspect the exact synthetic target within the registered read profile.",
        "acceptance_criteria_ids": ["TP-02", "TP-03"],
        "targets": [target],
        "operations": [operation],
        "source_scope_id": "source-" + token,
        "audience_scope_id": "audience-scope-" + token,
        "execution_profile_id": "bounded-synthetic",
        "budget": {
            "reservation_id": "reservation-" + token,
            "root_ledger_id": "ledger-" + token,
            "max_tokens": 100,
            "max_tool_calls": 5,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": timestamp(900),
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
        "cleanup_plan_digest": digest({"cleanup": token}),
        "recovery_plan_digest": digest({"recovery": token}),
        "previous_manifest_digest": None,
        "policy_digest": digest({"policy": token}),
        "expires_at": timestamp(600),
        "task_deadline": timestamp(900),
    }
    manifest["manifest_digest"] = digest(manifest)
    assessment = {
        "assessment_id": "assessment-" + token,
        "binding": copy.deepcopy(binding),
        "manifest_digest": manifest["manifest_digest"],
        "executor_identity_id": "executor-" + token,
        "status": "sufficient",
        "visibility_complete": True,
        "observed_at": timestamp(-30),
        "valid_until": timestamp(600),
        "evidence_manifest_ids": ["evidence-" + token],
        "evidence_digest": digest({"evidence": token}),
        "missing_permission_ids": [],
        "excess_permission_ids": [],
        "accepted_excess_decision_id": None,
        "permission_delta_digest": digest({"delta": token}),
        "provisioning_mode": "operator_assisted",
    }
    challenges = []
    for index, purpose in enumerate(PURPOSES):
        text = (
            "Synthetic registered target resource-synthetic; passive read, at most five calls; "
            "finite task lifetime, no provider grants or execution performed. Purpose: " + purpose
        )
        challenges.append(
            {
                "approval_id": "approval-" + str(index) + "-" + token,
                "purpose": purpose,
                "expires_at": timestamp(450),
                "proposal_digest": digest(
                    {
                        "purpose": purpose,
                        "manifest_digest": manifest["manifest_digest"],
                        "assessment_digest": digest(assessment),
                        "review_text": text,
                        "action_ids": [],
                    }
                ),
                "expected_version": index + 2,
                "decision_eligible": True,
                "review_text": text,
            }
        )
    review = {
        "view": "full",
        "review_id": "review-" + token,
        "manifest": manifest,
        "assessment": assessment,
        "lease": None,
        "version": 19,
        "state": "needs_approval",
        "approval_challenges": challenges,
    }
    context = {
        "binding": copy.deepcopy(binding),
        "agent_instance_id": manifest["agent_instance_id"],
        "review_id": review["review_id"],
        "workflow_binding_id": "workflow-binding-" + token,
        "target_scopes": {target["target_scope_id"]: copy.deepcopy(target)},
        "operation_profiles": {operation["operation_profile_id"]: copy.deepcopy(operation)},
        "task_current": True,
        "cancelled": False,
    }
    source_validate("TaskPermissionFullReview", review)
    return review, context


def authority(**changes):
    return {
        "revision": 1,
        "expires_at": timestamp(600),
        "case_task_read": True,
        "source_entitled": True,
        "audience_entitled": True,
        "upstream_allows": True,
        "task_authorization_current": True,
        "iam_admin_current": True,
        "source_owner_current": True,
        "separation_of_duties_satisfied": True,
        "purposes": list(PURPOSES),
        "authentication_evidence_id": "fixture-current-authentication",
        "authority_evidence_id": "fixture-current-delegation",
        **changes,
    }


class World:
    """All credential handling is inherited from the protected foundation fixture."""

    def __init__(self, database, *, transform=None):
        self.database = database
        self.transform = transform
        self.stack = ExitStack()
        self.actors = {}

    def __enter__(self):
        try:
            return self._start()
        except BaseException:
            self.stack.close()
            raise

    def _start(self):
        self.protocol = self.stack.enter_context(foundation.ProtocolFixture(self.database))
        response, _ = self.protocol.login()
        assert response.status_code == 303
        session = self.protocol.client.get("/v1/session")
        assert session.status_code == 200
        self.session = session.json()
        response = self.protocol.client.post(
            "/v1/tenants/" + self.protocol.tenant + "/projects",
            json={"display_name": "Permission fixture"},
            headers=self.protocol.headers(self.session),
        )
        assert response.status_code == 202
        self.project = response.json()["application_project_id"]
        self.tenant = self.protocol.tenant
        self.review, self.context = records(
            tenant=self.tenant, project=self.project, principal=self.protocol.person
        )
        if self.transform is not None:
            self.transform(self.review, self.context)
        self.task = self.context["binding"]["task_id"]
        with self.connection() as connection:
            connection.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',to_jsonb('active'::text)) WHERE application_project_id=%s",
                (self.project,),
            )
        self.grant_roles(self.protocol.person, ["approver"])
        self.actors["full"] = (self.protocol.person, self.protocol.client, self.session)
        self.seed()
        self.add_actor("approver", ["approver"], authority(case_task_read=False))
        self.add_actor("other", ["approver"], authority(case_task_read=False))
        self.add_actor(
            "outsider", ["project-viewer"], authority(source_entitled=False, purposes=[])
        )
        return self

    def connection(self):
        connection = self.database.connect()
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (self.tenant,))
        connection.execute("SELECT set_config('aep.project_id',%s,true)", (self.project,))
        connection.execute("SELECT set_config('aep.principal_id','fixture-setup',true)")
        return connection

    def insert(self, connection, table, key, value, record, **extra):
        from psycopg import sql
        from psycopg.types.json import Jsonb

        values = {
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            key: value,
            **extra,
            "record": Jsonb(record),
        }
        connection.execute(
            sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, values)),
                sql.SQL(",").join(sql.Placeholder() for _ in values),
            ),
            list(values.values()),
        )

    def seed(self):
        binding = self.context["binding"]
        with self.connection() as connection:
            self.insert(
                connection,
                "task_permission_records",
                "review_id",
                self.review["review_id"],
                self.review,
                task_id=self.task,
            )
            self.insert(connection, "task_permission_heads", "task_id", self.task, self.context)
            if binding["case_id"] is not None:
                self.insert(
                    connection,
                    "case_fences",
                    "case_id",
                    binding["case_id"],
                    {"generation": binding["generation"], "admission_open": True},
                )
            self.insert(
                connection,
                "workflow_bindings",
                "workflow_binding_id",
                self.context["workflow_binding_id"],
                {
                    "case_id": binding["case_id"],
                    "generation": binding["generation"],
                    "run_id": binding["run_id"],
                    "objective_revision": binding["objective_revision"],
                    "admission_open": True,
                    "next_sequence": 1,
                    "namespace": "synthetic-local",
                    "workflow_type": "CaseWorkflow",
                    "workflow_id": "synthetic-" + uuid.uuid4().hex,
                    "release": "fixture-not-runtime-qualified",
                },
            )
            for challenge in self.review["approval_challenges"]:
                self.insert(
                    connection,
                    "approvals",
                    "approval_id",
                    challenge["approval_id"],
                    {
                        "authority_kind": "access_provisioning"
                        if challenge["purpose"] == "access_provisioning"
                        else "task",
                        "review_id": self.review["review_id"],
                        "challenge": challenge,
                        "manifest_digest": self.review["manifest"]["manifest_digest"],
                        "assessment_digest": digest(self.review["assessment"]),
                    },
                    task_id=self.task,
                )
            self.insert(
                connection,
                "task_permission_authorities",
                "principal_id",
                self.protocol.person,
                authority(),
                task_id=self.task,
            )

    def grant_roles(self, person, roles):
        group = "group-" + uuid.uuid4().hex
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,'Permission fixture',%s,1)",
                (self.tenant, group, self.project),
            )
            connection.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                (self.tenant, group, person),
            )
            for role in roles:
                connection.execute(
                    "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
                    (self.tenant, "assignment-" + uuid.uuid4().hex, group, role, self.project),
                )

    def add_actor(self, name, roles, observation):
        import httpx

        person, subject = "person-" + uuid.uuid4().hex, "subject-" + uuid.uuid4().hex
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO aep.principals VALUES (%s,%s,%s,%s,%s,'synthetic@example.invalid','Synthetic principal','active',1)",
                (self.tenant, person, self.protocol.provider, self.protocol.issuer, subject),
            )
            self.insert(
                connection,
                "task_permission_authorities",
                "principal_id",
                person,
                observation,
                task_id=self.task,
            )
        self.grant_roles(person, roles)
        client = self.stack.enter_context(
            httpx.Client(
                base_url=self.protocol.origin,
                verify=self.protocol.context,
                follow_redirects=False,
                trust_env=False,
                timeout=10,
            )
        )
        exchange_marker = self.protocol.directory / "token-request-observed"
        assert exchange_marker.read_bytes() == b"observed"
        exchange_marker.unlink()
        response, _ = self.protocol.login(claims={"sub": subject}, browser=client)
        assert response.status_code == 303
        response = client.get("/v1/session")
        assert response.status_code == 200 and response.json()["principal_id"] == person
        self.actors[name] = (person, client, response.json())

    def set_authority(self, actor, **changes):
        """Pre-request authoritative fixture transition; never an IAM writer claim."""
        from psycopg.types.json import Jsonb

        person = self.actors[actor][0]
        with self.connection() as connection:
            connection.execute(
                "UPDATE aep.task_permission_authorities SET record=record || %s WHERE task_id=%s AND principal_id=%s",
                (Jsonb(changes), self.task, person),
            )

    def outputs(self):
        return {
            table: self.database.observe(
                "SELECT command_id, record FROM aep."
                + table
                + " WHERE tenant_id=%s ORDER BY command_id",
                (self.tenant,),
            )
            for table in OUTPUT_TABLES
        }

    def request(
        self,
        actor,
        purpose="task_authorization",
        decision="approve",
        *,
        key=None,
        body=None,
        headers=None,
    ):
        _, client, session = self.actors[actor]
        challenge = next(x for x in self.review["approval_challenges"] if x["purpose"] == purpose)
        payload = (
            {
                "proposal_digest": challenge["proposal_digest"],
                "decision": decision,
                "expected_version": challenge["expected_version"],
            }
            if body is None
            else body
        )
        selected_headers = self.protocol.headers(session, key)
        if headers is not None:
            selected_headers = headers
        return client.post(
            "/v1/approvals/" + challenge["approval_id"] + "/" + decision,
            json=payload,
            headers=selected_headers,
        )

    def __exit__(self, *_):
        self.stack.close()
