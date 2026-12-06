"""Actual signed retention with existing PostgreSQL and controlled TLS owners."""

import asyncio
import copy
import importlib.util
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus
from tests.fixtures.foundation import DatabaseFixture
from tests.unit.test_configuration_evidence import actual_inputs
from tests.unit.test_configuration_review_evidence import M, P

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control import configuration_evidence as owner
from ai_support.deployment_control.configuration_evidence_migration import (
    migrate_configuration_evidence,
)
from ai_support.deployment_control.registry import _owner

# Reuse the existing loopback listener/thread/secret cleanup owner unchanged.
SOURCE = Path(__file__).parents[1] / "test_configuration_review_evidence.py"
SPEC = importlib.util.spec_from_file_location("retention_merged_review_fixture", SOURCE)
assert SPEC is not None and SPEC.loader is not None
review_fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review_fixture)
pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with DatabaseFixture() as value:
        record_testsuite_property("fixture_owner", value.owner)
        record_testsuite_property("fixture_container", value.container_id)
        record_testsuite_property("fixture_volumes", json.dumps(value.volume_ids))
        record_testsuite_property("fixture_directory", str(value.directory))
        binding = value.bindings["application"]
        with (
            psycopg.connect(value.migration_urls["application_db"], autocommit=True) as db,
            db.transaction(),
        ):
            _owner(db, binding)
            db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
            )
            migrate_configuration_evidence(
                db, sql.Identifier(*binding["migration_ledger"].split(".")), binding["runtime_role"]
            )
        yield value
    assert value.container_id is None and not value.volume_ids and not value.directory.exists()
    record_testsuite_property("fixture_cleanup", "existing exact resource owner completed")


@pytest.fixture
def scenario(database, tmp_path, monkeypatch):
    state = SimpleNamespace(args=None, data=None, observe=lambda: None, observations=[])

    class Routes(dict):
        def __getitem__(self, key):
            state.observe()
            return super().__getitem__(key)

    def prepared(ca):
        args, data = actual_inputs(tmp_path, monkeypatch, ca)
        identity = uuid.uuid4().hex
        args.update(operation_id=identity, evidence_artifact_id="artifact-" + identity)
        # One independently signed review identity is unique per native criterion.
        from tests.unit.test_configuration_assembly import signed

        revision = strict_json(args["assembly_inputs"]["raw_revision"])
        revision["review_evidence_id"] = "review-" + identity
        raw = canonical_json(revision)
        pem, digest, bundle = signed(raw)
        args["review_evidence_id"] = revision["review_evidence_id"]
        args["assembly_inputs"].update(
            raw_revision=raw, configuration_public_key_pem=pem, configuration_bundle_bytes=bundle
        )
        args["assembly_inputs"]["configuration_trust_policy"]["trusted_keys"][0][
            "public_key_digest"
        ] = digest
        state.args, state.data = args, Routes(data)
        return args["review_inputs"], state.data, ()

    monkeypatch.setattr(review_fixture, "fixture_data", prepared)
    with review_fixture.fixture(tmp_path) as (review, calls, _):
        state.args["review_inputs"] = review
        state.calls = calls
        yield state
    assert not (tmp_path / "owned-merged-review-tls").exists()


def connection(database, runtime=False):
    urls = database.runtime_urls if runtime else database.migration_urls
    return psycopg.connect(urls["application_db"], autocommit=True)


def retain(database, scenario, db=None, args=None):
    args = args or scenario.args
    if db is not None:
        return asyncio.run(
            owner.retain_configuration_evidence(
                db, database.bindings["application"], **args, cancel_event=threading.Event()
            )
        )
    with connection(database) as selected:
        return retain(database, scenario, selected, args)


def retained_rows(database, scenario):
    with database.connect() as db:
        return db.execute(
            "SELECT operation_id,request_sha256,metadata_bytes,metadata_sha256,raw_revision,raw_payload,raw_manifest,merged_review "
            "FROM aep.configuration_evidence WHERE operation_id=%s",
            (scenario.args["operation_id"],),
        ).fetchall()


