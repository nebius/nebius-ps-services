from __future__ import annotations

import pytest

from nebius_cxcli import destroy_generation as generation


def drift(before, after, *, address="module.vpc.nebius_vpc_v1_network.this[0]", **extra):
    return {
        "address": address,
        "mode": "managed",
        "type": "nebius_vpc_v1_network",
        "change": {
            "actions": ["update"],
            "before": before,
            "after": after,
            "after_unknown": {"id": False, "status": {"state": False}},
        },
        **extra,
    }


NETWORK = {"id": "vpcnetwork-1", "name": "net", "resource_version": 3, "updated_at": "t1"}


def test_bookkeeping_only_drift_on_an_unrelated_resource_does_not_block_destroy():
    row = drift(NETWORK, {**NETWORK, "resource_version": 4, "updated_at": "t2"})

    generation._validate_refresh_drift(
        {"resource_drift": [row]}, updates={}, absent={}, phase="preview"
    )


@pytest.mark.parametrize(
    "after",
    [
        {**NETWORK, "name": "renamed", "updated_at": "t2"},
        {**NETWORK, "id": "vpcnetwork-2", "updated_at": "t2"},
        NETWORK,
    ],
)
def test_other_drift_on_an_unrelated_resource_still_blocks_destroy(after):
    with pytest.raises(RuntimeError, match="Unrelated or identity-changing Terraform drift"):
        generation._validate_refresh_drift(
            {"resource_drift": [drift(NETWORK, after)]}, updates={}, absent={}, phase="preview"
        )


def test_unknown_or_deleted_unrelated_resources_still_block_destroy():
    unknown = drift(NETWORK, {**NETWORK, "updated_at": "t2"})
    unknown["change"]["after_unknown"] = {"id": True}
    deleted = drift(NETWORK, None)
    deleted["change"]["actions"] = ["delete"]
    for row in (unknown, deleted):
        with pytest.raises(RuntimeError, match="Unrelated or identity-changing Terraform drift"):
            generation._validate_refresh_drift(
                {"resource_drift": [row]}, updates={}, absent={}, phase="preview"
            )


def _values(network):
    return {
        "root_module": {
            "resources": [
                {
                    "address": "module.vpc.nebius_vpc_v1_network.this[0]",
                    "mode": "managed",
                    "type": "nebius_vpc_v1_network",
                    "values": network,
                }
            ]
        }
    }


def test_final_state_ignores_provider_bookkeeping_on_remaining_resources():
    frozen = {
        "remaining": {
            address: generation._remaining_digest(row)
            for address, row in generation._managed(_values(NETWORK)).items()
        },
        "outputs": generation._outputs(_values(NETWORK)),
    }
    assert frozen["remaining"]

    # Deleting the cluster bumps the parent network's bookkeeping fields.
    generation.validate_final_state(
        _values({**NETWORK, "resource_version": 63, "updated_at": "t9"}), frozen
    )

    with pytest.raises(RuntimeError, match="differ from the frozen final generation"):
        generation.validate_final_state(_values({**NETWORK, "name": "renamed"}), frozen)


FILESYSTEM = {
    "id": "computefilesystem-1",
    "name": "jail",
    "size_gibibytes": 512,
    "status": {"state": "READY", "read_write_attachments": ["computeinstance-1"]},
}


def test_attachment_list_drift_on_a_retained_filesystem_does_not_block_destroy():
    detached = {**FILESYSTEM, "status": {"state": "READY", "read_write_attachments": []}}
    address = 'module.sfs.nebius_compute_v1_filesystem.this["jail"]'

    generation._validate_refresh_drift(
        {"resource_drift": [drift(FILESYSTEM, detached, address=address)]},
        updates={},
        absent={},
        phase="preview",
    )
    assert generation._remaining_digest({"values": FILESYSTEM}) == generation._remaining_digest(
        {"values": detached}
    )


@pytest.mark.parametrize(
    "after",
    [
        {**FILESYSTEM, "status": {"state": "ERROR", "read_write_attachments": []}},
        {**FILESYSTEM, "size_gibibytes": 1024},
    ],
)
def test_other_filesystem_drift_still_blocks_destroy(after):
    with pytest.raises(RuntimeError, match="Unrelated or identity-changing Terraform drift"):
        generation._validate_refresh_drift(
            {"resource_drift": [drift(FILESYSTEM, after)]}, updates={}, absent={}, phase="preview"
        )
    assert generation._remaining_digest({"values": FILESYSTEM}) != generation._remaining_digest(
        {"values": after}
    )


ALLOCATION = {
    "id": "vpcallocation-1",
    "name": "gateway-public-ip",
    "status": {"state": "ALLOCATED", "assignment": None},
}


def test_assignment_of_a_retained_gateway_address_does_not_block_destroy():
    assigned = {
        **ALLOCATION,
        "status": {"state": "ASSIGNED", "assignment": {"network_interface": "eth0"}},
    }
    attached_disk = (
        {"id": "computedisk-1", "status": {"state": "READY"}},
        {"id": "computedisk-1", "status": {"state": "READY", "read_write_attachment": "vm-1"}},
    )

    generation._validate_refresh_drift(
        {
            "resource_drift": [
                drift(ALLOCATION, assigned, address="module.wg.nebius_vpc_v1_allocation.public[0]"),
                drift(*attached_disk, address="module.wg.module.vm.nebius_compute_v1_disk.boot[0]"),
            ]
        },
        updates={},
        absent={},
        phase="preview",
    )


def test_a_retained_address_entering_another_state_still_blocks_destroy():
    failed = {**ALLOCATION, "status": {"state": "ERROR", "assignment": None}}
    with pytest.raises(RuntimeError, match="Unrelated or identity-changing Terraform drift"):
        generation._validate_refresh_drift(
            {"resource_drift": [drift(ALLOCATION, failed)]}, updates={}, absent={}, phase="preview"
        )
