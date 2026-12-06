"""Unmounted, SQL-only Case message SIGNAL claims and transport observations.

Call inside an already scoped transaction and commit immediately on return.
Network calls belong outside that transaction. A claim is a coordination token,
not authenticated relay/worker authority or permission to apply a command.
"""

from __future__ import annotations

import copy
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from psycopg import Connection
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.cases.contracts import TASK_QUEUE, WORKFLOW_TYPE, CaseWorkflowRegistration
from ai_support.contracts import ContractRegistry

MAX_INTEGER = 9007199254740991
HANDOFF_KEYS = {
    "state",
    "workflow_binding_id",
    "command_id",
    "sequence",
    "handoff_kind",
}
RELAY_KEYS = {
    "attempt",
    "token",
    "claimed_at",
    "claim_expires_at",
    "observation",
    "acknowledged_at",
}


def _require(condition):
    if not condition:
        raise ValueError("Invalid Case SIGNAL handoff")


def _text(value):
    _require(type(value) is str and 1 <= len(value) <= 512 and "\0" not in value)
    value.encode("utf-8", "strict")
    return value


def _integer(value, maximum=MAX_INTEGER):
    _require(type(value) is int and 1 <= value <= maximum)
    return value


def _instant(value):
    _require(type(value) is str)
    result = datetime.fromisoformat(value)
    _require(result.tzinfo is not None)
    return result.astimezone(UTC)


def _time(value):
    _require(type(value) is datetime and value.tzinfo is not None)
    return value.astimezone(UTC)


def _handoff(value):
    _require(type(value) is dict and HANDOFF_KEYS <= value.keys() <= HANDOFF_KEYS | {"relay"})
    _require(value["state"] in {"pending", "notified", "blocked"})
    _require(
        value["handoff_kind"] == "signal"
        and type(value["sequence"]) is int
        and 2 <= value["sequence"] <= MAX_INTEGER
    )
    for key in ("workflow_binding_id", "command_id"):
        _text(value[key])
    relay = value.get("relay")
    if relay is None:
        _require("relay" not in value and value["state"] == "pending")
        return None
    _require(type(relay) is dict and relay.keys() == RELAY_KEYS)
    _integer(relay["attempt"])
    token = relay["token"]
    _require(
        type(token) is str and len(token) == 64 and all(c in "0123456789abcdef" for c in token)
    )
    claimed, expires = _instant(relay["claimed_at"]), _instant(relay["claim_expires_at"])
    _require(claimed < expires)
    observed = relay["observation"]
    if relay["acknowledged_at"] is not None:
        _require(_instant(relay["acknowledged_at"]) < expires)
    if observed is not None:
        _require(type(observed) is dict and observed.keys() == {"kind", "at", "attempt"})
        _require(observed["kind"] in {"acknowledged", "unknown"})
        _require(_integer(observed["attempt"]) <= relay["attempt"])
        _require(_instant(observed["at"]) < expires)
        if observed["attempt"] == relay["attempt"]:
            _require(claimed <= _instant(observed["at"]))
        _require(
            value["state"] == ("notified" if observed["kind"] == "acknowledged" else "blocked")
        )
        if observed["kind"] == "acknowledged":
            _require(relay["acknowledged_at"] is not None)
    else:
        _require(value["state"] == "pending" and relay["acknowledged_at"] is None)
    return relay


@dataclass(frozen=True, slots=True)
class CaseSignalScope:
    tenant_id: str
    application_project_id: str

    def __post_init__(self):
        _text(self.tenant_id)
        _text(self.application_project_id)


@dataclass(frozen=True, slots=True)
class CaseSignalIdentity:
    """Immutable stored routing and message identifiers, never private payloads."""

    scope: CaseSignalScope
    case_id: str
    generation: int
    workflow_binding_id: str
    command_id: str
    sequence: int
    payload_digest: str
    namespace: str
    workflow_id: str
    workflow_type: str
    task_queue: str
    worker_deployment_name: str
    worker_build_id: str
    release_manifest_digest: str


@dataclass(frozen=True, slots=True)
class CaseSignalClaim:
    identity: CaseSignalIdentity
    token: str = field(repr=False)
    expires_at: datetime
    reconciliation_required: bool


@dataclass(frozen=True, slots=True)
class _Loaded:
    identity: CaseSignalIdentity
    handoff: dict
    generation_open: bool


