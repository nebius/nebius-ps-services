"""One authentication action under retained original runtime and key custody."""

from __future__ import annotations

import hmac
import ipaddress
import secrets
from datetime import datetime

from ai_support import local_factors as factors

from .common import ArgonNotStarted, SessionMaterial
from .inputs import LocalOperatorError, require, text


class LocalAuthentication:
    def __init__(self, owner):
        from ai_support.deployment_control.runtime_authentication import _AuthenticationOwner

        require(type(owner) is _AuthenticationOwner)
        owner.local()
        self._owner = owner
        self.scope, self.custody = owner.scope, owner.custody

    def __repr__(self):
        return "<PrivateLocalAuthentication>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Authentication owners cannot be serialized")

    def _hash(self, purpose, value):
        self._owner.local()
        return self._owner.key.bind(purpose, value)

    def _ip(self, value):
        # Only private trusted transport context supplies this input.
        require(type(value) is str)
        try:
            address = ipaddress.ip_address(value).compressed
        except ValueError:
            raise LocalOperatorError("Trusted ingress context rejected") from None
        return self._hash("ip", address)

    async def challenge(self, browser, *, purpose="login", prior_session=None):
        self._owner.begin_action()
        require(purpose in ("login", "sensitive"))
        require((prior_session is not None) == (purpose == "sensitive"))
        return await self._owner.call(
            "challenge",
            browser_hmac=self._hash("browser", text(browser, 256)),
            purpose=purpose,
            prior_session_hmac=None
            if prior_session is None
            else self._hash("session", text(prior_session, 256)),
        )

    async def password(self, challenge_id, browser, username, password, *, trusted_ip):
        self._owner.begin_action()
        username = text(username)
        factors._password_bytes(password, enrollment=False)
        challenge_id = text(challenge_id)
        browser_hmac = self._hash("browser", text(browser, 256))
        begin = await self._owner.call(
            "password_begin",
            challenge_id=challenge_id,
            browser_hmac=browser_hmac,
            username=username,
            account_hmac=self._hash("account", username),
            ip_hmac=self._ip(trusted_ip),
        )
        require(begin["reserved"])
        continuation = dict(
            challenge_id=challenge_id, browser_hmac=browser_hmac, attempt_id=begin["attempt_id"]
        )
        try:
            # Every admitted password performs the same dummy-generation step,
            # including a known account; no cache survives an action lifetime.
            dummy = await self._owner.factor(
                factors.create_password_verifier, secrets.token_hex(32)
            )
            verifier = (
                factors.PasswordVerifier(begin["password_phc"]) if begin["password_phc"] else dummy
            )
            matches = await self._owner.factor(factors.verify_password, password, verifier)
        except ArgonNotStarted:
            # Only a definite executor refusal may settle this reservation.
            await self._owner.call("not_started", **continuation)
            raise
        result = await self._owner.call("password_finish", **continuation, matches=matches)
        require(result["accepted"])
        return {
            "challenge_id": challenge_id,
            "stage": "mfa_required",
            "expires_at": begin["expires_at"],
        }

    async def second_factor(self, challenge_id, browser, value, *, trusted_ip, recovery=False):
        self._owner.begin_action()
        require(type(recovery) is bool)
        if recovery:
            factors._recovery_bytes(value)
        else:
            require(type(value) is str and len(value) == 6 and value.isascii() and value.isdigit())
        challenge_id = text(challenge_id)
        browser_hmac = self._hash("browser", text(browser, 256))
        begin = await self._owner.call(
            "factor_begin",
            challenge_id=challenge_id,
            browser_hmac=browser_hmac,
            ip_hmac=self._ip(trusted_ip),
            recovery=recovery,
        )
        continuation = dict(
            challenge_id=challenge_id,
            browser_hmac=browser_hmac,
            attempt_id=begin["attempt_id"],
            enrollment_id=begin["enrollment_id"],
            recovery=recovery,
        )
        if recovery:
            verifiers = [
                factors.RecoveryVerifier(**record) for record in begin["recovery_verifiers"]
            ]
            self._owner.local()
            matched = factors.match_recovery(value, verifiers)
            self._owner.local()
            return await self._finish_factor(
                continuation,
                matched_slot=matched,
                seed_hex=None,
                totp=None,
                seed_hmac=None,
                secret_uid=None,
            )
        async with self.custody.observe(
            begin["secret_name"], "totp_seed", expected_uid=begin["secret_uid"]
        ) as material:
            require(
                hmac.compare_digest(
                    self._hash("seed:" + begin["enrollment_id"], material.reveal().hex()),
                    begin["seed_hmac"],
                )
            )
            return await self._finish_factor(
                continuation,
                matched_slot=None,
                seed_hex=material.reveal().hex(),
                totp=value,
                seed_hmac=begin["seed_hmac"],
                secret_uid=begin["secret_uid"],
            )

    async def _finish_factor(self, continuation, **factor):
        # The token stays in the parent; only its original-key binding enters SQL.
        token = secrets.token_urlsafe(32)
        result = await self._owner.call(
            "factor_finish",
            **continuation,
            **factor,
            session_hmac=self._hash("session", token),
        )
        require(result["accepted"])
        self._owner.local()
        return SessionMaterial(
            token, result["authority"], datetime.fromisoformat(result["expires_at"])
        )

    async def current_session(self, token, *, sensitive=False):
        """Private idle-expiry refresh; no public SessionView or admin permission."""
        self._owner.begin_action()
        require(type(sensitive) is bool)
        return await self._owner.call(
            "current_session",
            session_hmac=self._hash("session", text(token, 256)),
            sensitive=sensitive,
        )
