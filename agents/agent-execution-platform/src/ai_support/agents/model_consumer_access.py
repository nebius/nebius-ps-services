"""Current access to retained model inputs, without model-use or Run authority."""

from dataclasses import dataclass

from psycopg.pq import TransactionStatus

from ai_support._protected_key import check_cancelled
from ai_support.agents.activation_model_preparation import prepare_activation_model_choices
from ai_support.agents.invocation_records import (
    AgentInvocationOriginal,
    identifier,
    require,
    sha,
    timestamp,
)
from ai_support.agents.invocations import CurrentAgentInvocationAuthority
from ai_support.contracts import canonical_json
from ai_support.db.binding import check_identity
from ai_support.model_configurations.consumer_access_records import decode_envelope, decode_snapshot

_ISSUER = object()
_IDENTITY = (
    "SELECT pg_backend_pid(),pg_current_xact_id_if_assigned()::text,"
    "current_user,session_user,current_database(),"
    "current_setting('aep.tenant_id',true),current_setting('aep.project_id',true),"
    "current_setting('aep.principal_id',true)"
)
_HELD = (
    "SELECT EXISTS(SELECT FROM pg_catalog.pg_locks WHERE locktype='advisory' "
    "AND pid=pg_backend_pid() AND granted AND mode='ExclusiveLock' AND objsubid=1 "
    "AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()) "
    "AND classid::bigint=((hashtextextended(%s,0)>>32)&4294967295) "
    "AND objid::bigint=(hashtextextended(%s,0)&4294967295))"
)


def _identity(authority):
    """Read actual identity without acquiring any earlier authority locks."""
    require(type(authority) is CurrentAgentInvocationAuthority)
    db = authority.db
    require(not db.closed and db.info.transaction_status == TransactionStatus.INTRANS)
    check_cancelled(authority._duty.cancel_event)
    binding = authority._duty.domain.pool.binding
    check_identity(db, binding, "runtime")
    row = db.execute(_IDENTITY).fetchone()
    require(
        row is not None
        and row[1:]
        == (
            authority._duty.transaction_id,
            binding["runtime_role"],
            binding["runtime_role"],
            binding["database_name"],
            authority.tenant,
            authority.project,
            authority._duty.context.authority.current_session.principal_id,
        )
    )
    return row


def _query(db, arguments, *, retained_digest=None):
    # MATERIALIZED ensures the volatile function runs once. Keep PostgreSQL's
    # exact JSONB bytes, separate from any detached RFC8785 representation.
    name = "model_consumer_activation_inputs"
    if retained_digest is not None:
        name = "model_consumer_activation_recheck"
        arguments = (*arguments, retained_digest)
    placeholders = ",".join("%s" for _ in arguments)
    row = db.execute(
        f"WITH selected AS MATERIALIZED (SELECT aep.{name}({placeholders}) AS value) "
        "SELECT convert_to(value::text,'UTF8'),"
        "convert_to((value->'snapshot')::text,'UTF8') FROM selected",
        arguments,
    ).fetchone()
    require(row is not None and all(value is not None for value in row))
    raw, snapshot_raw = (bytes(value) for value in row)
    snapshot, digest, _ = decode_envelope(raw, snapshot_raw)
    return snapshot_raw, snapshot, digest


@dataclass(frozen=True, slots=True, repr=False, init=False)
class ModelConsumerAuthority:
    _authority: CurrentAgentInvocationAuthority
    _preparation: object
    _connection: object
    _identity: tuple
    _original_bytes: bytes
    _snapshot_bytes: bytes
    _snapshot_digest: str
    _sentinel: str
    _arguments: tuple
    _expires_at: object

    def __init__(self, issuer, authority, preparation, identity, raw, snapshot, digest):
        require(issuer is _ISSUER)
        original = AgentInvocationOriginal(preparation.binding._original_bytes)
        record = original.record
        arguments = (
            authority.tenant,
            authority.project,
            record["invocation_id"],
            record["original_sha256"],
        )
        for name, value in (
            ("_authority", authority),
            ("_preparation", preparation),
            ("_connection", authority.db),
            ("_identity", identity),
            ("_original_bytes", original.canonical_bytes),
            ("_snapshot_bytes", raw),
            ("_snapshot_digest", digest),
            ("_sentinel", canonical_json(["model-consumer-access-v1", *arguments]).decode()),
            ("_arguments", arguments),
            ("_expires_at", timestamp(snapshot["expires_at"])),
        ):
            object.__setattr__(self, name, value)

    def __reduce__(self):
        raise TypeError("Current model consumer authority is not serializable")

    def __reduce_ex__(self, protocol):
        raise TypeError("Current model consumer authority is not serializable")

    def __setstate__(self, state):
        raise TypeError("Current model consumer authority cannot be restored")

    def _held(self):
        require(self._authority.db is self._connection)
        require(_identity(self._authority) == self._identity)
        require(
            self._connection.execute(_HELD, (self._sentinel, self._sentinel)).fetchone() == (True,)
        )
        require(
            self._connection.execute("SELECT clock_timestamp()").fetchone()[0] < self._expires_at
        )

    def recheck(self):
        # Neither SQL nor parent preparation may reacquire a rolled-back sentinel.
        self._held()
        raw, _, digest = _query(
            self._connection, self._arguments, retained_digest=self._snapshot_digest
        )
        require(raw == self._snapshot_bytes and digest == self._snapshot_digest)
        self._preparation.recheck()
        require(self._preparation.binding._original_bytes == self._original_bytes)
        self._held()
        check_cancelled(self._authority._duty.cancel_event)
        return self

    def read_inputs(self):
        self.recheck()
        return decode_snapshot(self._snapshot_bytes)


def admit_activation_model_consumer(
    authority: CurrentAgentInvocationAuthority, invocation_id: str
) -> ModelConsumerAuthority:
    """Fresh pending-invocation entry; no caller-provided selection or connection."""
    identity = _identity(authority)
    identifier(invocation_id)
    preparation = prepare_activation_model_choices(authority, invocation_id)
    original = AgentInvocationOriginal(preparation.binding._original_bytes)
    record = original.record
    raw, snapshot, digest = _query(
        authority.db,
        (authority.tenant, authority.project, invocation_id, record["original_sha256"]),
    )
    require(
        snapshot["tenant_id"] == authority.tenant
        and snapshot["application_project_id"] == authority.project
        and snapshot["invocation_id"] == invocation_id
        and snapshot["invocation_original_sha256"] == record["original_sha256"]
        and snapshot["invocation_bytes_sha256"] == sha(original.canonical_bytes)
        and snapshot["server_contract_identity_sha256"] == record["server_contract_identity_sha256"]
        and snapshot["human"] == record["human"]
        and (snapshot["backend_pid"], snapshot["transaction_id"]) == identity[:2]
        and timestamp(snapshot["expires_at"]) <= timestamp(record["expires_at"])
    )
    for slot, choice in zip(snapshot["slots"], preparation.choices, strict=True):
        require(
            slot["slot"] == choice.candidate.role
            and slot["definition"] == choice.candidate.reference
            and slot["parent_agent_definition_id"] == choice.parent_agent_definition_id
            and slot["purpose"] == choice.candidate.purpose
            and slot["selection_source"] == choice.source
            and slot["selection"] == choice.selection
            and slot["default_provenance"] == choice.default_provenance
        )
    result = ModelConsumerAuthority(
        _ISSUER, authority, preparation, identity, raw, snapshot, digest
    )
    return result.recheck()
