from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, patch

import pytest
from nebius.aio.cli_config import Config
from nebius.aio.token.token import Token
from nebius.sdk import SDK

from nebius_vpngw.nebius.auth import (
    NebiusCLIAccessTokenCredentials,
    NebiusCLIAuthenticationError,
)
from nebius_vpngw.nebius.sdk import (
    build_operator_sdk_client,
    build_route_read_sdk,
    read_service_account_credentials,
)


def test_cli_bearer_caches_then_forces_one_request_refresh() -> None:
    async def scenario() -> None:
        credentials = NebiusCLIAccessTokenCredentials()
        receiver = credentials.receiver()
        first = await receiver.fetch(timeout=5.0)
        assert first.token == "token-a"
        assert receiver.can_retry(RuntimeError("rejected"))
        second = await receiver.fetch(timeout=5.0)
        assert second.token == "token-b"
        assert not receiver.can_retry(RuntimeError("rejected again"))

        another_receiver = credentials.receiver()
        shared = await another_receiver.fetch(timeout=5.0)
        assert shared is second

    with patch(
        "nebius_vpngw.nebius.auth._cli_access_token",
        side_effect=("token-a", "token-b"),
    ) as token_source:
        asyncio.run(scenario())

    assert token_source.call_count == 2
    for token_call in token_source.call_args_list:
        assert token_call.kwargs["ignore_ambient_token"] is True
        assert token_call.kwargs["no_browser"] is True
        assert 0 < token_call.kwargs["process_timeout_seconds"] <= 30


def test_cli_bearer_failure_is_redacted_and_bounded() -> None:
    async def scenario() -> None:
        receiver = NebiusCLIAccessTokenCredentials().receiver()
        with pytest.raises(NebiusCLIAuthenticationError) as first:
            await receiver.fetch(timeout=0.5)
        assert str(first.value) == "Nebius CLI could not provide a current access token"
        assert receiver.can_retry(first.value)

        with pytest.raises(NebiusCLIAuthenticationError) as second:
            await receiver.fetch(timeout=0.5)
        assert str(second.value) == str(first.value)
        assert not receiver.can_retry(second.value)

    with patch(
        "nebius_vpngw.nebius.auth._cli_access_token",
        return_value=None,
    ) as token_source:
        asyncio.run(scenario())

    assert token_source.call_count == 2


def test_cli_bearer_is_shared_safely_across_event_loops() -> None:
    credentials = NebiusCLIAccessTokenCredentials()
    ready = threading.Barrier(2)

    def fetch_from_thread() -> Token:
        ready.wait(timeout=2)
        return asyncio.run(credentials.receiver().fetch(timeout=5.0))

    with (
        patch(
            "nebius_vpngw.nebius.auth._cli_access_token",
            return_value="shared-token",
        ) as token_source,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        first = executor.submit(fetch_from_thread)
        second = executor.submit(fetch_from_thread)
        tokens = (first.result(timeout=5), second.result(timeout=5))

    assert tokens[0] is tokens[1]
    assert tokens[0].token == "shared-token"
    token_source.assert_called_once()


def test_operator_sdk_explicit_token_does_not_require_cli_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)

    sdk = build_operator_sdk_client(explicit_token="explicit-token")
    try:
        assert sdk.get_authorization_provider() is not None
    finally:
        sdk.sync_close()


def test_operator_sdk_explicit_endpoint_does_not_require_cli_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEBIUS_PROFILE", "missing-profile")
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.eu.nebius.cloud:443")

    with (
        patch("nebius.sdk.SDK") as sdk,
        patch("nebius.aio.cli_config.Config") as config,
    ):
        client = build_operator_sdk_client(explicit_token="explicit-token")

    assert client is sdk.return_value
    config.assert_not_called()
    sdk.assert_called_once_with(
        credentials="explicit-token",
        domain="api.eu.nebius.cloud:443",
        user_agent_prefix="nebius-vpngw",
        interceptors=ANY,
    )


def test_operator_sdk_selected_profile_supplies_endpoint_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEBIUS_PROFILE", "operator-profile")
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)

    with (
        patch("nebius.sdk.SDK") as sdk,
        patch("nebius.aio.cli_config.Config") as config,
    ):
        client = build_operator_sdk_client(explicit_token="explicit-token")

    assert client is sdk.return_value
    config.assert_called_once_with(
        no_env=True,
        no_parent_id=True,
        profile="operator-profile",
        endpoint=None,
    )
    sdk.assert_called_once_with(
        credentials="explicit-token",
        config_reader=config.return_value,
        user_agent_prefix="nebius-vpngw",
        interceptors=ANY,
    )


