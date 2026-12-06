"""One private PostgreSQL owner; no public route or tenant-session authority."""

from __future__ import annotations

import base64
import hmac
import secrets
import time
import uuid
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ai_support import local_factors as factors
from ai_support.contracts import canonical_json
from ai_support.db.binding import validate_binding, validate_connection
from ai_support.deployment_control.registry import _bounds, _owner

from .common import ArgonNotStarted, ArgonPool, PlatformPrimitives
from .inputs import (
    CHALLENGE_SECONDS,
    MAX_REVISION,
    EnrollmentInputs,
    LocalOperatorError,
    RuntimeScope,
    bootstrap,
    disclose,
    output_preflight,
    require,
    revision,
    text,
    timestamp,
)


class LocalOperators(PlatformPrimitives):
    def __init__(
        self,
        enrollment: EnrollmentInputs,
        binding: dict,
        database_url: str,
        custody,
        protected_key: bytes,
    ):
        require(
            type(enrollment) is EnrollmentInputs
            and type(enrollment.scope) is RuntimeScope
            and type(protected_key) is bytes
            and len(protected_key) == 32
        )
        scope = enrollment.scope
        self.scope = scope
        self.enrollment = enrollment
        self.binding = validate_binding(binding)
        require(self.binding["database_name"] == "application_db")
        validate_connection(self.binding, database_url, "migration")
        require(custody.namespace == scope.namespace)
        self._url = database_url
        self.custody = custody
        self._key = protected_key
        self.argon = ArgonPool()
        self._actor = self.binding["migration_role"]

    def __repr__(self):
        return "<PrivateLocalOperators>"

    def close(self):
        self.argon.close()

    @contextmanager
    def _transaction(self, *, initialize=False):
        started = time.monotonic()
        try:
            with psycopg.connect(self._url, connect_timeout=5) as connection:
                _bounds(connection)
                _owner(connection, self.binding)
                connection.row_factory = dict_row
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (canonical_json(["aep.local", *self.scope.key()]).decode(),),
                )
                if initialize:
                    connection.execute(
                        "INSERT INTO aep.local_platforms(deployment_id,environment_id,recovery_generation,head_sha256) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (*self.scope.key(), self.scope.recovery_generation, "0" * 64),
                    )
                anchor = connection.execute(
                    "SELECT * FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
                    self.scope.key(),
                ).fetchone()
                require(
                    anchor is not None
                    and anchor["recovery_generation"] == self.scope.recovery_generation
                )
                yield connection, anchor
                require(time.monotonic() - started < 10)
        except psycopg.Error:
            raise LocalOperatorError("Local operator transaction rejected") from None

    def initialize(self):
        with self._transaction(initialize=True):
            pass

    def _row(self, connection, table, key, value):
        # Table and key are only fixed local literals at the call sites below.
        from psycopg import sql

        return connection.execute(
            sql.SQL(
                "SELECT * FROM aep.{} WHERE deployment_id=%s AND environment_id=%s AND {}=%s FOR UPDATE"
            ).format(sql.Identifier(table), sql.Identifier(key)),
            (*self.scope.key(), value),
        ).fetchone()

    def _enrollment(self, connection, enrollment_id, *, live=True):
        row = self._row(connection, "local_enrollments", "enrollment_id", text(enrollment_id))
        require(
            row is not None
            and row["recovery_generation"] == self.scope.recovery_generation
            and row["profile_sha256"] == self.scope.profile_sha256
        )
        account = self._row(connection, "local_operators", "operator_id", row["operator_id"])
        require(account is not None)
        if live:
            require(
                row["state"] not in ("confirmed", "abandoned")
                and self._now(connection) < row["expires_at"]
                and account["revision"] == row["expected_revision"]
            )
        require(row["custody_binding"] == self.custody.binding())
        return row, account

    def status(self, enrollment_id):
        with self._transaction() as (connection, _):
            row, account = self._enrollment(connection, enrollment_id, live=False)
            return {
                "enrollment_id": row["enrollment_id"],
                "operator_id": account["operator_id"],
                "state": row["state"],
                "revision": account["revision"],
                "disclosure_claimed": row["disclosure_claimed"],
                "external_acknowledgment": "pending",
            }

    async def prepare(
        self,
        username: str,
        password: str,
        output: Path,
        *,
        operator_id=None,
        expected_revision=None,
    ):
        """Protected operator only. Replacement preserves the active predecessor."""
        username = text(username)
        factors._password_bytes(password, enrollment=True)
        output_preflight(output)
        grant = None
        uid = None
        with self._transaction() as (connection, anchor):
            initial = not anchor["completed_enrollment"] and operator_id is None
        if initial:
            require(operator_id is None)
            async with self.custody.observe(
                self.enrollment.bootstrap_name, self.enrollment.bootstrap_key
            ) as material:
                with self._transaction() as (connection, _):
                    grant = bootstrap(material.reveal(), self.scope, self._now(connection))
                    uid = material.uid
        enrollment_id = uuid.uuid4().hex
        secret_name = "aep-local-" + enrollment_id
        with self._transaction() as (connection, anchor):
            now = self._now(connection)
            require(not initial or not anchor["completed_enrollment"])
            if operator_id is None:
                operator_id = uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO aep.local_operators(deployment_id,environment_id,operator_id,username,revision) VALUES(%s,%s,%s,%s,1)",
                    (*self.scope.key(), operator_id, username),
                )
                expected_revision = 1
                kind = "initial" if initial else "additional"
            else:
                revision(expected_revision)
                account = self._row(connection, "local_operators", "operator_id", text(operator_id))
                require(
                    account is not None
                    and account["username"] == username
                    and account["revision"] == expected_revision
                )
                kind = "replacement"
            expiry = now + timedelta(seconds=CHALLENGE_SECONDS)
            if grant:
                require(now < timestamp(grant["expires_at"]))
                expiry = min(expiry, timestamp(grant["expires_at"]))
            connection.execute(
                """INSERT INTO aep.local_enrollments(deployment_id,environment_id,enrollment_id,operator_id,kind,expected_revision,state,recovery_generation,created_at,expires_at,bootstrap_id,bootstrap_uid,grant_sha256,secret_name,custody_binding,profile_sha256)
                VALUES(%s,%s,%s,%s,%s,%s,'prepared',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    *self.scope.key(),
                    enrollment_id,
                    operator_id,
                    kind,
                    expected_revision,
                    self.scope.recovery_generation,
                    now,
                    expiry,
                    grant["bootstrap_id"] if grant else None,
                    uid,
                    self._hash("bootstrap", grant["enrollment_grant"]) if grant else None,
                    secret_name,
                    self.custody.binding(),
                    self.scope.profile_sha256,
                ),
            )
            self._event(connection, anchor, "enrollment.prepare", enrollment_id)
        # Bootstrap has been consumed. Failure leaves an inactive, non-replayable attempt.
        verifier = await self.argon.run(factors.create_password_verifier, password)
        seed = factors.generate_totp_seed()
        codes, verifiers = factors.generate_recovery_set()
        nonce = secrets.token_hex(32)
        try:
            with self._transaction() as (connection, _):
                row, _ = self._enrollment(connection, enrollment_id)
                require(row["state"] == "prepared")
                connection.execute(
                    """UPDATE aep.local_enrollments SET state='unknown',password_phc=%s,recovery_verifiers=%s,nonce_sha256=%s,seed_hmac=%s
                    WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s""",
                    (
                        verifier.storage_value(),
                        Jsonb([v.storage_record() for v in verifiers]),
                        self._hash("output:" + enrollment_id, nonce),
                        self._hash("seed:" + enrollment_id, seed.reveal().hex()),
                        *self.scope.key(),
                        enrollment_id,
                    ),
                )
            # Only this definitely committed transition sends the single POST.
            async with self.custody.observe(
                secret_name, "totp_seed", create=seed.reveal()
            ) as material:
                require(hmac.compare_digest(material.reveal(), seed.reveal()))
                with self._transaction() as (connection, anchor):
                    row, _ = self._enrollment(connection, enrollment_id)
                    require(row["state"] == "unknown")
                    connection.execute(
                        "UPDATE aep.local_enrollments SET state='custodied',secret_uid=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                        (material.uid, *self.scope.key(), enrollment_id),
                    )
                    self._event(connection, anchor, "enrollment.custody", enrollment_id)
            with self._transaction() as (connection, anchor):
                row, _ = self._enrollment(connection, enrollment_id)
                require(row["state"] == "custodied" and not row["disclosure_claimed"])
                connection.execute(
                    "UPDATE aep.local_enrollments SET disclosure_claimed=true WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                    (*self.scope.key(), enrollment_id),
                )
                self._event(connection, anchor, "enrollment.disclosure_claim", enrollment_id)
            disclose(
                output,
                {
                    "format": "aep.local-enrollment.v1",
                    "enrollment_id": enrollment_id,
                    "operator_id": operator_id,
                    "deployment_id": self.scope.deployment_id,
                    "environment_id": self.scope.environment_id,
                    "username": username,
                    "expires_at": row["expires_at"].isoformat(),
                    "totp": {
                        "secret_base32": base64.b32encode(seed.reveal()).decode("ascii"),
                        "algorithm": "SHA256",
                        "digits": 6,
                        "period_seconds": 30,
                    },
                    "recovery_codes": [code.reveal() for code in codes],
                    "confirmation_nonce": nonce,
                },
            )
            return self.status(enrollment_id)
        finally:
            seed.release()
            for code in codes:
                code.release()

    async def reconcile(self, enrollment_id):
        with self._transaction() as (connection, _):
            row, _ = self._enrollment(connection, enrollment_id)
            require(row["state"] == "unknown")
        async with self.custody.observe(row["secret_name"], "totp_seed") as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + enrollment_id, material.reveal().hex()), row["seed_hmac"]
                )
            )
            with self._transaction() as (connection, anchor):
                current, _ = self._enrollment(connection, enrollment_id)
                require(current["state"] == "unknown" and current["seed_hmac"] == row["seed_hmac"])
                connection.execute(
                    "UPDATE aep.local_enrollments SET state='custodied',secret_uid=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                    (material.uid, *self.scope.key(), enrollment_id),
                )
                self._event(connection, anchor, "enrollment.custody", enrollment_id)
        # Reconciliation cannot reconstruct recovery-code/nonce output or redisclose it.
        return self.status(enrollment_id)

    def abandon(self, enrollment_id):
        with self._transaction() as (connection, anchor):
            row, _ = self._enrollment(connection, enrollment_id, live=False)
            require(row["state"] not in ("confirmed", "abandoned"))
            connection.execute(
                "UPDATE aep.local_enrollments SET state='abandoned' WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                (*self.scope.key(), enrollment_id),
            )
            self._event(connection, anchor, "enrollment.abandon", enrollment_id, denial=True)
        return self.status(enrollment_id)

    async def confirm(self, enrollment_id, password, totp, nonce, *, expected_revision):
        """A protected CLI caller has no IP; enrollment/account reservations still apply."""
        revision(expected_revision)
        factors._password_bytes(password, enrollment=False)
        require(type(totp) is str and len(totp) == 6 and totp.isascii() and totp.isdigit())
        require(type(nonce) is str and len(nonce) == 64)
        with self._transaction() as (connection, anchor):
            row, account = self._enrollment(connection, enrollment_id)
            require(
                row["state"] == "custodied"
                and row["disclosure_claimed"]
                and expected_revision == account["revision"]
                and (row["kind"] != "initial" or not anchor["completed_enrollment"])
            )
            attempt = self._reserve(
                connection, enrollment_id, self._hash("account", account["username"]), "confirm"
            )
        # Unexpected errors or cancellation keep the admitted attempt unresolved.
        try:
            valid = await self.argon.run(
                factors.verify_password, password, factors.PasswordVerifier(row["password_phc"])
            )
        except ArgonNotStarted:
            self._failed(attempt)
            raise
        valid = valid and hmac.compare_digest(
            self._hash("output:" + enrollment_id, nonce), row["nonce_sha256"]
        )
        counter = None
        async with self.custody.observe(
            row["secret_name"], "totp_seed", expected_uid=row["secret_uid"]
        ) as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + enrollment_id, material.reveal().hex()), row["seed_hmac"]
                )
            )
            seed = factors.TOTPSeed(material.reveal())
            try:
                with self._transaction() as (connection, anchor):
                    current, account = self._enrollment(connection, enrollment_id)
                    require(
                        current["state"] == "custodied"
                        and current["secret_uid"] == row["secret_uid"]
                        and account["revision"] == expected_revision
                        and (current["kind"] != "initial" or not anchor["completed_enrollment"])
                    )
                    now = self._now(connection)
                    counter = (
                        factors.match_totp(
                            seed, totp, int(now.timestamp()), current["last_counter"]
                        )
                        if valid
                        else None
                    )
                    if counter is not None:
                        require(account["revision"] < MAX_REVISION)
                        predecessor = account["active_enrollment"]
                        connection.execute(
                            "UPDATE aep.local_enrollments SET state='confirmed',last_counter=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                            (counter, *self.scope.key(), enrollment_id),
                        )
                        connection.execute(
                            "UPDATE aep.local_operators SET enabled=true,active_enrollment=%s,revision=revision+1 WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                            (enrollment_id, *self.scope.key(), account["operator_id"]),
                        )
                        connection.execute(
                            "UPDATE aep.local_platforms SET completed_enrollment=true WHERE deployment_id=%s AND environment_id=%s",
                            self.scope.key(),
                        )
                        connection.execute(
                            "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                            (*self.scope.key(), account["operator_id"]),
                        )
                        self._bump(connection, anchor)
                        self._event(
                            connection,
                            anchor,
                            "enrollment.confirm",
                            enrollment_id,
                            denial=row["kind"] == "replacement",
                            predecessor=predecessor,
                            counter=counter,
                        )
                    self._settle(connection, anchor, attempt, counter is not None)
                    require(self._now(connection) < current["expires_at"])
            finally:
                seed.release()
        require(counter is not None)
        return self.status(enrollment_id)

    def disable(self, operator_id, *, expected_revision):
        revision(expected_revision)
        with self._transaction() as (connection, anchor):
            account = self._row(connection, "local_operators", "operator_id", text(operator_id))
            require(
                account is not None
                and account["enabled"]
                and account["revision"] == expected_revision
                and expected_revision < MAX_REVISION
            )
            usable = connection.execute(
                "SELECT count(*) AS count FROM aep.local_operators o JOIN aep.local_enrollments e ON (e.deployment_id,e.environment_id,e.enrollment_id)=(o.deployment_id,o.environment_id,o.active_enrollment) WHERE o.deployment_id=%s AND o.environment_id=%s AND o.enabled AND e.state='confirmed'",
                self.scope.key(),
            ).fetchone()["count"]
            require(usable > 1)
            connection.execute(
                "UPDATE aep.local_operators SET enabled=false,revision=revision+1 WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                (*self.scope.key(), operator_id),
            )
            connection.execute(
                "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                (*self.scope.key(), operator_id),
            )
            self._bump(connection, anchor)
            self._event(connection, anchor, "operator.disable", operator_id, denial=True)
        return {
            "operator_id": operator_id,
            "revision": expected_revision + 1,
            "state": "disabled",
            "external_acknowledgment": "pending",
        }
