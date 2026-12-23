"""Genuine original custody over declared synthetic history; run --assert=plain.

Historical fixture insertion finishes before reader trials. It is not evidence
of issued grants, authenticated imported history, completed verification or spend.
Independent protected snapshots stay in memory and out of assertion reports.
"""

import asyncio

import pytest
from psycopg import ServerCursor
from tests.fixtures.configuration_accounting import history, seed
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as trial
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_original_journal_observation import snapshot

from ai_support.contracts import strict_json

pytestmark = pytest.mark.local_network


def test_genuine_custody_observes_declared_history_without_persistent_changes(trial, connections):
    root = provision(trial)
    deployment = strict_json(trial.journal.original.raw_tenant_budget_policy)["deployment_id"]
    environment = strict_json(trial.journal.original.raw_revision)["environment_id"]
    rows = history(
        ("issued", "completed"),
        deployment=deployment,
        environments=[environment, "declared-other-environment"],
        revoked=True,
    )
    # Fixture setup is complete before the observation boundary below.
    with admin(trial) as connection:
        seed(connection, rows, deployment=deployment)
    before = snapshot(trial, root)
    fetched, closed = [], []

    class Cursor(ServerCursor):
        def __next__(self):
            row = super().__next__()
            fetched.append(self.pgresult.ntuples)
            assert self.itersize == 1 and not self.withhold
            return row

        def close(self):
            super().close()
            closed.append(self.closed)

    async def run():
        async with opened(trial, root, connections) as (owner, _):
            owner._opened_connection.server_cursor_factory = Cursor
            first = await owner.observe_budget_accounting()
            second = await owner.observe_budget_accounting()
            assert first == second and not first.qualified_for_runtime
            (ledger,) = first.record["ledgers"]
            assert ledger["charged_maxima"] == {"tokens": 20, "tool_calls": 2, "cost_microunits": 4}
            assert {row["environment_id"] for row in ledger["grants"]} == {
                environment,
                "declared-other-environment",
            }
            assert len(fetched) == 4 and all(count == 1 for count in fetched)
            assert closed and all(closed)

    asyncio.run(run())
    assert len(connections) == 1 and snapshot(trial, root) == before
