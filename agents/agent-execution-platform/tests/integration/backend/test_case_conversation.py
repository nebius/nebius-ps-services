"""Actual HTTPS/PostgreSQL reader; applied tuples are fixture prerequisites."""

import re
import tempfile

import pytest
from tests.integration.backend import test_case_application_storage as initial
from tests.integration.backend import test_case_message_application_storage as applied

from ai_support.cases.authority import sha
from ai_support.contracts import ContractRegistry

intake = initial.intake
database = intake.database
connection_protocol = intake.connection_protocol
shared_reader_protocol = intake.shared_reader_protocol
pytestmark = pytest.mark.local_network


@pytest.fixture
def protocol(connection_protocol):
    # Diagnostics observe only setup failure locations, never runtime settings,
    # exception arguments or key material. No product behavior is substituted.
    original = intake.prior.subprocess.Popen
    with tempfile.TemporaryFile() as diagnostics:

        def launch(*args, **kwargs):
            return original(*args, **{**kwargs, "stderr": diagnostics})

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(intake.prior.subprocess, "Popen", launch)
            try:
                intake.prior.prepare(
                    connection_protocol, intake.connections.fixture, intake.connections.scoped
                )
            except BaseException:
                diagnostics.seek(0)
                lines = diagnostics.read(65536).decode("utf-8", "replace").splitlines()
                locations = [
                    line.strip()
                    for line in lines
                    if re.fullmatch(r'  File "[^"]+", line [0-9]+, in [A-Za-z_<>]+', line)
                ]
                raise AssertionError("Case setup failed at " + " | ".join(locations)) from None
        yield connection_protocol


def read(protocol, receipt, *, client=None, **params):
    response = (client or protocol.client).get(
        "/v1/cases/" + receipt["case_id"] + "/messages", params=params
    )
    assert response.status_code == 200, response.status_code
    result = response.json()
    ContractRegistry().validate("ConversationPage", result)
    return result


def test_intake_does_not_publish_seed_but_applied_original_does(protocol):
    created = initial.create(protocol)
    before = snapshot(protocol, created)
    assert read(protocol, created) == {"items": [], "next_cursor": None, "projection_version": 0}
    assert snapshot(protocol, created) == before
    # Explicit fixture-owned application; this trial qualifies only the reader.
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial_rows(protocol, created))
    before = snapshot(protocol, created)
    page = read(protocol, created)
    assert page["projection_version"] == 1 and page["next_cursor"] is None
    assert len(page["items"]) == 1
    original = applied.seed_bytes(protocol, created)[0]
    item = page["items"][0]
    assert item == {
        "message_id": original[0],
        "revision_id": original[3],
        "case_id": created["case_id"],
        "generation": 1,
        "sequence": 1,
        "created_at": original[1]["created_at"],
        "author_kind": "human",
        "content_status": "available",
        "content": original[1]["message"],
        "resource_ids": [],
        "run_id": None,
    }
    assert snapshot(protocol, created) == before


def initial_rows(protocol, receipt, status="applied"):
    rows = initial.rows(protocol, receipt, status)
    command = protocol.database.observe(
        "SELECT record FROM aep.commands WHERE tenant_id=%s AND command_id=%s",
        (protocol.tenant, receipt["command_id"]),
    )[0][0]
    rows["case_transitions"]["decision_digest"] = sha(
        {
            "schema_version": 1,
            "operation": "commit_initial_create",
            **initial.columns(protocol, receipt),
            "input_digest": command["payload_digest"],
            "transition_sequence": 1,
        }
    )
    return rows


def initialized(protocol, status="applied", *, source=None):
    response = intake.create(protocol, source=source)
    assert response.status_code == 202
    created = response.json()
    with protocol.database.connect() as db:
        initial.write(db, protocol, initial_rows(protocol, created, status))
    return created


@pytest.mark.parametrize("status", ["rejected", "expired"])
def test_negative_initialization_publishes_nothing(protocol, status):
    created = initialized(protocol, status)
    before = snapshot(protocol, created)
    assert read(protocol, created) == {"items": [], "next_cursor": None, "projection_version": 0}
    assert snapshot(protocol, created) == before


