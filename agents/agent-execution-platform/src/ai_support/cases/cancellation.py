"""Received cancellation commands and their immediate PostgreSQL admission fence."""

import re

from psycopg.types.json import Jsonb

from ai_support.cases.authority import instant, require, sha
from ai_support.cases.contracts import CaseWorkflowRegistration, InitiatingAuthority
from ai_support.contracts import canonical_json
from ai_support.domain import CurrentProjectAuthority, fail, identifier

OPERATION = "cancel_case"


class CaseCancellation:
    def __init__(self, cases):
        self.cases, self.domain = cases, cases.domain

    def authorize(self, db, session, case_id):
        self.cases.permission(session, "task.cancel")
        if self.cases.authority(db, session).now() >= instant(session["expires_at"]):
            fail(401)
        return self.cases.access(db, session, case_id)

    def state(self, db, session, case_id, value):
        _, initial, payload = self.authorize(db, session, case_id)
        scope = (session["tenant_id"], session["project_permissions"]["application_project_id"])
        fence = db.execute(
            "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND application_project_id=%s "
            "AND case_id=%s FOR UPDATE",
            (*scope, case_id),
        ).fetchone()
        self.authorize(db, session, case_id)
        stream = db.execute(
            "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND application_project_id=%s "
            "AND workflow_binding_id=%s FOR UPDATE",
            (*scope, initial["workflow_binding_id"]),
        ).fetchone()
        _, current_initial, current_payload = self.authorize(db, session, case_id)
        require(initial == current_initial and payload == current_payload)
        require(fence is not None and stream is not None)
        fence, stream = fence[0], stream[0]
        if (
            fence.get("admission_open") is not True
            or stream.get("admission_open") is not True
            or fence.get("cancel_requested") is not False
            or fence.get("cancellation_generation") != 0
            or fence.get("effect_admission_generation") != 0
            or value["generation"] != fence.get("generation")
            or value["generation"] != stream.get("generation")
            or value["expected_objective_revision"] != stream.get("objective_revision")
        ):
            fail(409)
        require(fence["case_id"] == stream["case_id"] == case_id)
        require(stream["generation"] == initial["generation"] == 1 and stream["run_id"] is None)
        require(fence["recovery_generation"] == self.domain.recovery.recovery_generation)
        require(
            stream["registration"] == payload["registration"]
            and stream["policy"] == payload["policy"]
        )
        require(
            stream["registration_observation_digest"] == payload["registration_observation_digest"]
        )
        require(
            type(stream["next_sequence"]) is int and 2 <= stream["next_sequence"] < 9007199254740991
        )
        return initial, payload, stream

    def admit(self, db, session, request, case_id, value, origin, *, current_authority):
        self.authorize(db, session, case_id)
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
            fail(400)
        if any(len(request.headers.getlist(name)) != 1 for name in ("origin", "x-csrf-token")):
            fail(403)
        key = self.domain.mutation(request, session, "task.cancel", origin)
        if any(
            type(value[k]) is not int or not 1 <= value[k] <= 9007199254740991
            for k in ("generation", "expected_objective_revision")
        ):
            fail(422)
        try:
            value["reason"].encode("utf-8", "strict")
            if "\x00" in value["reason"]:
                fail(422)
        except UnicodeError:
            fail(422)
        canonical_json(value)
        target = "/v1/cases/" + case_id + "/cancel"

        def after_lock():
            self.authorize(db, session, case_id)
            previous = db.execute(
                "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s "
                "AND operation=%s AND target=%s AND retry_key=%s",
                (session["tenant_id"], session["principal_id"], OPERATION, target, key),
            ).fetchone()
            if previous is not None:
                self.cases.authorize_receipt(db, session, previous[0]["command"]["command_id"])

        try:
            result = self.domain.admitted(
                db,
                session,
                key,
                OPERATION,
                target,
                value,
                lambda request_digest: self.produce(
                    db, session, case_id, value, request_digest, current_authority
                ),
                validate_after_lock=after_lock,
            )
            self.authorize(db, session, case_id)
            self.cases.authorize_receipt(db, session, result[1]["command"]["command_id"])
            return result
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def produce(self, db, session, case_id, value, request_digest, current_authority):
        require(type(current_authority) is CurrentProjectAuthority)
        require(current_authority.current_session.principal_id == session["principal_id"])
        require(current_authority.current_session.tenant_id == session["tenant_id"])
        require(
            current_authority.application_project_id
            == session["project_permissions"]["application_project_id"]
        )
        require(
            current_authority.access_state == "active"
            and "task.cancel" in current_authority.project_permissions
        )
        initial, original, stream = self.state(db, session, case_id, value)
        authority = self.cases.authority(db, session)
        context = authority.historical_source(original)
        now = authority.now()
        initiating = InitiatingAuthority.from_current_session(current_authority.current_session)
        deadline = min(
            initiating.original_session_expires_at,
            context.expires_at or initiating.original_session_expires_at,
        )
        require(now < deadline)
        payload = {
            **{
                k: original[k]
                for k in (
                    "registration",
                    "registration_head",
                    "registration_observation_digest",
                    "policy",
                )
            },
            "source_operation": OPERATION,
            "initiating_authority": initiating.to_mapping(),
            "case_id": case_id,
            "actor_principal_id": session["principal_id"],
            "request": value,
            "request_digest": request_digest,
            "source_context": context.record,
            "received_at": now.isoformat(),
            "expires_at": deadline.isoformat(),
        }
        registration = CaseWorkflowRegistration.from_mapping(stream["registration"])
        self.cases.capacity(
            db, session, initial["workflow_binding_id"], registration, payload, control=True
        )
        command_id, sequence = identifier(), stream["next_sequence"]
        command = {
            **initial,
            "command_id": command_id,
            "sequence": sequence,
            "kind": "cancel",
            "principal_id": session["principal_id"],
            "payload_ref": command_id,
            "audience_id": context.record["audience"]["output_audience_id"],
            "payload_digest": sha(payload),
            "expected_objective_revision": value["expected_objective_revision"],
            "received_at": now.isoformat(),
            "deadline": deadline.isoformat(),
        }
        receipt = {
            k: command[k]
            for k in (
                "schema_version",
                "command_id",
                "case_id",
                "generation",
                "run_id",
                "workflow_binding_id",
                "sequence",
            )
        }
        receipt.update(status="received", projection_version=0)
        result = {
            "command": receipt,
            "cancellation_generation": 1,
            "fence_committed": True,
            "cleanup_pending": True,
            "admitted_effects_may_complete": True,
        }
        self.domain.registry.validate("Command", command)
        self.domain.registry.validate("CancellationReceipt", result)
        scope = (session["tenant_id"], registration.application_project_id)
        binding_id = initial["workflow_binding_id"]
        db.execute(
            "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,%s,%s)",
            (*scope, command_id, binding_id, sequence, Jsonb(command)),
        )
        db.execute(
            "INSERT INTO aep.command_inputs(tenant_id,application_project_id,command_id,input_kind,record,canonical_bytes) VALUES(%s,%s,%s,'case_cancel',%s,%s)",
            (*scope, command_id, Jsonb(payload), canonical_json(payload)),
        )
        self.cases.insert_record(
            db,
            "case_cancellations",
            "case_id",
            case_id,
            session,
            {
                "case_id": case_id,
                "generation": 1,
                "workflow_binding_id": binding_id,
                "command_id": command_id,
                "principal_id": session["principal_id"],
                "cancellation_generation": 1,
                "effect_admission_generation": 1,
                "received_at": now.isoformat(),
            },
            {"command_id": command_id, "workflow_binding_id": binding_id},
        )
        db.execute(
            "INSERT INTO aep.command_receipts(tenant_id,application_project_id,command_id,record) VALUES(%s,%s,%s,%s)",
            (*scope, command_id, Jsonb(receipt)),
        )
        handoff = {
            "state": "pending",
            "workflow_binding_id": binding_id,
            "command_id": command_id,
            "sequence": sequence,
            "handoff_kind": "cancel",
        }
        db.execute(
            "INSERT INTO aep.command_handoffs(tenant_id,application_project_id,command_id,record) VALUES(%s,%s,%s,%s)",
            (*scope, command_id, Jsonb(handoff)),
        )
        db.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s AND application_project_id=%s AND case_id=%s",
            (
                Jsonb(
                    {
                        "admission_open": False,
                        "cancel_requested": True,
                        "cancellation_generation": 1,
                        "effect_admission_generation": 1,
                    }
                ),
                *scope,
                case_id,
            ),
        )
        db.execute(
            "UPDATE aep.workflow_bindings SET record=record||%s WHERE tenant_id=%s AND application_project_id=%s AND workflow_binding_id=%s",
            (Jsonb({"admission_open": False, "next_sequence": sequence + 1}), *scope, binding_id),
        )
        self.authorize(db, session, case_id)
        require(authority.historical_source(original) == context)
        require(authority.now() < deadline)
        return 202, result, "/v1/commands/" + command_id
