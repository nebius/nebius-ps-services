"""Fixed protected-operator transactions; the lifecycle owns their admission.

This module performs no network custody, factor generation or disclosure. It
receives structural inputs from the fixed child, never an authority receipt.
"""

from __future__ import annotations

import re
from datetime import timedelta

from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support import local_factors as factors
from ai_support.contracts import canonical_json

from .common import PlatformPrimitives
from .inputs import (
    BOOTSTRAP_SECONDS,
    CHALLENGE_SECONDS,
    MAX_REVISION,
    RuntimeScope,
    require,
    revision,
    text,
    timestamp,
)

ACTION_FIELDS = {
    "platform_probe": set(),
    "prepare_reserve": {
        "enrollment_id",
        "operator_id",
        "username",
        "expected_revision",
        "kind",
        "bootstrap",
    },
    "factor_stage": {
        "enrollment_id",
        "password_phc",
        "recovery_verifiers",
        "nonce_hmac",
        "seed_hmac",
    },
    "custody_commit": {"enrollment_id", "seed_hmac", "secret_uid"},
    "disclosure_claim": {"enrollment_id"},
    "enrollment_inspect": {"enrollment_id", "purpose"},
    "status": {"enrollment_id"},
    "confirmation_reserve": {
        "enrollment_id",
        "expected_revision",
        "username",
        "operator_id",
        "account_hmac",
    },
    "confirmation_complete": {
        "enrollment_id",
        "attempt_id",
        "expected_revision",
        "secret_uid",
        "seed_hmac",
        "password_nonce_valid",
        "totp",
        "seed_hex",
    },
    "factor_not_started": {"enrollment_id", "attempt_id"},
    "abandon": {"enrollment_id"},
    "disable": {"operator_id", "expected_revision"},
}
DATA_BYTES = 16_384
RESULT_BYTES = 16_384


def validate_action(action, data):
    require(type(action) is str and action in ACTION_FIELDS)
    require(type(data) is dict and set(data) == ACTION_FIELDS[action])
    require(len(canonical_json(data)) <= DATA_BYTES)
    for name in ("enrollment_id", "operator_id", "attempt_id", "username", "secret_uid"):
        if name in data:
            text(data[name])
    for name in ("nonce_hmac", "seed_hmac", "account_hmac", "seed_hex"):
        if name in data:
            require(type(data[name]) is str and re.fullmatch(r"[a-f0-9]{64}", data[name]))
    if "expected_revision" in data:
        revision(data["expected_revision"])
    if action == "prepare_reserve":
        require(data["kind"] in {"initial", "additional", "replacement"})
        grant = data["bootstrap"]
        require((grant is not None) == (data["kind"] == "initial"))
        if grant is not None:
            require(
                type(grant) is dict
                and set(grant) == {"bootstrap_id", "secret_uid", "expires_at", "grant_hmac"}
            )
            text(grant["bootstrap_id"])
            text(grant["secret_uid"])
            timestamp(grant["expires_at"])
            require(
                type(grant["grant_hmac"]) is str
                and re.fullmatch(r"[a-f0-9]{64}", grant["grant_hmac"])
            )
    if action == "factor_stage":
        factors.PasswordVerifier(data["password_phc"])
        values = data["recovery_verifiers"]
        require(type(values) is list and len(values) == 10)
        for index, value in enumerate(values):
            require(type(value) is dict and set(value) == {"slot_id", "salt", "digest"})
            require(value["slot_id"] == index)
            factors.RecoveryVerifier(**value)
    if action == "enrollment_inspect":
        require(data["purpose"] in {"reconcile", "confirm"})
    if action == "confirmation_complete":
        require(type(data["password_nonce_valid"]) is bool)
        require(type(data["totp"]) is str and re.fullmatch(r"[0-9]{6}", data["totp"]))
    return data


