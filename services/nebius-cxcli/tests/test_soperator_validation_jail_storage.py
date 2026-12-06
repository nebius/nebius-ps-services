"""The acceptance storage snapshot inspects the objects that actually back the active Jail rootfs."""

from __future__ import annotations

from nebius_cxcli.soperator_adapter import JAIL_MOUNT_DAEMONSET_NAME
from nebius_cxcli.soperator_validation import _soperator_jail_storage_from_chart_row


def test_slot_owned_rootfs_names_the_active_slot_and_adapter_mount():
    row = {
        "values": {
            "jailRootfs": {
                "strategy": "activePassive",
                "activeSlot": "slot-b",
                "passiveSlot": "slot-a",
                "adoption": {"activeSource": "slot"},
            }
        }
    }

    assert _soperator_jail_storage_from_chart_row(row) == {
        "pvc_name": "jail-rootfs-slot-b-pvc",
        "pv_name": "jail-rootfs-slot-b-pv",
        "mount_daemonset_name": JAIL_MOUNT_DAEMONSET_NAME,
        "local_path": "/mnt/jail-store/rootfs/slot-b",
    }


def test_legacy_rootfs_and_plain_values_keep_the_legacy_object_names():
    legacy = {
        "values": {
            "jailRootfs": {
                "strategy": "activePassive",
                "adoption": {"activeSource": "legacy-rootfs"},
            }
        }
    }

    for row in (legacy, {"values": {}}, {"values": {"jailRootfs": {"strategy": "other"}}}):
        names = _soperator_jail_storage_from_chart_row(row)
        assert (names["pvc_name"], names["pv_name"], names["mount_daemonset_name"]) == (
            "jail-pvc",
            "jail-pv",
            "jail-mount",
        )
