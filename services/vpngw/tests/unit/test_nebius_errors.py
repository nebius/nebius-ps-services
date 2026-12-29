"""Rendered SDK failures and retry authority at the public service boundary."""

import logging
import traceback
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest
from grpc import StatusCode
from grpc.aio import AioRpcError, Metadata
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common.v1 import QuotaFailure, ServiceError, TooManyRequests
from nebius.api.nebius.compute import v1 as compute
from tests.sdk_boundary import cloud_client, serve

from nebius_vpngw.deploy.vm_ha_cloud import (
    RetryableHACloudError,
    VMHACloudAdapter,
    read_vm_ha_cloud,
    vm_ha_observation_budget,
)
from nebius_vpngw.nebius.client import BearerToken, NebiusClient
from nebius_vpngw.nebius.errors import (
    FailureKind,
    NebiusCredentialError,
    NebiusReadUnavailable,
    OperationUnavailable,
    SubmissionRejected,
    SubmissionUncertain,
    failure_kind,
)
from nebius_vpngw.nebius.operations import OperationStatusError, operation_outcome
from nebius_vpngw.nebius.pagination import NebiusPaginationError, listing_failure
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.prepared import PreparedRequest
from nebius_vpngw.nebius.reads import read_exact_id, read_exact_name

PRIVATE = (
    "Bearer private-token",
    "-----BEGIN PRIVATE KEY-----",
    "psk=private-value",
    "#cloud-config",
    '{"body":"private-request"}',
)


def provider(code, details=()):
    return RequestError(
        RequestStatusExtended(code, " ".join(PRIVATE), [], "request-id", "trace-id", list(details))
    )


@pytest.fixture(params=["direct", "runner"])
def policy(request):
    if request.param == "direct":
        return ReadPolicy()
    return ReadPolicy(runner=lambda call: call({}))


@pytest.mark.parametrize(
    "code,category",
    [
        (StatusCode.NOT_FOUND, FailureKind.NOT_FOUND),
        (StatusCode.UNAUTHENTICATED, FailureKind.AUTHENTICATION),
        (StatusCode.PERMISSION_DENIED, FailureKind.PERMISSION),
        (StatusCode.ABORTED, FailureKind.ABORTED),
        (StatusCode.ALREADY_EXISTS, FailureKind.ALREADY_EXISTS),
        (StatusCode.INVALID_ARGUMENT, FailureKind.INVALID_REQUEST),
        (StatusCode.RESOURCE_EXHAUSTED, FailureKind.EXHAUSTED),
        (StatusCode.UNAVAILABLE, FailureKind.UNAVAILABLE),
        (StatusCode.DEADLINE_EXCEEDED, FailureKind.PROVIDER_DEADLINE),
        (StatusCode.DATA_LOSS, FailureKind.UNKNOWN),
    ],
)
def test_only_verified_optional_absence_can_trigger_creation(monkeypatch, policy, code, category):
    raw = provider(code)
    service = Mock()
    service.get_by_name.return_value.wait.side_effect = raw
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: service)
    with cloud_client() as owner:

        def lookup(optional):
            return owner.compute.get_instance_by_name(
                project_id="project",
                name="vm",
                policy=policy,
                allow_absence=optional,
            )

        with pytest.raises(NebiusReadUnavailable) as required:
            lookup(False)
        assert required.value.__cause__ is raw
        assert required.value.category is category
        assert required.value.code == code.name
        if category is FailureKind.NOT_FOUND:
            assert lookup(True) is None
        else:
            with pytest.raises(NebiusReadUnavailable):
                lookup(True)
    assert service.get_by_name.call_count == 2


@pytest.mark.parametrize(
    "detail,kind",
    [
        (ServiceError(too_many_requests=TooManyRequests()), FailureKind.THROTTLED),
        (ServiceError(quota_failure=QuotaFailure()), FailureKind.QUOTA),
    ],
)
def test_exhaustion_requires_structured_evidence(detail, kind, policy):
    raw = provider(StatusCode.RESOURCE_EXHAUSTED, [detail])
    with pytest.raises(NebiusReadUnavailable) as failure:
        read_exact_id(Mock(side_effect=raw), kind="Network", expected_id="network", policy=policy)
    assert failure_kind(failure.value) is kind
    assert failure.value.code == "RESOURCE_EXHAUSTED"


