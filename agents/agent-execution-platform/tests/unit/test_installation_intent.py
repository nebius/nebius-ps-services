"""Private reservation admission never creates original bootstrap authority."""

import threading

import pytest
from tests.unit.test_installation_witness import witness_owner as witness_owner

from ai_support.deployment_control.installation_intent import reserve_intent
from ai_support.deployment_control.installation_intent_state import IntentError, target_key


def test_absent_original_record_refuses_without_creating_state(tmp_path, witness_owner):
    root = tmp_path.resolve() / "absent"
    root.mkdir(mode=0o700)
    with pytest.raises(IntentError):
        reserve_intent(root, "1" * 64, cancel_event=threading.Event(), witness=witness_owner)
    assert list(root.iterdir()) == []


def test_target_identity_excludes_mutable_operation_and_repository_aliases():
    intent = {
        "cluster_uid": "original-cluster-uid",
        "release_namespace": "aep",
        "release_name": "platform",
        "operation_id": "first",
    }
    first = target_key(intent)
    intent.update(operation_id="second", prefix="another", repository="alias")
    assert target_key(intent) == first
    intent["cluster_uid"] = "different-cluster-uid"
    assert target_key(intent) != first
