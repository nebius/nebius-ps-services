"""Pin public deployment diagnostics across SDK error translation."""

import json
from types import SimpleNamespace

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError, RequestStatusExtended
from typer.testing import CliRunner

from nebius_vpngw import cli
from nebius_vpngw.deploy.authority_observation import AuthorityUnavailable
from nebius_vpngw.deploy.recovery import Invocation, RepairInspectionFailure, advice
from nebius_vpngw.deploy.replacement_cloud import CONVERSION_TERMINAL
from nebius_vpngw.deploy.vm_ha_cloud import RetryableHACloudError, VMHACloudAdapter
from nebius_vpngw.nebius.errors import rejection_code
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.reads import read_exact_id

PRIVATE = (
    "private-provider-text",
    "Bearer private-token",
    "-----BEGIN PRIVATE KEY-----",
    "psk=private-value",
    "#cloud-config",
    "private-request-body",
)


def fail_read(code, policy):
    def fail(_options):
        if code is None:
            raise TimeoutError("local deadline")
        error = RequestError(RequestStatusExtended(code, " ".join(PRIVATE), [], "r", "t", []))
        if hasattr(error, "add_note"):
            error.add_note(PRIVATE[2])
        raise error from RuntimeError(PRIVATE[3])

    read_exact_id(fail, kind="Compute instance", expected_id="vm", policy=policy)


@pytest.mark.parametrize("policy", [ReadPolicy(), ReadPolicy(runner=lambda call: call({}))])
@pytest.mark.parametrize("wrapper", ["repair", "package"])
@pytest.mark.parametrize(
    "code,ordinary,repair",
    [
        (
            StatusCode.PERMISSION_DENIED,
            "authentication-or-provider-unavailable",
            "provider-permission-denied",
        ),
        (
            StatusCode.UNAUTHENTICATED,
            "authentication-or-provider-unavailable",
            "provider-authentication-failed",
        ),
        (StatusCode.UNAVAILABLE, "unknown-failure", "provider-unavailable"),
        (StatusCode.DEADLINE_EXCEEDED, "operation-timeout", "operation-timeout"),
        (None, "operation-timeout", "operation-timeout"),
        (StatusCode.UNKNOWN, "unknown-failure", "unknown-failure"),
        (StatusCode.ABORTED, "unknown-failure", "unknown-failure"),
        (StatusCode.RESOURCE_EXHAUSTED, "unknown-failure", "unknown-failure"),
        ("pending", "waiting-for-authority", "waiting-for-authority"),
    ],
)
def test_recovery_through_public_json(
    monkeypatch, tmp_path, policy, wrapper, code, ordinary, repair
):
    path = tmp_path / "config.yaml"
    path.touch()
    monkeypatch.setattr(cli, "load_local_config", lambda _: {})
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *_: SimpleNamespace())

    if code == "pending":
        failure = AuthorityUnavailable("compute-read-timeout", attempts=3)
        expected = (ordinary, None)
    else:
        with pytest.raises(Exception) as caught:
            fail_read(code, policy)
        assert advice(Invocation("apply"), caught.value).reason_code == ordinary
        if wrapper == "repair":
            failure = RepairInspectionFailure("members")
            expected = (repair, None)
        else:
            failure = cli._VMHAAgentPackagePreparationFailed(1, None)
            expected = ("package-preparation-failed-member-1", ordinary)
        failure.__cause__ = caught.value

    def apply(**kwargs):
        kwargs["result_report"].started = True
        raise failure

    monkeypatch.setattr(cli, "_apply_impl", apply)
    recovery = advice(Invocation("apply"), failure)
    assert (recovery.reason_code, recovery.cause_code) == expected
    result = CliRunner().invoke(cli.app, ["apply", "-c", str(path), "--output-format", "json"])
    assert result.exit_code == 1
    for marker in PRIVATE:
        assert marker not in result.output
    public = json.loads(result.stdout)["recovery"]
    assert (public["reason_code"], public["cause_code"]) == expected


@pytest.mark.parametrize(
    "code,rejection", [(StatusCode.ABORTED, "ABORTED"), (StatusCode.RESOURCE_EXHAUSTED, None)]
)
def test_observation_and_submission_decisions_are_distinct(code, rejection):
    def read():
        fail_read(code, ReadPolicy(runner=lambda call: call({})))

    with pytest.raises(RetryableHACloudError) as caught:
        VMHACloudAdapter._call("observation", read)
    assert rejection_code(caught.value.__cause__) == rejection
    assert {
        "CreateRouteTableRequest": {"RESOURCE_EXHAUSTED"},
        "CreateRouteRequest": {"RESOURCE_EXHAUSTED"},
    } == CONVERSION_TERMINAL
