"""Finite runtime authentication SQL algorithms, without keys or connection owners."""

from __future__ import annotations

import hmac
import re
import uuid
from datetime import timedelta
from hashlib import sha256

from psycopg import sql

from ai_support import local_factors as factors
from ai_support.contracts import canonical_json

from .common import AUTH_COLUMNS, CapacityRefused, PlatformPrimitives
from .inputs import (
    CHALLENGE_SECONDS,
    IDLE_SECONDS,
    MAX_CHALLENGES,
    SESSION_SECONDS,
    RuntimeScope,
    require,
    text,
)

DATA_BYTES = 16_384
RESULT_BYTES = 16_384
ACTION_FIELDS = {
    "challenge": {"browser_hmac", "purpose", "prior_session_hmac"},
    "password_begin": {"challenge_id", "browser_hmac", "username", "account_hmac", "ip_hmac"},
    "password_finish": {"challenge_id", "browser_hmac", "attempt_id", "matches"},
    "not_started": {"challenge_id", "browser_hmac", "attempt_id"},
    "factor_begin": {"challenge_id", "browser_hmac", "ip_hmac", "recovery"},
    "factor_finish": {
        "challenge_id",
        "browser_hmac",
        "attempt_id",
        "enrollment_id",
        "recovery",
        "matched_slot",
        "seed_hex",
        "totp",
        "seed_hmac",
        "secret_uid",
        "session_hmac",
    },
    "current_session": {"session_hmac", "sensitive"},
}


def validate_action(action, data):
    require(type(action) is str and action in ACTION_FIELDS)
    require(type(data) is dict and set(data) == ACTION_FIELDS[action])
    require(len(canonical_json(data)) <= DATA_BYTES)
    for name in ("challenge_id", "attempt_id", "username", "enrollment_id"):
        if name in data:
            text(data[name])
    for name in ("browser_hmac", "account_hmac", "ip_hmac", "session_hmac"):
        if name in data:
            require(type(data[name]) is str and re.fullmatch(r"[a-f0-9]{64}", data[name]))
    for name in ("matches", "recovery", "sensitive"):
        if name in data:
            require(type(data[name]) is bool)
    if action == "challenge":
        require(data["purpose"] in {"login", "sensitive"})
        prior = data["prior_session_hmac"]
        require((prior is not None) == (data["purpose"] == "sensitive"))
        if prior is not None:
            require(type(prior) is str and re.fullmatch(r"[a-f0-9]{64}", prior))
    if action == "factor_finish":
        if data["recovery"]:
            slot = data["matched_slot"]
            require(slot is None or (type(slot) is int and 0 <= slot < 10))
            require(
                all(data[name] is None for name in ("seed_hex", "totp", "seed_hmac", "secret_uid"))
            )
        else:
            require(data["matched_slot"] is None)
            for name in ("seed_hex", "seed_hmac"):
                require(type(data[name]) is str and re.fullmatch(r"[a-f0-9]{64}", data[name]))
            require(type(data["totp"]) is str and re.fullmatch(r"[0-9]{6}", data["totp"]))
            text(data["secret_uid"])
    return data


