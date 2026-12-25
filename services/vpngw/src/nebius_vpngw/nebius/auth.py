"""Bounded Nebius credential acquisition and identity errors."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import socket
import subprocess
import threading
import typing as t

from nebius.aio.token.token import Bearer, Receiver, Token

from .errors import NebiusCredentialError, nebius_request_error_code
from .policy import CLI_TOKEN_BUDGET_SECONDS as _CLI_TOKEN_BUDGET_SECONDS


class NebiusCLIAuthenticationError(NebiusCredentialError):
    """A redacted failure to obtain credentials from the current CLI profile."""


def error_chain_has_cli_authentication_failure(error: BaseException) -> bool:
    """Match only explicit causes owned by the bounded CLI credential source."""

    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, NebiusCLIAuthenticationError):
            return True
        current = current.__cause__
    return False


class _NebiusCLIAccessTokenReceiver(Receiver):
    def __init__(self, parent: NebiusCLIAccessTokenCredentials) -> None:
        super().__init__()
        self._parent = parent
        self._attempt = 0
        self._latest = None

    async def _fetch(
        self,
        timeout: float | None = None,
        options: dict[str, str] | None = None,
    ) -> Token:
        del options
        self._attempt += 1
        stale_token = self._latest if self._attempt > 1 else None
        return await self._parent.fetch_token(
            timeout=timeout,
            force_refresh=self._attempt > 1,
            stale_token=stale_token,
        )

    def can_retry(
        self,
        err: Exception,
        options: dict[str, str] | None = None,
    ) -> bool:
        del err, options
        return self._attempt < 2


class NebiusCLIAccessTokenCredentials(Bearer):
    """SDK bearer backed by bounded CLI token acquisition.

    ``profile`` is the CLI profile bound when the SDK was built. When it is
    set, every token fetch, including each forced refresh, names that profile
    explicitly, so a later change to the CLI's default profile or to
    ``NEBIUS_PROFILE`` cannot switch the identity behind a live client. When
    it is ``None`` the CLI selects its current profile on each fetch.
    """

    def __init__(self, *, profile: str | None = None) -> None:
        super().__init__()
        if profile is not None and (
            not profile or profile.startswith("-") or re.search(r"\s", profile)
        ):
            raise NebiusCLIAuthenticationError("Nebius CLI profile selection is invalid")
        self._profile = profile
        self._lock = threading.Lock()
        self._cached_token: Token | None = None

    @property
    def name(self) -> str:
        return "nebius-cli-current-profile"

    @property
    def profile(self) -> str | None:
        return self._profile

    def __repr__(self) -> str:
        return f"{type(self).__name__}(profile={self._profile!r})"

    def receiver(self) -> Receiver:
        return _NebiusCLIAccessTokenReceiver(self)

    async def fetch_token(
        self,
        *,
        timeout: float | None,
        force_refresh: bool,
        stale_token: Token | None,
    ) -> Token:
        budget = _CLI_TOKEN_BUDGET_SECONDS
        if timeout is not None and math.isfinite(timeout) and timeout > 0:
            budget = min(timeout, budget)
        budget = max(0.1, budget)

        return await asyncio.to_thread(
            self._fetch_token_locked,
            budget=budget,
            force_refresh=force_refresh,
            stale_token=stale_token,
        )

    def _fetch_token_locked(
        self,
        *,
        budget: float,
        force_refresh: bool,
        stale_token: Token | None,
    ) -> Token:
        with self._lock:
            if not force_refresh and self._cached_token is not None:
                return self._cached_token
            if (
                force_refresh
                and self._cached_token is not None
                and stale_token is not None
                and self._cached_token is not stale_token
            ):
                return self._cached_token

            cli_timeout = max(1, math.floor(max(1.0, budget - 1.0)))
            token = _cli_access_token(
                timeout_seconds=cli_timeout,
                ignore_ambient_token=True,
                no_browser=True,
                process_timeout_seconds=budget,
                profile=self._profile,
            )
            if token is None:
                raise NebiusCLIAuthenticationError(
                    "Nebius CLI could not provide a current access token"
                )
            self._cached_token = Token(token)
            return self._cached_token


def renewable_cli_access_token_credentials(*, profile: str | None = None) -> Bearer:
    """Return the one canonical tokenless-apply credential source.

    ``profile`` binds every later refresh to the profile chosen at build time.
    """

    return NebiusCLIAccessTokenCredentials(profile=profile)


def _parse_access_token(stdout: str) -> str | None:
    token: t.Any = None
    try:
        payload = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        payload = None
    if isinstance(payload, dict):
        token = payload.get("access_token") or payload.get("token")
    elif isinstance(payload, str):
        token = payload
    elif payload is None:
        token = stdout.strip()
    if not isinstance(token, str):
        return None
    token = token.strip()
    if not token or len(token) > 65536 or re.search(r"\s", token):
        return None
    return token


def _cli_access_token(
    *,
    timeout_seconds: int,
    service_account_id: str | None = None,
    ignore_ambient_token: bool = False,
    no_browser: bool = False,
    process_timeout_seconds: float | None = None,
    profile: str | None = None,
) -> str | None:
    command = ["nebius"]
    if profile is not None:
        command.extend(["--profile", profile])
    if service_account_id is not None:
        command.extend(["--impersonate-service-account-id", service_account_id])
    if service_account_id is not None or no_browser:
        command.append("--no-browser")
    command.extend(
        [
            "--format",
            "json",
            "--no-progress",
            "--auth-timeout",
            f"{timeout_seconds}s",
            "--timeout",
            f"{timeout_seconds}s",
            "--retries",
            "1",
            "iam",
            "get-access-token",
        ]
    )
    try:
        cli_environment = None
        if ignore_ambient_token:
            cli_environment = os.environ.copy()
            cli_environment.pop("NEBIUS_IAM_TOKEN", None)
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=(
                process_timeout_seconds
                if process_timeout_seconds is not None
                else timeout_seconds + 5
            ),
            check=False,
            env=cli_environment,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return _parse_access_token(result.stdout)


def get_cli_token() -> str | None:
    """Attempt to read an IAM token from Nebius CLI config via SDK's Config reader.

    Returns a token string if discoverable, else None.
    """
    try:
        from nebius.aio.cli_config import Config  # type: ignore
    except Exception:
        return None

    try:
        cfg = Config(no_parent_id=True)
    except Exception:
        return None

    # Try common attribute/method names defensively
    try:
        if hasattr(cfg, "token"):
            tok = cfg.token
            if callable(tok):
                tok = tok()  # type: ignore[call-arg]
            return tok  # type: ignore[return-value]
    except Exception:
        pass
    try:
        if hasattr(cfg, "access_token"):
            at = cfg.access_token
            if callable(at):
                at = at()  # type: ignore[call-arg]
            return at  # type: ignore[return-value]
    except Exception:
        pass
    # Some configs expose a dict-like interface
    try:
        tok = getattr(cfg, "get", None)
        if callable(tok):
            val = tok("token")  # type: ignore[call-arg]
            if val:
                return val
    except Exception:
        pass
    return None


def ensure_cli_access_token(timeout_seconds: int = 60) -> str | None:
    """Obtain an IAM access token using Nebius CLI config.

    Order:
    1) Try the SDK Config reader (fast path).
    2) Invoke the supported Nebius CLI access-token command.

    Args:
        timeout_seconds: Maximum time to wait for authentication (default: 60s)

    Returns:
        Token string if successful, None if auth fails or times out
    """
    # 1) Config reader fast path
    tok = get_cli_token()
    if tok:
        return tok

    return _cli_access_token(timeout_seconds=timeout_seconds)


class VMHACredentialIdentityError(NebiusCredentialError):
    """A closed, non-secret credential identity failure."""

    def __init__(self, reason: str, *, cause: BaseException | None = None) -> None:
        self.reason = reason
        super().__init__(
            f"VM-HA runtime credential identity is {reason}",
            cause=cause,
            service="IAM" if cause else None,
            action="whoami" if cause else None,
        )


def identity_failure_reason(error: Exception) -> str:
    """Classify identity reads without retaining provider messages or secrets."""

    codes = {
        "UNAUTHENTICATED": "authentication-failed",
        "PERMISSION_DENIED": "authorization-failed",
        "DEADLINE_EXCEEDED": "provider-timeout",
        "UNAVAILABLE": "provider-unavailable",
        "RESOURCE_EXHAUSTED": "provider-unavailable",
        "INTERNAL": "provider-unavailable",
    }
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = nebius_request_error_code(current)
        if code in codes:
            return codes[code]
        if isinstance(current, socket.gaierror):
            return "dns-unavailable"
        if isinstance(current, TimeoutError):
            return "provider-timeout"
        if isinstance(current, ConnectionError):
            return "provider-unavailable"
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return "identity-unverified"