def assert_safe(error, caplog):
    try:
        raise error
    except Exception:
        logging.getLogger("test.vpngw").exception("Adapter failure: %r", error)
    text = str(error) + repr(error) + "".join(traceback.format_exception(error)) + caplog.text
    assert "Adapter failure" in text
    for secret in PRIVATE:
        assert secret not in text


def test_rendered_nested_cause_keeps_frames_ids_and_notes_private(policy, caplog):
    grpc_error = AioRpcError(StatusCode.INTERNAL, Metadata(), Metadata(), PRIVATE[0], PRIVATE[1])
    inner = RuntimeError(PRIVATE[2])
    inner.__cause__ = grpc_error
    raw = provider(StatusCode.PERMISSION_DENIED)
    raw.__cause__ = inner
    if hasattr(raw, "add_note"):
        raw.add_note(PRIVATE[3])
        inner.add_note(PRIVATE[4])
    with pytest.raises(NebiusReadUnavailable) as caught:
        read_exact_id(Mock(side_effect=raw), kind="Network", expected_id="net", policy=policy)
    failure = caught.value
    assert failure.__cause__ is raw and raw.__cause__ is inner and inner.__cause__ is grpc_error
    assert raw.__traceback__ is not None
    assert (failure.request_id, failure.trace_id) == ("request-id", "trace-id")
    assert (failure.action, failure.kind, failure.resource_id) == ("get", "Network", "net")
    assert_safe(failure, caplog)


@pytest.mark.parametrize("logger_name", ["nebius.aio.token.renewable", "nebius.aio.token.file"])
def test_token_filters_survive_client_close_without_accumulating(logger_name, caplog, monkeypatch):
    logger = logging.getLogger(logger_name)
    caplog.set_level(logging.DEBUG, logger=logger_name)
    # Isolate this test from filters already installed by earlier client opens.
    monkeypatch.setattr(logger, "filters", [])
    with patch("nebius.sdk.SDK", side_effect=lambda **_options: NS(sync_close=Mock())):
        for _ in range(3):
            with NebiusClient.open(BearerToken(explicit_token=PRIVATE[0])):
                assert len(logger.filters) == 1

    assert len(logger.filters) == 1
    logger.debug("token refresh %s", PRIVATE[0])
    try:
        raise ValueError(PRIVATE[1])
    except ValueError:
        logger.exception("refresh failed")
    logger.info("refresh complete")
    assert [record.message for record in caplog.records if record.name == logger_name] == [
        "refresh complete"
    ]


def test_sdk_retry_log_cannot_publish_request_before_translation(caplog):
    raw = provider(StatusCode.UNAVAILABLE)
    logger = logging.getLogger("nebius.aio.request")
    caplog.set_level(logging.DEBUG, logger=logger.name)

    def build(**_options):
        try:
            raise raw
        except RequestError:
            logger.exception("request attempt 1 for %s failed but will be retried", PRIVATE)
            logger.debug("RPC Debug info: %s", PRIVATE)
            raise

    with patch("nebius.sdk.SDK", side_effect=build), pytest.raises(NebiusCredentialError) as caught:
        NebiusClient.open(BearerToken(explicit_token=PRIVATE[0]))
    assert caught.value.__cause__ is raw
    assert_safe(caught.value, caplog)


@pytest.mark.parametrize("bug", [TypeError("bad argument"), AssertionError("invariant")])
def test_programming_errors_are_unmodified(policy, bug):
    before = bug.args
    with pytest.raises(type(bug)) as caught:
        read_exact_id(Mock(side_effect=bug), kind="Subnet", expected_id="subnet", policy=policy)
    assert caught.value is bug and bug.args == before


def test_implicit_unrelated_failure_is_not_rewritten(policy, caplog):
    unrelated = TypeError("unrelated bug")
    raw = provider(StatusCode.UNAVAILABLE)
    try:
        raise unrelated
    except TypeError:
        with pytest.raises(NebiusReadUnavailable) as caught:
            read_exact_id(Mock(side_effect=raw), kind="Network", expected_id="net", policy=policy)
    assert str(unrelated) == "unrelated bug"
    assert raw.__context__ is unrelated
    assert_safe(caught.value, caplog)


