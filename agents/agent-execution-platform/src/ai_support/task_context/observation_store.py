"""Append-only private effect history. The caller owns the outer transaction.

Only a trusted effects owner submits receipts, including recovery after a
lost response. The callback performs the current publication check under the
task lock. No callback or return value authorizes another execution.
"""

from collections.abc import Callable
from dataclasses import dataclass

from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction

from .inputs import integer, require, scope_values, sha
from .migration import _revoke
from .observation_outcome import AuthorizedView, EffectOutcome, _receipt, prepare_outcome
from .observation_page import _READERS
from .records import WorkingStateError
from .store import WHERE_KEY, owner_transaction, protected_head

_DDL = """
CREATE TABLE aep.task_observation_outcomes(
 tenant_id text NOT NULL, application_project_id text NOT NULL, run_id text NOT NULL,
 task_id text NOT NULL, principal_id text NOT NULL, execution_epoch bigint NOT NULL,
 recovery_generation text NOT NULL, position bigint NOT NULL CHECK (position BETWEEN 1 AND 9007199254740991),
 task_key text NOT NULL, receipt_id text NOT NULL, tool_name text NOT NULL,
 effect_id text NOT NULL, receipt_sha256 text NOT NULL,
 receipt_bytes bytea NOT NULL CHECK (octet_length(receipt_bytes) BETWEEN 1 AND 1048576),
 disposition text NOT NULL CHECK (disposition IN ('reconcile','recorded','suppressed')),
 view_bytes bytea, metadata_sha256 text, observation_id text,
 CHECK ((view_bytes IS NULL) = (observation_id IS NULL)),
 UNIQUE (task_key,observation_id),
 CHECK (receipt_sha256=encode(sha256(receipt_bytes),'hex')),
 CHECK ((disposition='recorded') = (view_bytes IS NOT NULL)),
 CHECK (view_bytes IS NULL OR octet_length(view_bytes) BETWEEN 1 AND 16384),
 CHECK (metadata_sha256 IS NULL OR (view_bytes IS NOT NULL AND metadata_sha256 ~ '^[0-9a-f]{64}$')),
 PRIMARY KEY (task_key,position)
);
CREATE UNIQUE INDEX task_observation_final_receipt ON aep.task_observation_outcomes
 (task_key,receipt_id) WHERE disposition!='reconcile';
CREATE UNIQUE INDEX task_observation_final_effect ON aep.task_observation_outcomes
 (task_key,effect_id) WHERE disposition!='reconcile';
CREATE INDEX task_observation_receipts ON aep.task_observation_outcomes (task_key,receipt_id,position);
CREATE INDEX task_observation_effects ON aep.task_observation_outcomes (task_key,effect_id,position);
ALTER TABLE aep.task_observation_outcomes ENABLE ROW LEVEL SECURITY;
ALTER TABLE aep.task_observation_outcomes FORCE ROW LEVEL SECURITY;
CREATE POLICY task_observation_scope ON aep.task_observation_outcomes
 USING (aep.task_context_scope(tenant_id,application_project_id,principal_id));
CREATE TRIGGER task_observation_immutable BEFORE UPDATE OR DELETE ON aep.task_observation_outcomes
 FOR EACH ROW EXECUTE FUNCTION aep.task_context_immutable();
CREATE TRIGGER task_observation_no_truncate BEFORE TRUNCATE ON aep.task_observation_outcomes
 FOR EACH STATEMENT EXECUTE FUNCTION aep.task_context_immutable();
"""


@dataclass(frozen=True, slots=True)
class ObservationCommit:
    """A proposed position until the outer transaction is committed. No view on replay."""

    position: int
    disposition: str


def install_observation_store(connection) -> None:
    """Create only after the unregistered task context foundation. No runtime grants."""
    owner_transaction(connection)
    with connection.transaction():
        connection.execute(_DDL)
        _revoke(connection, "TABLE", "task_observation_outcomes")


