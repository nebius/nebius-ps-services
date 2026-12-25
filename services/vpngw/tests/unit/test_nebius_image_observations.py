"""Image observations and typed provisioning reads against the legacy code."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.compute import v1
from tests import legacy_provisioning, observed

from nebius_vpngw.deploy import provisioning_inventory
from nebius_vpngw.nebius import compute, observations, provisioning
from nebius_vpngw.nebius.errors import NebiusIdentityError

UNKNOWN = b"\xf8\x3e\x07"  # field 999, varint 7


def legacy_image_family(image):
    """vm_manager's former attached-disk image family read (verbatim)."""
    return str(getattr(getattr(image, "spec", None), "image_family", "") or "")


@pytest.mark.parametrize("family", ["ubuntu24.04-driverless", ""])
def test_image_fields_match_the_legacy_reads(family):
    message = observed.image_message(id="computeimage-a", image_family=family)
    image = observations.image(message)
    assert image.image_family == legacy_image_family(message)
    assert image.id == message.metadata.id  # _resolve_boot_image_id: image.metadata.id


@pytest.mark.parametrize("change", [None, "revision", "updated", "labels", "spec", "unknown"])
def test_image_provisioning_snapshot_matches_the_legacy_digest(change):
    message = observed.image_message(id="computeimage-a", resource_version=3)
    before = provisioning.snapshot("image", observations.image(message), status=False)
    assert before == legacy_provisioning.snapshot("image", message, status=False)
    if change == "revision":
        message.metadata.resource_version = 4
    elif change == "updated":
        message.metadata.__pb2_message__.updated_at.seconds = 100
    elif change == "labels":
        message.metadata.labels = {"unreviewed": "label"}
    elif change == "spec":
        message.spec.image_family = "other"
    elif change == "unknown":
        message.__pb2_message__.spec.MergeFromString(UNKNOWN)
    after = provisioning.snapshot("image", observations.image(message), status=False)
    assert after == legacy_provisioning.snapshot("image", message, status=False)
    assert (after == before) == (change in {None, "revision", "updated"})


def test_unversioned_image_refuses_as_before():
    message = observed.image_message(resource_version=0)
    with pytest.raises(RuntimeError, match="versioned") as legacy:
        legacy_provisioning.snapshot("image", message, status=False)
    with pytest.raises(RuntimeError, match="versioned") as current:
        provisioning.snapshot("image", observations.image(message), status=False)
    assert str(current.value) == str(legacy.value)


def test_provisioning_refuses_raw_messages():
    message = observed.image_message()
    with pytest.raises(TypeError):
        provisioning.snapshot("image", message, status=False)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "change,field",
    [(None, None), ("id", "id-missing"), ("family", "family"), ("parent", "parent")],
)
def test_latest_image_identity_refusals_are_unchanged(monkeypatch, change, field):
    message = observed.image_message(id="computeimage-a", parent_id="project-public-images")
    if change == "id":
        message.metadata.id = ""
    elif change == "family":
        message.spec.image_family = "foreign"
    elif change == "parent":
        message.metadata.parent_id = "project-other"
    service = Mock()
    service.get_latest_by_family.return_value.wait.return_value = message
    monkeypatch.setattr(v1, "ImageServiceClient", lambda _sdk: service)

    def read():
        return compute.get_latest_image_by_family(
            object(), family="ubuntu24.04-driverless", parent_id="project-public-images"
        )

    if field is None:
        assert read() == observations.image(message)
    else:
        with pytest.raises(NebiusIdentityError) as caught:
            read()
        assert caught.value.field == field


def _services(**compute_reads):
    return SimpleNamespace(compute=SimpleNamespace(**compute_reads), vpc=SimpleNamespace())


def test_typed_provisioning_read_enforces_the_kind_observation():
    image = observations.image(observed.image_message(id="computeimage-a"))
    services = _services(get_image=lambda **_: image)
    assert provisioning_inventory.read(services, "image", "computeimage-a") is image  # type: ignore[arg-type]

    disk = observations.disk(observed.disk_message(id="computeimage-a"))
    wrong = _services(get_image=lambda **_: disk)
    with pytest.raises(RuntimeError, match="different resource"):
        provisioning_inventory.read(wrong, "image", "computeimage-a")  # type: ignore[arg-type]
    with pytest.raises(KeyError):
        provisioning_inventory.read(services, "unknown", "x")  # type: ignore[arg-type]
    assert set(provisioning_inventory.KIND_TYPES) == provisioning_inventory.RESOURCE_KINDS


def test_image_observation_is_detached_and_frozen():
    message = observed.image_message(image_family="a")
    image = observations.image(message)
    message.spec.image_family = "b"
    assert image.image_family == "a"
    with pytest.raises(AttributeError):
        image.image_family = "c"  # type: ignore[misc]