@pytest.mark.parametrize("run", [False, True])
def test_each_page_uses_remaining_budget_and_incomplete_inventory_never_escapes(
    monkeypatch, run, caplog
):
    now = [0.0]
    calls = []
    denied = provider(StatusCode.PERMISSION_DENIED)

    def page(request, **options):
        calls.append((request.page_token, options))
        now[0] += 0.25
        if not request.page_token:
            return NS(items=[NS(id="first")], next_page_token="next")
        if run and len(calls) == 2:
            raise provider(StatusCode.UNAVAILABLE)
        raise denied

    def runner(call):
        return read_vm_ha_cloud(
            call,
            clock=lambda: now[0],
            sleep=lambda delay: now.__setitem__(0, now[0] + delay),
            jitter=lambda: 0,
        )

    def options():
        return {"timeout": 2 - now[0], "retries": 1}

    selected = ReadPolicy(runner=runner) if run else ReadPolicy(request_kwargs=options)
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: NS(list=page))
    with (
        cloud_client() as owner,
        vm_ha_observation_budget(seconds=2, clock=lambda: now[0]),
        pytest.raises(NebiusPaginationError) as caught,
    ):
        owner.compute.list_instances(project_id="project", page_size=1, policy=selected)
    failure = caught.value
    assert failure.__cause__ is denied and failure.code == "PERMISSION_DENIED"
    assert failure.attempts == (2 if run else 1)
    assert (failure.request_id, failure.correlation_id) == ("request-id", "trace-id")
    assert (failure.action, failure.resource_id) == ("list", "project")
    assert [token for token, _ in calls] == (["", "next", "next"] if run else ["", "next"])
    assert [opts["timeout"] for _, opts in calls] == pytest.approx(
        [1.8, 1.55, 1.2] if run else [2, 1.75]
    )
    for _, opts in calls:
        assert opts["retries"] == 1
        if run:
            assert opts["auth_timeout"] == opts["per_retry_timeout"] == opts["timeout"]
    assert_safe(failure, caplog)


@pytest.mark.parametrize("run", [False, True])
def test_late_response_confers_no_authority(run):
    now = [0.0]

    def read(_options):
        now[0] = 3
        return NS(metadata=NS(id="net"))

    def runner(call):
        return read_vm_ha_cloud(call, clock=lambda: now[0])

    selected = ReadPolicy(runner=runner) if run else ReadPolicy()
    with (
        pytest.raises(TimeoutError) as caught,
        vm_ha_observation_budget(seconds=2, clock=lambda: now[0]),
    ):
        read_exact_id(read, kind="Network", expected_id="net", policy=selected)
    assert failure_kind(caught.value) is FailureKind.LOCAL_DEADLINE


@pytest.mark.parametrize(
    "code,failure",
    [
        (StatusCode.ABORTED, SubmissionRejected),
        (StatusCode.RESOURCE_EXHAUSTED, SubmissionUncertain),
        (StatusCode.UNAVAILABLE, SubmissionUncertain),
    ],
)
def test_submission_is_not_retried_and_does_not_expose_request(monkeypatch, code, failure, caplog):
    raw = provider(code)
    submit = Mock(return_value=NS(wait=Mock(side_effect=raw)))
    serve(monkeypatch, submit)
    with cloud_client() as owner, pytest.raises(failure) as caught:
        owner.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm")))
    submit.assert_called_once()
    assert caught.value.__cause__ is raw
    assert (caught.value.action, caught.value.resource_id) == ("stop", "vm")
    assert_safe(caught.value, caplog)