class RuntimeAuthenticationTransactions(PlatformPrimitives):
    """Each action runs in its caller's original-checked runtime transaction."""

    def __init__(self, payload):
        origin = payload["origin"]
        identity, target = origin["identity"], origin["original_target"]
        self.scope = RuntimeScope(
            identity["deployment_id"],
            identity["environment_id"],
            identity["recovery_generation"],
            origin["profile_sha256"],
            target["control_namespace"]["name"],
        )
        self.custody_binding = sha256(
            canonical_json([target["api_origin"], self.scope.namespace])
        ).hexdigest()
        self._actor = payload["binding"]["runtime_role"]

    def execute(self, connection, anchor, action, data):
        validate_action(action, data)
        return getattr(self, action)(connection, anchor, **data)

    def _row(self, connection, table, key, value):
        require(table in AUTH_COLUMNS and (key is None or key in AUTH_COLUMNS[table]))
        query = sql.SQL("SELECT {} FROM {} WHERE deployment_id=%s AND environment_id=%s").format(
            sql.SQL(",").join(map(sql.Identifier, AUTH_COLUMNS[table])),
            sql.Identifier("aep", table),
        )
        parameters = self.scope.key()
        if key is not None:
            query += sql.SQL(" AND {}=%s").format(sql.Identifier(key))
            parameters += (value,)
        # The platform lock serializes the read-only account table too.
        if table != "local_operators":
            query += sql.SQL(" FOR UPDATE")
        return connection.execute(query, parameters).fetchone()

    def _session(self, connection, session_hmac, *, authenticated=False):
        session = self._row(connection, "local_sessions", "session_hash", session_hmac)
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

    def challenge(self, connection, anchor, *, browser_hmac, purpose, prior_session_hmac):
        now = self._now(connection)
        count = connection.execute(
            """SELECT count(*) AS count FROM aep.local_challenges c WHERE deployment_id=%s AND environment_id=%s AND
            ((expires_at>%s AND stage NOT IN ('complete','recovery_only')) OR EXISTS(SELECT 1 FROM aep.local_attempts a WHERE a.deployment_id=c.deployment_id AND a.environment_id=c.environment_id AND a.transaction_id=c.challenge_id AND a.status='pending'))""",
            (*self.scope.key(), now),
        ).fetchone()["count"]
        require(count < MAX_CHALLENGES)
        if purpose == "sensitive":
            session, _ = self._session(connection, prior_session_hmac, authenticated=True)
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
                browser_hmac,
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

    def _challenge(self, connection, identity, browser_hmac, stage):
        row = self._row(connection, "local_challenges", "challenge_id", identity)
        require(
            row is not None
            and row["stage"] in (("unbound", "password") if stage == "password" else (stage,))
            and self._now(connection) < row["expires_at"]
            and row["recovery_generation"] == self.scope.recovery_generation
            and hmac.compare_digest(row["browser_hash"], browser_hmac)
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

    def password_begin(
        self, connection, anchor, *, challenge_id, browser_hmac, username, account_hmac, ip_hmac
    ):
        refusal = False
        row, account = self._challenge(connection, challenge_id, browser_hmac, "password")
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
                account_key=account_hmac,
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
            require(hmac.compare_digest(row["account_key"], account_hmac))
        # Commit the username binding after a known refusal. Only bucket work
        # rolls back to the savepoint; a refusal is a completed protocol reply.
        if not refusal:
            try:
                with connection.transaction():
                    attempt = self._reserve(
                        connection, challenge_id, row["account_key"], "password", ip_hmac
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
            return {"reserved": False}
        return {
            "reserved": True,
            "attempt_id": attempt,
            "password_phc": enrollment["password_phc"] if enrollment else None,
            "expires_at": row["expires_at"].isoformat(),
        }

    def _enrollment(self, connection, row):
        enrollment = (
            self._row(connection, "local_enrollments", "enrollment_id", row["enrollment_id"])
            if row["enrollment_id"]
            else None
        )
        require(
            enrollment is not None
            and enrollment["state"] == "confirmed"
            and enrollment["operator_id"] == row["operator_id"]
            and enrollment["recovery_generation"] == self.scope.recovery_generation
            and enrollment["profile_sha256"] == self.scope.profile_sha256
            and enrollment["custody_binding"] == self.custody_binding
        )
        return enrollment

    def _attempt(self, connection, row, attempt_id, kind):
        attempt = self._row(connection, "local_attempts", "attempt_id", attempt_id)
        require(
            attempt is not None
            and attempt["status"] == "pending"
            and attempt["transaction_id"] == row["challenge_id"]
            and attempt["account_key"] == row["account_key"]
            and attempt["kind"] == kind
        )

    def password_finish(
        self, connection, anchor, *, challenge_id, browser_hmac, attempt_id, matches
    ):
        row, account = self._challenge(connection, challenge_id, browser_hmac, "password")
        self._attempt(connection, row, attempt_id, "password")
        enrollment = (
            self._row(connection, "local_enrollments", "enrollment_id", row["enrollment_id"])
            if row["enrollment_id"]
            else None
        )
        accepted = bool(
            matches
            and account
            and account["enabled"]
            and enrollment
            and enrollment["operator_id"] == row["operator_id"]
            and enrollment["state"] == "confirmed"
            and enrollment["recovery_generation"] == self.scope.recovery_generation
            and enrollment["profile_sha256"] == self.scope.profile_sha256
            and enrollment["custody_binding"] == self.custody_binding
        )
        if accepted:
            connection.execute(
                "UPDATE aep.local_challenges SET stage='mfa',password_at=%s WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
                (self._now(connection), *self.scope.key(), challenge_id),
            )
        self._settle(connection, anchor, attempt_id, accepted)
        require(self._now(connection) < row["original_deadline"])
        return {"accepted": accepted}

    def not_started(self, connection, anchor, *, challenge_id, browser_hmac, attempt_id):
        # Denial-only cleanup cannot grant authority. A definitely unstarted
        # attempt remains settleable after challenge expiry/advancement or an
        # account revision change; pending reservations never age out by time.
        row = self._row(connection, "local_challenges", "challenge_id", challenge_id)
        require(
            row is not None
            and row["recovery_generation"] == self.scope.recovery_generation
            and hmac.compare_digest(row["browser_hash"], browser_hmac)
        )
        self._attempt(connection, row, attempt_id, "password")
        self._settle(connection, anchor, attempt_id, False)
        return {"state": "failed"}

    def factor_begin(self, connection, anchor, *, challenge_id, browser_hmac, ip_hmac, recovery):
        row, account = self._challenge(connection, challenge_id, browser_hmac, "mfa")
        require(account is not None and account["enabled"])
        enrollment = self._enrollment(connection, row)
        attempt = self._reserve(
            connection, challenge_id, row["account_key"], "recovery" if recovery else "mfa", ip_hmac
        )
        require(self._now(connection) < row["original_deadline"])
        result = {"attempt_id": attempt, "enrollment_id": row["enrollment_id"]}
        if recovery:
            result["recovery_verifiers"] = enrollment["recovery_verifiers"]
        else:
            result.update(
                {name: enrollment[name] for name in ("secret_name", "secret_uid", "seed_hmac")}
            )
        return result

    def factor_finish(
        self,
        connection,
        anchor,
        *,
        challenge_id,
        browser_hmac,
        attempt_id,
        enrollment_id,
        recovery,
        matched_slot,
        seed_hex,
        totp,
        seed_hmac,
        secret_uid,
        session_hmac,
    ):
        result = {"accepted": False}
        row, account = self._challenge(connection, challenge_id, browser_hmac, "mfa")
        require(
            account is not None and account["enabled"] and row["enrollment_id"] == enrollment_id
        )
        enrollment = self._enrollment(connection, row)
        self._attempt(connection, row, attempt_id, "recovery" if recovery else "mfa")
        if not recovery:
            require(
                enrollment["secret_uid"] == secret_uid
                and hmac.compare_digest(enrollment["seed_hmac"], seed_hmac)
            )
        matched = matched_slot
        now = self._now(connection)
        if recovery:
            valid = matched is not None and matched not in enrollment["consumed_slots"]
        else:
            seed = factors.TOTPSeed(bytes.fromhex(seed_hex))
            try:
                matched = factors.match_totp(
                    seed, totp, int(now.timestamp()), enrollment["last_counter"]
                )
            finally:
                seed.release()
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
                    session_hmac,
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
            result = {"accepted": True, "authority": authority, "expires_at": expires.isoformat()}
        self._settle(connection, anchor, attempt_id, valid)
        require(self._now(connection) < row["original_deadline"])
        return result

    def current_session(self, connection, anchor, *, session_hmac, sensitive):
        """Refresh private session observation; no public cookie/admin permission."""
        session, account = self._session(connection, session_hmac, authenticated=sensitive)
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