def _prior(connection, task_key, event, receipt):
    previous = connection.execute(
        """
        SELECT position,disposition,receipt_id,tool_name,execution_epoch,recovery_generation,
               receipt_bytes,receipt_sha256
        FROM aep.task_observation_outcomes
        WHERE task_key=%s AND (receipt_id=%s OR effect_id=%s)
        ORDER BY position DESC LIMIT 1
    """,
        (task_key, event.receipt_id, receipt["effect_id"]),
    ).fetchone()
    if previous is None:
        return None
    position, code, identifier, tool, epoch, generation, raw, pin = previous
    require(
        (identifier, tool, epoch, generation)
        == (
            event.receipt_id,
            event.tool_name,
            event.scope.execution_epoch,
            event.scope.recovery_generation,
        ),
        "idempotency_conflict",
    )
    prior = _receipt(EffectOutcome(event.scope, identifier, tool, bytes(raw), pin))
    if raw == event.receipt:
        return ObservationCommit(position, code)
    require(
        all(
            prior[k] == receipt[k]
            for k in ("effect_id", "action_id", "request_digest", "reservation_id", "submitted_at")
        ),
        "idempotency_conflict",
    )
    replay = connection.execute(
        """
        SELECT 1 FROM aep.task_observation_outcomes WHERE task_key=%s AND receipt_id=%s
        AND receipt_sha256=%s AND receipt_bytes=%s LIMIT 1
    """,
        (task_key, identifier, event.receipt_sha256, event.receipt),
    ).fetchone()
    if replay:
        return ObservationCommit(position, code)
    require(
        code == "reconcile"
        and receipt["state"] != "submitted"
        and all(
            prior[k] is None or prior[k] == receipt[k]
            for k in ("remote_receipt_id", "result_artifact_id")
        ),
        "idempotency_conflict",
    )
    return None


def _publication(connection, task_key, event, authorize):
    hidden = prepare_outcome(event, None)
    if authorize is None or hidden.disposition == "reconcile" or event.tool_name in _READERS:
        return hidden
    try:
        # The task may have closed while an external effect was in flight.
        # Loss of publication rights cannot erase its receipt.
        with protected_head(connection, event.scope) as (_, raw, _, _):
            head_sha256 = sha(raw)
            grant = authorize(event, head_sha256)
            result = prepare_outcome(event, grant)
        if result.view is not None:
            # The renderer must never encounter two observations with one identity.
            used = connection.execute(
                "SELECT 1 FROM aep.task_observation_outcomes WHERE task_key=%s AND observation_id=%s",
                (task_key, result.observation_id),
            ).fetchone()
            if used:
                return hidden
            with protected_head(connection, event.scope) as (_, current, _, _):
                if grant is not None and grant.task_head_sha256 == head_sha256 == sha(current):
                    return result
    except WorkingStateError:
        return hidden
    return hidden


def record_outcome(
    connection,
    event: EffectOutcome,
    *,
    authorize: Callable[[EffectOutcome, str], AuthorizedView | None] | None = None,
) -> ObservationCommit:
    """Serialize with the task head. Receipt and visibility occupy one immutable row."""
    receipt = _receipt(event)
    owner_transaction(connection)
    scope = event.scope
    values = scope_values(scope)
    task_key = sha(canonical_json(list(values[:4])))
    with tenant_transaction(
        connection,
        tenant_id=scope.tenant_id,
        application_project_id=scope.application_project_id,
        principal_id=scope.principal_id,
    ):
        require(
            connection.execute("SHOW transaction_isolation").fetchone() == ("read committed",),
            "authority_unavailable",
        )
        locked = connection.execute(
            "SELECT 1 FROM aep.task_context_heads WHERE " + WHERE_KEY + " FOR UPDATE", values[:5]
        ).fetchone()
        require(locked == (1,), "authority_unavailable")
        previous = _prior(connection, task_key, event, receipt)
        if previous is not None:
            return previous
        result = _publication(connection, task_key, event, authorize)
        position = integer(
            connection.execute(
                "SELECT coalesce(max(position),0)+1 FROM aep.task_observation_outcomes WHERE task_key=%s",
                (task_key,),
            ).fetchone()[0],
            1,
        )
        connection.execute(
            """
            INSERT INTO aep.task_observation_outcomes
            (tenant_id,application_project_id,run_id,task_id,principal_id,execution_epoch,
             recovery_generation,position,task_key,receipt_id,tool_name,effect_id,receipt_sha256,
             receipt_bytes,disposition,view_bytes,metadata_sha256,observation_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
            (
                *values,
                position,
                task_key,
                event.receipt_id,
                event.tool_name,
                receipt["effect_id"],
                event.receipt_sha256,
                event.receipt,
                result.disposition,
                result.view,
                result.metadata_sha256,
                result.observation_id,
            ),
        )
        return ObservationCommit(position, result.disposition)