def _loaded(scope, command_id, command, binding, fence, handoff, registry):
    registry.validate("Command", command)
    _handoff(handoff)
    _require(command["tenant_id"] == scope.tenant_id)
    _require(command["application_project_id"] == scope.application_project_id)
    _require(command["kind"] == "message" and command["run_id"] is None)
    _require(command["command_id"] == command_id == command["payload_ref"] == handoff["command_id"])
    _require(command["workflow_binding_id"] == handoff["workflow_binding_id"])
    _require(command["sequence"] == handoff["sequence"] >= 2 and command["generation"] == 1)
    _integer(command["sequence"])
    _integer(command["generation"])
    _integer(command["expected_objective_revision"])
    _require(binding["case_id"] == fence["case_id"] == command["case_id"])
    _require(binding["generation"] == 1 and type(binding["generation"]) is int)
    _require(
        binding["run_id"] is None
        and binding["objective_revision"] == command["expected_objective_revision"]
    )
    _integer(binding["objective_revision"])
    _require(_integer(binding["next_sequence"]) > command["sequence"])
    _require(type(binding["admission_open"]) is bool and type(fence["admission_open"]) is bool)
    _integer(fence["generation"])
    registration = CaseWorkflowRegistration.from_mapping(binding["registration"])
    _require(
        (registration.tenant_id, registration.application_project_id)
        == (scope.tenant_id, scope.application_project_id)
    )
    _require(binding["namespace"] == registration.temporal_namespace)
    _require(binding["workflow_type"] == WORKFLOW_TYPE and binding["task_queue"] == TASK_QUEUE)
    _require(binding["worker_deployment_name"] == registration.worker_deployment_name)
    _require(binding["worker_build_id"] == registration.worker_build_id)
    _require(binding["release"] == registration.release_manifest_digest)
    _text(binding["workflow_id"])
    generation_deadline = _instant(binding["generation_deadline"])
    _require(
        _instant(command["received_at"]) < _instant(command["deadline"]) <= generation_deadline
    )
    if fence["generation"] == 1:
        _require(_instant(fence["generation_deadline"]) == generation_deadline)
    identity = CaseSignalIdentity(
        scope,
        command["case_id"],
        1,
        command["workflow_binding_id"],
        command_id,
        command["sequence"],
        command["payload_digest"],
        binding["namespace"],
        binding["workflow_id"],
        WORKFLOW_TYPE,
        TASK_QUEUE,
        registration.worker_deployment_name,
        registration.worker_build_id,
        registration.release_manifest_digest,
    )
    return _Loaded(
        identity,
        handoff,
        fence["generation"] == 1 and fence["admission_open"] and binding["admission_open"],
    )