def test_failed_reopened_poll_preserves_receipt_service_and_attempts(monkeypatch, caplog):
    raw = provider(StatusCode.UNAVAILABLE)
    submit = Mock()
    poll = Mock(side_effect=raw)
    serve(monkeypatch, submit, operation_get=poll)

    with cloud_client() as owner:
        reference = owner.operations.ref("StopInstanceRequest", "op")
        with pytest.raises(OperationUnavailable) as caught:
            reference.poll_once(ReadPolicy())
    failure = caught.value
    assert failure.service == ".nebius.compute.v1.InstanceService"
    assert failure.operation_id == "op" and failure.code == "UNAVAILABLE"
    assert (failure.attempts, failure.request_id, failure.trace_id) == (1, "request-id", "trace-id")
    assert failure.__cause__.__cause__ is raw
    poll.assert_called_once()
    submit.assert_not_called()
    assert_safe(failure, caplog)


@pytest.mark.parametrize("run", [False, True])
def test_missing_credentials_are_never_an_optional_resource_miss(run):
    raw = provider(StatusCode.NOT_FOUND)
    credentials = Mock(side_effect=raw)
    policy = ReadPolicy(runner=credentials) if run else ReadPolicy(request_kwargs=credentials)
    read = Mock()
    with pytest.raises(NebiusReadUnavailable) as caught:
        read_exact_name(
            read,
            kind="Network",
            project_id="project",
            name="name",
            allow_absence=True,
            policy=policy,
        )
    read.assert_not_called()
    assert caught.value.__cause__ is raw and caught.value.attempts == 0
    assert failure_kind(caught.value) is FailureKind.UNKNOWN


@pytest.mark.parametrize("run", [False, True])
def test_ha_grpc_transport_retry_remains_with_the_runner(run, caplog):
    raw = AioRpcError(StatusCode.UNAVAILABLE, Metadata(), Metadata(), PRIVATE[0], PRIVATE[1])
    network = NS(metadata=NS(id="net"))
    read = Mock(side_effect=[raw, network])
    sleep = Mock()

    def runner(call):
        return read_vm_ha_cloud(call, sleep=sleep)

    def lookup():
        return read_exact_id(read, kind="Network", expected_id="net", policy=selected)

    selected = ReadPolicy(runner=runner) if run else ReadPolicy()
    if run:
        assert VMHACloudAdapter._call("read", lookup) is network
        sleep.assert_called_once()
        assert read.call_count == 2
        return

    with pytest.raises(RetryableHACloudError) as caught:
        VMHACloudAdapter._call("read", lookup)
    assert caught.value.__cause__.__cause__ is raw
    read.assert_called_once()
    assert_safe(caught.value, caplog)


def test_ha_raw_callback_renders_only_safe_transport_text(caplog):
    raw = provider(StatusCode.ABORTED)
    with pytest.raises(RetryableHACloudError) as caught:
        VMHACloudAdapter._call("read", Mock(side_effect=raw))
    assert caught.value.__cause__ is raw
    assert_safe(caught.value, caplog)


def test_failed_page_preparation_cannot_prove_absence(monkeypatch):
    service = Mock()
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: service)
    raw = provider(StatusCode.NOT_FOUND)
    policy = ReadPolicy(request_kwargs=Mock(side_effect=raw))
    with cloud_client() as owner, pytest.raises(NebiusPaginationError) as caught:
        owner.compute.list_instances(project_id="project", page_size=1, policy=policy)
    assert caught.value.__cause__ is raw and caught.value.attempts == 0
    assert listing_failure(caught.value) is FailureKind.UNKNOWN
    service.list.assert_not_called()


def test_unreadable_terminal_status_does_not_erase_acceptance(monkeypatch, caplog):
    raw = provider(StatusCode.UNAVAILABLE)
    operation = NS(id="op", done=lambda: True, successful=Mock(side_effect=raw))
    submit = Mock(return_value=NS(wait=lambda: operation))
    serve(monkeypatch, submit)
    with cloud_client() as owner:
        accepted = owner.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm")))
        with pytest.raises(OperationStatusError) as caught:
            operation_outcome(accepted)
    failure = caught.value
    assert failure.operation_id == accepted.id == "op"
    assert failure.service == ".nebius.compute.v1.InstanceService"
    assert failure.request_id == "request-id" and failure.code == "UNAVAILABLE"
    assert failure.__cause__ is raw
    submit.assert_called_once()
    assert_safe(failure, caplog)
