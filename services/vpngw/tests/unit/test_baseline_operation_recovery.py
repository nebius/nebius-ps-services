"""Reopen accepted provisioning journals produced by #314 at aac4766c."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc

from nebius_vpngw.deploy.provisioning_journal import ProvisioningJournal
from nebius_vpngw.deploy.provisioning_plan import Request
from nebius_vpngw.deploy.replacement_cloud import Cloud, effect_key, message_digest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "nebius_312"


@pytest.mark.parametrize(
    "label,module,service_name",
    [("route", vpc, "RouteServiceClient"), ("instance", compute, "InstanceServiceClient")],
)
def test_baseline_accepted_journal_resumes_on_original_service(
    tmp_path, monkeypatch, label, module, service_name
):
    root = tmp_path.resolve() / "state"
    root.mkdir(mode=0o700)
    checkpoint = root / "recovery.json"
    checkpoint.write_bytes((FIXTURES / f"{label}.json").read_bytes())
    checkpoint.chmod(0o600)

    service = Mock()
    operation = SimpleNamespace(
        id=f"accepted-{label}",
        resource_id=f"created-{label}",
        sync_wait=Mock(),
        successful=lambda: True,
    )
    lookup = service.operation_service.return_value.get
    lookup.return_value.wait.return_value = operation
    monkeypatch.setattr(module, service_name, lambda sdk: service)

    with ProvisioningJournal("project-a", "gateway", root=root) as journal:
        transaction = journal.state["transaction"]
        key = effect_key(transaction["approval"], 0, label, transaction["execution_id"])
        record = transaction["operations"][key]
        assert record["status"] == "accepted"
        recipe = Request.parse(transaction["plan"]["requests"][0])
        request = recipe.resolve({}, bootstrap="synthetic bootstrap" if recipe.guest else None)
        assert message_digest(request) == record["request_sha256"]
        cloud = Cloud(
            object(),
            journal,
            operation_scope=transaction["execution_id"],
            restore_request=lambda record: request,
        )
        cloud.settle()
        journal.verified(recipe, request)
        journal.complete()

    with ProvisioningJournal("project-a", "gateway", root=root) as reopened:
        assert reopened.state["bindings"][label]["resource_id"] == f"created-{label}"
        record = reopened.state["transaction"]["operations"][key]
        assert record["status"] == "settled"
        assert record["submission_count"] == 1
        assert record["cloud_operation_id"] == operation.id
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == operation.id
    service.create.assert_not_called()