def test_operator_sdk_tokenless_path_uses_renewable_cli_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)
    credentials = object()

    with (
        patch("nebius.sdk.SDK") as sdk,
        patch("nebius.aio.cli_config.Config") as config,
        patch(
            "nebius_vpngw.nebius.sdk.renewable_cli_access_token_credentials",
            return_value=credentials,
        ) as renewable_credentials,
    ):
        config.return_value.profile_name.return_value = "cli-default"
        client = build_operator_sdk_client(explicit_token=None)

    assert client is sdk.return_value
    # The profile that supplied the endpoint is the one every refresh uses.
    renewable_credentials.assert_called_once_with(profile="cli-default")
    config.assert_called_once_with(
        no_env=True,
        no_parent_id=True,
        profile=None,
        endpoint=None,
    )
    sdk.assert_called_once_with(
        credentials=credentials,
        config_reader=config.return_value,
        user_agent_prefix="nebius-vpngw",
        interceptors=ANY,
    )


def test_explicit_bearer_bypasses_incomplete_federation_credential_resolution(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "default: operator\n"
        "profiles:\n"
        "  operator:\n"
        "    auth-type: federation\n"
        "    endpoint: api.eu.nebius.cloud:443\n"
        "    federation-endpoint: https://auth.example.invalid\n",
        encoding="utf-8",
    )
    config = Config(config_file=config_path, no_env=True, no_parent_id=True)
    credentials = NebiusCLIAccessTokenCredentials()

    sdk = SDK(credentials=credentials, config_reader=config)
    try:
        assert sdk.get_authorization_provider() is not None
    finally:
        sdk.sync_close()


@pytest.mark.parametrize(
    ("explicit_token", "selected"), [("explicit", "explicit"), (None, "ambient")]
)
def test_route_read_sdk_uses_selected_bearer_without_profile_context(
    monkeypatch, explicit_token, selected
) -> None:
    monkeypatch.setenv("NEBIUS_IAM_TOKEN", "ambient")
    monkeypatch.setenv("NEBIUS_PROFILE", "unrelated-profile")
    monkeypatch.setenv("NEBIUS_ENDPOINT", "unrelated.example.invalid")
    with patch("nebius.sdk.SDK") as sdk, patch("nebius.aio.cli_config.Config") as config:
        assert build_route_read_sdk(explicit_token=explicit_token) is sdk.return_value

    config.assert_not_called()
    assert sdk.call_args.kwargs["credentials"] == selected
    assert "domain" not in sdk.call_args.kwargs
    assert "config_reader" not in sdk.call_args.kwargs


def test_service_account_reader_returns_parsed_sdk_credentials(tmp_path: Path) -> None:
    path = tmp_path / "credential.json"
    with patch("nebius.base.service_account.credentials_file.Reader") as reader:
        assert read_service_account_credentials(path) is reader.return_value.read.return_value

    reader.assert_called_once_with(path)
    reader.return_value.read.assert_called_once_with()


def _write_cli_config(home: Path, *, default: str) -> None:
    config = home / ".nebius" / "config.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f"default: {default}\n"
        "profiles:\n"
        "  alpha:\n"
        "    endpoint: alpha.example.invalid:443\n"
        "  beta:\n"
        "    endpoint: beta.example.invalid:443\n",
        encoding="utf-8",
    )


class _RecordingSDK:
    def __init__(self, **options: object) -> None:
        self.options = options

    def sync_close(self) -> None:
        pass


def _refresh_twice(credentials: NebiusCLIAccessTokenCredentials) -> list[list[str]]:
    """Fetch, then force one same-request refresh, recording each CLI command."""
    commands: list[list[str]] = []

    def run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        commands.append(list(command))
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"access_token": f"token-{len(commands)}"})
        )

    async def scenario() -> None:
        receiver = credentials.receiver()
        await receiver.fetch(timeout=5.0)
        assert receiver.can_retry(RuntimeError("rejected"))
        await receiver.fetch(timeout=5.0)

    with patch("nebius_vpngw.nebius.auth.subprocess.run", side_effect=run):
        asyncio.run(scenario())
    return commands


def _profile_flag(command: list[str]) -> str | None:
    return command[command.index("--profile") + 1] if "--profile" in command else None


