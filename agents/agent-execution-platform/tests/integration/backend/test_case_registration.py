"""Real one-head denial fencing; predecessor registration is declared fixture setup."""

import copy
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from ai_support.contracts import canonical_json
from ai_support.deployment_control.case_registration import (
    CaseRegistrationError,
    invalidate_case_registration,
)

SOURCE = Path(__file__).with_name("test_case_intake.py")
spec = importlib.util.spec_from_file_location("case_registration_intake_fixture", SOURCE)
assert spec is not None and spec.loader is not None
case = importlib.util.module_from_spec(spec)
spec.loader.exec_module(case)
database = case.database
connection_protocol = case.connection_protocol
protocol = case.protocol
pytestmark = pytest.mark.local_network


def invalidate(protocol, *, revision=1, recovery_file=None, runtime=False, **scope):
    selected = protocol.case_records["head"]
    arguments = {
        key: selected[key]
        for key in ("tenant_id", "application_project_id", "deployment_id", "environment_id")
    }
    arguments.update(scope)
    if recovery_file is None:
        recovery_file = Path(protocol.custody.runtime_settings()["recovery_generation_file"])
    urls = protocol.database.runtime_urls if runtime else protocol.database.migration_urls
    with psycopg.connect(urls["application_db"], autocommit=True) as db:
        return invalidate_case_registration(
            db,
            protocol.database.bindings["application"],
            expected_revision=revision,
            recovery_file=recovery_file,
            **arguments,
        )


def stored(protocol):
    return protocol.database.observe(
        "SELECT record,canonical_bytes,record_digest FROM aep.case_registration_heads "
        "WHERE tenant_id=%s AND application_project_id=%s ORDER BY deployment_id,environment_id",
        (protocol.tenant, protocol.project),
    )


def observations(protocol):
    return protocol.database.observe(
        "SELECT record,canonical_bytes,record_digest FROM aep.case_registration_observations "
        "WHERE tenant_id=%s AND application_project_id=%s ORDER BY observation_id",
        (protocol.tenant, protocol.project),
    )


def test_clear_denies_new_intake_preserves_history_and_original_observation(protocol):
    headers = protocol.headers(protocol.session)
    admitted = case.create(protocol, headers=headers)
    assert admitted.status_code == 202, admitted.status_code
    receipt = admitted.json()
    before, history, custody = (
        case.counts(protocol),
        observations(protocol),
        protocol.custody.observations(),
    )
    result = invalidate(protocol)
    assert result == {
        **protocol.case_records["head"],
        "revision": 2,
        "observation_id": None,
        "observation_digest": None,
        "updated_at": result["updated_at"],
    }
    assert stored(protocol) == [(result, canonical_json(result), case.prior.sha(result))]
    assert observations(protocol) == history
    refused = case.create(protocol)
    assert refused.status_code == 503, refused.status_code
    assert case.create(protocol, headers=headers).json() == receipt
    assert protocol.client.get(admitted.headers["location"]).json() == receipt
    previous = protocol.client.get("/v1/cases/" + receipt["case_id"])
    assert previous.status_code == 200, previous.status_code
    assert case.counts(protocol) == before and protocol.custody.observations() == custody
    with pytest.raises(CaseRegistrationError):
        invalidate(protocol)
    assert stored(protocol)[0][0] == result
    again = invalidate(protocol, revision=2)
    assert again["revision"] == 3 and again["observation_id"] is None
    assert observations(protocol) == history


def test_recovery_pin_advances_only_denied_head_and_old_process_stays_denied(protocol, tmp_path):
    pin = tmp_path / "recovery.json"
    pin.write_text('{"recovery_generation":"replacement-recovery"}')
    pin.chmod(0o600)
    before, history = case.counts(protocol), observations(protocol)
    result = invalidate(protocol, recovery_file=pin)
    assert result["recovery_generation"] == "replacement-recovery"
    assert result["revision"] == 2 and result["observation_id"] is None
    refused = case.create(protocol)
    assert refused.status_code == 404, refused.status_code
    assert observations(protocol) == history and case.counts(protocol) == before


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "deployment_id", "environment_id"]
)
def test_other_scope_and_missing_head_cannot_change_selected_head(protocol, field):
    before, history = stored(protocol), observations(protocol)
    with pytest.raises(CaseRegistrationError):
        invalidate(protocol, **{field: "absent-scope"})
    assert stored(protocol) == before and observations(protocol) == history


def test_http_runtime_has_no_writer_or_owner_authority(protocol):
    before = stored(protocol)
    with psycopg.connect(protocol.database.runtime_urls["application_db"], autocommit=True) as db:
        assert db.execute(
            "SELECT has_table_privilege(current_user,'aep.case_registration_heads','SELECT'), "
            "has_any_column_privilege(current_user,'aep.case_registration_heads','UPDATE'), "
            "has_table_privilege(current_user,'aep.case_registration_heads','INSERT'), "
            "has_table_privilege(current_user,'aep.case_registration_heads','DELETE')"
        ).fetchone() == (True, False, False, False)
    with pytest.raises(CaseRegistrationError):
        invalidate(protocol, runtime=True)
    assert stored(protocol) == before


def test_shared_reader_blocks_product_invalidation_and_retains_old_head_until_exit(protocol):
    original = stored(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect(runtime=True) as reader:
            case.connections.scoped(reader, protocol)
            reader.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (protocol.tenant,)
            )
            future = executor.submit(invalidate, protocol)
            case.connections.wait_for_blocker(protocol.database, reader.info.backend_pid)
            assert not future.done()
            row = reader.execute(
                "SELECT record FROM aep.case_registration_heads WHERE tenant_id=%s AND application_project_id=%s",
                (protocol.tenant, protocol.project),
            ).fetchone()
            assert row[0] == original[0][0]
        assert future.result(timeout=5)["revision"] == 2
    refused = case.create(protocol)
    assert refused.status_code == 503, refused.status_code


def test_two_concurrent_cas_writers_advance_once(protocol):
    history = observations(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(invalidate, protocol) for _ in range(2)]
        successes, failures = [], []
        for future in futures:
            try:
                successes.append(future.result(timeout=5))
            except CaseRegistrationError as error:
                failures.append(error)
    assert len(successes) == len(failures) == 1
    assert stored(protocol)[0][0] == successes[0] and successes[0]["revision"] == 2
    assert observations(protocol) == history


def test_failure_after_update_rolls_back_head_and_keeps_intake_available(protocol):
    before, history = copy.deepcopy(stored(protocol)), observations(protocol)
    with protocol.database.connect() as db:
        db.execute("""
            CREATE FUNCTION aep.fixture_registration_refusal() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Declared final-write refusal'; END $$;
            CREATE TRIGGER fixture_registration_refusal AFTER UPDATE ON aep.case_registration_heads
            FOR EACH ROW EXECUTE FUNCTION aep.fixture_registration_refusal();
        """)
    try:
        with pytest.raises(CaseRegistrationError):
            invalidate(protocol)
        assert stored(protocol) == before and observations(protocol) == history
    finally:
        with protocol.database.connect() as db:
            db.execute(
                sql.SQL("DROP TRIGGER fixture_registration_refusal ON aep.case_registration_heads")
            )
            db.execute("DROP FUNCTION aep.fixture_registration_refusal()")
    admitted = case.create(protocol)
    assert admitted.status_code == 202, admitted.status_code