def resolve(database, scenario, db, **changes):
    args = scenario.args
    scope = dict(
        deployment_id=args["assembly_inputs"]["expected_deployment_id"],
        environment_id=args["assembly_inputs"]["expected_environment_id"],
        evidence_artifact_id=args["evidence_artifact_id"],
    )
    scope.update(changes)
    return owner.read_configuration_evidence(db, database.bindings["application"], **scope)


def test_actual_signatures_tls_retention_local_replay_and_idle_transactions(database, scenario):
    before = database.observe(
        "SELECT (SELECT count(*) FROM aep.lifecycle_registrations), (SELECT count(*) FROM aep.lifecycle_operator_receipts), (SELECT count(*) FROM aep.local_journal_operations)"
    )
    with (
        connection(database) as db,
        psycopg.connect(database.admin_url, autocommit=True) as observer,
    ):
        pid = db.info.backend_pid

        def observe():
            state = observer.execute(
                "SELECT state,xact_start FROM pg_stat_activity WHERE pid=%s", (pid,)
            ).fetchone()
            advisory = observer.execute(
                "SELECT count(*) FROM pg_locks WHERE pid=%s AND locktype='advisory'", (pid,)
            ).fetchone()
            scenario.observations.append(state == ("idle", None) and advisory == (0,))

        scenario.observe = observe
        receipt = retain(database, scenario, db)
        assert len(scenario.observations) == len(scenario.calls) == 42 and all(
            scenario.observations
        )
        assert db.info.transaction_status == TransactionStatus.IDLE
        assert db.execute("SELECT current_user,current_setting('role')").fetchone() == (
            database.bindings["application"]["migration_role"],
            "none",
        )
        ContractRegistry().validate("ConfigurationReviewEvidence", receipt["review_evidence"])
        result = resolve(database, scenario, db)
        assert result.receipt == receipt and result.review_evidence["commit_sha"] == M
        for key in ("raw_revision", "raw_payload", "raw_manifest"):
            assert dict(result.original_bytes)[key] == scenario.args["assembly_inputs"][key]
        rows = retained_rows(database, scenario)
        assert len(rows) == 1 and rows[0][2] == result.metadata_bytes
        assert scenario.args["review_inputs"]["reader_credential"] not in result.metadata_bytes
        assert all(
            scenario.args["review_inputs"]["reader_credential"] not in raw
            for _, raw in result.original_bytes
        )
        scenario.data[P + "/pulls/3"]["merged"] = False
        assert retain(database, scenario, db) == receipt and len(scenario.calls) == 42
        changed = copy.deepcopy(scenario.args)
        changed.update(
            operation_id="new-" + changed["operation_id"], evidence_artifact_id="new-artifact"
        )
        with pytest.raises(owner.ConfigurationEvidenceError):
            retain(database, scenario, db, changed)
        assert retained_rows(database, scenario) == rows
    assert (
        database.observe(
            "SELECT (SELECT count(*) FROM aep.lifecycle_registrations), (SELECT count(*) FROM aep.lifecycle_operator_receipts), (SELECT count(*) FROM aep.local_journal_operations)"
        )
        == before
    )


