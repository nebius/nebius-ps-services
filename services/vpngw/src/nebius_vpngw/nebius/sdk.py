"""Construct and close the synchronous Nebius SDK for each credential source."""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from grpc.aio import UnaryUnaryClientInterceptor  # type: ignore[import-untyped]
from nebius.aio.token.token import Bearer

from .auth import VMHACredentialIdentityError, renewable_cli_access_token_credentials
from .iam import verify_sdk_service_account_profile
from .operations import OperationIdentityError

_SDK_USER_AGENT_PREFIX = "nebius-vpngw"


class _OperationIdentityInterceptor(UnaryUnaryClientInterceptor):
    """Reject a mismatched Get before the SDK waiter adopts its mutable identity."""

    async def intercept_unary_unary(
        self, continuation: Any, client_call_details: Any, request: Any
    ) -> Any:
        call = await continuation(client_call_details, request)
        if client_call_details.method == b"/nebius.common.v1.OperationService/Get":
            response = await call
            if not request.id or response.id != request.id:
                raise OperationIdentityError("Cloud operation identity changed during Get")
        return call


def _sdk(**options: Any) -> Any:
    from nebius.sdk import SDK

    return SDK(interceptors=[_OperationIdentityInterceptor()], **options)


def build_operator_sdk_client(*, explicit_token: str | None) -> Any:
    """Build an operator SDK without making explicit tokens depend on CLI config.

    An explicit endpoint is authoritative. An explicitly selected profile is
    consulted only when its endpoint is needed. Tokenless operation keeps the
    renewable CLI bearer and default-profile endpoint discovery.
    """

    endpoint = os.environ.get("NEBIUS_ENDPOINT") or None
    profile = os.environ.get("NEBIUS_PROFILE") or None
    credentials: str | Bearer
    if explicit_token is not None:
        credentials = explicit_token
    else:
        credentials = renewable_cli_access_token_credentials()

    if endpoint is not None:
        return _sdk(
            credentials=credentials,
            domain=endpoint,
            user_agent_prefix=_SDK_USER_AGENT_PREFIX,
        )

    if profile is not None or explicit_token is None:
        from nebius.aio.cli_config import Config  # type: ignore

        config_reader = Config(
            no_env=True,
            no_parent_id=True,
            profile=profile,
            endpoint=None,
        )
        return _sdk(
            credentials=credentials,
            config_reader=config_reader,
            user_agent_prefix=_SDK_USER_AGENT_PREFIX,
        )

    return _sdk(
        credentials=credentials,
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


class RenewableNebiusSDK:
    """Own exactly one renewable SDK and close its background resources."""

    def __init__(
        self,
        credentials_file_name: str,
        *,
        factory: Callable[..., Any] = build_credentials_file_sdk,
        credential_check: Callable[[], object] | None = None,
        expected_service_account_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        credentials = _credential_file(credentials_file_name, "Nebius credentials")
        if credential_check is not None:
            credential_check()
        self.client: Any | None = None
        self._closed = False
        try:
            self.client = factory(credentials_file_name=str(credentials))
            if optional_sdk_closer(self.client) is None:
                raise RuntimeError("Nebius SDK does not provide the required synchronous lifecycle")
            if expected_service_account_id is not None:
                if expected_project_id is None:
                    raise VMHACredentialIdentityError("binding-incomplete")
                verify_sdk_service_account_profile(
                    self.client,
                    expected_service_account_id=expected_service_account_id,
                    expected_project_id=expected_project_id,
                )
        except Exception:
            close_sdk_quietly(self.client)
            self._closed = True
            raise

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            assert self.client is not None
            close_sdk(self.client)

    def __enter__(self) -> RenewableNebiusSDK:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
