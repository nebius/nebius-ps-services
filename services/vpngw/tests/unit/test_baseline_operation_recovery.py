"""Reopen accepted provisioning journals written by the release before the typed client."""

import base64
import hashlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc

from nebius_vpngw.deploy.provisioning_journal import ProvisioningJournal
from nebius_vpngw.deploy.provisioning_plan import Request
from nebius_vpngw.deploy.replacement_cloud import Cloud, effect_key
from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_request_kwargs
from nebius_vpngw.nebius.client import CliProfile, NebiusClient
from nebius_vpngw.nebius.identities import IdempotencyKey

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "accepted_journals"
BASELINES = {
    "route": (
        vpc,
        "RouteServiceClient",
        "ChISB3RhYmxlLWEaB3JvdXRlLWESDxINCgsxMC4wLjAuMC8yNA==",
        "42ac78887d41db233e99f535a472f1d8c7c261efc603773a7d150dca19d01266",
    ),
    "instance": (
        compute,
        "InstanceServiceClient",
        "ChYSCXByb2plY3QtYRoJZ2F0ZXdheS0wEhVCE3N5bnRoZXRpYyBib290c3RyYXA=",
        "517464252e79c3df2c114b19291b86abc654e73bac9af657cacfa845de91e35d",
    ),
}


@pytest.mark.parametrize("label", list(BASELINES))
def test_baseline_accepted_journal_resumes_on_original_service(tmp_path, label):
    root = tmp_path.resolve() / "state"
    root.mkdir(mode=0o700)
    checkpoint = root / "recovery.json"
    checkpoint.write_bytes((FIXTURES / f"{label}.json").read_bytes())
    checkpoint.chmod(0o600)
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), label, str(root)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def reopen(label: str, root: Path) -> None:
    module, service_name, serialized, wire_key = BASELINES[label]
    service = Mock()
    operation = SimpleNamespace(
        id=f"accepted-{label}",
        resource_id=f"created-{label}",
        sync_wait=Mock(),
        done=lambda: True,
        successful=lambda: True,
    )
    lookup = service.operation_service.return_value.get
    lookup.return_value.wait.return_value = operation

    transport = SimpleNamespace(sync_close=Mock())
    with (
        patch("nebius_vpngw.nebius.sdk.build_operator_sdk_client", return_value=transport),
        NebiusClient.open(CliProfile()) as client,
        patch.object(module, service_name, return_value=service) as factory,
        ProvisioningJournal("project-a", "gateway", root=root) as journal,
    ):
        transaction = journal.state["transaction"]
        key = effect_key(transaction["approval"], 0, label, transaction["execution_id"])
        record = transaction["operations"][key]
        assert record["status"] == "accepted"
        recipe = Request.parse(transaction["plan"]["requests"][0])
        request = recipe.resolve({}, bootstrap="synthetic bootstrap" if recipe.guest else None)
        assert base64.b64decode(request.protobuf) == base64.b64decode(serialized)
        assert request.sha256 == hashlib.sha256(base64.b64decode(serialized)).hexdigest()
        assert request.sha256 == record["request_sha256"]
        [(header, value)] = vm_ha_request_kwargs(key)["metadata"]
        assert header == "x-idempotency-key" and type(value) is IdempotencyKey
        assert value == wire_key
        cloud = Cloud(
            client,
            journal,
            operation_scope=transaction["execution_id"],
            restore_request=lambda record: request,
        )
        cloud.settle()
        journal.verified(recipe, request)
        journal.complete()

    transport.sync_close.assert_called_once_with()
    factory.assert_called_once_with(transport)
    with ProvisioningJournal("project-a", "gateway", root=root) as reopened:
        assert reopened.state["bindings"][label]["resource_id"] == f"created-{label}"
        record = reopened.state["transaction"]["operations"][key]
        assert record["status"] == "settled"
        assert record["submission_count"] == 1
        assert record["cloud_operation_id"] == operation.id
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == operation.id
    assert [call[0] for call in service.mock_calls] == [
        "operation_service",
        "operation_service().get",
        "operation_service().get().wait",
    ]


if __name__ == "__main__":
    reopen(sys.argv[1], Path(sys.argv[2]))
