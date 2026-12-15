"""Real conditional storage mechanics with explicitly doubled enrollment/custody.

The fixture independently supplies a synthetic genesis. These tests do not
qualify the absent external custodian, genuine SQL enrollment or full assembly.
The isolated SDK child must already contain the exact ordinary installed source;
this module does not build, install, or prepare a missing image.
"""

import pytest
from tests.integration.test_journal_current_key import (
    exact_installed_candidate as exact_installed_candidate,
)
from tests.integration.test_journal_current_key import history, peer_owner
from tests.integration.test_workspace_custody_s3 import objects as _storage_objects
from tests.unit.test_allocation_enrollment import mechanics, run

from ai_support.deployment_control.allocation_assembly_records import object_reference
from ai_support.domain_budgets.enrollment_records import decode
from ai_support.local_operators.journal_storage import StorageObservation

objects = _storage_objects

pytestmark = pytest.mark.local_network


class StorageMechanics:
    """Test adapter only; production accepts no supplied storage or callback."""

    def __init__(self, peer, owner, objects, lose_reply):
        self.owner = owner
        self.namespace = peer.binding.namespace
        self.objects = objects
        self.lose_reply = lose_reply
        self.puts = 0

    def seed(self, key, raw):
        # Independent fixture custodian setup, before the declared operation.
        binding, observer, _ = self.objects
        response = observer.put_object(Bucket=binding.bucket, Key=key, Body=raw, IfNoneMatch="*")
        return object_reference(raw, response["VersionId"])

    def current_key(self, *args, **kwargs):
        return self.owner.current_key(*args, **kwargs)

    def get(self, *args, **kwargs):
        return self.owner.get(*args, **kwargs)

    def put(self, *args, **kwargs):
        self.puts += 1
        result = self.owner.put(*args, **kwargs)
        if self.lose_reply and self.puts == 5:
            assert result.state == "verified" and result.local_quiescent
            return StorageObservation("unknown", True)
        return result


@pytest.mark.parametrize("lose_reply", [False, True])
def test_real_versioned_storage_preserves_chain_and_recovers_exact_versions(
    objects,
    tmp_path,
    monkeypatch,
    lose_reply,
):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        store = StorageMechanics(peer, owner, objects, lose_reply)
        assembly = mechanics(store)
        assert len(history(objects, assembly.names["head"])) == 1
        first = run(assembly)
        if lose_reply:
            assert not first.complete
            retained = {name: history(objects, key) for name, key in assembly.names.items()}
            store.lose_reply = False
            result = run(assembly)
            assert all(
                set(history(objects, assembly.names[name])) >= set(rows)
                for name, rows in retained.items()
            )
        else:
            result = first
        assert result.complete and not result.qualified_for_runtime
        binding, observer, _ = objects
        revisions = []
        for _, key, version, _ in history(objects, assembly.names["head"]):
            response = observer.get_object(Bucket=binding.bucket, Key=key, VersionId=version)
            try:
                raw = response["Body"].read(16_385)
                assert response["Body"].read(1) == b""
                revisions.append(decode(raw)["revision"])
            finally:
                response["Body"].close()
        assert sorted(revisions) == list(range(9))
        before = {name: history(objects, key) for name, key in assembly.names.items()}
        assert run(assembly) == result
        assert before == {name: history(objects, key) for name, key in assembly.names.items()}
        assert all(len(rows) == (9 if name == "head" else 1) for name, rows in before.items())
