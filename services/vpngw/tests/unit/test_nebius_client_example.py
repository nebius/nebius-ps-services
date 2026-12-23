"""The documented daemon example runs on the public client against a fake provider.

Only the external provider is faked: the credentials-file SDK constructor and the
generated Compute service. The client, factory, identity proof, read translation
and typed errors are the production components.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "nebius_client_daemon.py"
ACCOUNT = "service-account-a"
PROJECT = "project-a"


def _example():
    spec = importlib.util.spec_from_file_location("nebius_client_daemon", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Provider:
    """The external SDK: whoami, one Compute service and a close counter."""

    def __init__(self, *, account: str = ACCOUNT, answer=None) -> None:
        self.account = account
        self.answer = answer
        self.closed = 0
        self.reads: list[dict] = []

    def whoami(self, **_options):
        metadata = SimpleNamespace(id=self.account, parent_id=PROJECT, name="gateway-ha")
        profile = SimpleNamespace(info=SimpleNamespace(metadata=metadata))
        response = SimpleNamespace(service_account_profile=profile)
        return SimpleNamespace(wait=lambda: response)

    def sync_close(self) -> None:
        self.closed += 1


@pytest.fixture
def credentials(tmp_path: Path) -> str:
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({"fixture": True}), encoding="utf-8")
    path.chmod(0o600)
    return str(path)


def _install(monkeypatch, provider: _Provider) -> None:
    monkeypatch.setattr(
        "nebius_vpngw.nebius.sdk.build_credentials_file_sdk", lambda **_kwargs: provider
    )

    class Instances:
        def __init__(self, _sdk) -> None:
            pass

        def get_by_name(self, request, **options):
            provider.reads.append({"name": request.name, "parent": request.parent_id, **options})
            if isinstance(provider.answer, BaseException):
                raise provider.answer
            return SimpleNamespace(wait=lambda: provider.answer)

    monkeypatch.setattr(compute, "InstanceServiceClient", Instances)


def _instance(state=compute.InstanceStatus.InstanceState.RUNNING) -> compute.Instance:
    return compute.Instance(
        metadata=ResourceMetadata(id="compute-a", parent_id=PROJECT, name="gateway-a"),
        spec=compute.InstanceSpec(),
        status=compute.InstanceStatus(state=state),
    )


def _failure(code: StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "private text", [], "request", "trace", []))


def test_example_observes_the_gateway_and_closes_its_one_client(monkeypatch, credentials):
    provider = _Provider(answer=_instance())
    _install(monkeypatch, provider)
    assert _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a") == "RUNNING"
    assert provider.closed == 1
    assert [read["name"] for read in provider.reads] == ["gateway-a"]
    assert provider.reads[0]["timeout"] <= _example().READ_BUDGET_SECONDS


def test_example_reports_absence_only_for_a_verified_miss(monkeypatch, credentials):
    provider = _Provider(answer=_failure(StatusCode.NOT_FOUND))
    _install(monkeypatch, provider)
    assert _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a") == "absent"
    assert provider.closed == 1


@pytest.mark.parametrize(
    "code,reported",
    [
        (StatusCode.UNAUTHENTICATED, "unknown (authentication)"),
        (StatusCode.PERMISSION_DENIED, "unknown (permission)"),
        (StatusCode.UNAVAILABLE, "unknown (unavailable)"),
    ],
)
def test_example_never_turns_a_failed_read_into_absence(monkeypatch, credentials, code, reported):
    provider = _Provider(answer=_failure(code))
    _install(monkeypatch, provider)
    result = _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a")
    assert result == reported
    assert "private text" not in result
    assert provider.closed == 1


@pytest.mark.parametrize("missing", [True, False])
def test_example_rejects_unusable_credentials_before_sdk_construction(
    monkeypatch, credentials, missing
):
    path = Path(credentials)
    if missing:
        path.unlink()
    else:
        path.chmod(0o644)

    def unexpected_build(**_options):
        pytest.fail("invalid credentials reached the SDK")

    monkeypatch.setattr("nebius.sdk.SDK", unexpected_build)
    result = _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a")
    assert result == "unknown (credentials)"


def test_example_reports_a_credential_failure_without_provider_details(monkeypatch, credentials):
    def failed_build(**_options):
        raise _failure(StatusCode.NOT_FOUND)

    monkeypatch.setattr("nebius.sdk.SDK", failed_build)
    result = _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a")
    assert result == "unknown (credentials)"


def test_example_rejects_a_foreign_account_before_any_read(monkeypatch, credentials):
    provider = _Provider(account="someone-else", answer=_instance())
    _install(monkeypatch, provider)
    result = _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a")
    assert result == "unknown (credential identity: service-account-mismatch)"
    assert provider.reads == []
    assert provider.closed == 1


def test_example_reports_an_inexact_identity(monkeypatch, credentials):
    wrong = compute.Instance(metadata=ResourceMetadata(id="compute-a", parent_id=PROJECT, name="x"))
    provider = _Provider(answer=wrong)
    _install(monkeypatch, provider)
    result = _example().observe_gateway(credentials, ACCOUNT, PROJECT, "gateway-a")
    assert result.startswith("unknown (inexact")
    assert provider.closed == 1


class _Clock:
    """A fake monotonic clock that the provider advances while it answers."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_example_refuses_a_read_after_the_budget_expired(monkeypatch, credentials):
    provider = _Provider(answer=_instance())
    _install(monkeypatch, provider)
    clock = _Clock()
    # The identity proof consumes the whole budget before the read begins.
    original = provider.whoami

    def whoami(**options):
        clock.now += 30.0
        return original(**options)

    provider.whoami = whoami  # type: ignore[method-assign]
    result = _example().observe_gateway(
        credentials, ACCOUNT, PROJECT, "gateway-a", budget=20.0, clock=clock
    )
    assert result == "unknown (deadline)"
    assert provider.reads == []
    assert provider.closed == 1


@pytest.mark.parametrize("answer", [_instance(), _failure(StatusCode.NOT_FOUND)])
def test_example_discards_a_late_success_or_miss(monkeypatch, credentials, answer):
    provider = _Provider(answer=answer)
    _install(monkeypatch, provider)
    clock = _Clock()
    answered = provider.answer

    class Late:
        def __init__(self, _sdk) -> None:
            pass

        def get_by_name(self, request, **options):
            provider.reads.append({"name": request.name, **options})

            def wait():
                clock.now += 25.0
                if isinstance(answered, BaseException):
                    raise answered
                return answered

            return SimpleNamespace(wait=wait)

    monkeypatch.setattr(compute, "InstanceServiceClient", Late)
    result = _example().observe_gateway(
        credentials, ACCOUNT, PROJECT, "gateway-a", budget=20.0, clock=clock
    )
    assert result == "unknown (deadline)"
    assert len(provider.reads) == 1
    assert 0 < provider.reads[0]["timeout"] <= 20.0
    assert provider.closed == 1


def test_example_shrinks_the_request_timeout_as_the_budget_is_spent(monkeypatch, credentials):
    provider = _Provider(answer=_instance())
    _install(monkeypatch, provider)
    clock = _Clock()
    original = provider.whoami

    def whoami(**options):
        clock.now += 5.0
        return original(**options)

    provider.whoami = whoami  # type: ignore[method-assign]
    result = _example().observe_gateway(
        credentials, ACCOUNT, PROJECT, "gateway-a", budget=20.0, clock=clock
    )
    assert result == "RUNNING"
    assert provider.reads[0]["timeout"] == 15.0
