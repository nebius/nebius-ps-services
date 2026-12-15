"""Ordinary Case intake must roll back without its required notification storage."""

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_case_intake as intake
from tests.integration.backend import test_connection_upgrade as upgrade

pytestmark = pytest.mark.local_network
database = upgrade.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol


@pytest.mark.parametrize("source", [None, "case-source"])
def test_missing_notification_storage_preserves_empty_stream_across_upgrade(protocol, source):
    # Establish the authorized project through the API on the registered M66 prefix.
    # Neither ordinary schema includes the unnumbered notification contribution.
    db = protocol.database
    before = intake.counts(protocol)
    assert all(
        before[table] == 0
        for table in (
            "cases",
            "case_fences",
            "case_intakes",
            "workflow_bindings",
            "case_messages",
            "commands",
            "command_inputs",
            "command_receipts",
            "command_handoffs",
        )
    )
    custody = protocol.custody.observations()
    headers = protocol.headers(protocol.session)
    for version in (66, 71):
        if version == 71:
            advance_to_current(db, 66)
        assert db.observe(
            "SELECT max(version),to_regclass('aep.case_notification_originals') "
            "FROM aep.application_migrations"
        ) == [(version, None)]
        for _ in range(2):
            response = intake.create(protocol, source=source, headers=headers)
            assert intake.counts(protocol) == before
            assert protocol.custody.observations() == custody
            assert response.status_code == 503
            assert response.json()["code"] == "dependency_unavailable"
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
            assert "case_notification_originals" not in response.text
