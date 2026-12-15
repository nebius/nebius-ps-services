"""Atomic received-only Case commands and independently authorized history."""

from __future__ import annotations

import re
from dataclasses import asdict

from fastapi import Request
from psycopg import sql
from psycopg.errors import UndefinedTable
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.cases.authority import CaseAuthority, instant, require, sha
from ai_support.cases.cancellation import CaseCancellation
from ai_support.cases.contracts import (
    TASK_QUEUE,
    WORKFLOW_TYPE,
    InitiatingAuthority,
    case_deadlines,
)
from ai_support.cases.conversation import (
    RESPONSE_BYTES,
    read_conversation_page,
    visible_original,
)
from ai_support.cases.conversation_cursor import (
    conversation_scope,
    issue_conversation_cursor,
    parse_conversation_cursor,
)
from ai_support.cases.notification_original_records import original_record
from ai_support.cases.projections import read_projection
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import CurrentProjectAuthority, fail, identifier
from ai_support.security import seal

OPERATION = "create_case"
MESSAGE_OPERATION = "messages_case"
INPUT_LIMIT = 2 * 1024 * 1024


class Cases:
    def __init__(self, domain, settings):
        self.domain, self.settings = domain, settings

    @staticmethod
    def permission(session, name):
        if session["access_state"] != "active" or session["project_permissions"] is None:
            fail(404)
        if name not in session["project_permissions"]["permissions"]:
            fail(404)

    def authority(self, db, session):
        return CaseAuthority(db, self.domain, session, self.settings)

    @staticmethod
    def insert_record(db, table, key, identity, session, record, extra=None):
        columns = [
            "tenant_id",
            "application_project_id",
            key,
            "record",
            "canonical_bytes",
            "record_digest",
        ]
        values = [
            session["tenant_id"],
            session["project_permissions"]["application_project_id"],
            identity,
            Jsonb(record),
            canonical_json(record),
            sha(record),
        ]
        for name, value in (extra or {}).items():
            columns.append(name)
            values.append(value)
        db.execute(
            sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.SQL(",").join(sql.Placeholder() for _ in values),
            ),
            values,
        )

    def cursor(self, session, case_id, version):
        return seal(
            self.domain.secret,
            "case-events-v1",
            {
                "scope": sha(
                    {
                        "tenant_id": session["tenant_id"],
                        "application_project_id": session["project_permissions"][
                            "application_project_id"
                        ],
                        "principal_id": session["principal_id"],
                        "case_id": case_id,
                        "stream": "case",
                        "sequence": version,
                        "authorization_revision": session["authorization_revision"],
                        "recovery_generation": self.domain.recovery.recovery_generation,
                    }
                ),
                "expires_at": session["expires_at"],
            },
        ).rstrip("=")

    def command(self, db, session, command_id):
        scope = (session["tenant_id"], session["project_permissions"]["application_project_id"])
        row = db.execute(
            "SELECT c.record,i.record,i.input_kind FROM aep.commands c JOIN aep.command_inputs i "
            "USING(tenant_id,application_project_id,command_id) WHERE c.tenant_id=%s "
            "AND c.application_project_id=%s AND c.command_id=%s",
            (*scope, command_id),
        ).fetchone()
        if row is None:
            fail(404)
        command, payload, kind = row
        self.domain.registry.validate("Command", command)
        require(
            (kind, command["kind"])
            in {("case_create", "create"), ("case_message", "message"), ("case_cancel", "cancel")}
        )
        require(command["tenant_id"] == scope[0] and command["application_project_id"] == scope[1])
        require(command["command_id"] == command_id == command["payload_ref"])
        require(command["payload_digest"] == sha(payload))
        require(command["case_id"] == payload["case_id"])
        require(command["principal_id"] == payload["actor_principal_id"])
        require(command["run_id"] is None and command["generation"] == 1)
        if kind == "case_create":
            require(payload["source_operation"] == OPERATION and command["sequence"] == 1)
            self.domain.registry.validate("CaseCreate", payload["request"])
            require(payload["request"]["application_project_id"] == scope[1])
        else:
            operation, schema = (
                ("cancel_case", "CaseControl")
                if kind == "case_cancel"
                else (MESSAGE_OPERATION, "CaseMessage")
            )
            require(payload["source_operation"] == operation and command["sequence"] > 1)
            self.domain.registry.validate(schema, payload["request"])
            require(payload["request"]["generation"] == command["generation"])
            require(
                payload["request"]["expected_objective_revision"]
                == command["expected_objective_revision"]
            )
            initiating = InitiatingAuthority.from_mapping(payload["initiating_authority"])
            require(initiating.principal_id == command["principal_id"])
        return command, payload

    def authorize_receipt(self, db, session, command_id):
        command, payload = self.command(db, session, command_id)
        self.permission(session, "task.cancel" if command["kind"] == "cancel" else "chat.use")
        if command["principal_id"] != session["principal_id"]:
            fail(404)
        if command["kind"] == "message":
            self.permission(session, "case.contribute")
            self.access(db, session, command["case_id"])
        if command["kind"] == "cancel":
            CaseCancellation(self).authorize(db, session, command["case_id"])
        authority = self.authority(db, session)
        authority.historical_source(payload)
        return command, payload

    def receipt(self, db, session, command_id):
        try:
            command, _ = self.authorize_receipt(db, session, command_id)
            row = db.execute(
                "SELECT record FROM aep.command_receipts WHERE tenant_id=%s "
                "AND application_project_id=%s AND command_id=%s",
                (
                    session["tenant_id"],
                    session["project_permissions"]["application_project_id"],
                    command_id,
                ),
            ).fetchone()
            require(row is not None)
            receipt = row[0]
            self.domain.registry.validate("CommandReceipt", receipt)
            require(
                all(
                    receipt[key] == command[key]
                    for key in (
                        "command_id",
                        "case_id",
                        "generation",
                        "sequence",
                        "workflow_binding_id",
                        "run_id",
                    )
                )
            )
            # Reads cannot publish a result after a source lease expired during SQL.
            self.authorize_receipt(db, session, command_id)
            return receipt
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def access(self, db, session, case_id):
        """Own/shared access independently of the operation's permission set."""
        try:
            authority = self.authority(db, session)
            stored = authority.read("cases", "case_id", case_id)
            intake = authority.read("case_intakes", "case_id", case_id)
            command, payload = self.command(db, session, intake["command_id"])
            require(command["case_id"] == case_id)
            context = authority.historical_source(payload).record
            audience = context["audience"]["output_audience_id"]
            if session["principal_id"] != payload["actor_principal_id"]:
                member = db.execute(
                    "SELECT m.revision FROM aep.group_memberships m JOIN aep.groups g "
                    "USING(tenant_id,group_id) WHERE m.tenant_id=%s AND g.application_project_id=%s "
                    "AND g.group_id=%s AND m.user_id=%s",
                    (
                        session["tenant_id"],
                        session["project_permissions"]["application_project_id"],
                        audience,
                        session["principal_id"],
                    ),
                ).fetchone()
                if member is None:
                    fail(404)
            return stored, command, payload
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def get(self, db, session, case_id):
        self.permission(session, "case.read")
        try:
            stored, command, payload = self.access(db, session, case_id)
            result = read_projection(db, self.domain.registry, session, stored, command)
            result["events_cursor"] = self.cursor(session, case_id, result["projection_version"])
            self.domain.registry.validate("Case", result)
            self.authority(db, session).historical_source(payload)
            return result
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def messages(self, db, session, request, case_id):
        self.permission(session, "case.read")
        scope = conversation_scope(session, case_id, self.domain.recovery.recovery_generation)
        limit, cursor = parse_conversation_cursor(request, self.domain.secret, scope)
        try:
            _, command, _ = self.access(db, session, case_id)
            snapshot, originals, scanned, _ = read_conversation_page(
                db,
                self.domain.registry,
                session,
                case_id=case_id,
                initial_command=command,
                cursor=cursor,
                limit=limit,
            )
            selected = []
            after = cursor[2] if cursor else 0
            size = 1024  # Envelope and maximum authenticated continuation.
            authority = self.authority(db, session)
            for item, payload in originals:
                if visible_original(authority, payload):
                    encoded = len(canonical_json(item)) + 1
                    if len(selected) == limit or size + encoded > RESPONSE_BYTES:
                        break
                    selected.append((item, payload))
                    size += encoded
                after = item["sequence"]
            else:
                after = scanned
            # Current source/audience checks are repeated after all SQL work.
            # The contributor's original session is historical, not a read lease.
            _, fresh_command, _ = self.access(db, session, case_id)
            require(fresh_command == command)
            checked = []
            for item, payload in selected:
                context = visible_original(authority, payload)
                if context is not None:
                    checked.append((item, context.expires_at))
            # An earlier source may expire while later originals are checked.
            # Read one final database clock, then apply every retained lease.
            now = authority.now()
            items = [item for item, expiry in checked if expiry is None or now < expiry]
            result = {
                "items": items,
                "projection_version": snapshot[0],
                "next_cursor": issue_conversation_cursor(self.domain.secret, scope, snapshot, after)
                if after < snapshot[1]
                else None,
            }
            self.domain.registry.validate("ConversationPage", result)
            require(len(canonical_json(result)) <= RESPONSE_BYTES)
            return result
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def admit(
        self,
        db,
        session,
        request,
        value,
        origin,
        *,
        current_authority: CurrentProjectAuthority,
        case_id=None,
    ):
        self.permission(session, "chat.use")
        if case_id is not None:
            self.permission(session, "case.contribute")
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
            fail(400)
        if any(len(request.headers.getlist(name)) != 1 for name in ("origin", "x-csrf-token")):
            fail(403)
        key = self.domain.mutation(request, session, "chat.use", origin)
        if case_id is not None and any(
            type(value[field]) is not int or not 1 <= value[field] <= 9007199254740991
            for field in ("generation", "expected_objective_revision")
        ):
            # JSON Schema accepts integral floats, and canonical JSON equates
            # 1.0 with 1. Validate exact scalars before the retry digest lookup.
            fail(422)
        try:
            value["message"].encode("utf-8", "strict")
            if "\x00" in value["message"]:
                fail(422)
        except UnicodeError:
            fail(422)
        canonical_json(value)
        project = session["project_permissions"]["application_project_id"]
        if case_id is None:
            require(value["application_project_id"] == project)
        # The existing retry identity includes the project even though this public
        # route has no project segment. A second project never shares its receipt.
        target = "/v1/cases/" + project if case_id is None else "/v1/cases/" + case_id + "/messages"
        operation = OPERATION if case_id is None else MESSAGE_OPERATION

        def after_lock():
            authority = self.authority(db, session)
            if authority.now() >= instant(session["expires_at"]):
                fail(401)
            previous = db.execute(
                "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s "
                "AND operation=%s AND target=%s AND retry_key=%s",
                (session["tenant_id"], session["principal_id"], operation, target, key),
            ).fetchone()
            if previous is not None:
                # Authenticate original scope before even an expired-key Location
                # can be disclosed by the shared receipt owner.
                self.authorize_receipt(db, session, previous[0]["command_id"])

        created = False

        def produce(request_digest):
            nonlocal created
            if case_id is None:
                result = self.produce(
                    db, session, value, request_digest, current_authority=current_authority
                )
            else:
                result = self.produce_message(
                    db, session, case_id, value, request_digest, current_authority=current_authority
                )
            created = True
            return result

        try:
            result = self.domain.admitted(
                db, session, key, operation, target, value, produce, validate_after_lock=after_lock
            )
            # The shared retry receipt is inserted after produce returns. Renew
            # the wall-clock fences after that final write, before transaction exit.
            command, payload = self.authorize_receipt(db, session, result[1]["command_id"])
            if created:
                if case_id is not None:
                    self.recheck_message(db, session, command, payload)
                require(self.authority(db, session).now() < instant(command["deadline"]))
            return result
        except (ValueError, KeyError, TypeError, OverflowError):
            fail(404)

    def message_state(self, db, session, case_id, value):
        _, initial, payload = self.access(db, session, case_id)
        require(initial["kind"] == "create")
        authority = self.authority(db, session)
        scope = (session["tenant_id"], session["project_permissions"]["application_project_id"])
        fence_row = db.execute(
            "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND application_project_id=%s "
            "AND case_id=%s FOR UPDATE",
            (*scope, case_id),
        ).fetchone()
        require(fence_row is not None)
        self.access(db, session, case_id)  # Fresh checks after the Case lock wait.
        stream_row = db.execute(
            "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND application_project_id=%s "
            "AND workflow_binding_id=%s FOR UPDATE",
            (*scope, initial["workflow_binding_id"]),
        ).fetchone()
        require(stream_row is not None)
        fence, stream = fence_row[0], stream_row[0]
        _, fresh_initial, fresh_payload = self.access(db, session, case_id)
        require(initial == fresh_initial and payload == fresh_payload)
        if (
            fence.get("admission_open") is not True
            or stream.get("admission_open") is not True
            or value["generation"] != fence.get("generation")
            or value["generation"] != stream.get("generation")
            or value["expected_objective_revision"] != stream.get("objective_revision")
        ):
            fail(409)
        require(fence["case_id"] == stream["case_id"] == case_id)
        require(stream["generation"] == initial["generation"] == 1 and stream["run_id"] is None)
        require(fence["recovery_generation"] == authority.recovery)
        require(
            type(stream["next_sequence"]) is int and 2 <= stream["next_sequence"] < 9007199254740991
        )
        current = authority.current()
        registration = current.registration
        require(asdict(registration) == stream["registration"] == payload["registration"])
        require(
            stream["registration_observation_digest"]
            == payload["registration_observation_digest"]
            == sha(current.observation)
        )
        binding = payload["source_context"]["source_binding"]
        policy, _ = authority.current_source(
            current, None if binding is None else binding["source_binding_id"]
        )
        require(policy == stream["policy"] == payload["policy"])
        for name, expected in (
            ("namespace", registration.temporal_namespace),
            ("workflow_type", WORKFLOW_TYPE),
            ("task_queue", TASK_QUEUE),
            ("release", registration.release_manifest_digest),
            ("worker_deployment_name", registration.worker_deployment_name),
            ("worker_build_id", registration.worker_build_id),
        ):
            require(stream[name] == expected)
        require(isinstance(stream["workflow_id"], str) and 1 <= len(stream["workflow_id"]) <= 512)
        require(instant(fence["generation_deadline"]) == instant(stream["generation_deadline"]))
        if authority.now() >= instant(stream["generation_deadline"]):
            fail(409)
        context = authority.historical_source(payload)
        return initial, stream, current, policy, context

    @staticmethod
    def capacity_rows(db, session, binding_id):
        # Admission holds the binding lock. Keyset batches avoid materializing
        # the generation's complete finalized history in the API process.
        sequence = 0
        while True:
            rows = db.execute(
                "SELECT c.sequence,c.record,i.input_kind,i.record,i.canonical_bytes,r.record "
                "FROM aep.commands c "
                "LEFT JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id) "
                "LEFT JOIN aep.command_receipts r USING(tenant_id,application_project_id,command_id) "
                "WHERE c.tenant_id=%s AND c.application_project_id=%s AND c.sequence>%s "
                "AND c.workflow_binding_id=%s ORDER BY c.sequence LIMIT 32",
                (
                    session["tenant_id"],
                    session["project_permissions"]["application_project_id"],
                    sequence,
                    binding_id,
                ),
            ).fetchall()
            if not rows:
                return
            for position, *record in rows:
                require(type(position) is int and position > sequence)
                sequence = position
                yield record

    def capacity(self, db, session, binding_id, registration, proposed=None, *, control=False):
        count = 1 if proposed is not None else 0
        size = len(canonical_json(proposed)) if proposed is not None else 0
        for command, kind, payload, stored, receipt in self.capacity_rows(db, session, binding_id):
            final = False
            try:
                self.domain.registry.validate("CommandReceipt", receipt)
                final = receipt["status"] in {"applied", "rejected", "expired"} and all(
                    receipt[k] == command[k]
                    for k in (
                        "command_id",
                        "case_id",
                        "generation",
                        "run_id",
                        "workflow_binding_id",
                        "sequence",
                    )
                )
            except (ValueError, KeyError, TypeError):
                pass  # Missing/ambiguous receipts cannot release capacity.
            if final:
                continue
            require(type(payload) is dict)
            raw = canonical_json(payload)
            require(strict_json(raw, max_bytes=INPUT_LIMIT) == payload)
            require(
                command["payload_ref"] == command["command_id"]
                and command["payload_digest"] == sha(payload)
            )
            require(kind in {"approval", "case_create", "case_message", "case_cancel"})
            if kind != "approval" or stored is not None:
                require(stored is not None and bytes(stored) == raw)
            count += 1
            size += len(raw)
        if count > registration.max_pending_commands - (
            0 if control else registration.reserved_control_commands
        ) or size > registration.max_pending_command_bytes - (
            0 if control else registration.reserved_control_bytes
        ):
            fail(429)

    def recheck_message(self, db, session, command, payload):
        initial, _, current, policy, context = self.message_state(
            db, session, command["case_id"], payload["request"]
        )
        require(initial["workflow_binding_id"] == command["workflow_binding_id"])
        require(asdict(current.registration) == payload["registration"])
        require(strict_json(current.head_bytes) == payload["registration_head"])
        require(sha(current.observation) == payload["registration_observation_digest"])
        require(policy == payload["policy"] and context.record == payload["source_context"])
        self.capacity(db, session, command["workflow_binding_id"], current.registration)
        require(self.authority(db, session).now() < instant(command["deadline"]))

    def produce_message(self, db, session, case_id, value, request_digest, *, current_authority):
        require(type(current_authority) is CurrentProjectAuthority)
        require(
            (
                current_authority.current_session.tenant_id,
                current_authority.current_session.principal_id,
                current_authority.application_project_id,
            )
            == (
                session["tenant_id"],
                session["principal_id"],
                session["project_permissions"]["application_project_id"],
            )
        )
        require(
            current_authority.access_state == "active"
            and {"chat.use", "case.contribute"} <= current_authority.project_permissions
        )
        initiating = InitiatingAuthority.from_current_session(current_authority.current_session)
        initial, stream, current, policy, context = self.message_state(db, session, case_id, value)
        authority = self.authority(db, session)
        now = authority.now()
        deadline = min(
            instant(stream["generation_deadline"]),
            initiating.original_session_expires_at,
            context.expires_at or instant(stream["generation_deadline"]),
        )
        require(now < deadline)
        payload = {
            "source_operation": MESSAGE_OPERATION,
            "initiating_authority": initiating.to_mapping(),
            "case_id": case_id,
            "actor_principal_id": session["principal_id"],
            "request": value,
            "request_digest": request_digest,
            "registration": asdict(current.registration),
            "registration_head": strict_json(current.head_bytes),
            "registration_observation_digest": sha(current.observation),
            "policy": policy,
            "source_context": context.record,
            "received_at": now.isoformat(),
            "expires_at": deadline.isoformat(),
        }
        binding_id, sequence, command_id = (
            initial["workflow_binding_id"],
            stream["next_sequence"],
            identifier(),
        )
        self.capacity(db, session, binding_id, current.registration, payload)
        command = {
            **initial,
            "command_id": command_id,
            "sequence": sequence,
            "kind": "message",
            "principal_id": session["principal_id"],
            "audience_id": context.record["audience"]["output_audience_id"],
            "payload_ref": command_id,
            "payload_digest": sha(payload),
            "expected_objective_revision": stream["objective_revision"],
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
        self.domain.registry.validate("Command", command)
        self.domain.registry.validate("CommandReceipt", receipt)
        scope = (session["tenant_id"], current.registration.application_project_id)
        db.execute(
            "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,%s,%s)",
            (*scope, command_id, binding_id, sequence, Jsonb(command)),
        )
        db.execute(
            "INSERT INTO aep.command_inputs(tenant_id,application_project_id,command_id,input_kind,record,canonical_bytes) VALUES(%s,%s,%s,'case_message',%s,%s)",
            (*scope, command_id, Jsonb(payload), canonical_json(payload)),
        )
        for table, record in (
            ("command_receipts", receipt),
            (
                "command_handoffs",
                {
                    "state": "pending",
                    "workflow_binding_id": binding_id,
                    "command_id": command_id,
                    "sequence": sequence,
                    "handoff_kind": "signal",
                },
            ),
        ):
            db.execute(
                sql.SQL(
                    "INSERT INTO aep.{}(tenant_id,application_project_id,command_id,record) VALUES(%s,%s,%s,%s)"
                ).format(sql.Identifier(table)),
                (*scope, command_id, Jsonb(record)),
            )
        db.execute(
            "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}',to_jsonb(%s::bigint)) WHERE tenant_id=%s AND application_project_id=%s AND workflow_binding_id=%s",
            (sequence + 1, *scope, binding_id),
        )
        self.recheck_message(db, session, command, payload)
        return 202, receipt, "/v1/commands/" + command_id

    def produce(
        self, db, session, value, request_digest, *, current_authority: CurrentProjectAuthority
    ):
        require(type(current_authority) is CurrentProjectAuthority)
        current_session = current_authority.current_session
        require(
            (
                current_session.tenant_id,
                current_session.principal_id,
                current_authority.application_project_id,
            )
            == (session["tenant_id"], session["principal_id"], value["application_project_id"])
        )
        require(
            current_authority.access_state == "active"
            and "chat.use" in current_authority.project_permissions
        )
        initiating = InitiatingAuthority.from_current_session(current_session)
        authority = CaseAuthority(db, self.domain, current_authority, self.settings)
        current = authority.current()
        registration = current.registration
        policy, context = authority.current_source(current, value.get("source_binding_id"))
        now = authority.now()
        deadlines = case_deadlines(self.settings, registration, policy, now)
        case_id, command_id, binding_id, message_id = (identifier() for _ in range(4))
        command_deadline = min(
            deadlines.start_expires_at,
            instant(session["expires_at"]),
            context.expires_at or deadlines.start_expires_at,
        )
        require(now < command_deadline)
        payload = {
            "source_operation": OPERATION,
            "initiating_authority": initiating.to_mapping(),
            "case_id": case_id,
            "actor_principal_id": session["principal_id"],
            "request": value,
            "request_digest": request_digest,
            "registration": asdict(registration),
            "registration_head": strict_json(current.head_bytes),
            "registration_observation_digest": sha(current.observation),
            "policy": policy,
            "source_context": context.record,
            "received_at": now.isoformat(),
            "expires_at": command_deadline.isoformat(),
        }
        if (
            len(canonical_json(payload))
            > registration.max_pending_command_bytes - registration.reserved_control_bytes
        ):
            fail(429)
        if registration.max_pending_commands - registration.reserved_control_commands < 1:
            fail(429)
        case = {
            "case_id": case_id,
            "application_project_id": registration.application_project_id,
            "generation": 1,
            "objective_revision": 1,
            "phase": "received",
            "execution_health": "healthy",
            "projection_version": 0,
            "updated_at": now.isoformat(),
            "delivery_status": "not_requested",
            "cleanup_pending": False,
            "events_cursor": self.cursor(session, case_id, 0),
            "steering": None,
            "authorization": None,
            "run_id": None,
            "investigation_command_id": None,
        }
        self.domain.registry.validate("Case", case)
        self.insert_record(db, "cases", "case_id", case_id, session, case)
        self.insert_record(
            db,
            "case_messages",
            "message_id",
            message_id,
            session,
            {
                "message_id": message_id,
                "case_id": case_id,
                "principal_id": session["principal_id"],
                "message": value["message"],
                "created_at": now.isoformat(),
            },
            {"case_id": case_id},
        )
        scope = (session["tenant_id"], registration.application_project_id)
        fence = {
            "case_id": case_id,
            "generation": 1,
            "admission_open": True,
            "recovery_generation": authority.recovery,
            "generation_deadline": deadlines.generation_deadline.isoformat(),
            "cancel_requested": False,
            "cancellation_generation": 0,
            "effect_admission_generation": 0,
        }
        db.execute(
            "INSERT INTO aep.case_fences(tenant_id,application_project_id,case_id,record) VALUES(%s,%s,%s,%s)",
            (*scope, case_id, Jsonb(fence)),
        )
        stream = {
            "case_id": case_id,
            "generation": 1,
            "run_id": None,
            "objective_revision": 1,
            "admission_open": True,
            "next_sequence": 2,
            "namespace": registration.temporal_namespace,
            "workflow_type": WORKFLOW_TYPE,
            "task_queue": TASK_QUEUE,
            "workflow_id": "case-" + case_id + "-1",
            "release": registration.release_manifest_digest,
            "worker_deployment_name": registration.worker_deployment_name,
            "worker_build_id": registration.worker_build_id,
            "registration": asdict(registration),
            "generation_deadline": deadlines.generation_deadline.isoformat(),
            "start_expires_at": deadlines.start_expires_at.isoformat(),
            "policy": policy,
            "registration_observation_digest": sha(current.observation),
        }
        db.execute(
            "INSERT INTO aep.workflow_bindings(tenant_id,application_project_id,workflow_binding_id,record) VALUES(%s,%s,%s,%s)",
            (*scope, binding_id, Jsonb(stream)),
        )
        command = {
            "schema_version": 1,
            "command_id": command_id,
            "tenant_id": scope[0],
            "application_project_id": scope[1],
            "case_id": case_id,
            "generation": 1,
            "run_id": None,
            "workflow_binding_id": binding_id,
            "sequence": 1,
            "kind": "create",
            "principal_id": session["principal_id"],
            "audience_id": context.record["audience"]["output_audience_id"],
            "payload_ref": command_id,
            "payload_digest": sha(payload),
            "expected_objective_revision": 1,
            "received_at": now.isoformat(),
            "deadline": command_deadline.isoformat(),
        }
        receipt = {
            key: command[key]
            for key in (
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
        self.domain.registry.validate("Command", command)
        self.domain.registry.validate("CommandReceipt", receipt)
        db.execute(
            "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,1,%s)",
            (*scope, command_id, binding_id, Jsonb(command)),
        )
        db.execute(
            "INSERT INTO aep.command_inputs(tenant_id,application_project_id,command_id,input_kind,record,canonical_bytes) VALUES(%s,%s,%s,'case_create',%s,%s)",
            (*scope, command_id, Jsonb(payload), canonical_json(payload)),
        )
        for table, record in (
            ("command_receipts", receipt),
            (
                "command_handoffs",
                {
                    "state": "pending",
                    "workflow_binding_id": binding_id,
                    "command_id": command_id,
                    "sequence": 1,
                    "handoff_kind": "start",
                    "start_expires_at": deadlines.start_expires_at.isoformat(),
                },
            ),
        ):
            db.execute(
                sql.SQL(
                    "INSERT INTO aep.{}(tenant_id,application_project_id,command_id,record) VALUES(%s,%s,%s,%s)"
                ).format(sql.Identifier(table)),
                (*scope, command_id, Jsonb(record)),
            )
        self.insert_record(
            db,
            "case_intakes",
            "case_id",
            case_id,
            session,
            {"case_id": case_id, "command_id": command_id, "workflow_binding_id": binding_id},
            {"command_id": command_id, "workflow_binding_id": binding_id},
        )
        try:
            self.insert_record(
                db,
                "case_notification_originals",
                "case_id",
                case_id,
                session,
                original_record(command, payload, stream, authority.recovery),
                {"generation": 1, "command_id": command_id, "workflow_binding_id": binding_id},
            )
        except UndefinedTable:
            # The original is mandatory. Exit the transaction without publishing a receipt.
            fail(503)
        require(authority.current() == current)
        require(authority.current_source(current, value.get("source_binding_id"))[1] == context)
        require(authority.now() < command_deadline)
        return 202, receipt, "/v1/commands/" + command_id


def install_routes(app, domain, settings, *, body, query, output, admitted_response, origin):
    cases = Cases(domain, settings)

    def create_transaction(request, value):
        with domain.session_context(
            request, value["application_project_id"], content=True
        ) as context:
            result = cases.admit(
                context.db,
                context.view,
                request,
                value,
                origin,
                current_authority=context.authority,
            )
        return admitted_response(result)

    @app.post("/v1/cases", operation_id="create_case")
    async def create_case(request: Request):
        query(request)
        value = await body(request, "CaseCreate")
        return await run_in_threadpool(create_transaction, request, value)

    def message_transaction(request, case_id, value):
        with domain.session_context(request, resource=("case", case_id), content=True) as context:
            result = cases.admit(
                context.db,
                context.view,
                request,
                value,
                origin,
                current_authority=context.authority,
                case_id=case_id,
            )
        return admitted_response(result)

    @app.post("/v1/cases/{id}/messages", operation_id="messages_case")
    async def messages_case(request: Request, id: str):
        query(request)
        value = await body(request, "CaseMessage")
        return await run_in_threadpool(message_transaction, request, id, value)

    @app.get("/v1/cases/{id}/messages", operation_id="list_case_messages")
    def list_case_messages(request: Request, id: str):
        with domain.session(request, resource=("case", id), content=True) as (db, session, _):
            return output("ConversationPage", cases.messages(db, session, request, id))

    @app.get("/v1/cases/{id}", operation_id="get_case")
    def get_case(request: Request, id: str):
        query(request)
        with domain.session(request, resource=("case", id), content=True) as (db, session, _):
            return output("Case", cases.get(db, session, id))

    def cancel_transaction(request, case_id, value):
        with domain.session_context(request, resource=("case", case_id), content=True) as context:
            result = CaseCancellation(cases).admit(
                context.db,
                context.view,
                request,
                case_id,
                value,
                origin,
                current_authority=context.authority,
            )
        return admitted_response(result)

    @app.post("/v1/cases/{id}/cancel", operation_id="cancel_case")
    async def cancel_case(request: Request, id: str):
        query(request)
        value = await body(request, "CaseControl")
        return await run_in_threadpool(cancel_transaction, request, id, value)

    return cases
