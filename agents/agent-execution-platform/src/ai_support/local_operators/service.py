"""One protected operator action under concrete authenticated original custody."""

from __future__ import annotations

import base64
import hmac
import secrets
import uuid
from pathlib import Path

from ai_support import local_factors as factors

from .common import ArgonNotStarted
from .inputs import bootstrap, disclose, output_preflight, require, revision, text


class LocalOperators:
    def __init__(self, owner):
        from ai_support.deployment_control.installation_local_operators import _OperatorOwner

        require(type(owner) is _OperatorOwner)
        owner.local()
        self._owner = owner
        self.scope, self.custody = owner.scope, owner.custody

    def __repr__(self):
        return "<PrivateLocalOperators>"

    def _hash(self, purpose, value):
        self._owner.local()
        return self._owner.key.bind(purpose, value)

    async def status(self, enrollment_id):
        self._owner.begin_action()
        return await self._owner.call("status", enrollment_id=text(enrollment_id))

    async def prepare(
        self, username, password, output: Path, *, operator_id=None, expected_revision=None
    ):
        self._owner.begin_action()
        username = text(username)
        factors._password_bytes(password, enrollment=True)
        output_preflight(output)
        require((operator_id is None) == (expected_revision is None))
        anchor = await self._owner.call("platform_probe")
        initial = not anchor["completed_enrollment"] and operator_id is None
        grant = None
        if initial:
            ref = self._owner.profile["spec"]["human_access"]["bootstrap_secret_ref"]
            require(type(ref) is dict and ref["namespace_ref"] == "control")
            async with self.custody.observe(ref["secret_name"], ref["key"]) as material:
                parsed = bootstrap(material.reveal(), self.scope)
                grant = {
                    "bootstrap_id": parsed["bootstrap_id"],
                    "secret_uid": material.uid,
                    "expires_at": parsed["expires_at"],
                    "grant_hmac": self._hash("bootstrap", parsed["enrollment_grant"]),
                }
        enrollment_id = uuid.uuid4().hex
        kind = "replacement" if operator_id is not None else "initial" if initial else "additional"
        if operator_id is None:
            operator_id, expected_revision = uuid.uuid4().hex, 1
        else:
            text(operator_id)
            revision(expected_revision)
        await self._owner.call(
            "prepare_reserve",
            enrollment_id=enrollment_id,
            operator_id=operator_id,
            username=username,
            expected_revision=expected_revision,
            kind=kind,
            bootstrap=grant,
        )
        # A failed or cancelled factor never refunds the committed bootstrap claim.
        verifier = await self._owner.factor(factors.create_password_verifier, password)
        seed = factors.generate_totp_seed()
        codes = ()
        try:
            codes, verifiers = factors.generate_recovery_set()
            nonce = secrets.token_hex(32)
            seed_hmac = self._hash("seed:" + enrollment_id, seed.reveal().hex())
            await self._owner.call(
                "factor_stage",
                enrollment_id=enrollment_id,
                password_phc=verifier.storage_value(),
                recovery_verifiers=[value.storage_record() for value in verifiers],
                nonce_hmac=self._hash("output:" + enrollment_id, nonce),
                seed_hmac=seed_hmac,
            )
            # Only this acknowledged unknown transition permits this one POST.
            # The concrete HTTP request hook refreshes custody at the actual send.
            async with self.custody.observe(
                "aep-local-" + enrollment_id, "totp_seed", create=seed.reveal()
            ) as material:
                require(hmac.compare_digest(material.reveal(), seed.reveal()))
                await self._owner.call(
                    "custody_commit",
                    enrollment_id=enrollment_id,
                    seed_hmac=seed_hmac,
                    secret_uid=material.uid,
                )
            row = await self._owner.call("disclosure_claim", enrollment_id=enrollment_id)
            await self._owner.fresh()
            self._owner.local()
            disclose(
                output,
                {
                    "format": "aep.local-enrollment.v1",
                    "enrollment_id": enrollment_id,
                    "operator_id": row["operator_id"],
                    "deployment_id": self.scope.deployment_id,
                    "environment_id": self.scope.environment_id,
                    "username": row["username"],
                    "expires_at": row["expires_at"],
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
            return await self._owner.call("status", enrollment_id=enrollment_id)
        finally:
            seed.release()
            for code in codes:
                code.release()

    async def reconcile(self, enrollment_id):
        self._owner.begin_action()
        enrollment_id = text(enrollment_id)
        row = await self._owner.call(
            "enrollment_inspect", enrollment_id=enrollment_id, purpose="reconcile"
        )
        async with self.custody.observe(row["secret_name"], "totp_seed") as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + enrollment_id, material.reveal().hex()), row["seed_hmac"]
                )
            )
            await self._owner.call(
                "custody_commit",
                enrollment_id=enrollment_id,
                seed_hmac=row["seed_hmac"],
                secret_uid=material.uid,
            )
        # GET-only reconciliation never reconstructs codes/nonce or claims disclosure.
        return await self._owner.call("status", enrollment_id=enrollment_id)

    async def abandon(self, enrollment_id):
        self._owner.begin_action()
        return await self._owner.call("abandon", enrollment_id=text(enrollment_id))

    async def confirm(self, enrollment_id, password, totp, nonce, *, expected_revision):
        self._owner.begin_action()
        enrollment_id = text(enrollment_id)
        revision(expected_revision)
        factors._password_bytes(password, enrollment=False)
        require(type(totp) is str and len(totp) == 6 and totp.isascii() and totp.isdigit())
        require(type(nonce) is str and len(nonce) == 64)
        identity = await self._owner.call(
            "enrollment_inspect", enrollment_id=enrollment_id, purpose="confirm"
        )
        require(identity["revision"] == expected_revision)
        row = await self._owner.call(
            "confirmation_reserve",
            enrollment_id=enrollment_id,
            expected_revision=expected_revision,
            username=identity["username"],
            operator_id=identity["operator_id"],
            account_hmac=self._hash("account", identity["username"]),
        )
        try:
            valid = await self._owner.factor(
                factors.verify_password, password, factors.PasswordVerifier(row["password_phc"])
            )
        except ArgonNotStarted:
            await self._owner.call(
                "factor_not_started", enrollment_id=enrollment_id, attempt_id=row["attempt_id"]
            )
            raise
        valid = valid and hmac.compare_digest(
            self._hash("output:" + enrollment_id, nonce), row["nonce_sha256"]
        )
        async with self.custody.observe(
            row["secret_name"], "totp_seed", expected_uid=row["secret_uid"]
        ) as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + enrollment_id, material.reveal().hex()), row["seed_hmac"]
                )
            )
            outcome = await self._owner.call(
                "confirmation_complete",
                enrollment_id=enrollment_id,
                attempt_id=row["attempt_id"],
                expected_revision=expected_revision,
                secret_uid=row["secret_uid"],
                seed_hmac=row["seed_hmac"],
                password_nonce_valid=valid,
                totp=totp,
                seed_hex=material.reveal().hex(),
            )
        # Denial was already settled and committed by the transaction child.
        require(outcome["confirmed"])
        return await self._owner.call("status", enrollment_id=enrollment_id)

    async def disable(self, operator_id, *, expected_revision):
        self._owner.begin_action()
        return await self._owner.call(
            "disable", operator_id=text(operator_id), expected_revision=revision(expected_revision)
        )