class CaseSignalHandoffs:
    """Storage seam for a future independently authenticated SIGNAL relay.

    The caller owns transaction/RLS setup, real Signal acknowledgment evidence,
    current C10/worker authorization and recovery. No result here proves them.
    """

    def __init__(self, db: Connection, scope: CaseSignalScope, registry: ContractRegistry):
        _require(type(scope) is CaseSignalScope)
        self.db, self.scope, self.registry = db, scope, registry

    def _scope(self):
        _require(self.db.info.transaction_status == TransactionStatus.INTRANS)
        row = self.db.execute(
            "SELECT current_setting('aep.tenant_id',true),current_setting('aep.project_id',true)"
        ).fetchone()
        _require(row == (self.scope.tenant_id, self.scope.application_project_id))
        _require(
            self.db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
                (self.scope.tenant_id,),
            ).fetchone()
            is not None
        )

    def _now(self):
        row = self.db.execute("SELECT clock_timestamp()").fetchone()
        if row is None:
            raise ValueError("Missing Case handoff database time")
        return _time(row[0])

    def _load(self, command_id, *, unfinished=False):
        scope = (self.scope.tenant_id, self.scope.application_project_id)
        command = self.db.execute(
            "SELECT c.record FROM aep.commands c JOIN aep.command_inputs i "
            "USING(tenant_id,application_project_id,command_id) "
            "WHERE c.tenant_id=%s AND c.application_project_id=%s AND c.command_id=%s "
            "AND i.input_kind='case_message'",
            (*scope, command_id),
        ).fetchone()
        if command is None:
            return None
        command = command[0]
        # Discovery never reverses the Case-before-binding-before-handoff order.
        fence = self.db.execute(
            "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND application_project_id=%s AND case_id=%s FOR UPDATE SKIP LOCKED",
            (*scope, command.get("case_id")),
        ).fetchone()
        if fence is None:
            return None
        binding = self.db.execute(
            "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND application_project_id=%s AND workflow_binding_id=%s FOR UPDATE SKIP LOCKED",
            (*scope, command.get("workflow_binding_id")),
        ).fetchone()
        if binding is None:
            return None
        handoff = self.db.execute(
            "SELECT record FROM aep.command_handoffs WHERE tenant_id=%s AND application_project_id=%s AND command_id=%s FOR UPDATE SKIP LOCKED",
            (*scope, command_id),
        ).fetchone()
        if handoff is None:
            return None
        receipt = self.db.execute(
            "SELECT record FROM aep.command_receipts WHERE tenant_id=%s AND application_project_id=%s AND command_id=%s",
            (*scope, command_id),
        ).fetchone()
        if receipt is None:
            raise ValueError("Missing Case SIGNAL receipt")
        self.registry.validate("CommandReceipt", receipt[0])
        _require(
            all(
                receipt[0][key] == command[key]
                for key in (
                    "command_id",
                    "case_id",
                    "generation",
                    "workflow_binding_id",
                    "run_id",
                    "sequence",
                )
            )
        )
        if unfinished and receipt[0]["status"] not in {"received", "reconciliation_required"}:
            return None
        return _loaded(
            self.scope, command_id, command, binding[0], fence[0], handoff[0], self.registry
        )

    def _write(self, loaded, replacement, token, expires):
        return self.db.execute(
            "UPDATE aep.command_handoffs SET record=%s WHERE tenant_id=%s AND application_project_id=%s AND command_id=%s "
            "AND record=%s AND (record->'relay'->>'token') IS NOT DISTINCT FROM %s AND clock_timestamp()<%s RETURNING clock_timestamp()",
            (
                Jsonb(replacement),
                self.scope.tenant_id,
                self.scope.application_project_id,
                loaded.identity.command_id,
                Jsonb(loaded.handoff),
                token,
                expires,
            ),
        ).fetchone()

    def claim(self, *, limit: int, lease_seconds: int) -> tuple[CaseSignalClaim, ...]:
        """Claim at most 100 scoped unfinished messages; retries require reconciliation."""
        _integer(limit, 100)
        _integer(lease_seconds)
        self._scope()
        now = self._now()
        # Explicit finite duration; unsupported datetime arithmetic rejects.
        try:
            now + timedelta(seconds=lease_seconds)
        except OverflowError:
            raise ValueError("Unsupported Case claim duration") from None
        candidates = self.db.execute(
            "SELECT h.command_id FROM aep.command_handoffs h JOIN aep.commands c USING(tenant_id,application_project_id,command_id) "
            "JOIN aep.command_receipts r USING(tenant_id,application_project_id,command_id) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.record->>'handoff_kind'='signal' "
            "AND h.record->>'state' IN ('pending','notified','blocked') AND c.record->>'kind'='message' "
            "AND r.record->>'status' IN ('received','reconciliation_required') "
            "AND (h.record->'relay' IS NULL OR (h.record->'relay'->>'claim_expires_at')::timestamptz<=%s) "
            "ORDER BY h.command_id LIMIT %s",
            (self.scope.tenant_id, self.scope.application_project_id, now, limit),
        ).fetchall()
        claims = []
        for (command_id,) in candidates:
            loaded = self._load(command_id, unfinished=True)
            if loaded is None:
                continue
            relay = _handoff(loaded.handoff)
            now = self._now()
            if relay and now < _instant(relay["claim_expires_at"]):
                continue
            attempt = 1 if relay is None else _integer(relay["attempt"] + 1)
            expires = now + timedelta(seconds=lease_seconds)
            token = secrets.token_hex(32)
            replacement = copy.deepcopy(loaded.handoff)
            replacement["relay"] = {
                "attempt": attempt,
                "token": token,
                "claimed_at": now.isoformat(),
                "claim_expires_at": expires.isoformat(),
                "observation": None if relay is None else relay["observation"],
                "acknowledged_at": None if relay is None else relay["acknowledged_at"],
            }
            result = self._write(
                loaded, replacement, None if relay is None else relay["token"], expires
            )
            if result is not None:
                _time(result[0])
                claims.append(
                    CaseSignalClaim(
                        loaded.identity,
                        token,
                        expires,
                        relay is not None
                        or loaded.handoff["state"] != "pending"
                        or not loaded.generation_open,
                    )
                )
        return tuple(claims)

    def _observe(self, claim, outcome: Literal["acknowledged", "unknown"]):
        _require(type(claim) is CaseSignalClaim and claim.identity.scope == self.scope)
        self._scope()
        loaded = self._load(claim.identity.command_id)
        if loaded is None or loaded.identity != claim.identity:
            return False
        relay = _handoff(loaded.handoff)
        now = self._now()
        if (
            relay is None
            or relay["token"] != claim.token
            or _instant(relay["claim_expires_at"]) != claim.expires_at
            or now >= claim.expires_at
        ):
            return False
        previous = relay["observation"]
        if previous and previous["attempt"] == relay["attempt"] and previous["kind"] == outcome:
            return True
        if (
            previous
            and previous["attempt"] == relay["attempt"]
            and previous["kind"] == "acknowledged"
        ):
            return False
        replacement = copy.deepcopy(loaded.handoff)
        replacement["state"] = "notified" if outcome == "acknowledged" else "blocked"
        replacement["relay"]["observation"] = {
            "kind": outcome,
            "at": now.isoformat(),
            "attempt": relay["attempt"],
        }
        if outcome == "acknowledged" and relay["acknowledged_at"] is None:
            replacement["relay"]["acknowledged_at"] = now.isoformat()
        return self._write(loaded, replacement, claim.token, claim.expires_at) is not None

    def acknowledge(self, claim: CaseSignalClaim) -> bool:
        """Persist the caller's exact transport acknowledgment, never application."""
        return self._observe(claim, "acknowledged")

    def unresolved(self, claim: CaseSignalClaim) -> bool:
        """Retain unknown transport outcome; never create a START or a new identity."""
        return self._observe(claim, "unknown")
