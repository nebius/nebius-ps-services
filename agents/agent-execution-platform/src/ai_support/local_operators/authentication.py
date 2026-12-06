"""Private local authentication using only the checked application runtime pool."""

from __future__ import annotations

import hmac
import ipaddress
import secrets
import time
import uuid
from contextlib import contextmanager
from datetime import timedelta

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from ai_support import local_factors as factors
from ai_support.contracts import canonical_json
from ai_support.db.pool import DomainPool
from ai_support.deployment_control.registry import _bounds

from .common import ArgonNotStarted, ArgonPool, CapacityRefused, PlatformPrimitives, SessionMaterial
from .inputs import (
    CHALLENGE_SECONDS,
    IDLE_SECONDS,
    MAX_CHALLENGES,
    SESSION_SECONDS,
    LocalOperatorError,
    RuntimeScope,
    require,
    text,
)


class LocalAuthentication(PlatformPrimitives):
    def __init__(self, scope: RuntimeScope, pool: DomainPool, custody, protected_key: bytes):
        require(type(scope) is RuntimeScope and type(pool) is DomainPool)
        require(type(protected_key) is bytes and len(protected_key) == 32)
        require(
            pool.binding["database_name"] == "application_db"
            and custody.namespace == scope.namespace
        )
        self.scope, self.pool, self.custody = scope, pool, custody
        self.binding = pool.binding
        self._actor = self.binding["runtime_role"]
        self._key = protected_key
        self.argon = ArgonPool()
        self._dummy = None

    def __repr__(self):
        return "<PrivateLocalAuthentication>"

    def close(self):
        # The caller owns the pool and custody; this owner releases only its factor borrower.
        self.argon.close()

    @contextmanager
    def _transaction(self):
        started = time.monotonic()
        try:
            with self.pool.connection(timeout=5) as connection:
                previous = connection.row_factory
                try:
                    connection.row_factory = dict_row
                    with connection.transaction():
                        _bounds(connection)
                        connection.execute(
                            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                            (canonical_json(["aep.local", *self.scope.key()]).decode(),),
                        )
                        anchor = self._row(connection, "local_platforms", None, None)
                        require(
                            anchor is not None
                            and anchor["recovery_generation"] == self.scope.recovery_generation
                        )
                        yield connection, anchor
                        require(time.monotonic() - started < 10)
                finally:
                    connection.row_factory = previous
        except psycopg.Error:
            raise LocalOperatorError("Local authentication transaction rejected") from None

    def _row(self, connection, table, key, value):
        from .common import AUTH_COLUMNS

        require(table in AUTH_COLUMNS and (key is None or key in AUTH_COLUMNS[table]))
        query = sql.SQL("SELECT {} FROM {} WHERE deployment_id=%s AND environment_id=%s").format(
            sql.SQL(",").join(map(sql.Identifier, AUTH_COLUMNS[table])),
            sql.Identifier("aep", table),
        )
        parameters = self.scope.key()
        if key is not None:
            query += sql.SQL(" AND {}=%s").format(sql.Identifier(key))
            parameters += (value,)
        # The exclusive platform guard serializes operator reads. No UPDATE privilege is
        # granted just to lock the read-only account table.
        if table != "local_operators":
            query += sql.SQL(" FOR UPDATE")
        return connection.execute(query, parameters).fetchone()

    def _session(self, connection, token, *, authenticated=False):
        session = self._row(
            connection, "local_sessions", "session_hash", self._hash("session", text(token, 256))
        )
        require(session is not None)
        account = self._row(connection, "local_operators", "operator_id", session["operator_id"])
        now = self._now(connection)
        require(
            account is not None
            and account["enabled"]
            and not session["revoked"]
            and session["account_revision"] == account["revision"]
            and session["enrollment_id"] == account["active_enrollment"]
            and session["recovery_generation"] == self.scope.recovery_generation
            and now < min(session["expires_at"], session["idle_expires_at"])
            and (not authenticated or session["authority"] == "authenticated")
        )
        return session, account

    def challenge(self, browser, *, purpose="login", prior_session=None):
        browser = text(browser, 256)
        require(
            purpose in ("login", "sensitive")
            and (prior_session is not None) == (purpose == "sensitive")
        )
        with self._transaction() as (connection, _):
            now = self._now(connection)
            count = connection.execute(
                """SELECT count(*) AS count FROM aep.local_challenges c WHERE deployment_id=%s AND environment_id=%s AND
                ((expires_at>%s AND stage NOT IN ('complete','recovery_only')) OR EXISTS(SELECT 1 FROM aep.local_attempts a WHERE a.deployment_id=c.deployment_id AND a.environment_id=c.environment_id AND a.transaction_id=c.challenge_id AND a.status='pending'))""",
                (*self.scope.key(), now),
            ).fetchone()["count"]
            require(count < MAX_CHALLENGES)
            if purpose == "sensitive":
                session, _ = self._session(connection, prior_session, authenticated=True)
                prior = session["session_hash"]
            else:
                prior = None
            challenge = uuid.uuid4().hex
            expiry = now + timedelta(seconds=CHALLENGE_SECONDS)
            connection.execute(
                """INSERT INTO aep.local_challenges(deployment_id,environment_id,challenge_id,browser_hash,account_key,operator_id,account_revision,enrollment_id,prior_session_hash,purpose,stage,recovery_generation,created_at,expires_at)
                VALUES(%s,%s,%s,%s,NULL,NULL,NULL,NULL,%s,%s,'unbound',%s,%s,%s)""",
                (
                    *self.scope.key(),
                    challenge,
                    self._hash("browser", browser),
                    prior,
                    purpose,
                    self.scope.recovery_generation,
                    now,
                    expiry,
                ),
            )
            deadline = (
                expiry
                if prior is None
                else min(expiry, session["expires_at"], session["idle_expires_at"])
            )
            require(self._now(connection) < deadline)
            return {
                "challenge_id": challenge,
                "expires_at": expiry.isoformat(),
                "stage": "password_required",
            }

    def _challenge(self, connection, identity, browser, stage):
        row = self._row(connection, "local_challenges", "challenge_id", text(identity))
        require(
            row is not None
            and row["stage"] in (("unbound", "password") if stage == "password" else (stage,))
            and self._now(connection) < row["expires_at"]
            and row["recovery_generation"] == self.scope.recovery_generation
            and hmac.compare_digest(row["browser_hash"], self._hash("browser", text(browser, 256)))
        )
        account = None
        if row["operator_id"]:
            account = self._row(connection, "local_operators", "operator_id", row["operator_id"])
            require(
                account is not None
                and account["revision"] == row["account_revision"]
                and account["active_enrollment"] == row["enrollment_id"]
            )
        if row["prior_session_hash"]:
            prior = self._row(
                connection, "local_sessions", "session_hash", row["prior_session_hash"]
            )
            prior_account = (
                self._row(connection, "local_operators", "operator_id", prior["operator_id"])
                if prior
                else None
            )
            now = self._now(connection)
            require(
                prior is not None
                and prior_account is not None
                and prior_account["enabled"]
                and prior_account["revision"] == prior["account_revision"]
                and prior_account["active_enrollment"] == prior["enrollment_id"]
                and not prior["revoked"]
                and prior["authority"] == "authenticated"
                and prior["recovery_generation"] == self.scope.recovery_generation
                and (
                    row["stage"] == "unbound"
                    or (
                        prior["operator_id"] == row["operator_id"]
                        and prior["enrollment_id"] == row["enrollment_id"]
                        and prior["account_revision"] == row["account_revision"]
                    )
                )
                and now < min(prior["expires_at"], prior["idle_expires_at"])
            )
            row["original_deadline"] = min(
                row["expires_at"], prior["expires_at"], prior["idle_expires_at"]
            )
        else:
            row["original_deadline"] = row["expires_at"]
        return row, account

    def _ip(self, value):
        # Private callers supply trusted transport context; no public field accepts it.
        require(type(value) is str)
        try:
            address = ipaddress.ip_address(value).compressed
        except ValueError:
            raise LocalOperatorError("Trusted ingress context rejected") from None
        return self._hash("ip", address)

    async def password(self, challenge_id, browser, username, password, *, trusted_ip):
        username = text(username)
        factors._password_bytes(password, enrollment=False)
        ip = self._ip(trusted_ip)
        refusal = False
        with self._transaction() as (connection, _):
            row, account = self._challenge(connection, challenge_id, browser, "password")
            account_key = self._hash("account", username)
            if row["stage"] == "unbound":
                account = self._row(connection, "local_operators", "username", username)
                if row["prior_session_hash"]:
                    prior = self._row(
                        connection, "local_sessions", "session_hash", row["prior_session_hash"]
                    )
                    refusal = not (
                        account is not None
                        and account["operator_id"] == prior["operator_id"]
                        and account["revision"] == prior["account_revision"]
                        and account["active_enrollment"] == prior["enrollment_id"]
                    )
                row.update(
                    account_key=account_key,
                    operator_id=account["operator_id"] if account else None,
                    account_revision=account["revision"] if account else None,
                    enrollment_id=account["active_enrollment"] if account else None,
                    stage="password",
                )
                connection.execute(
                    """UPDATE aep.local_challenges SET account_key=%s,operator_id=%s,account_revision=%s,enrollment_id=%s,stage='password'
                    WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s""",
                    (
                        row["account_key"],
                        row["operator_id"],
                        row["account_revision"],
                        row["enrollment_id"],
                        *self.scope.key(),
                        challenge_id,
                    ),
                )
            else:
                require(hmac.compare_digest(row["account_key"], account_key))
            # Only a known capacity refusal is committed as a bound challenge. The
            # savepoint discards partial bucket maintenance, not the original binding.
            if not refusal:
                try:
                    with connection.transaction():
                        attempt = self._reserve(
                            connection, challenge_id, row["account_key"], "password", ip
                        )
                except CapacityRefused:
                    refusal = True
            enrollment = (
                self._row(connection, "local_enrollments", "enrollment_id", row["enrollment_id"])
                if row["enrollment_id"]
                else None
            )
            require(self._now(connection) < row["original_deadline"])
        if refusal:
            raise LocalOperatorError("Local authentication unavailable")
        try:
            if self._dummy is None:
                self._dummy = await self.argon.run(
                    factors.create_password_verifier, secrets.token_hex(32)
                )
            verifier = (
                factors.PasswordVerifier(enrollment["password_phc"]) if enrollment else self._dummy
            )
            matches = await self.argon.run(factors.verify_password, password, verifier)
        except ArgonNotStarted:
            self._failed(attempt)
            raise
        accepted = bool(
            matches
            and account
            and account["enabled"]
            and enrollment
            and enrollment["state"] == "confirmed"
            and enrollment["recovery_generation"] == self.scope.recovery_generation
            and enrollment["profile_sha256"] == self.scope.profile_sha256
            and enrollment["custody_binding"] == self.custody.binding()
        )
        with self._transaction() as (connection, anchor):
            current, account = self._challenge(connection, challenge_id, browser, "password")
            accepted = bool(accepted and account and account["enabled"])
            if accepted:
                connection.execute(
                    "UPDATE aep.local_challenges SET stage='mfa',password_at=%s WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
                    (self._now(connection), *self.scope.key(), challenge_id),
                )
            self._settle(connection, anchor, attempt, accepted)
            require(self._now(connection) < current["original_deadline"])
        require(accepted)
        return {
            "challenge_id": challenge_id,
            "stage": "mfa_required",
            "expires_at": row["expires_at"].isoformat(),
        }

    async def second_factor(self, challenge_id, browser, value, *, trusted_ip, recovery=False):
        ip = self._ip(trusted_ip)
        require(type(recovery) is bool)
        if recovery:
            factors._recovery_bytes(value)
        else:
            require(type(value) is str and len(value) == 6 and value.isascii() and value.isdigit())
        with self._transaction() as (connection, _):
            row, account = self._challenge(connection, challenge_id, browser, "mfa")
            require(account is not None and account["enabled"])
            enrollment = self._row(
                connection, "local_enrollments", "enrollment_id", row["enrollment_id"]
            )
            require(
                enrollment is not None
                and enrollment["state"] == "confirmed"
                and enrollment["custody_binding"] == self.custody.binding()
            )
            attempt = self._reserve(
                connection, challenge_id, row["account_key"], "recovery" if recovery else "mfa", ip
            )
        if recovery:
            verifiers = [
                factors.RecoveryVerifier(**record) for record in enrollment["recovery_verifiers"]
            ]
            matched = factors.match_recovery(value, verifiers)
            return self._finish_factor(row, browser, attempt, matched, recovery=True)
        async with self.custody.observe(
            enrollment["secret_name"], "totp_seed", expected_uid=enrollment["secret_uid"]
        ) as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + enrollment["enrollment_id"], material.reveal().hex()),
                    enrollment["seed_hmac"],
                )
            )
            seed = factors.TOTPSeed(material.reveal())
            try:
                return self._finish_factor(row, browser, attempt, (seed, value), recovery=False)
            finally:
                seed.release()

    def _finish_factor(self, original, browser, attempt, matched, *, recovery):
        result = None
        with self._transaction() as (connection, anchor):
            row, account = self._challenge(connection, original["challenge_id"], browser, "mfa")
            require(account is not None and account["enabled"])
            enrollment = self._row(
                connection, "local_enrollments", "enrollment_id", row["enrollment_id"]
            )
            require(
                enrollment is not None
                and enrollment["state"] == "confirmed"
                and row["enrollment_id"] == original["enrollment_id"]
            )
            now = self._now(connection)
            if recovery:
                valid = matched is not None and matched not in enrollment["consumed_slots"]
            else:
                matched = factors.match_totp(
                    matched[0], matched[1], int(now.timestamp()), enrollment["last_counter"]
                )
                valid = matched is not None
            if valid:
                if recovery:
                    connection.execute(
                        "UPDATE aep.local_enrollments SET consumed_slots=array_append(consumed_slots,%s) WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                        (matched, *self.scope.key(), row["enrollment_id"]),
                    )
                    connection.execute(
                        "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                        (*self.scope.key(), account["operator_id"]),
                    )
                    self._bump(connection, anchor)
                else:
                    connection.execute(
                        "UPDATE aep.local_enrollments SET last_counter=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                        (matched, *self.scope.key(), row["enrollment_id"]),
                    )
                if row["prior_session_hash"]:
                    connection.execute(
                        "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s AND session_hash=%s",
                        (*self.scope.key(), row["prior_session_hash"]),
                    )
                token = secrets.token_urlsafe(32)
                authority = "recovery_only" if recovery else "authenticated"
                expires = now + timedelta(seconds=SESSION_SECONDS)
                sensitive = (
                    None
                    if recovery
                    else min(
                        now + timedelta(seconds=CHALLENGE_SECONDS),
                        row["password_at"] + timedelta(seconds=CHALLENGE_SECONDS),
                    )
                )
                connection.execute(
                    """INSERT INTO aep.local_sessions(deployment_id,environment_id,session_hash,operator_id,enrollment_id,account_revision,recovery_generation,authority,created_at,expires_at,idle_expires_at,password_at,totp_at,sensitive_until)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        *self.scope.key(),
                        self._hash("session", token),
                        account["operator_id"],
                        row["enrollment_id"],
                        account["revision"],
                        self.scope.recovery_generation,
                        authority,
                        now,
                        expires,
                        now + timedelta(seconds=IDLE_SECONDS),
                        row["password_at"],
                        None if recovery else now,
                        sensitive,
                    ),
                )
                connection.execute(
                    "UPDATE aep.local_challenges SET stage=%s WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
                    (
                        "recovery_only" if recovery else "complete",
                        *self.scope.key(),
                        row["challenge_id"],
                    ),
                )
                self._event(
                    connection,
                    anchor,
                    "session.recovery" if recovery else "session.login",
                    account["operator_id"],
                    denial=recovery,
                    counter=None if recovery else matched,
                    slot=matched if recovery else None,
                )
                result = SessionMaterial(token, authority, expires)
            self._settle(connection, anchor, attempt, valid)
            require(self._now(connection) < row["original_deadline"])
        require(result is not None)
        return result

    def current_session(self, token, *, sensitive=False):
        """Private observations only; no public SessionView/cookie or admin permission."""
        require(type(sensitive) is bool)
        with self._transaction() as (connection, _):
            session, account = self._session(connection, token, authenticated=sensitive)
            original_deadline = min(session["expires_at"], session["idle_expires_at"])
            now = self._now(connection)
            require(now < original_deadline)
            if sensitive:
                require(
                    session["sensitive_until"] is not None
                    and now < session["sensitive_until"]
                    and session["password_at"] is not None
                    and session["totp_at"] is not None
                )
                original_deadline = min(original_deadline, session["sensitive_until"])
            connection.execute(
                "UPDATE aep.local_sessions SET idle_expires_at=%s WHERE deployment_id=%s AND environment_id=%s AND session_hash=%s",
                (
                    min(session["expires_at"], now + timedelta(seconds=IDLE_SECONDS)),
                    *self.scope.key(),
                    session["session_hash"],
                ),
            )
            require(self._now(connection) < original_deadline)
            return {
                "operator_id": account["operator_id"],
                "authority": session["authority"],
                "revision": account["revision"],
                "expires_at": session["expires_at"].isoformat(),
            }
