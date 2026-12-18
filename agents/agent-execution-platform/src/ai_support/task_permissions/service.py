"""Authenticated permission views and transactional, received-only command ingress."""

from __future__ import annotations

import copy
import re

from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.domain import fail, identifier
from ai_support.task_permissions.records import (
    action_ids,
    digest,
    purpose_allowed,
    same,
    scalar_integrity,
    timestamp,
    validate_authority,
    validate_review,
)


class TaskPermissions:
    def __init__(self, domain):
        self.domain = domain

    @staticmethod
    def scope(session):
        return session["tenant_id"], session["project_permissions"]["application_project_id"]

    @staticmethod
    def now(db):
        return db.execute("SELECT clock_timestamp()").fetchone()[0]

    def read(self, db, session, table, key, identity, *, lock=False):
        tenant, project = self.scope(session)
        row = db.execute(
            sql.SQL(
                "SELECT record FROM aep.{} WHERE tenant_id=%s AND application_project_id=%s AND {}=%s{}"
            ).format(
                sql.Identifier(table), sql.Identifier(key), sql.SQL(" FOR UPDATE" if lock else "")
            ),
            (tenant, project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return row[0]

    def authority(self, db, session, task_id):
        tenant, project = self.scope(session)
        project_record = self.read(
            db, session, "access_projects", "application_project_id", project
        )
        if project_record["status"] != "active":
            fail(404)
        row = db.execute(
            "SELECT record FROM aep.task_permission_authorities WHERE tenant_id=%s AND application_project_id=%s AND task_id=%s AND principal_id=%s",
            (tenant, project, task_id, session["principal_id"]),
        ).fetchone()
        if row is None:
            fail(404)
        try:
            validate_authority(row[0], self.now(db))
        except ValueError:
            fail(404)
        return row[0]

    def review(self, db, session, task_id, *, lock=False):
        head = self.read(db, session, "task_permission_heads", "task_id", task_id, lock=lock)
        try:
            binding = head["binding"]
            tenant, project = self.scope(session)
            if (
                binding["tenant_id"] != tenant
                or binding["application_project_id"] != project
                or binding["task_id"] != task_id
                or type(binding["project_authorization_revision"]) is not int
                or binding["project_authorization_revision"]
                != session["project_permissions"]["authorization_revision"]
                or type(head["task_current"]) is not bool
                or type(head["cancelled"]) is not bool
                or not isinstance(head["workflow_binding_id"], str)
                or not head["workflow_binding_id"]
            ):
                fail(404)
            review = self.read(
                db, session, "task_permission_records", "review_id", head["review_id"]
            )
            validate_review(
                review,
                binding=binding,
                agent_instance_id=head["agent_instance_id"],
                target_scopes=head["target_scopes"],
                operation_profiles=head["operation_profiles"],
            )
            if review["review_id"] != head["review_id"]:
                fail(404)
        except (ValueError, KeyError, TypeError):
            fail(404)
        return head, review

    @staticmethod
    def current(head, review, now):
        return (
            head["task_current"] is True
            and head["cancelled"] is False
            and review["state"] == "needs_approval"
            and review["assessment"]["visibility_complete"] is True
            and review["assessment"]["status"] != "unknown"
            and timestamp(review["assessment"]["observed_at"]) <= now
            and now
            < min(
                timestamp(review["assessment"]["valid_until"]),
                timestamp(review["manifest"]["expires_at"]),
                timestamp(review["manifest"]["task_deadline"]),
                timestamp(review["manifest"]["budget"]["deadline"]),
            )
        )

    def approval(self, db, session, approval_id):
        row = db.execute(
            "SELECT task_id,record FROM aep.approvals WHERE tenant_id=%s AND application_project_id=%s AND approval_id=%s",
            (*self.scope(session), approval_id),
        ).fetchone()
        if row is None:
            fail(404)
        task_id, approval = row
        try:
            challenge = approval["challenge"]
            self.domain.registry.validate("TaskPermissionApprovalChallenge", challenge)
            scalar_integrity(challenge)
            if challenge["approval_id"] != approval_id or approval["authority_kind"] != (
                "access_provisioning" if challenge["purpose"] == "access_provisioning" else "task"
            ):
                fail(404)
        except (ValueError, KeyError, TypeError):
            fail(404)
        return task_id, approval

    def authorize_decision(self, db, session, task_id, purpose):
        authority = self.authority(db, session, task_id)
        if "approval.decide" not in session["project_permissions"][
            "permissions"
        ] or not purpose_allowed(authority, purpose):
            fail(404)
        return authority

    def view(self, db, session, task_id):
        head, review = self.review(db, session, task_id)
        authority = self.authority(db, session, task_id)
        permissions = session["project_permissions"]["permissions"]
        now = self.now(db)
        challenges = []
        if "approval.decide" in permissions and self.current(head, review, now):
            for challenge in review["approval_challenges"]:
                if (
                    challenge["decision_eligible"] is True
                    and timestamp(challenge["expires_at"]) > now
                    and purpose_allowed(authority, challenge["purpose"])
                ):
                    task, approval = self.approval(db, session, challenge["approval_id"])
                    if task != task_id or not self.matches(approval, review, challenge):
                        fail(404)
                    if not self.decided(db, session, challenge):
                        challenges.append(copy.deepcopy(challenge))
        if "case.read" in permissions and all(
            authority[key] is True
            for key in (
                "case_task_read",
                "source_entitled",
                "audience_entitled",
                "upstream_allows",
            )
        ):
            result = copy.deepcopy(review)
            result["approval_challenges"] = challenges
            return result
        if not challenges:
            fail(404)
        return {
            "view": "approval_only",
            "review_id": review["review_id"],
            "version": review["version"],
            "approval_challenges": challenges,
        }

    @staticmethod
    def matches(approval, review, challenge):
        return (
            approval.get("review_id") == review["review_id"]
            and approval.get("manifest_digest") == review["manifest"]["manifest_digest"]
            and approval.get("assessment_digest") == digest(review["assessment"])
            and same(approval["challenge"], challenge)
        )

    def decided(self, db, session, challenge):
        return (
            db.execute(
                "SELECT 1 FROM aep.command_inputs WHERE tenant_id=%s AND application_project_id=%s AND approval_id=%s AND expected_version=%s",
                (*self.scope(session), challenge["approval_id"], challenge["expected_version"]),
            ).fetchone()
            is not None
        )

    def admit(self, db, session, request, approval_id, body, origin):
        try:
            scalar_integrity(body)
        except ValueError:
            fail(422)
        task_id, approval = self.approval(db, session, approval_id)
        purpose = approval["challenge"]["purpose"]
        self.authorize_decision(db, session, task_id, purpose)
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
            fail(422)
        key = self.domain.mutation(request, session, "approval.decide", origin)
        operation = "approve_proposal" if body["decision"] == "approve" else "deny_proposal"
        return self.domain.admitted(
            db,
            session,
            key,
            operation,
            request.url.path,
            body,
            lambda _digest: self.produce(db, session, task_id, approval, body, operation),
            # The retry lock may outlive the task grant even with a valid session.
            validate_after_lock=lambda: self.authorize_decision(db, session, task_id, purpose),
        )

    def produce(self, db, session, task_id, approval, body, operation):
        # Transport identity is already locked. Discover the registered stream,
        # then lock case -> binding -> task and revalidate after every wait.
        discovered, _review = self.review(db, session, task_id)
        binding = discovered["binding"]
        if binding["case_id"] is not None:
            fence = self.read(db, session, "case_fences", "case_id", binding["case_id"], lock=True)
            if fence.get("admission_open") is not True or not same(
                fence.get("generation"), binding["generation"]
            ):
                fail(409)
        stream_id = discovered["workflow_binding_id"]
        stream = self.read(
            db, session, "workflow_bindings", "workflow_binding_id", stream_id, lock=True
        )
        head, review = self.review(db, session, task_id, lock=True)
        if not same(head, discovered):
            fail(409)
        for key in ("case_id", "generation", "run_id", "objective_revision"):
            if not same(stream.get(key), binding[key]):
                fail(409)
        if (
            stream.get("admission_open") is not True
            or type(stream.get("next_sequence")) is not int
            or stream["next_sequence"] < 1
            or any(
                not isinstance(stream.get(key), str) or not stream[key]
                for key in (
                    "namespace",
                    "workflow_type",
                    "workflow_id",
                    "release",
                )
            )
        ):
            fail(409)
        authority = self.authorize_decision(db, session, task_id, approval["challenge"]["purpose"])
        now = self.now(db)
        challenge = next(
            (
                row
                for row in review["approval_challenges"]
                if row["approval_id"] == approval["challenge"]["approval_id"]
            ),
            None,
        )
        if (
            challenge is None
            or not self.matches(approval, review, challenge)
            or body["proposal_digest"] != challenge["proposal_digest"]
            or body["expected_version"] != challenge["expected_version"]
            or challenge["decision_eligible"] is not True
            or timestamp(challenge["expires_at"]) <= now
            or not self.current(head, review, now)
            or self.decided(db, session, challenge)
        ):
            fail(409)
        return self.commit_command(
            db, session, head, review, authority, challenge, body, operation, stream, now
        )

    def commit_command(
        self, db, session, head, review, authority, challenge, body, operation, stream, now
    ):
        binding, manifest = head["binding"], review["manifest"]
        command_id, sequence = identifier(), stream["next_sequence"]
        deadline = min(
            timestamp(value)
            for value in (
                challenge["expires_at"],
                manifest["expires_at"],
                manifest["task_deadline"],
                manifest["budget"]["deadline"],
                review["assessment"]["valid_until"],
                authority["expires_at"],
                session["expires_at"],
            )
        ).isoformat()
        payload = {
            "approval_id": challenge["approval_id"],
            "purpose": challenge["purpose"],
            "request": body,
            "binding": binding,
            "actor_principal_id": session["principal_id"],
            "authentication_evidence_id": authority["authentication_evidence_id"],
            "authority_evidence_id": authority["authority_evidence_id"],
            "authority_revision": authority["revision"],
            "separation_of_duties_satisfied": authority["separation_of_duties_satisfied"],
            "manifest_digest": manifest["manifest_digest"],
            "assessment_digest": digest(review["assessment"]),
            "review_text_digest": digest(challenge["review_text"]),
            "approved_action_ids": action_ids(manifest),
            "source_operation": operation,
            "decided_at": now.isoformat(),
            "expires_at": deadline,
            "use_allowance": 1,
        }
        command = {
            "schema_version": 1,
            "command_id": command_id,
            "tenant_id": binding["tenant_id"],
            "application_project_id": binding["application_project_id"],
            "case_id": binding["case_id"],
            "generation": binding["generation"],
            "run_id": binding["run_id"],
            "workflow_binding_id": head["workflow_binding_id"],
            "sequence": sequence,
            "kind": "approval",
            "principal_id": session["principal_id"],
            "audience_id": binding["audience_id"],
            "payload_ref": command_id,
            "payload_digest": digest(payload),
            "expected_objective_revision": binding["objective_revision"],
            "received_at": now.isoformat(),
            "deadline": deadline,
        }
        receipt = {
            "schema_version": 1,
            "command_id": command_id,
            "case_id": binding["case_id"],
            "generation": binding["generation"],
            "run_id": binding["run_id"],
            "workflow_binding_id": head["workflow_binding_id"],
            "sequence": sequence,
            "status": "received",
            "projection_version": 0,
        }
        self.domain.registry.validate("Command", command)
        self.domain.registry.validate("CommandReceipt", receipt)
        tenant, project = self.scope(session)
        db.execute(
            "INSERT INTO aep.commands (tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES (%s,%s,%s,%s,%s,%s)",
            (tenant, project, command_id, head["workflow_binding_id"], sequence, Jsonb(command)),
        )
        db.execute(
            "INSERT INTO aep.command_inputs (tenant_id,application_project_id,command_id,approval_id,expected_version,record) VALUES (%s,%s,%s,%s,%s,%s)",
            (
                tenant,
                project,
                command_id,
                challenge["approval_id"],
                challenge["expected_version"],
                Jsonb(payload),
            ),
        )
        for table, record in (
            ("command_receipts", receipt),
            (
                "command_handoffs",
                {
                    "state": "pending",
                    "workflow_binding_id": head["workflow_binding_id"],
                    "command_id": command_id,
                    "sequence": sequence,
                },
            ),
        ):
            db.execute(
                sql.SQL(
                    "INSERT INTO aep.{} (tenant_id,application_project_id,command_id,record) VALUES (%s,%s,%s,%s)"
                ).format(sql.Identifier(table)),
                (tenant, project, command_id, Jsonb(record)),
            )
        db.execute(
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}',to_jsonb(%s::bigint)) WHERE tenant_id=%s AND application_project_id=%s AND workflow_binding_id=%s",
            (sequence + 1, tenant, project, head["workflow_binding_id"]),
        )
        return 202, receipt, "/v1/commands/" + command_id

    def receipt(self, db, session, command_id):
        command = self.read(db, session, "commands", "command_id", command_id)
        payload = self.read(db, session, "command_inputs", "command_id", command_id)
        try:
            self.domain.registry.validate("Command", command)
            scalar_integrity(command)
            tenant, project = self.scope(session)
            operation = payload["source_operation"]
            if (
                command["kind"] != "approval"
                or operation not in {"approve_proposal", "deny_proposal"}
                or command["principal_id"] != session["principal_id"]
                or payload["actor_principal_id"] != session["principal_id"]
                or command["tenant_id"] != tenant
                or command["application_project_id"] != project
                or command["command_id"] != command_id
                or command["payload_ref"] != command_id
                or command["payload_digest"] != digest(payload)
                or payload["binding"]["tenant_id"] != tenant
                or payload["binding"]["application_project_id"] != project
            ):
                fail(404)
            self.domain.registry.validate(
                "ApprovalApprove" if operation == "approve_proposal" else "ApprovalDeny",
                payload["request"],
            )
            self.authorize_decision(db, session, payload["binding"]["task_id"], payload["purpose"])
        except (ValueError, KeyError, TypeError):
            fail(404)
        receipt = self.read(db, session, "command_receipts", "command_id", command_id)
        self.domain.registry.validate("CommandReceipt", receipt)
        if any(
            not same(receipt[key], command[key])
            for key in (
                "command_id",
                "case_id",
                "generation",
                "run_id",
                "workflow_binding_id",
                "sequence",
            )
        ):
            fail(404)
        return receipt
