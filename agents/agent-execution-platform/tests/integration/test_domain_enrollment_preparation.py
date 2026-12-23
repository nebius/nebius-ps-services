"""Real original-owner/signature mechanics with an explicitly synthetic custodian.

These local fixtures do not establish genuine external approval, enrollment,
allocation authority, or runtime qualification. No candidate is provisioned.
"""

import asyncio
import dataclasses
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fixtures.installation_database import original_database_fixture
from tests.integration.test_installation_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_database import (
    objects as objects,
)
from tests.integration.test_installation_database import (
    package_resources as package_resources,
)
from tests.integration.test_installation_database import (
    verifier as verifier,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import domain_enrollment_policy
from ai_support.deployment_control.domain_enrollment import original_domain_enrollment
from ai_support.deployment_control.domain_enrollment_authority import AUTHORITY_FIELDS, FILES, _load
from ai_support.deployment_control.domain_enrollment_preparation import (
    prepare_application_enrollment_authority,
)
from ai_support.deployment_control.installation_database import initialize_original_database
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest

pytestmark = pytest.mark.local_network

PROPOSAL = {
    "enrollment_id": "custodian-proposal-only",
    "window_start": "2026-01-01T00:00:00.000000Z",
    "window_end": "2027-01-01T00:00:00.000000Z",
}


def enrollment_state(trial):
    """Independent fixture observation of every fixed enrollment metadata relation."""
    result = []
    for table in (
        "domain_enrollment_head",
        "domain_enrollment_operations",
        "domain_enrollment_tail",
    ):
        present = trial.database.observe("SELECT to_regclass(%s)", ("aep." + table,))[0][0]
        rows = None
        if present is not None:
            # The three names above are fixed test-owned identifiers, never input.
            rows = trial.database.observe(
                f"SELECT row_to_json(t)::text FROM aep.{table} t ORDER BY row_to_json(t)::text"
            )
        result.append((table, present, rows))
    return result


@pytest.mark.parametrize("control", ["candidate", "changed_input", "cancelled", "overlap"])
def test_original_application_candidate_has_no_authority_or_state_effect(
    tmp_path, monkeypatch, record_property, package_resources, objects, verifier, control
):
    archive = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if archive is None:
        pytest.skip("Explicit approved ordinary wheel required")
    wheel = Path(archive).read_bytes()
    record_property("candidate_wheel_sha256", hashlib.sha256(wheel).hexdigest())
    with original_database_fixture(
        tmp_path, objects, monkeypatch, record_property, verifier, application_wheel=wheel
    ) as trial:
        record_property("candidate_container", trial.database.container_id)
        record_property("candidate_volumes", json.dumps(trial.database.volume_ids))
        root = trial.provision()

        async def run():
            creation = trial.arguments(root)
            try:
                assert (await initialize_original_database(**creation)).state == "present"
            finally:
                assert creation["witness"].close()
            values = trial.arguments(root, expires_at=datetime.now(UTC) + timedelta(seconds=410))
            owner = None
            try:
                async with original_domain_enrollment(**values) as owner:
                    before = (
                        trial.rows(),
                        trial.versions(),
                        trial.schema_versions(),
                        enrollment_state(trial),
                    )
                    files = {p.name: digest(p.read_bytes()) for p in root.iterdir()}
                    candidate = await prepare_application_enrollment_authority(owner, **PROPOSAL)
                    payload = strict_json(owner._lineage.payload_raw)
                    initial = owner._lineage.originals.journal.installation
                    policy = strict_json(trial.journal.original.raw_global_budget_policy)
                    assert set(candidate.record) == set(AUTHORITY_FIELDS)
                    assert len(candidate.canonical_bytes) <= 16384
                    expected = dict(PROPOSAL) | {
                        "format": "aep.installation-domain-enrollment-authority.v1",
                        "purpose": "configuration-verification-allocation-v1",
                        "domain": "application_db",
                        "identity": payload["origin"]["identity"],
                        "installation_operation_id": initial.value["intent"]["operation_id"],
                        "original_authority_sha256": digest(initial.raw),
                        "database_origin_sha256": digest(canonical_json(payload["origin"])),
                        "schema_origin_sha256": digest(canonical_json(payload["schema"]["origin"])),
                        "journal_pin_sha256": digest(canonical_json(payload["pin_record"])),
                        "binding_sha256": digest(canonical_json(payload["binding"])),
                        "global_policy_sha256": digest(
                            trial.journal.original.raw_global_budget_policy
                        ),
                        "authority_id": policy["authority_id"],
                        "window_id": policy["window_id"],
                    }
                    assert candidate.canonical_bytes == canonical_json(expected)
                    assert owner._inventory_policy is owner._inventory_connection is None
                    assert not (root / FILES["application_db"]).exists()
                    with pytest.raises((EnrollmentError, ValueError, OSError)):
                        _load(owner)
                    if control == "candidate":
                        assert candidate == await prepare_application_enrollment_authority(
                            owner, **PROPOSAL
                        )
                        with pytest.raises(EnrollmentError):
                            await prepare_application_enrollment_authority(
                                owner, **(PROPOSAL | {"enrollment_id": ""})
                            )
                    elif control == "changed_input":
                        original, selection, review, tool = owner._policy_inputs
                        owner._policy_inputs = (
                            dataclasses.replace(original, raw_global_budget_policy=b"{}"),
                            selection,
                            review,
                            tool,
                        )
                        with pytest.raises((EnrollmentError, ValueError)):
                            await prepare_application_enrollment_authority(owner, **PROPOSAL)
                    else:
                        # Timing control only: real verification completes before the
                        # gate. No successful verification result is fabricated.
                        actual = domain_enrollment_policy._joined_verification
                        reached, release = asyncio.Event(), asyncio.Event()
                        joined = []

                        async def gated(*args):
                            result = await actual(*args)
                            reached.set()
                            try:
                                while not release.is_set() and not args[3].is_set():
                                    await asyncio.sleep(0.01)
                                return result
                            finally:
                                joined.append(True)

                        monkeypatch.setattr(domain_enrollment_policy, "_joined_verification", gated)
                        pending = asyncio.create_task(
                            prepare_application_enrollment_authority(owner, **PROPOSAL)
                        )
                        try:
                            await asyncio.wait_for(reached.wait(), 20)
                            if control == "cancelled":
                                pending.cancel()
                                with pytest.raises(asyncio.CancelledError):
                                    await pending
                            else:
                                with pytest.raises((EnrollmentError, ValueError)):
                                    await prepare_application_enrollment_authority(
                                        owner, **PROPOSAL
                                    )
                                release.set()
                                assert await pending == candidate
                        finally:
                            release.set()
                            if not pending.done():
                                pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
                        assert joined == [True] and not owner._workers and not owner._busy
                    assert (
                        trial.rows(),
                        trial.versions(),
                        trial.schema_versions(),
                        enrollment_state(trial),
                    ) == before
                    assert {p.name: digest(p.read_bytes()) for p in root.iterdir()} == files
                    assert owner._inventory_policy is owner._inventory_connection is None
                assert owner._opened_connection.closed and owner._cleanup_task.done()
                assert not owner._directory.exists() and not owner._workers
            finally:
                assert values["witness"].close()
            with pytest.raises((EnrollmentError, ValueError)):
                await prepare_application_enrollment_authority(owner, **PROPOSAL)

        asyncio.run(run())
