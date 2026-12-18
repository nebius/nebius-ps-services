"""Private reservation admission never creates original bootstrap authority."""

import threading
from types import SimpleNamespace

import pytest
from tests.unit.test_installation_witness import witness_owner as witness_owner

from ai_support.deployment_control.installation_intent import _observe, reserve_intent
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


@pytest.mark.parametrize("phase", ["bound", "prepared", "dispatched"])
def test_observation_rejects_nonterminal_local_state_before_transport(phase):
    state = SimpleNamespace(value={"phase": phase})
    with pytest.raises(IntentError):
        _observe(state, object(), object())


@pytest.mark.parametrize("fault", [None, "candidate", "missing", "prepared", "branch"])
def test_observation_requires_exact_terminal_evidence_and_has_no_write_owner(fault):
    calls = []

    class ReadGit:
        def fetch(self):
            calls.append("fetch")
            return "head"

        def candidate(self):
            calls.append("candidate")
            return "other" if fault == "candidate" else "original"

        def observed(self, head, candidate):
            calls.append("readback")
            assert (head, candidate) == ("head", "original")
            return fault != "branch"

    class ReadWitness:
        def ready(self):
            calls.append("ready")

        def read(self, candidate):
            calls.append("witness")
            assert candidate == "original"
            return (
                None
                if fault == "missing"
                else SimpleNamespace(phase="prepared" if fault == "prepared" else "observed")
            )

    state = SimpleNamespace(value={"phase": "observed", "candidate_commit": "original"})
    if fault is None:
        assert _observe(state, ReadGit(), ReadWitness()) == "observed"
        assert calls == ["ready", "fetch", "candidate", "witness", "readback"]
    else:
        with pytest.raises(IntentError):
            _observe(state, ReadGit(), ReadWitness())
    assert state.value == {"phase": "observed", "candidate_commit": "original"}