@pytest.mark.parametrize(
    ("selected", "default", "bound", "endpoint"),
    [
        (None, "alpha", "alpha", "alpha.example.invalid:443"),
        ("beta", "alpha", "beta", "beta.example.invalid:443"),
    ],
)
def test_operator_profile_is_bound_once_for_endpoint_and_every_refresh(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    selected: str | None,
    default: str,
    bound: str,
    endpoint: str,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    if selected is None:
        monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
    else:
        monkeypatch.setenv("NEBIUS_PROFILE", selected)
    _write_cli_config(tmp_path, default=default)

    with patch("nebius_vpngw.nebius.sdk._sdk", side_effect=_RecordingSDK):
        sdk = build_operator_sdk_client(explicit_token=None)

    assert sdk.options["config_reader"].endpoint() == endpoint
    credentials = sdk.options["credentials"]
    assert isinstance(credentials, NebiusCLIAccessTokenCredentials)
    assert credentials.profile == bound

    # Neither a new CLI default nor a new environment selection moves a live client.
    other = "beta" if bound == "alpha" else "alpha"
    _write_cli_config(tmp_path, default=other)
    monkeypatch.setenv("NEBIUS_PROFILE", other)
    commands = _refresh_twice(credentials)

    assert [_profile_flag(command) for command in commands] == [bound, bound]
    assert all(command[-2:] == ["iam", "get-access-token"] for command in commands)


def test_explicit_endpoint_binds_the_profile_selected_at_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.setenv("NEBIUS_PROFILE", "beta")

    with (
        patch("nebius_vpngw.nebius.sdk._sdk", side_effect=_RecordingSDK),
        patch("nebius.aio.cli_config.Config") as config,
    ):
        sdk = build_operator_sdk_client(explicit_token=None)

    config.assert_not_called()
    assert sdk.options["domain"] == "api.example.invalid:443"
    monkeypatch.setenv("NEBIUS_PROFILE", "alpha")
    commands = _refresh_twice(sdk.options["credentials"])
    assert [_profile_flag(command) for command in commands] == ["beta", "beta"]


def test_unnamed_resolved_profile_fails_closed_without_building_an_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)

    with (
        patch("nebius_vpngw.nebius.sdk._sdk") as build,
        patch("nebius.aio.cli_config.Config") as config,
    ):
        config.return_value.profile_name.return_value = None
        with pytest.raises(NebiusCLIAuthenticationError) as caught:
            build_operator_sdk_client(explicit_token=None)

    assert str(caught.value) == "Nebius CLI profile selection is unavailable"
    build.assert_not_called()


def test_cli_profile_binding_rejects_an_unsafe_profile_name() -> None:
    with pytest.raises(NebiusCLIAuthenticationError):
        NebiusCLIAccessTokenCredentials(profile="two words")
    with pytest.raises(NebiusCLIAuthenticationError):
        NebiusCLIAccessTokenCredentials(profile="")
    credentials = NebiusCLIAccessTokenCredentials(profile="alpha")
    with patch("nebius_vpngw.nebius.auth._cli_access_token", return_value="secret-value"):
        asyncio.run(credentials.receiver().fetch(timeout=5.0))
    assert repr(credentials) == "NebiusCLIAccessTokenCredentials(profile='alpha')"


@pytest.mark.parametrize("profile", ["", " ", "two words", "--impersonate-service-account-id"])
def test_cli_credential_rejects_profiles_that_cannot_be_bound_as_one_argument(profile) -> None:
    from nebius_vpngw.nebius.auth import (
        NebiusCLIAccessTokenCredentials,
        NebiusCLIAuthenticationError,
    )

    with pytest.raises(NebiusCLIAuthenticationError, match="profile selection is invalid"):
        NebiusCLIAccessTokenCredentials(profile=profile)


def test_explicit_endpoint_without_selection_binds_the_cli_default_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    _write_cli_config(tmp_path, default="alpha")

    with patch("nebius_vpngw.nebius.sdk._sdk", side_effect=_RecordingSDK):
        sdk = build_operator_sdk_client(explicit_token=None)

    assert sdk.options["domain"] == "api.example.invalid:443"
    assert "config_reader" not in sdk.options
    credentials = sdk.options["credentials"]
    assert isinstance(credentials, NebiusCLIAccessTokenCredentials)
    assert credentials.profile == "alpha"

    # A later CLI default change does not move the identity behind the live client.
    _write_cli_config(tmp_path, default="beta")
    assert [_profile_flag(command) for command in _refresh_twice(credentials)] == [
        "alpha",
        "alpha",
    ]


def test_explicit_endpoint_with_a_fixed_token_reads_no_cli_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)

    with (
        patch("nebius_vpngw.nebius.sdk._sdk", side_effect=_RecordingSDK),
        patch("nebius.aio.cli_config.Config") as config,
    ):
        sdk = build_operator_sdk_client(explicit_token="fixed-token")

    config.assert_not_called()
    assert sdk.options["credentials"] == "fixed-token"
