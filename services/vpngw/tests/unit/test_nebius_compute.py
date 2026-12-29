from types import SimpleNamespace
from unittest.mock import Mock

import grpc
import pytest
from nebius.aio.service_error import RequestError
from nebius.api.nebius.compute import v1
from tests import observed

from nebius_vpngw.nebius import compute, observations
from nebius_vpngw.nebius.errors import NebiusIdentityError, NebiusReadUnavailable
from nebius_vpngw.nebius.policy import WORKSTATION_EXACT_READ, ReadPolicy


def test_instance_name_accepts_only_typed_absence_and_can_propagate_it(monkeypatch):
    missing = RequestError(SimpleNamespace(code=grpc.StatusCode.NOT_FOUND))
    service = Mock()
    service.get_by_name.return_value.wait.side_effect = missing
    monkeypatch.setattr(v1, "InstanceServiceClient", lambda _sdk: service)
    arguments = dict(project_id="project-a", name="gateway", policy=WORKSTATION_EXACT_READ)

    assert compute.get_instance_by_name(object(), **arguments) is None
    with pytest.raises(NebiusReadUnavailable) as caught:
        compute.get_instance_by_name(object(), **arguments, allow_absence=False)

    assert caught.value.__cause__ is missing
    assert service.get_by_name.call_count == 2
    assert service.get_by_name.call_args.args[0].parent_id == "project-a"
    assert service.get_by_name.call_args.args[0].name == "gateway"


def test_authority_runner_owns_compute_service_construction_and_wait(monkeypatch):
    sdk = object()
    service = Mock()
    value = observed.instance_message(id="compute-a")
    service.get.return_value.wait.return_value = value
    unavailable = RequestError(SimpleNamespace(code=grpc.StatusCode.UNAVAILABLE))
    factory = Mock(side_effect=[unavailable, service])
    monkeypatch.setattr(v1, "InstanceServiceClient", factory)
    remaining_budget = [12.0]
    delays = []

    def sleep(delay):
        delays.append(delay)
        remaining_budget[0] = 8.0

    def runner(read):
        return compute.retry_authority_read(
            read, remaining=lambda: remaining_budget[0], sleep=sleep, jitter=lambda: 0.0
        )

    assert (
        compute.get_instance(sdk, instance_id="compute-a", policy=ReadPolicy(runner=runner))
        == observations.instance(value)
    )
    assert [call.args for call in factory.call_args_list] == [(sdk,), (sdk,)]
    assert delays == [0.1]
    assert service.get.call_args.kwargs == {
        "auth_timeout": 7.8,
        "per_retry_timeout": 7.8,
        "retries": 1,
        "timeout": 7.8,
    }
    assert service.get.return_value.wait.call_count == 1


@pytest.mark.parametrize("parent", [None, "project-public-images"])
def test_latest_image_reads_exact_family_with_explicit_or_implicit_parent(monkeypatch, parent):
    service = Mock()
    image = observed.image_message(id="computeimage-a", parent_id="project-public-images")
    service.get_latest_by_family.return_value.wait.return_value = image
    monkeypatch.setattr(v1, "ImageServiceClient", lambda _sdk: service)

    found = compute.get_latest_image_by_family(
        object(), family="ubuntu24.04-driverless", parent_id=parent
    )
    assert (found.id, found.parent_id, found.image_family) == (
        "computeimage-a",
        "project-public-images",
        "ubuntu24.04-driverless",
    )
    request = service.get_latest_by_family.call_args.args[0]
    assert request.image_family == "ubuntu24.04-driverless"
    assert request.parent_id == (parent or "")
    image.spec.image_family = "foreign-family"
    with pytest.raises(NebiusIdentityError) as caught:
        compute.get_latest_image_by_family(
            object(), family="ubuntu24.04-driverless", parent_id=parent
        )
    assert caught.value.field == "family"


def test_disk_inventory_uses_supported_page_size_and_recomputes_options_between_pages(monkeypatch):
    service = Mock()
    disk = observed.disk_message(id="disk-a", parent_id="project-a")
    service.list.side_effect = [
        SimpleNamespace(items=[], next_page_token="next"),
        SimpleNamespace(items=[disk], next_page_token=""),
    ]
    options = Mock(side_effect=[{"timeout": 9.0}, {"timeout": 3.0}])
    monkeypatch.setattr(v1, "DiskServiceClient", lambda _sdk: service)

    assert compute.list_disks(
        object(), project_id="project-a", policy=ReadPolicy(request_kwargs=options)
    ) == (observations.disk(disk),)
    calls = service.list.call_args_list
    assert [call.args[0].page_size for call in calls] == [500, 500]
    assert [call.args[0].parent_id for call in calls] == ["project-a", "project-a"]
    assert [call.args[0].page_token for call in calls] == ["", "next"]
    assert [call.kwargs for call in calls] == [{"timeout": 9.0}, {"timeout": 3.0}]
