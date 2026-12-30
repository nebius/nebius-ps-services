"""Construct and close the synchronous Nebius SDK for each credential source."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from grpc.aio import UnaryUnaryCall, UnaryUnaryClientInterceptor  # type: ignore[import-untyped]
from nebius.aio.token.token import Bearer

from .auth import NebiusCLIAuthenticationError, renewable_cli_access_token_credentials
from .errors import NebiusCredentialError, is_transport_error
from .operations import OperationIdentityError

_SDK_USER_AGENT_PREFIX = "nebius-vpngw"


class _OperationGetCall(UnaryUnaryCall):
    """Check each Get result before SDK consumption, outside the interceptor task.

    gRPC consults that task again when cancelling or destroying a call. Raising
    a domain error in the task would surface it a second time during cleanup.
    """

    def __init__(self, call: UnaryUnaryCall, expected_id: str) -> None:
        self._call = call
        self._expected_id = expected_id

    def __await__(self):
        response = yield from self._call.__await__()
        if not self._expected_id or response.id != self._expected_id:
            raise OperationIdentityError("Cloud operation identity changed during Get")
        return response

    def cancel(self) -> bool:
        return self._call.cancel()

    def cancelled(self) -> bool:
        return self._call.cancelled()

    def done(self) -> bool:
        return self._call.done()

    def add_done_callback(self, callback: Callable[[Any], None]) -> None:
        self._call.add_done_callback(lambda _: callback(self))

    def time_remaining(self) -> float | None:
        return self._call.time_remaining()

    async def initial_metadata(self):
        return await self._call.initial_metadata()

    async def trailing_metadata(self):
        return await self._call.trailing_metadata()

    async def code(self):
        return await self._call.code()

    async def details(self) -> str:
        return await self._call.details()

    async def wait_for_connection(self) -> None:
        await self._call.wait_for_connection()


class _OperationIdentityInterceptor(UnaryUnaryClientInterceptor):
    """Reject a mismatched Get before the SDK waiter adopts its mutable identity."""

    async def intercept_unary_unary(
        self, continuation: Any, client_call_details: Any, request: Any
    ) -> Any:
        call = await continuation(client_call_details, request)
        if client_call_details.method == b"/nebius.common.v1.OperationService/Get":
            return _OperationGetCall(call, request.id)
        return call


def _safe_sdk_record(record: logging.LogRecord) -> bool:
    """The SDK logs retries before translation, including raw requests and causes."""
    if record.exc_info or record.exc_text:
        return False
    if record.name == "nebius.aio.request":
        message = record.getMessage()
        return not message.startswith("RPC Debug info:") and not (
            message.startswith("request attempt ") and " failed with " in message
        )
    # Token refresh debug output can contain credential material.
    return record.levelno >= logging.INFO


@contextmanager
def _credential_errors() -> Iterator[None]:
    try:
        yield
    except Exception as error:
        if not isinstance(error, (KeyError, ValueError)) and not is_transport_error(error):
            raise
        raise NebiusCredentialError(
            "Nebius credentials could not be loaded", cause=error, action="authenticate"
        ) from error


def _sdk(**options: Any) -> Any:
    from nebius.sdk import SDK

    # addFilter is idempotent for the same function, including concurrent owners.
    for logger in ("nebius.aio.request", "nebius.aio.token.renewable", "nebius.aio.token.file"):
        logging.getLogger(logger).addFilter(_safe_sdk_record)
    with _credential_errors():
        return SDK(interceptors=[_OperationIdentityInterceptor()], **options)


def _resolved_profile_name(config_reader: Any) -> str:
    """Name the profile the CLI config reader selected, explicit or default.

    Supported SDKs expose it as ``profile_name()`` (newer) or only as the
    reader's resolved ``_profile_name`` (0.3.40). A reader that cannot name
    its profile fails closed: an unnamed profile cannot be bound for refresh.
    """

    selector = getattr(config_reader, "profile_name", None)
    name = selector() if callable(selector) else getattr(config_reader, "_profile_name", None)
    if not isinstance(name, str) or not name:
        raise NebiusCLIAuthenticationError("Nebius CLI profile selection is unavailable")
    return name


def _cli_config(profile: str | None) -> Any:
    from nebius.aio.cli_config import Config  # type: ignore

    with _credential_errors():
        return Config(no_env=True, no_parent_id=True, profile=profile, endpoint=None)


def build_operator_sdk_client(*, explicit_token: str | None) -> Any:
    """Build an operator SDK without making explicit tokens depend on CLI config.

    An explicit endpoint is authoritative. An explicitly selected profile is
    consulted only when its endpoint is needed. Tokenless operation keeps the
    renewable CLI bearer and default-profile endpoint discovery, and binds the
    CLI profile selected here to every later token refresh. An explicit token
    is a fixed credential: the SDK never refreshes or replaces it.
    """

    endpoint = os.environ.get("NEBIUS_ENDPOINT") or None
    profile = os.environ.get("NEBIUS_PROFILE") or None

    if endpoint is not None:
        credentials: str | Bearer
        if explicit_token is not None:
            credentials = explicit_token
        else:
            # The endpoint is authoritative, but token refresh still runs the
            # CLI: bind the profile it selects now so a later default-profile
            # change cannot switch the identity behind this client.
            credentials = renewable_cli_access_token_credentials(
                profile=profile or _resolved_profile_name(_cli_config(None))
            )
        return _sdk(
            credentials=credentials,
            domain=endpoint,
            user_agent_prefix=_SDK_USER_AGENT_PREFIX,
        )

    if profile is not None or explicit_token is None:
        config_reader = _cli_config(profile)
        if explicit_token is not None:
            credentials = explicit_token
        else:
            credentials = renewable_cli_access_token_credentials(
                profile=_resolved_profile_name(config_reader)
            )
        return _sdk(
            credentials=credentials,
            config_reader=config_reader,
            user_agent_prefix=_SDK_USER_AGENT_PREFIX,
        )

    return _sdk(
        credentials=explicit_token,
        user_agent_prefix=_SDK_USER_AGENT_PREFIX,
    )


def build_route_read_sdk(*, explicit_token: str | None) -> Any:
    """Preserve the route reader's explicit or environment bearer selection."""
    token = explicit_token or os.environ.get("NEBIUS_IAM_TOKEN")
    if not token:
        raise ValueError(
            "No authentication token available. Set NEBIUS_IAM_TOKEN or pass auth_token."
        )
    return _sdk(credentials=token, user_agent_prefix=_SDK_USER_AGENT_PREFIX)


def build_credentials_file_sdk(*, credentials_file_name: str) -> Any:
    return _sdk(credentials_file_name=credentials_file_name)


def read_service_account_credentials(path: Path) -> Any:
    from nebius.base.service_account.credentials_file import Reader

    with _credential_errors():
        return Reader(path).read()


def close_sdk(client: Any) -> None:
    """Close a client that must provide the synchronous lifecycle interface."""
    client.sync_close()


def optional_sdk_closer(client: Any) -> Callable[[], None] | None:
    close = getattr(client, "sync_close", None)
    return close if callable(close) else None


def close_sdk_quietly(client: Any) -> None:
    close = optional_sdk_closer(client)
    if close is not None:
        with suppress(Exception):
            close()


def _credential_file(path: str, name: str) -> Path:
    candidate = Path(path)
    try:
        stat = candidate.lstat()
        if (
            not candidate.is_absolute()
            or candidate.is_symlink()
            or not candidate.is_file()
            or stat.st_mode & 0o077
        ):
            raise ValueError
        with candidate.open("rb"):
            pass
    except (OSError, ValueError):
        raise ValueError(f"installed VM-HA {name} is not a private readable regular file") from None
    return candidate