def test_applied_negative_applied_and_snapshot_pagination(protocol):
    created = initialized(protocol)
    for text, status in [("one", "applied"), ("hidden negative", "rejected"), ("two", "applied")]:
        receipt = applied.admit(protocol, created, text)
        assert applied.commit(protocol, applied.message_rows(protocol, receipt, status))
    first = read(protocol, created, limit=1)
    assert first["projection_version"] == 3 and first["items"][0]["sequence"] == 1
    later = applied.admit(protocol, created, "after retained snapshot")
    assert applied.commit(protocol, applied.message_rows(protocol, later))
    before = snapshot(protocol, created)
    second = read(protocol, created, limit=1, cursor=first["next_cursor"])
    third = read(protocol, created, limit=1, cursor=second["next_cursor"])
    assert [second["items"][0]["content"], third["items"][0]["content"]] == ["one", "two"]
    assert second["projection_version"] == third["projection_version"] == 3
    assert third["next_cursor"] is None
    fresh = read(protocol, created)
    assert [item["sequence"] for item in fresh["items"]] == [1, 2, 3, 4]
    assert fresh["items"][-1]["content"] == "after retained snapshot"
    assert snapshot(protocol, created) == before


def test_transaction_rollback_excludes_uncommitted_message(protocol):
    created = initialized(protocol)
    receipt = applied.admit(protocol, created)
    rows = applied.message_rows(protocol, receipt)
    with protocol.database.connect() as db:
        assert applied.write(db, protocol, rows)
        assert len(read(protocol, created)["items"]) == 1
        db.rollback()
    assert len(read(protocol, created)["items"]) == 1
    assert applied.commit(protocol, rows)
    assert len(read(protocol, created)["items"]) == 2


@pytest.mark.parametrize("grant", ["principal_grant", "audience_grant"])
def test_revoked_source_refuses_without_business_changes(protocol, grant):
    created = initialized(protocol, source="case-source")
    assert len(read(protocol, created)["items"]) == 1
    intake.change_record(
        protocol,
        "case_source_grants",
        grant,
        lambda record: record.update(revoked_at="2026-01-01T00:00:00+00:00"),
    )
    before = snapshot(protocol, created)
    assert protocol.client.get("/v1/cases/" + created["case_id"] + "/messages").status_code == 404
    assert snapshot(protocol, created) == before


def test_shared_cursor_binding_and_membership_removal(shared_reader_protocol):
    protocol, reader, person, audience = shared_reader_protocol
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    created = initialized(protocol)
    receipt = applied.admit(protocol, created)
    assert applied.commit(protocol, applied.message_rows(protocol, receipt))
    page = read(protocol, created, limit=1)
    path = "/v1/cases/" + created["case_id"] + "/messages"
    assert reader.get(path, params={"cursor": page["next_cursor"]}).status_code == 400
    assert len(read(protocol, created, client=reader)["items"]) == 2
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (protocol.tenant,)
        )
        db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (protocol.tenant, audience, person),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    before = snapshot(protocol, created)
    assert reader.get(path).status_code == 404
    assert len(read(protocol, created)["items"]) == 2
    assert snapshot(protocol, created) == before


def test_cross_case_cursor_and_closed_http_parameters(protocol):
    first = initialized(protocol)
    receipt = applied.admit(protocol, first)
    assert applied.commit(protocol, applied.message_rows(protocol, receipt))
    cursor = read(protocol, first, limit=1)["next_cursor"]
    second = initialized(protocol)
    path = "/v1/cases/" + second["case_id"] + "/messages"
    before = snapshot(protocol, second)
    for params in (
        {"cursor": cursor},
        {"limit": 101},
        {"cursor": "not-an-envelope"},
        {"extra": "value"},
    ):
        assert protocol.client.get(path, params=params).status_code == 400
    assert snapshot(protocol, second) == before


def test_reader_does_not_need_original_contributors_live_session(shared_reader_protocol):
    protocol, reader, _, _ = shared_reader_protocol
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    created = initialized(protocol)
    receipt = applied.admit(protocol, created)
    assert applied.commit(protocol, applied.message_rows(protocol, receipt))
    assert (
        protocol.client.post("/auth/logout", headers=protocol.headers(protocol.session)).status_code
        == 303
    )
    assert protocol.client.get("/v1/cases/" + created["case_id"] + "/messages").status_code == 401
    before = snapshot(protocol, created)
    page = read(protocol, created, client=reader)
    assert [item["sequence"] for item in page["items"]] == [1, 2]
    assert snapshot(protocol, created) == before


def snapshot(protocol, receipt):
    """Independent SQL includes admission originals as well as application state."""
    result = applied.snapshot(protocol, receipt)
    for table in (
        "commands",
        "command_inputs",
        "command_receipts",
        "workflow_bindings",
        "cases",
        "case_intakes",
        "case_fences",
    ):
        result[table] = protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s AND application_project_id=%s AND record->>'case_id'=%s ORDER BY to_jsonb(t)::text",
            (protocol.tenant, protocol.project, receipt["case_id"]),
        )
    return result
