"""Signed disposable installation and product enrollment with a local test custodian.

Run with --assert=plain. The fixture approves only the enrollment purpose. It
never inserts a source, a head, an operation, a tail or a runtime authorization.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from tests.fixtures.domain_enrollment import command
from tests.fixtures.foundation import protected_file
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
    run,
    verify_complete,
)
from tests.integration.test_installation_database import (
    trial as trial,
)
from tests.integration.test_installation_database import (
    verifier as verifier,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.c10_source_footprint import _NAMES
from ai_support.deployment_control.domain_enrollment import original_domain_enrollment
from ai_support.deployment_control.domain_enrollment_authority import FILES
from ai_support.deployment_control.domain_enrollment_preparation import (
    prepare_application_enrollment_authority,
)
from ai_support.domain_budgets.enrollment_records import digest

pytestmark = pytest.mark.local_network


def observe(database):
    # Independent administrative observer sees all tenants under FORCE RLS.
    assert len(set(_NAMES)) == len(_NAMES) == 30
    counts = " UNION ALL ".join(f"SELECT count(*) FROM {name}" for name in _NAMES)
    assert database.observe(counts) == [(0,)] * 30
    return tuple(
        database.observe(f"SELECT record FROM aep.domain_enrollment_{kind}")
        for kind in ("head", "operations", "tail")
    )


def test_signed_installation_empty_enrollment_and_replay(trial):
    root = trial.provision()
    assert trial.schema_absent()
    verify_complete(trial, root, run(trial, root))
    assert observe(trial.database) == ([], [], [])

    def inputs():
        return trial.arguments(root, expires_at=datetime.now(UTC) + timedelta(seconds=410))

    now = datetime.now(UTC)
    proposal = {
        "enrollment_id": "fixture-application",
        "window_start": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "window_end": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    }

    async def prepare():
        values = inputs()
        try:
            async with original_domain_enrollment(**values) as owner:
                return await prepare_application_enrollment_authority(owner, **proposal)
        finally:
            assert values["witness"].close()

    candidate = asyncio.run(prepare())
    path = root / FILES["application_db"]
    assert not path.exists()
    assert observe(trial.database) == ([], [], [])
    # Fixture-only custodian checks the signed installation and scope independently.
    approved = candidate.record
    policy = strict_json(trial.journal.original.raw_global_budget_policy)
    assert all(approved[key] == value for key, value in proposal.items())
    assert approved["domain"] == "application_db"
    assert approved["global_policy_sha256"] == digest(
        trial.journal.original.raw_global_budget_policy
    )
    assert approved["authority_id"] == policy["authority_id"]
    assert approved["window_id"] == policy["window_id"]
    assert approved["binding_sha256"] == digest(canonical_json(trial.binding))
    assert approved["schema_origin_sha256"] == digest(
        canonical_json(
            trial.database.observe("SELECT origin FROM aep.application_schema_origin")[0][0]
        )
    )
    protected_file(path, candidate.canonical_bytes)
    assert observe(trial.database) == ([], [], [])

    async def enroll():
        values = inputs()
        try:
            async with original_domain_enrollment(**values) as owner:
                request = command(candidate).canonical_bytes
                receipt = await owner.execute(request)
                state = observe(trial.database)
                assert tuple(map(len, state)) == (1, 1, 1)
                readback = await owner.observe_command(request)
                assert readback.head_bytes == bytes(state[0][0][0])
                assert readback.operation_bytes == bytes(state[1][0][0])
                assert readback.receipt_bytes == receipt and readback.tail_sequence == 1
                assert readback.authority_sha256 == candidate.digest
                assert not readback.qualified_for_runtime
                assert await owner.execute(request) == receipt
                assert observe(trial.database) == state
                return state
        finally:
            assert values["witness"].close()

    committed = asyncio.run(enroll())
    assert observe(trial.database) == committed
