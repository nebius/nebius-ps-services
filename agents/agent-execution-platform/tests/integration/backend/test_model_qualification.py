"""Actual local operation/SQL boundaries; no positive provider or Q fixture grant."""

import importlib.util
from pathlib import Path

import pytest
from psycopg import sql
from psycopg.errors import InsufficientPrivilege

from ai_support.model_configurations.qualification_migration import migrate_model_qualifications

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "qualification_native_drafts",
    ROOT / "tests/integration/backend/test_project_model_configurations.py",
)
assert spec is not None and spec.loader is not None
drafts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drafts)
fixture = drafts.fixture
protocol = drafts.protocol


@pytest.fixture(scope="module")
def database():
    # Product migrations themselves establish these tables; no synthetic ledger
    # row, completion, current head or successful qualification is supplied.
    from ai_support.deployment_control.configuration_publication_migration import (
        migrate_configuration_publication,
    )

    with drafts.fixture.DatabaseFixture() as value:
        binding = value.bindings["application"]
        ledger = sql.Identifier(*binding["migration_ledger"].split("."))
        with value.connect() as connection:
            migrate_configuration_publication(connection, ledger, binding["runtime_role"])
            migrate_model_qualifications(connection, ledger, binding["runtime_role"])
        yield value


def candidate(protocol):
    link, _ = drafts.connection(
        protocol,
        provider_metadata={
            "kind": "self_hosted",
            "locality": "controlled-fixture",
            "budget_owner_ref": "synthetic-budget",
        },
    )
    result = drafts.create(protocol, link["connection_id"])
    assert result.status_code == 200
    return result.json()


def command(record):
    return {"expected_revision": record["revision"], "candidate_digest": record["candidate_digest"]}


def post(protocol, record, kind, *, body=None, headers=None):
    return drafts.post(
        protocol,
        protocol.base + "/" + record["configuration_id"] + "/" + kind,
        command(record) if body is None else body,
        headers,
    )


def stored(protocol, record):
    return protocol.database.observe(
        "SELECT revision,active_revision,credential_generation,state FROM aep.project_model_configurations "
        "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
        (protocol.tenant, protocol.project, record["configuration_id"]),
    )


def test_local_validation_succeeds_without_model_state_or_qualification(protocol):
    record = candidate(protocol)
    before = stored(protocol, record)
    result = post(protocol, record, "validate")
    assert result.status_code == 202
    assert result.json()["kind"] == "validate" and result.json()["state"] == "succeeded"
    assert stored(protocol, record) == before
    assert (
        protocol.database.observe("SELECT count(*) FROM aep.project_model_qualifications")[0][0]
        == 0
    )
    assert (
        protocol.database.observe("SELECT count(*) FROM aep.configuration_verification_grants")[0][
            0
        ]
        == 0
    )


def test_missing_private_relay_is_durable_failed_operation_without_effect_claim(protocol):
    record = candidate(protocol)
    before = stored(protocol, record)
    result = post(protocol, record, "probe")
    assert result.status_code == 202 and result.json()["state"] == "failed"
    assert result.json()["blocking_codes"] == ["qualification_unavailable"]
    polled = protocol.client.get(result.headers["location"])
    assert polled.status_code == 200 and polled.json() == result.json()
    assert stored(protocol, record) == before
    rows = protocol.database.observe(
        "SELECT state,send_claimed_at FROM aep.project_model_operations WHERE operation_id=%s",
        (result.json()["operation_id"],),
    )
    assert rows == [("failed", None)]


def test_exact_operation_replay_precedes_new_candidate_cas_and_current_authority_still_applies(
    protocol,
):
    record = candidate(protocol)
    headers = protocol.headers(protocol.session)
    first = post(protocol, record, "validate", headers=headers)
    assert first.status_code == 202
    changed = drafts.post(
        protocol,
        protocol.base + "/" + record["configuration_id"] + "/revisions",
        {"expected_revision": 1, "settings": {**record["settings"], "max_output_tokens": 50}},
    )
    assert changed.status_code == 200
    retry = post(protocol, record, "validate", headers=headers)
    assert retry.status_code == 202 and retry.json() == first.json()
    assert post(protocol, record, "validate").status_code == 409
    drafts.grant(protocol, "user")
    drafts.revoke(protocol, "model-administrator")
    assert post(protocol, record, "validate", headers=headers).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"expected_revision": True, "candidate_digest": "a" * 64},
        {"expected_revision": 1.0, "candidate_digest": "a" * 64},
        {"expected_revision": 1, "candidate_digest": "a" * 64, "authorized": True},
    ],
)
def test_commands_refuse_noncanonical_or_supplied_authority(protocol, body):
    record = candidate(protocol)
    before = protocol.database.observe("SELECT count(*) FROM aep.project_model_operations")[0][0]
    assert post(protocol, record, "probe", body=body).status_code == 422
    assert (
        protocol.database.observe("SELECT count(*) FROM aep.project_model_operations")[0][0]
        == before
    )


@pytest.mark.parametrize("column,value", [("active_revision", 1), ("credential_generation", 1)])
def test_runtime_cannot_forge_protected_activation_columns(protocol, column, value):
    record = candidate(protocol)
    before = stored(protocol, record)
    with protocol.database.connect(runtime=True) as connection:
        drafts.scoped(connection, protocol)
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute(
                sql.SQL(
                    "UPDATE aep.project_model_configurations SET {}=%s WHERE configuration_id=%s"
                ).format(sql.Identifier(column)),
                (value, record["configuration_id"]),
            )
    assert stored(protocol, record) == before


def test_runtime_cannot_read_or_insert_qualification_history(protocol):
    with protocol.database.connect(runtime=True) as connection:
        drafts.scoped(connection, protocol)
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute("SELECT qualification_bytes FROM aep.project_model_qualifications")
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute("INSERT INTO aep.project_model_qualifications DEFAULT VALUES")


def test_runtime_cannot_promote_operation_to_success(protocol):
    record = candidate(protocol)
    response = post(protocol, record, "probe")
    assert response.status_code == 202 and response.json()["state"] == "failed"
    with protocol.database.connect(runtime=True) as connection:
        drafts.scoped(connection, protocol)
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute(
                "UPDATE aep.project_model_operations SET state='succeeded' WHERE operation_id=%s",
                (response.json()["operation_id"],),
            )
    assert protocol.client.get(response.headers["location"]).json() == response.json()


def test_migration_replay_keeps_one_original_ledger_entry(database):
    binding = database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    with database.connect() as connection:
        before = connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        migrate_model_qualifications(connection, ledger, binding["runtime_role"])
        assert (
            connection.execute(
                sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
            ).fetchall()
            == before
        )
        assert before.count((35,)) == 1


@pytest.mark.parametrize("kind", ["validate", "probe"])
def test_disabled_source_refuses_qualification_without_operations(protocol, kind):
    link, path = drafts.connection(protocol)
    created = drafts.create(protocol, link["connection_id"])
    assert created.status_code == 200
    record = created.json()
    assert drafts.post(protocol, path + "/disable", command(link)).status_code == 202
    tables = (
        "project_model_operations",
        "project_model_qualifications",
        "configuration_verification_grants",
    )

    def counts():
        return {
            table: protocol.database.observe("SELECT count(*) FROM aep." + table)[0][0]
            for table in tables
        }

    before = stored(protocol, record), drafts.effects(protocol), counts()
    assert post(protocol, record, kind).status_code == 409
    assert (stored(protocol, record), drafts.effects(protocol), counts()) == before
