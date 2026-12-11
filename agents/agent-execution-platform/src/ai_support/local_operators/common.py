"""Private shared factor capacity and platform journal primitives."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
from threading import Lock

from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json

from .inputs import (
    CHALLENGE_SECONDS,
    MAX_ATTEMPTS,
    MAX_BUCKETS,
    MAX_IP_ATTEMPTS,
    MAX_REVISION,
    LocalOperatorError,
    require,
)

AUTH_COLUMNS = {
    "local_platforms": (
        "deployment_id",
        "environment_id",
        "recovery_generation",
        "epoch",
        "sequence",
        "head_sha256",
    ),
    "local_operators": (
        "deployment_id",
        "environment_id",
        "operator_id",
        "username",
        "revision",
        "enabled",
        "active_enrollment",
    ),
    "local_enrollments": (
        "deployment_id",
        "environment_id",
        "enrollment_id",
        "operator_id",
        "state",
        "recovery_generation",
        "profile_sha256",
        "custody_binding",
        "secret_name",
        "secret_uid",
        "seed_hmac",
        "password_phc",
        "recovery_verifiers",
        "last_counter",
        "consumed_slots",
    ),
    "local_challenges": (
        "deployment_id",
        "environment_id",
        "challenge_id",
        "browser_hash",
        "account_key",
        "operator_id",
        "account_revision",
        "enrollment_id",
        "prior_session_hash",
        "purpose",
        "stage",
        "recovery_generation",
        "created_at",
        "expires_at",
        "password_at",
    ),
    "local_sessions": (
        "deployment_id",
        "environment_id",
        "session_hash",
        "operator_id",
        "enrollment_id",
        "account_revision",
        "recovery_generation",
        "authority",
        "created_at",
        "expires_at",
        "idle_expires_at",
        "password_at",
        "totp_at",
        "sensitive_until",
        "revoked",
    ),
    "local_attempts": (
        "deployment_id",
        "environment_id",
        "attempt_id",
        "transaction_id",
        "account_key",
        "ip_key",
        "kind",
        "status",
        "created_at",
    ),
    "local_buckets": ("deployment_id", "environment_id", "bucket_key", "kind", "expires_at"),
    "local_audit": (
        "deployment_id",
        "environment_id",
        "sequence",
        "previous_sha256",
        "event_sha256",
        "record",
    ),
    "local_outbox": (
        "deployment_id",
        "environment_id",
        "sequence",
        "event_sha256",
        "external_acknowledgment",
    ),
    "local_denials": ("deployment_id", "environment_id", "sequence", "event_sha256"),
}


class ArgonNotStarted(LocalOperatorError):
    """Definite local refusal before submitting any factor work."""


class _ArgonState:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aep-local-argon")
        self.lock = Lock()
        self.pending = None
        self.borrowers = 0
        self.closing = False


class ArgonPool:
    """Borrow one process-wide actual Future; no instance has a separate queue."""

    _registry_lock = Lock()
    _shared = None

    def __init__(self):
        with self._registry_lock:
            if ArgonPool._shared is None:
                ArgonPool._shared = _ArgonState()
            state = ArgonPool._shared
            if state.closing:
                raise ArgonNotStarted("Local factor capacity unavailable")
            state.borrowers += 1
            self._state = state
        self._closed = False
        self._owned_future = None

    @property
    def pending(self):
        with self._state.lock:
            return self._state.pending is not None

    def _done(self, future):
        with self._state.lock:
            if self._state.pending is future:
                self._state.pending = None

    async def run(self, function, *args):
        with self._state.lock:
            if self._closed or self._state.closing or self._state.pending is not None:
                raise ArgonNotStarted("Local factor capacity unavailable")
            future = self._state.executor.submit(function, *args)
            self._state.pending = future
            self._owned_future = future
        future.add_done_callback(self._done)
        return await asyncio.shield(asyncio.wrap_future(future))

    def close(self):
        with self._registry_lock, self._state.lock:
            if self._closed:
                return
            self._closed = True
            self._state.borrowers -= 1
            last = self._state.borrowers == 0
            if last:
                self._state.closing = True
            owned = self._owned_future
        # Closing a non-last borrower must still join the work it admitted.
        # Cancellation of its asyncio waiter never stopped that actual Future.
        if owned is not None:
            wait((owned,))
        if last:
            self._state.executor.shutdown(wait=True, cancel_futures=False)
            with self._registry_lock:
                require(ArgonPool._shared is self._state)
                ArgonPool._shared = None


class SessionMaterial:
    __slots__ = ("_token", "authority", "expires_at")

    def __init__(self, token, authority, expires_at):
        self._token, self.authority, self.expires_at = token, authority, expires_at

    def reveal(self):
        require(self._token is not None)
        return self._token

    def release(self):
        self._token = None

    def __repr__(self):
        return "<PrivateLocalSession redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Local session material cannot be serialized")


class CapacityRefused(LocalOperatorError):
    """Known durable capacity refusal, before a factor was admitted."""


class PlatformPrimitives:
    def _hash(self, purpose, value):
        return hmac.new(
            self._key,
            canonical_json(["aep.local.v1", *self.scope.key(), purpose, value]),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _now(connection):
        return connection.execute("SELECT clock_timestamp() AS now").fetchone()["now"]

    def _replay_facts(
        self, connection, operation, resource, *, predecessor=None, counter=None, slot=None
    ):
        if operation in ("factor.result", "enrollment.custody"):
            return []
        if operation.startswith("enrollment."):
            row = self._row(connection, "local_enrollments", "enrollment_id", resource)
            require(row is not None)
            subject = {"operator_id": row["operator_id"], "enrollment_id": resource}
            if operation == "enrollment.prepare":
                return (
                    [
                        {
                            "kind": "bootstrap_consumed",
                            "bootstrap_id": row["bootstrap_id"],
                            "secret_uid": row["bootstrap_uid"],
                            **subject,
                        }
                    ]
                    if row["kind"] == "initial"
                    else []
                )
            if operation == "enrollment.disclosure_claim":
                require(row["disclosure_claimed"])
                return [{"kind": "disclosure_claimed", **subject}]
            if operation == "enrollment.abandon":
                require(row["state"] == "abandoned")
                return [{"kind": "enrollment_abandoned", **subject}]
            require(operation == "enrollment.confirm" and row["state"] == "confirmed")
            account = self._row(connection, "local_operators", "operator_id", row["operator_id"])
            require(account is not None and account["active_enrollment"] == resource)
            require(
                type(counter) is int
                and 0 <= counter <= MAX_REVISION
                and counter == row["last_counter"]
            )
            return [
                {
                    "kind": "enrollment_committed",
                    **subject,
                    "account_revision": account["revision"],
                    "predecessor_enrollment_id": predecessor,
                },
                {"kind": "totp_consumed", **subject, "counter": counter},
            ]
        account = self._row(connection, "local_operators", "operator_id", resource)
        require(account is not None)
        subject = {"operator_id": resource, "enrollment_id": account["active_enrollment"]}
        if operation == "operator.disable":
            require(not account["enabled"])
            return [
                {"kind": "operator_disabled", **subject, "account_revision": account["revision"]}
            ]
        row = self._row(
            connection, "local_enrollments", "enrollment_id", account["active_enrollment"]
        )
        require(row is not None)
        if operation == "session.login":
            require(
                type(counter) is int
                and 0 <= counter <= MAX_REVISION
                and counter == row["last_counter"]
            )
            return [{"kind": "totp_consumed", **subject, "counter": counter}]
        require(
            operation == "session.recovery"
            and type(slot) is int
            and 0 <= slot <= 9
            and row["consumed_slots"]
            and row["consumed_slots"][-1] == slot
        )
        return [{"kind": "recovery_slot_consumed", **subject, "slot": slot}]

    def _event(
        self,
        connection,
        anchor,
        operation,
        resource,
        outcome="succeeded",
        *,
        denial=False,
        predecessor=None,
        counter=None,
        slot=None,
    ):
        require(anchor["sequence"] < MAX_REVISION and anchor["epoch"] < MAX_REVISION)
        sequence = anchor["sequence"] + 1
        record = {
            "actor": self._actor,
            "authority_scope": "platform",
            "deployment_id": self.scope.deployment_id,
            "environment_id": self.scope.environment_id,
            "operation": operation,
            "resource_id": resource,
            "outcome": outcome,
            "epoch": anchor["epoch"],
            "sequence": sequence,
            "occurred_at": self._now(connection).isoformat(),
            "replay_facts_version": 1,
            "recovery_generation": anchor["recovery_generation"],
            "replay_facts": self._replay_facts(
                connection, operation, resource, predecessor=predecessor, counter=counter, slot=slot
            ),
        }
        require(len(canonical_json(record)) <= 4096)
        digest = hashlib.sha256(canonical_json([anchor["head_sha256"], record])).hexdigest()
        values = (*self.scope.key(), sequence, anchor["head_sha256"], digest, Jsonb(record))
        connection.execute("INSERT INTO aep.local_audit VALUES(%s,%s,%s,%s,%s,%s)", values)
        connection.execute(
            "INSERT INTO aep.local_outbox(deployment_id,environment_id,sequence,event_sha256) VALUES(%s,%s,%s,%s)",
            (*self.scope.key(), sequence, digest),
        )
        if denial:
            connection.execute(
                "INSERT INTO aep.local_denials VALUES(%s,%s,%s,%s)",
                (*self.scope.key(), sequence, digest),
            )
        connection.execute(
            "UPDATE aep.local_platforms SET sequence=%s,head_sha256=%s WHERE deployment_id=%s AND environment_id=%s",
            (sequence, digest, *self.scope.key()),
        )
        anchor.update(sequence=sequence, head_sha256=digest)

    def _bump(self, connection, anchor):
        require(anchor["epoch"] < MAX_REVISION)
        anchor["epoch"] += 1
        connection.execute(
            "UPDATE aep.local_platforms SET epoch=%s WHERE deployment_id=%s AND environment_id=%s",
            (anchor["epoch"], *self.scope.key()),
        )

    def _reserve(self, connection, transaction_id, account_key, kind, ip_key=None):
        now = self._now(connection)
        cutoff = now - timedelta(seconds=CHALLENGE_SECONDS)
        # Pending work never expires merely because a wall-clock window passed.
        for column, value, ceiling in (
            ("transaction_id", transaction_id, MAX_ATTEMPTS),
            ("account_key", account_key, MAX_ATTEMPTS),
            ("ip_key", ip_key, MAX_IP_ATTEMPTS),
        ):
            if value is None:
                continue
            from psycopg import sql

            count = connection.execute(
                sql.SQL(
                    "SELECT count(*) AS count FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s AND {}=%s AND (status='pending' OR (status='failed' AND created_at>%s))"
                ).format(sql.Identifier(column)),
                (*self.scope.key(), value, cutoff),
            ).fetchone()["count"]
            if count >= ceiling:
                raise CapacityRefused("Local authentication capacity unavailable")
        # Expired buckets with unresolved work stay resident and counted.
        connection.execute(
            """DELETE FROM aep.local_buckets b WHERE deployment_id=%s AND environment_id=%s AND expires_at<=%s
            AND NOT EXISTS(SELECT 1 FROM aep.local_attempts a WHERE a.deployment_id=b.deployment_id AND a.environment_id=b.environment_id AND a.status='pending' AND (a.account_key=b.bucket_key OR a.ip_key=b.bucket_key))""",
            (*self.scope.key(), now),
        )
        for value, bucket_kind in ((account_key, "account"), (ip_key, "ip")):
            if value is None:
                continue
            exists = connection.execute(
                "SELECT 1 FROM aep.local_buckets WHERE deployment_id=%s AND environment_id=%s AND bucket_key=%s",
                (*self.scope.key(), value),
            ).fetchone()
            if not exists:
                count = connection.execute(
                    "SELECT count(*) AS count FROM aep.local_buckets WHERE deployment_id=%s AND environment_id=%s",
                    self.scope.key(),
                ).fetchone()["count"]
                if count >= MAX_BUCKETS:
                    raise CapacityRefused("Local authentication capacity unavailable")
            connection.execute(
                "INSERT INTO aep.local_buckets VALUES(%s,%s,%s,%s,%s) ON CONFLICT(deployment_id,environment_id,bucket_key) DO UPDATE SET expires_at=excluded.expires_at",
                (*self.scope.key(), value, bucket_kind, now + timedelta(seconds=CHALLENGE_SECONDS)),
            )
        attempt = uuid.uuid4().hex
        connection.execute(
            "INSERT INTO aep.local_attempts VALUES(%s,%s,%s,%s,%s,%s,%s,'pending',%s)",
            (*self.scope.key(), attempt, transaction_id, account_key, ip_key, kind, now),
        )
        return attempt

    def _settle(self, connection, anchor, attempt, success):
        changed = connection.execute(
            "UPDATE aep.local_attempts SET status=%s WHERE deployment_id=%s AND environment_id=%s AND attempt_id=%s AND status='pending' RETURNING attempt_id",
            ("succeeded" if success else "failed", *self.scope.key(), attempt),
        ).fetchone()
        require(changed is not None)
        self._event(
            connection, anchor, "factor.result", attempt, "succeeded" if success else "denied"
        )

    def _failed(self, attempt):
        with self._transaction() as (connection, anchor):
            self._settle(connection, anchor, attempt, False)