class OperatorTransactions(PlatformPrimitives):
    """One transaction's algorithm, with no key or connection factory."""

    def __init__(self, payload):
        origin = payload["origin"]
        identity = origin["identity"]
        target = origin["original_target"]
        self.scope = RuntimeScope(
            identity["deployment_id"],
            identity["environment_id"],
            identity["recovery_generation"],
            origin["profile_sha256"],
            target["control_namespace"]["name"],
        )
        from hashlib import sha256

        self.custody_binding = sha256(
            canonical_json([target["api_origin"], self.scope.namespace])
        ).hexdigest()
        self._actor = payload["binding"]["migration_role"]

    def _row(self, connection, table, key, value):
        return connection.execute(
            sql.SQL(
                "SELECT * FROM aep.{} WHERE deployment_id=%s AND environment_id=%s AND {}=%s FOR UPDATE"
            ).format(sql.Identifier(table), sql.Identifier(key)),
            (*self.scope.key(), value),
        ).fetchone()

    def _enrollment(self, connection, enrollment_id, *, live=True):
        row = self._row(connection, "local_enrollments", "enrollment_id", enrollment_id)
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
        require(row["custody_binding"] == self.custody_binding)
        return row, account

    def status(self, connection, anchor, data):
        row, account = self._enrollment(connection, data["enrollment_id"], live=False)
        return {
            "enrollment_id": row["enrollment_id"],
            "operator_id": account["operator_id"],
            "state": row["state"],
            "revision": account["revision"],
            "disclosure_claimed": row["disclosure_claimed"],
            "external_acknowledgment": "pending",
        }

    def platform_probe(self, connection, anchor, data):
        return {"completed_enrollment": anchor["completed_enrollment"]}

    def prepare_reserve(self, connection, anchor, data):
        now = self._now(connection)
        kind, grant = data["kind"], data["bootstrap"]
        if kind != "replacement":
            require((kind == "initial") == (not anchor["completed_enrollment"]))
            require(data["expected_revision"] == 1)
            connection.execute(
                "INSERT INTO aep.local_operators(deployment_id,environment_id,operator_id,username,revision) VALUES(%s,%s,%s,%s,1)",
                (*self.scope.key(), data["operator_id"], data["username"]),
            )
        else:
            account = self._row(connection, "local_operators", "operator_id", data["operator_id"])
            require(
                account is not None
                and account["username"] == data["username"]
                and account["revision"] == data["expected_revision"]
            )
        expiry = now + timedelta(seconds=CHALLENGE_SECONDS)
        if grant is not None:
            limit = timestamp(grant["expires_at"])
            require(0 < (limit - now).total_seconds() <= BOOTSTRAP_SECONDS)
            expiry = min(expiry, limit)
        connection.execute(
            """INSERT INTO aep.local_enrollments(deployment_id,environment_id,enrollment_id,operator_id,kind,expected_revision,state,recovery_generation,created_at,expires_at,bootstrap_id,bootstrap_uid,grant_sha256,secret_name,custody_binding,profile_sha256)
            VALUES(%s,%s,%s,%s,%s,%s,'prepared',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *self.scope.key(),
                data["enrollment_id"],
                data["operator_id"],
                kind,
                data["expected_revision"],
                self.scope.recovery_generation,
                now,
                expiry,
                grant["bootstrap_id"] if grant else None,
                grant["secret_uid"] if grant else None,
                grant["grant_hmac"] if grant else None,
                "aep-local-" + data["enrollment_id"],
                self.custody_binding,
                self.scope.profile_sha256,
            ),
        )
        self._event(connection, anchor, "enrollment.prepare", data["enrollment_id"])
        return {
            "enrollment_id": data["enrollment_id"],
            "operator_id": data["operator_id"],
            "kind": kind,
            "revision": data["expected_revision"],
            "expires_at": expiry.isoformat(),
        }

    def factor_stage(self, connection, anchor, data):
        row, _ = self._enrollment(connection, data["enrollment_id"])
        require(row["state"] == "prepared")
        connection.execute(
            """UPDATE aep.local_enrollments SET state='unknown',password_phc=%s,recovery_verifiers=%s,nonce_sha256=%s,seed_hmac=%s
            WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s""",
            (
                data["password_phc"],
                Jsonb(data["recovery_verifiers"]),
                data["nonce_hmac"],
                data["seed_hmac"],
                *self.scope.key(),
                data["enrollment_id"],
            ),
        )
        return {"state": "unknown"}

    def custody_commit(self, connection, anchor, data):
        row, _ = self._enrollment(connection, data["enrollment_id"])
        require(row["state"] == "unknown" and row["seed_hmac"] == data["seed_hmac"])
        connection.execute(
            "UPDATE aep.local_enrollments SET state='custodied',secret_uid=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
            (data["secret_uid"], *self.scope.key(), data["enrollment_id"]),
        )
        self._event(connection, anchor, "enrollment.custody", data["enrollment_id"])
        return {"state": "custodied"}

    def disclosure_claim(self, connection, anchor, data):
        row, account = self._enrollment(connection, data["enrollment_id"])
        require(row["state"] == "custodied" and not row["disclosure_claimed"])
        connection.execute(
            "UPDATE aep.local_enrollments SET disclosure_claimed=true WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
            (*self.scope.key(), data["enrollment_id"]),
        )
        self._event(connection, anchor, "enrollment.disclosure_claim", data["enrollment_id"])
        return {
            "enrollment_id": row["enrollment_id"],
            "operator_id": account["operator_id"],
            "username": account["username"],
            "expires_at": row["expires_at"].isoformat(),
        }

    def enrollment_inspect(self, connection, anchor, data):
        row, account = self._enrollment(connection, data["enrollment_id"])
        if data["purpose"] == "reconcile":
            require(row["state"] == "unknown")
            return {"secret_name": row["secret_name"], "seed_hmac": row["seed_hmac"]}
        require(row["state"] == "custodied" and row["disclosure_claimed"])
        return {
            "operator_id": account["operator_id"],
            "username": account["username"],
            "revision": account["revision"],
        }

    def confirmation_reserve(self, connection, anchor, data):
        row, account = self._enrollment(connection, data["enrollment_id"])
        require(
            row["state"] == "custodied"
            and row["disclosure_claimed"]
            and account["revision"] == data["expected_revision"]
            and account["operator_id"] == data["operator_id"]
            and account["username"] == data["username"]
            and (row["kind"] != "initial" or not anchor["completed_enrollment"])
        )
        attempt = self._reserve(connection, data["enrollment_id"], data["account_hmac"], "confirm")
        return {
            "attempt_id": attempt,
            **{
                name: row[name]
                for name in (
                    "password_phc",
                    "nonce_sha256",
                    "seed_hmac",
                    "secret_name",
                    "secret_uid",
                )
            },
        }

    def _attempt(self, connection, data):
        row = self._row(connection, "local_attempts", "attempt_id", data["attempt_id"])
        require(
            row is not None
            and row["transaction_id"] == data["enrollment_id"]
            and row["kind"] == "confirm"
            and row["status"] == "pending"
        )

    def confirmation_complete(self, connection, anchor, data):
        row, account = self._enrollment(connection, data["enrollment_id"])
        require(
            row["state"] == "custodied"
            and row["disclosure_claimed"]
            and row["secret_uid"] == data["secret_uid"]
            and row["seed_hmac"] == data["seed_hmac"]
            and account["revision"] == data["expected_revision"]
            and (row["kind"] != "initial" or not anchor["completed_enrollment"])
        )
        self._attempt(connection, data)
        seed = factors.TOTPSeed(bytes.fromhex(data["seed_hex"]))
        try:
            counter = (
                factors.match_totp(
                    seed, data["totp"], int(self._now(connection).timestamp()), row["last_counter"]
                )
                if data["password_nonce_valid"]
                else None
            )
        finally:
            seed.release()
        if counter is not None:
            require(account["revision"] < MAX_REVISION)
            predecessor = account["active_enrollment"]
            connection.execute(
                "UPDATE aep.local_enrollments SET state='confirmed',last_counter=%s WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
                (counter, *self.scope.key(), data["enrollment_id"]),
            )
            connection.execute(
                "UPDATE aep.local_operators SET enabled=true,active_enrollment=%s,revision=revision+1 WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
                (data["enrollment_id"], *self.scope.key(), account["operator_id"]),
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
                data["enrollment_id"],
                denial=row["kind"] == "replacement",
                predecessor=predecessor,
                counter=counter,
            )
        self._settle(connection, anchor, data["attempt_id"], counter is not None)
        require(self._now(connection) < row["expires_at"])
        return {"confirmed": counter is not None}

    def factor_not_started(self, connection, anchor, data):
        self._attempt(connection, data)
        self._settle(connection, anchor, data["attempt_id"], False)
        return {"state": "failed"}

    def abandon(self, connection, anchor, data):
        row, _ = self._enrollment(connection, data["enrollment_id"], live=False)
        require(row["state"] not in ("confirmed", "abandoned"))
        connection.execute(
            "UPDATE aep.local_enrollments SET state='abandoned' WHERE deployment_id=%s AND environment_id=%s AND enrollment_id=%s",
            (*self.scope.key(), data["enrollment_id"]),
        )
        self._event(connection, anchor, "enrollment.abandon", data["enrollment_id"], denial=True)
        return self.status(connection, anchor, data)

    def disable(self, connection, anchor, data):
        account = self._row(connection, "local_operators", "operator_id", data["operator_id"])
        require(
            account is not None
            and account["enabled"]
            and account["revision"] == data["expected_revision"]
            and data["expected_revision"] < MAX_REVISION
        )
        usable = connection.execute(
            "SELECT count(*) AS count FROM aep.local_operators o JOIN aep.local_enrollments e ON (e.deployment_id,e.environment_id,e.enrollment_id)=(o.deployment_id,o.environment_id,o.active_enrollment) WHERE o.deployment_id=%s AND o.environment_id=%s AND o.enabled AND e.state='confirmed'",
            self.scope.key(),
        ).fetchone()["count"]
        require(usable > 1)
        connection.execute(
            "UPDATE aep.local_operators SET enabled=false,revision=revision+1 WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
            (*self.scope.key(), data["operator_id"]),
        )
        connection.execute(
            "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s AND operator_id=%s",
            (*self.scope.key(), data["operator_id"]),
        )
        self._bump(connection, anchor)
        self._event(connection, anchor, "operator.disable", data["operator_id"], denial=True)
        return {
            "operator_id": data["operator_id"],
            "revision": data["expected_revision"] + 1,
            "state": "disabled",
            "external_acknowledgment": "pending",
        }

    def execute(self, connection, anchor, action, data):
        validate_action(action, data)
        return getattr(self, action)(connection, anchor, data)
