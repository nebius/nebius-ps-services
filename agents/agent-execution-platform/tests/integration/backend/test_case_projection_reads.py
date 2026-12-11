"""Real HTTP projection reads; application tuples are explicit SQL prerequisites."""

import base64
import copy
import json

import pytest
from tests.integration.backend import test_case_application_storage as initial
from tests.integration.backend import test_case_message_application_storage as applied

from ai_support.contracts import ContractRegistry
from ai_support.security import unseal

intake = initial.intake
database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
shared_reader_protocol = intake.shared_reader_protocol
pytestmark = pytest.mark.local_network


def read(protocol, receipt, *, client=None):
    response = (client or protocol.client).get("/v1/cases/" + receipt["case_id"])
    assert response.status_code == 200, response.status_code
    result = response.json()
    ContractRegistry().validate("Case", result)
    # AES-GCM uses a fresh nonce. Compare the authenticated scope association,
    # not ciphertext equality. Fixture key material stays in memory only.
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    token = result["events_cursor"]
    decoded = unseal(
        base64.b64decode(settings["session_secret"], validate=True),
        "case-events-v1",
        token + "=" * (-len(token) % 4),
    )
    assert set(decoded) == {"scope", "expires_at"}
    return {**result, "events_cursor": decoded["scope"]}


def expect_projection(protocol, receipt, version):
    result = read(protocol, receipt)
    expected = protocol.database.observe(
        "SELECT record FROM aep.case_projections WHERE tenant_id=%s "
        "AND application_project_id=%s AND case_id=%s AND projection_version=%s",
        (protocol.tenant, protocol.project, receipt["case_id"], version),
    )[0][0]
    assert result == {**expected, "events_cursor": result["events_cursor"]}
    assert result["events_cursor"] != expected["events_cursor"]
    assert result["phase"] == "received" and result["run_id"] is None
    return result


def test_latest_committed_projection_ignores_pending_and_negative_commands(protocol):
    created = initial.create(protocol)
    original = read(protocol, created)
    assert original["projection_version"] == 0
    # Fixture owner supplies committed application history. Only HTTP reads and
    # ordinary command admission below are the product behavior under trial.
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial.rows(protocol, created))
    before = applied.snapshot(protocol, created)
    first = expect_projection(protocol, created, 1)
    assert first["events_cursor"] != original["events_cursor"]
    assert applied.snapshot(protocol, created) == before

    pending = applied.admit(protocol, created)
    assert read(protocol, created) == first
    assert applied.commit(protocol, applied.message_rows(protocol, pending))
    second = expect_projection(protocol, created, 2)
    assert second["events_cursor"] != first["events_cursor"]
    rejected = applied.admit(protocol, created, "Rejected fixture command")
    assert applied.commit(protocol, applied.message_rows(protocol, rejected, "rejected"))
    before = applied.snapshot(protocol, created)
    assert read(protocol, created) == second
    assert (
        protocol.client.get("/v1/commands/" + rejected["command_id"]).json()["status"] == "rejected"
    )
    assert applied.snapshot(protocol, created) == before


@pytest.mark.parametrize("status", ["rejected", "expired"])
def test_negative_initialization_retains_the_admitted_projection(protocol, status):
    created = initial.create(protocol)
    original = read(protocol, created)
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial.rows(protocol, created, status))
    before = applied.snapshot(protocol, created)
    assert read(protocol, created) == original
    assert applied.snapshot(protocol, created) == before


def test_uncommitted_and_rolled_back_projections_are_never_published(protocol):
    created = applied.initialized(protocol)
    first = expect_projection(protocol, created, 1)
    pending = applied.admit(protocol, created)
    candidate = applied.message_rows(protocol, pending)
    with protocol.database.connect() as db:
        assert applied.write(db, protocol, candidate)
        assert read(protocol, created) == first
        db.rollback()
    assert read(protocol, created) == first
    with protocol.database.connect() as db:
        assert applied.write(db, protocol, candidate)
        assert read(protocol, created) == first
    assert expect_projection(protocol, created, 2)["events_cursor"] != first["events_cursor"]


@pytest.mark.parametrize("name", ["principal_grant", "audience_grant"])
def test_projected_history_still_requires_current_source_authority(protocol, name):
    response = intake.create(protocol, source="case-source")
    assert response.status_code == 202
    created = response.json()
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial.rows(protocol, created))
    expect_projection(protocol, created, 1)
    intake.change_record(
        protocol,
        "case_source_grants",
        name,
        lambda value: value.update(revoked_at="2026-01-01T00:00:00+00:00"),
    )
    before = applied.snapshot(protocol, created)
    assert protocol.client.get("/v1/cases/" + created["case_id"]).status_code == 404
    assert applied.snapshot(protocol, created) == before


def test_current_shared_reader_has_its_own_cursor_and_loses_removed_access(shared_reader_protocol):
    protocol, reader, person, audience = shared_reader_protocol
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    created = applied.initialized(protocol)
    author = expect_projection(protocol, created, 1)
    shared = read(protocol, created, client=reader)
    assert shared["events_cursor"] != author["events_cursor"]
    assert shared == {**author, "events_cursor": shared["events_cursor"]}
    before = copy.deepcopy(applied.snapshot(protocol, created))
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
            (protocol.tenant,),
        )
        db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (protocol.tenant, audience, person),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    current = reader.get("/v1/session", params={"application_project_id": protocol.project}).json()
    assert "case.read" in current["project_permissions"]["permissions"]
    assert reader.get("/v1/cases/" + created["case_id"]).status_code == 404
    expect_projection(protocol, created, 1)
    assert applied.snapshot(protocol, created) == before
