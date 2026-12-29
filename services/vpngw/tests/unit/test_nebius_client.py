"""NebiusClient lifetime, authentication and ownership.

The doubles sit at the external SDK boundary: either an object standing in for
``nebius.sdk.SDK``, or the real SDK against a loopback-only synthetic provider.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import grpc
import nebius.api.nebius.compute.v1 as compute_v1
import pytest
from nebius.aio.service_error import RequestError
from nebius.aio.token.renewable import OPTION_RENEW_REQUIRED
from nebius.api.nebius.common.v1.operation_pb2 import Operation
from nebius.api.nebius.compute.v1.instance_pb2 import Instance
from nebius.api.nebius.compute.v1.instance_service_pb2 import GetInstanceRequest as WireRequest
from nebius.base.resolver import Constant
from tests.sdk_boundary import cloud_client

from nebius_vpngw.agent import tunnel_health_monitor
from nebius_vpngw.agent.ordinary_cloud_routes import OrdinaryCloudRoutes
from nebius_vpngw.agent.tunnel_health_monitor import TunnelHealthMonitor
from nebius_vpngw.agent.vm_ha.runtime import build_identity_bound_client
from nebius_vpngw.deploy.authority_observation import read_compute
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import sdk as sdk_module
from nebius_vpngw.nebius.auth import VMHACredentialIdentityError
from nebius_vpngw.nebius.client import (
    BearerToken,
    CliProfile,
    CredentialsFile,
    NebiusClient,
    NebiusClientClosedError,
)
from nebius_vpngw.nebius.errors import NebiusReadUnavailable, nebius_request_error_code
from nebius_vpngw.nebius.identities import CloudOperationId, IdempotencyKey
from nebius_vpngw.nebius.mutations import MUTATIONS, message_bytes
from nebius_vpngw.nebius.policy import WORKSTATION_EXACT_READ, ReadPolicy
from nebius_vpngw.nebius.prepared import PreparedRequest
from nebius_vpngw.schema import VMHARuntimeBinding, VMHARuntimeNodeBinding


class FakeSDK:
    """Stands in for ``nebius.sdk.SDK``: the synchronous lifecycle and identity read."""

    def __init__(self, *, service_account_id: str = "sa-a", close_error: bool = False) -> None:
        self.service_account_id = service_account_id
        self.close_error = close_error
        self.closes = 0
        self.whoami_options: list[dict[str, object]] = []

    def sync_close(self) -> None:
        self.closes += 1
        if self.close_error:
            raise RuntimeError("close detail")

    def whoami(self, **options: object) -> SimpleNamespace:
        self.whoami_options.append(options)
        metadata = SimpleNamespace(id=self.service_account_id, parent_id="project-a", name="gw")
        response = SimpleNamespace(
            service_account_profile=SimpleNamespace(info=SimpleNamespace(metadata=metadata))
        )
        return SimpleNamespace(wait=lambda: response)


def _private(path: Path) -> Path:
    path.write_text("{}", encoding="utf-8")
    path.chmod(0o600)
    return path


# --- lifetime -------------------------------------------------------------------


def test_context_manager_releases_the_sdk_exactly_once_and_refuses_reuse() -> None:
    sdk = FakeSDK()
    with cloud_client(sdk) as client:
        assert not hasattr(client, "sdk") and not hasattr(client, "cloud")
        compute = client.compute
    assert client.closed and sdk.closes == 1

    client.close()
    client.__exit__(None, None, None)
    assert sdk.closes == 1
    with pytest.raises(NebiusClientClosedError):
        _ = client.compute
    with pytest.raises(NebiusClientClosedError):
        _ = client.vpc
    with pytest.raises(NebiusClientClosedError):
        compute.get_instance(instance_id="instance-a")
    with pytest.raises(NebiusClientClosedError):
        client.__enter__()


def test_context_manager_releases_on_body_failure_and_keeps_the_body_error() -> None:
    sdk = FakeSDK(close_error=True)
    with pytest.raises(ValueError, match="body"), cloud_client(sdk):
        raise ValueError("body")
    assert sdk.closes == 1


def test_close_failure_is_reported_once_and_never_retried() -> None:
    sdk = FakeSDK(close_error=True)
    client = cloud_client(sdk)
    with pytest.raises(RuntimeError, match="Failed to close the Nebius SDK") as error:
        client.close()
    assert "close detail" not in str(error.value)
    assert error.value.__suppress_context__
    client.close()
    assert client.closed and sdk.closes == 1


def test_constructor_failures_release_whatever_was_built(tmp_path: Path) -> None:
    path = _private(tmp_path / "credentials.json")
    with (
        pytest.raises(OSError, match="build"),
        patch.object(sdk_module, "build_operator_sdk_client", side_effect=OSError("build")),
    ):
        NebiusClient.open(CliProfile())

    built = FakeSDK()

    def reject(_sdk: object) -> None:
        raise VMHACredentialIdentityError("service-account-mismatch")

    with (
        pytest.raises(VMHACredentialIdentityError),
        patch.object(NebiusClient, "_verify", side_effect=reject),
        patch.object(sdk_module, "build_credentials_file_sdk", return_value=built),
    ):
        NebiusClient.open(CredentialsFile(str(path)))
    assert built.closes == 1

    interrupted = FakeSDK(close_error=True)

    def interrupt(_sdk: object) -> None:
        raise KeyboardInterrupt

    with (
        pytest.raises(KeyboardInterrupt),
        patch.object(NebiusClient, "_verify", side_effect=interrupt),
        patch.object(sdk_module, "build_credentials_file_sdk", return_value=interrupted),
    ):
        NebiusClient.open(CredentialsFile(str(path)))
    assert interrupted.closes == 1

    with pytest.raises(RuntimeError, match="synchronous lifecycle"):
        cloud_client(object())


def test_client_state_holds_no_call_scope_and_repr_holds_no_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    with patch.object(sdk_module, "_sdk", side_effect=lambda **_options: FakeSDK()):
        client = NebiusClient.open(CliProfile(explicit_token="secret-fixed-token"))
    with client:
        assert client.verified_identity is None
        assert set(vars(client)) == {
            "_sdk",
            "_closed",
            "_compute",
            "_iam",
            "_vpc",
            "_operations",
            "_verified_identity",
        }
        assert "secret-fixed-token" not in repr(client)
        assert repr(client) == "NebiusClient(closed=False)"


@pytest.mark.parametrize("source", [CliProfile, BearerToken])
def test_token_source_repr_omits_explicit_token(source) -> None:
    assert "sensitive-token" not in repr(source(explicit_token="sensitive-token"))


def test_file_source_repr_omits_private_path() -> None:
    assert "private-file" not in repr(CredentialsFile("/private-file"))


def test_unknown_credential_source_cannot_select_an_ambient_identity() -> None:
    with pytest.raises(TypeError, match="Unsupported Nebius credential source"):
        NebiusClient.open(None)  # type: ignore[arg-type]


# --- gateway credentials ----------------------------------------------------------


def test_gateway_client_validates_the_file_and_check_before_building(
    tmp_path: Path, monkeypatch
) -> None:
    built: list[FakeSDK] = []

    def factory(**_kwargs: object) -> FakeSDK:
        built.append(FakeSDK())
        return built[-1]

    monkeypatch.setattr(sdk_module, "build_credentials_file_sdk", factory)
    loose = tmp_path / "loose.json"
    loose.write_text("{}", encoding="utf-8")
    loose.chmod(0o644)
    with pytest.raises(ValueError, match="private readable regular file"):
        NebiusClient.open(CredentialsFile(str(loose)))

    def changed() -> None:
        raise VMHACredentialIdentityError("file-changed")

    path = _private(tmp_path / "credentials.json")
    with pytest.raises(VMHACredentialIdentityError):
        NebiusClient.open(CredentialsFile(str(path), credential_check=changed))
    assert built == []


def test_gateway_client_proves_identity_with_a_forced_renewal(tmp_path: Path) -> None:
    path = _private(tmp_path / "credentials.json")
    built: list[FakeSDK] = []

    def factory(*, credentials_file_name: str) -> FakeSDK:
        assert credentials_file_name == str(path)
        built.append(FakeSDK())
        return built[-1]

    with (
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=factory),
        NebiusClient.open(
            CredentialsFile(
                str(path),
                expected_service_account_id="sa-a",
                expected_project_id="project-a",
            )
        ) as client,
    ):
        assert len(built) == 1
        assert client.verified_identity == ("sa-a", "project-a", "gw")
        (options,) = built[0].whoami_options
        assert options["auth_options"][OPTION_RENEW_REQUIRED] == "true"  # type: ignore[index]
    assert built[0].closes == 1


@pytest.mark.parametrize(
    ("service_account", "project", "reason"),
    [
        ("sa-other", "project-a", "service-account-mismatch"),
        ("sa-a", None, "binding-incomplete"),
        (None, "project-a", "binding-incomplete"),
    ],
)
def test_gateway_identity_failure_releases_the_sdk(
    tmp_path: Path, service_account: str | None, project: str | None, reason: str
) -> None:
    path = _private(tmp_path / "credentials.json")
    built = FakeSDK(service_account_id="sa-a")
    with (
        pytest.raises(VMHACredentialIdentityError) as caught,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=built),
    ):
        NebiusClient.open(
            CredentialsFile(
                str(path),
                expected_service_account_id=service_account,
                expected_project_id=project,
            )
        )
    assert caught.value.reason == reason and built.closes == 1


# --- real SDK against a loopback provider ------------------------------------------


class Provider:
    def __init__(self) -> None:
        self.accepted: set[str] = set()
        self.unavailable = 0
        self.gets: list[str] = []
        self.mutations: list[str] = []
        self.stop_attempts: list[tuple[str, bytes, list[str | bytes]]] = []
        self.stop_acceptances = 0


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch):
    state = Provider()

    def token(context: grpc.ServicerContext) -> str:
        metadata = dict(context.invocation_metadata())
        return str(metadata.get("authorization", "")).removeprefix("Bearer ")

    def get(request: WireRequest, context: grpc.ServicerContext) -> Instance:
        presented = token(context)
        state.gets.append(presented)
        if presented not in state.accepted:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "synthetic expiry")
        if state.unavailable:
            state.unavailable -= 1
            context.abort(grpc.StatusCode.UNAVAILABLE, "synthetic transport loss")
        response = Instance()
        response.metadata.id = request.id
        return response

    def mutation(name: str):
        def handler(_request: bytes, context: grpc.ServicerContext) -> bytes:
            state.mutations.append(name)
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "synthetic mutation")
            return b""

        return grpc.unary_unary_rpc_method_handler(
            handler, request_deserializer=bytes, response_serializer=bytes
        )

    def stop(request: bytes, context: grpc.ServicerContext) -> Operation:
        presented = token(context)
        keys = [
            value for name, value in context.invocation_metadata() if name == "x-idempotency-key"
        ]
        state.stop_attempts.append((presented, request, keys))
        if presented not in state.accepted:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "synthetic expiry before acceptance")
        state.stop_acceptances += 1
        return Operation(id="operation-accepted", resource_id="instance-a")

    executor = ThreadPoolExecutor(max_workers=2)
    server = grpc.server(executor)
    server.add_generic_rpc_handlers(
        (
            grpc.method_handlers_generic_handler(
                "nebius.compute.v1.InstanceService",
                {
                    "Get": grpc.unary_unary_rpc_method_handler(
                        get,
                        request_deserializer=WireRequest.FromString,
                        response_serializer=Instance.SerializeToString,
                    ),
                    **{name: mutation(name) for name in ("Create", "Update", "Delete")},
                    "Stop": grpc.unary_unary_rpc_method_handler(
                        stop,
                        request_deserializer=bytes,
                        response_serializer=Operation.SerializeToString,
                    ),
                },
            ),
        )
    )
    port = server.add_insecure_port("127.0.0.1:0")
    assert port
    server.start()
    real_sdk = sdk_module._sdk

    def loopback_sdk(**options: Any) -> Any:
        # Production factories still choose credentials, endpoint and profile.
        return real_sdk(
            resolver=Constant(f"127.0.0.1:{port}"),
            options=[("nebius.insecure", True)],
            **options,
        )

    monkeypatch.setattr(sdk_module, "_sdk", loopback_sdk)
    try:
        yield state
    finally:
        assert server.stop(0).wait(timeout=2)
        executor.shutdown(wait=True)


def _cli_tokens(*tokens: str) -> tuple[list[list[str]], Any]:
    commands: list[list[str]] = []
    queue = list(tokens)

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(list(command))
        return subprocess.CompletedProcess(
            command, 0, stdout=json.dumps({"access_token": queue.pop(0)}), stderr=""
        )

    return commands, run


@pytest.mark.parametrize("source", ["operator", "route-reader"])
def test_fixed_token_expiry_fails_typed_and_redacted_without_switching_identity(
    provider: Provider, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.setenv("NEBIUS_PROFILE", "operator")
    fixed = "fixed-expired-secret"
    if source == "operator":
        # A working ambient token and CLI profile exist; neither may replace it.
        monkeypatch.setenv("NEBIUS_IAM_TOKEN", "ambient-working")
        provider.accepted = {"ambient-working", "cli-working"}
        credentials: CliProfile | BearerToken = CliProfile(explicit_token=fixed)
    else:
        monkeypatch.setenv("NEBIUS_IAM_TOKEN", fixed)
        provider.accepted = {"cli-working"}
        credentials = BearerToken()

    commands, run = _cli_tokens("cli-working")
    with (
        patch("nebius_vpngw.nebius.auth.subprocess.run", side_effect=run),
        NebiusClient.open(credentials) as client,
    ):
        with pytest.raises(NebiusReadUnavailable) as caught:
            client.compute.get_instance(instance_id="instance-a", policy=WORKSTATION_EXACT_READ)
        assert isinstance(caught.value.__cause__, RequestError)
        assert nebius_request_error_code(caught.value) == "UNAUTHENTICATED"
        # Expiry is permanent for this client; a second read fails the same way.
        with pytest.raises(NebiusReadUnavailable):
            client.compute.get_instance(instance_id="instance-a", policy=WORKSTATION_EXACT_READ)

    assert provider.gets == [fixed, fixed]
    assert commands == [] and provider.mutations == []
    assert fixed not in str(caught.value) and fixed not in repr(caught.value)
    assert fixed not in repr(client)


@pytest.mark.parametrize("policy", [ReadPolicy(), WORKSTATION_EXACT_READ])
def test_same_identity_refresh_recovers_a_read_without_any_mutation(
    policy: ReadPolicy, provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.setenv("NEBIUS_PROFILE", "operator")
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    provider.accepted = {"cli-fresh"}
    commands, run = _cli_tokens("cli-stale", "cli-fresh")

    with (
        patch("nebius_vpngw.nebius.auth.subprocess.run", side_effect=run),
        NebiusClient.open(CliProfile()) as client,
    ):
        monkeypatch.setenv("NEBIUS_PROFILE", "someone-else")
        instance = client.compute.get_instance(
            instance_id="instance-a", policy=policy
        )

    assert instance.id == "instance-a"
    assert provider.gets == ["cli-stale", "cli-fresh"]
    assert provider.mutations == []
    assert [command[command.index("--profile") + 1] for command in commands] == [
        "operator",
        "operator",
    ]


def test_sdk_auth_retry_preserves_mutation_bytes_and_wire_key(
    provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    monkeypatch.setenv("NEBIUS_PROFILE", "operator")
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    provider.accepted = {"cli-fresh"}
    commands, run = _cli_tokens("cli-stale", "cli-fresh")
    binding = MUTATIONS["StopInstanceRequest"]
    request = binding.new_request(id="instance-a")
    wire_key = "approved-stop-key"

    with (
        patch("nebius_vpngw.nebius.auth.subprocess.run", side_effect=run),
        NebiusClient.open(CliProfile()) as client,
    ):
        stop = compute_v1.InstanceServiceClient.stop
        with patch.object(
            compute_v1.InstanceServiceClient, "stop", autospec=True, side_effect=stop
        ) as dispatch:
            accepted = client.operations.submit(
                PreparedRequest(request), idempotency_key=IdempotencyKey(wire_key), timeout=2
            )
            assert accepted.id == "operation-accepted"
            assert type(accepted.id) is CloudOperationId
            assert accepted.mutation is binding
            dispatch.assert_called_once()

    assert provider.stop_attempts == [
        ("cli-stale", message_bytes(request), [wire_key]),
        ("cli-fresh", message_bytes(request), [wire_key]),
    ]
    assert provider.stop_acceptances == 1
    assert provider.mutations == []
    assert len(commands) == 2


def test_authority_reads_build_a_fresh_service_on_every_attempt(
    provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)
    monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
    provider.accepted = {"fixed-working"}
    provider.unavailable = 2
    constructed: list[object] = []
    real_service = compute_v1.InstanceServiceClient

    class CountingService(real_service):  # type: ignore[misc, valid-type]
        def __init__(self, sdk: object, *args: object, **kwargs: object) -> None:
            constructed.append(sdk)
            super().__init__(sdk, *args, **kwargs)

    monkeypatch.setattr(compute_v1, "InstanceServiceClient", CountingService)
    monkeypatch.setenv("NEBIUS_ENDPOINT", "api.example.invalid:443")
    with NebiusClient.open(CliProfile(explicit_token="fixed-working")) as client:
        instance = client.compute.get_instance(
            instance_id="instance-a", policy=ReadPolicy(runner=read_compute)
        )
        assert len(constructed) == 3 and all(item is constructed[0] for item in constructed)
        assert provider.gets == ["fixed-working"] * 3

    assert instance.id == "instance-a"
    assert provider.mutations == []


# --- ownership ------------------------------------------------------------------------


def test_identity_bound_controller_and_rearm_owners_are_clients(tmp_path: Path) -> None:
    path = _private(tmp_path / "credentials.json")
    local = VMHARuntimeNodeBinding.model_construct(
        node_id="node-a", nebius_credentials_path=str(path)
    )
    binding = VMHARuntimeBinding.model_construct(
        nodes=(local,),
        cluster_id="cluster-a",
        generation_id="a" * 64,
        nebius_project_id="project-a",
        nebius_service_account_id="",
        nebius_authorized_key_id="",
    )
    built: list[FakeSDK] = []

    def factory(**_kwargs: object) -> FakeSDK:
        built.append(FakeSDK())
        return built[-1]

    with patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=factory):
        owner = build_identity_bound_client(
            binding=binding,
            local=local,
            credential_bundle=SimpleNamespace(revalidate=lambda: None),
            state_dir=tmp_path,
            boot_id=None,
        )
    assert isinstance(owner, NebiusClient) and len(built) == 1
    owner.close()
    owner.close()
    assert [sdk.closes for sdk in built] == [1]


def test_ordinary_agent_owner_is_a_gateway_client() -> None:
    routes = OrdinaryCloudRoutes()
    assert routes.client_factory == NebiusClient.open
    assert routes.client is None


def test_health_monitor_never_constructs_a_client(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = (
        "import sys\n"
        "import nebius_vpngw.agent.tunnel_health_monitor\n"
        "loaded = sorted(name for name in sys.modules if name == 'nebius'"
        " or name.startswith(('nebius.', 'nebius_vpngw.nebius')))\n"
        "print(','.join(loaded))\n"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True, timeout=60
    ).stdout.strip()
    assert loaded == ""

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("health monitor constructed a Nebius client")

    monkeypatch.setattr(NebiusClient, "__init__", forbidden)
    monkeypatch.setattr(sdk_module, "_sdk", forbidden)
    monitor = TunnelHealthMonitor(max_failures_before_restart=1, observer_only=True)
    with patch.object(monitor, "get_configured_tunnels", return_value=[]):
        assert monitor.run_health_check() == {}
    assert tunnel_health_monitor.TunnelHealthMonitor is TunnelHealthMonitor


def test_command_owners_on_separate_workers_never_share_a_client() -> None:
    built: list[FakeSDK] = []
    lock = threading.Lock()
    ready = threading.Barrier(2)

    def operator_sdk(*, explicit_token: str | None) -> FakeSDK:
        del explicit_token
        with lock:
            built.append(FakeSDK())
            return built[-1]

    def worker() -> tuple[object, object]:
        ready.wait(timeout=5)
        with VMManager(project_id="project-a", region="eu-north1") as manager:
            first = manager._get_client()
            assert manager._get_client() is first
            return first, manager._nebius_client

    with (
        patch.object(sdk_module, "build_operator_sdk_client", side_effect=operator_sdk),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        results = [future.result(timeout=10) for future in [pool.submit(worker) for _ in "ab"]]

    assert len(built) == 2
    assert all(first is owner and first.closed for first, owner in results)
    assert built[0] is not built[1]
    assert results[0][1] is not results[1][1]
    assert [sdk.closes for sdk in built] == [1, 1]