def test_migration31_replay_and_runtime_zero_grants(database, scenario):
    binding = database.bindings["application"]
    with connection(database) as db, db.transaction():
        _owner(db, binding)
        ledger = sql.Identifier(*binding["migration_ledger"].split("."))
        before = db.execute(
            sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        assert [v for v, _ in before].count(31) == 1
        migrate_configuration_evidence(db, ledger, binding["runtime_role"])
        assert (
            db.execute(
                sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(ledger)
            ).fetchall()
            == before
        )
    with connection(database, runtime=True) as db:
        assert (
            db.execute(
                "SELECT has_table_privilege(current_user,'aep.configuration_evidence','SELECT'), has_table_privilege(current_user,'aep.configuration_evidence','INSERT'), has_table_privilege(current_user,'aep.configuration_evidence','UPDATE'), has_table_privilege(current_user,'aep.configuration_evidence','DELETE')"
            ).fetchone()
            == (False,) * 4
        )
        with pytest.raises(owner.ConfigurationEvidenceError):
            retain(database, scenario, db)
        with pytest.raises(owner.ConfigurationEvidenceError):
            resolve(database, scenario, db)
    assert not scenario.calls and not retained_rows(database, scenario)


@pytest.mark.parametrize("field", ["deployment_id", "environment_id", "evidence_artifact_id"])
def test_resolver_exact_scope_and_immutable_rows(database, scenario, field):
    retain(database, scenario)
    before = retained_rows(database, scenario)
    with connection(database) as db, pytest.raises(owner.ConfigurationEvidenceError):
        resolve(database, scenario, db, **{field: "foreign"})
    with database.connect() as db:
        for statement in (
            "UPDATE aep.configuration_evidence SET request_sha256=request_sha256 WHERE operation_id=%s",
            "DELETE FROM aep.configuration_evidence WHERE operation_id=%s",
        ):
            with pytest.raises(psycopg.Error), db.transaction():
                db.execute(statement, (scenario.args["operation_id"],))
    assert retained_rows(database, scenario) == before


@pytest.mark.parametrize("changed_intent", [False, True])
def test_concurrent_operations_are_serialized_by_global_identity(
    database, scenario, changed_intent
):
    arguments = [copy.deepcopy(scenario.args), copy.deepcopy(scenario.args)]
    if changed_intent:
        arguments[1]["review_inputs"]["prior_desired_commit_sha"] = "5" * 40

    def attempt(args):
        try:
            return retain(database, scenario, args=args)
        except owner.ConfigurationEvidenceError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, arguments))
    assert len(retained_rows(database, scenario)) == 1
    if changed_intent:
        assert sum(result is not None for result in results) == 1
    else:
        assert results[0] is not None and results[0] == results[1]


@pytest.mark.parametrize("field", ["review_evidence_id", "evidence_artifact_id"])
def test_new_operation_cannot_reuse_scoped_identity(database, scenario, field):
    retain(database, scenario)
    before = retained_rows(database, scenario)
    changed = copy.deepcopy(scenario.args)
    changed["operation_id"] = "changed-operation"
    other = "review_evidence_id" if field == "evidence_artifact_id" else "evidence_artifact_id"
    changed[other] = "different"
    with pytest.raises(owner.ConfigurationEvidenceError):
        retain(database, scenario, args=changed)
    assert retained_rows(database, scenario) == before and len(scenario.calls) == 42


def test_advisory_wait_is_bounded_and_failed_commit_has_no_row(database, scenario):
    with connection(database) as blocker, blocker.transaction():
        blocker.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ("aep.configuration.evidence.operation:" + scenario.args["operation_id"],),
        )
        with connection(database) as db:
            with pytest.raises(owner.ConfigurationEvidenceError):
                retain(database, scenario, db)
            assert db.info.transaction_status == TransactionStatus.IDLE
    assert len(scenario.calls) == 42 and not retained_rows(database, scenario)


def test_insert_failure_rolls_back_and_preserves_role(database, scenario):
    # Declared database fault only: product still performs its normal insert.
    with database.connect() as setup:
        setup.execute(
            "CREATE FUNCTION aep.retention_fixture_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic insertion failure'; END $$"
        )
        setup.execute(
            "CREATE TRIGGER retention_fixture_refuse BEFORE INSERT ON aep.configuration_evidence FOR EACH ROW EXECUTE FUNCTION aep.retention_fixture_refuse()"
        )
    try:
        with connection(database) as db:
            with pytest.raises(owner.ConfigurationEvidenceError):
                retain(database, scenario, db)
            assert db.info.transaction_status == TransactionStatus.IDLE
            assert db.execute("SELECT current_user,current_setting('role')").fetchone() == (
                database.bindings["application"]["migration_role"],
                "none",
            )
        assert not retained_rows(database, scenario)
    finally:
        with database.connect() as setup:
            setup.execute("DROP TRIGGER retention_fixture_refuse ON aep.configuration_evidence")
            setup.execute("DROP FUNCTION aep.retention_fixture_refuse()")
