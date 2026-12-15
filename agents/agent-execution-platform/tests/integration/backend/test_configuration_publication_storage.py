"""PostgreSQL storage controls with explicitly synthetic protected rows.

These fixtures are relational prerequisites, never issued Gbase, genuine model
qualification, successful provider execution, publication or activation proof.
The product migrations and SQL helpers run unchanged under the existing owner.
"""

import asyncio
import hashlib
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    RaiseException,
    UniqueViolation,
)
from psycopg.types.json import Jsonb
from tests.fixtures.foundation import DatabaseFixture
from tests.unit.test_controller_authority import dispatch_mechanics

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control import controller_authority
from ai_support.deployment_control.configuration_inputs import MODEL_PROFILE, utc
from ai_support.deployment_control.configuration_publication import _transaction
from ai_support.model_configurations.qualification_relay import encode_selector

pytestmark = pytest.mark.local_network
PUBLICATION_TABLES = (
    "configuration_publication_imports",
    "configuration_publication_heads",
    "configuration_verification_budgets",
    "configuration_verification_plans",
    "configuration_verification_grants",
    "configuration_verification_completions",
    "configuration_pending_publications",
    "configuration_publication_activations",
)
IMMUTABLE_TABLES = (
    "configuration_publication_imports",
    "configuration_verification_plans",
    "configuration_verification_completions",
    "configuration_pending_publications",
    "configuration_publication_activations",
    "project_model_qualifications",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def blob(label):
    return canonical_json({"synthetic_storage_fixture": label})


def recorded(label, **fields):
    raw = blob(label)
    return {"record": raw, "record_sha256": digest(raw), **fields}


def insert(connection, table, row):
    return connection.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier("aep", table),
            sql.SQL(",").join(map(sql.Identifier, row)),
            sql.SQL(",").join(sql.Placeholder() for _ in row),
        ),
        tuple(Jsonb(value) if isinstance(value, dict | list) else value for value in row.values()),
    )


def scoped(connection, tenant, project):
    connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
    connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))


@contextmanager
def migration(database, scenario=None):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        _transaction(connection, database.bindings["application"]),
    ):
        if scenario is not None:
            scoped(connection, scenario.tenant, scenario.project)
        yield connection


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    value = DatabaseFixture()
    record_testsuite_property("fixture_owner", value.owner)
    try:
        with value:
            record_testsuite_property("fixture_container", value.container_id)
            record_testsuite_property("fixture_volumes", json.dumps(value.volume_ids))
            record_testsuite_property("fixture_directory", str(value.directory))
            record_testsuite_property("proof_scope", "synthetic protected storage only")
            # Ordinary dispatcher must apply M34/M35; no ledger seeding or DDL fallback.
            with migration(value) as connection:
                assert connection.execute(
                    "SELECT version FROM aep.application_migrations WHERE version IN (34,35) ORDER BY version"
                ).fetchall() == [(34,), (35,)]
                assert connection.execute("SELECT session_user,current_user").fetchone() == (
                    value.bindings["application"]["migration_role"],
                    value.bindings["application"]["owner_role"],
                )
            yield value
    finally:
        cleaned = value.container_id is None and not value.volume_ids
        if hasattr(value, "directory"):
            cleaned = cleaned and not value.directory.exists()
            record_testsuite_property("fixture_final_directory", str(value.directory))
        record_testsuite_property("fixture_retained_container", value.container_id or "none")
        record_testsuite_property("fixture_retained_volumes", json.dumps(value.volume_ids))
        record_testsuite_property("fixture_cleanup", str(cleaned))
    assert cleaned


def model_operation(scenario, operation_id):
    value = {
        "tenant_id": scenario.tenant,
        "application_project_id": scenario.project,
        "configuration_id": scenario.configuration,
        "revision": 1,
        "operation_id": operation_id,
        "candidate_digest": digest(blob("model-candidate")),
        "kind": "probe",
        "state": "accepted",
    }
    return {
        **value,
        "principal_id": scenario.principal,
        "session_hash": digest(blob("synthetic-session")),
        "environment_id": scenario.environment,
        "context_bytes": blob("original-operation-context"),
        "record": {**value, "blocking_codes": []},
    }


def seed_model(connection, scenario, now):
    scoped(connection, scenario.tenant, scenario.project)
    insert(
        connection,
        "tenants",
        {
            "tenant_id": scenario.tenant,
            "slug": scenario.tenant,
            "display_name": "Synthetic storage tenant",
            "authorization_revision": 1,
        },
    )
    insert(
        connection,
        "access_projects",
        {
            "tenant_id": scenario.tenant,
            "application_project_id": scenario.project,
            "record": {"synthetic_storage_fixture": True},
        },
    )
    insert(
        connection,
        "identity_providers",
        {
            "tenant_id": scenario.tenant,
            "identity_provider_id": scenario.provider,
            "state": "draft",
            "revision": 1,
            "connection": {
                "tenant_id": scenario.tenant,
                "identity_provider_id": scenario.provider,
                "revision": 1,
            },
            "profile": {},
            "credential_location": None,
        },
    )
    insert(
        connection,
        "principals",
        {
            "tenant_id": scenario.tenant,
            "principal_id": scenario.principal,
            "identity_provider_id": scenario.provider,
            "issuer": "https://issuer.example.invalid",
            "subject": "synthetic-storage-subject",
            "email": "storage@example.invalid",
            "display_name": "Synthetic storage principal",
            "access_state": "active",
            "authorization_revision": 1,
        },
    )
    insert(
        connection,
        "model_connection_revisions",
        {
            "tenant_id": scenario.tenant,
            "application_project_id": scenario.project,
            "connection_id": scenario.connection,
            "revision": 1,
            "settings": {},
            "candidate_digest": digest(blob("connection")),
            "credential_connection_id": scenario.connection,
        },
    )
    insert(
        connection,
        "project_model_revisions",
        {
            "tenant_id": scenario.tenant,
            "application_project_id": scenario.project,
            "configuration_id": scenario.configuration,
            "revision": 1,
            "settings": {"connection_id": scenario.connection},
            "candidate_digest": digest(blob("model-candidate")),
            "source_pins": {"connection_revision": 1},
            "requires_credentials_manage": False,
            "connection_id": scenario.connection,
            "connection_revision": 1,
        },
    )
    for identity in (scenario.model_operation, scenario.unqualified_operation):
        insert(connection, "project_model_operations", model_operation(scenario, identity))
    qualification = {
        "tenant_id": scenario.tenant,
        "application_project_id": scenario.project,
        "configuration_id": scenario.configuration,
        "revision": 1,
        "operation_id": scenario.model_operation,
        "qualification_id": scenario.qualification,
        "deployment_id": scenario.deployment,
        "environment_id": scenario.environment,
        "completion_sha256": digest(blob(scenario.qualification)),
        "qualification_bytes": blob("synthetic-Q-not-issued"),
        "qualification_sha256": digest(blob("synthetic-Q-not-issued")),
        "approval_bytes": blob("synthetic-approval-not-authority"),
        "request_bytes": blob("synthetic-request"),
        "response_bytes": blob("synthetic-response"),
        "transcript_bytes": blob("synthetic-transcript"),
        "observation_bytes": blob("synthetic-observation"),
        "valid_until": now + timedelta(minutes=2),
    }
    insert(connection, "project_model_qualifications", qualification)
    scenario.rows["project_model_qualifications"] = qualification


def seed_publication(connection, scenario, now):
    scope = {"deployment_id": scenario.deployment, "environment_id": scenario.environment}
    original = recorded(
        "original-import",
        **scope,
        generation=1,
        operation_id=scenario.import_operation,
        request_sha256=digest(blob("import-request")),
        configuration_digest=digest(blob("configuration")),
        original_inputs=blob("original-inputs"),
        original_inputs_sha256=digest(blob("original-inputs")),
    )
    insert(connection, "configuration_publication_imports", original)
    head = {
        **scope,
        "revision": 1,
        "desired_generation": 1,
        "active_generation": None,
        "fence": 1,
        "lease_uid": "synthetic-lease",
        "holder_identity": "synthetic-holder",
        "recovery_generation": scenario.recovery,
        "policy_sha256": scenario.policy,
    }
    insert(connection, "configuration_publication_heads", head)
    insert(
        connection,
        "local_platforms",
        {
            **scope,
            "recovery_generation": scenario.recovery,
            "head_sha256": digest(blob("synthetic-local-head")),
        },
    )
    verification._debit_budget(
        connection,
        deployment_id=scenario.deployment,
        root_ledger=scenario.ledger,
        policy_sha256=scenario.policy,
        caps=(200, 2, 0),
        amount=100,
        cost=0,
    )
    plan = recorded(
        "original-plan",
        **scope,
        operation_id=scenario.operation,
        template_sha256=digest(blob("template")),
        template_bytes=blob("template"),
        context_sha256=digest(blob("context")),
        import_sha256=original["record_sha256"],
        generation=1,
    )
    insert(connection, "configuration_verification_plans", plan)
    grant = {
        "verification_id": scenario.verification,
        **scope,
        "release_manifest_digest": digest(blob("release")),
        "configuration_digest": original["configuration_digest"],
        "desired_generation": 1,
        "deployment_lock_id": "synthetic-lock",
        "recovery_generation": scenario.recovery,
        "fixture_manifest_id": "synthetic-fixture",
        "allowed_tenant_ids": [scenario.tenant],
        "allowed_target_scope_ids": ["synthetic-target"],
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
        "expires_at": utc(now + timedelta(seconds=60)),
        "budget": {
            "reservation_id": scenario.reservation,
            "root_ledger_id": scenario.ledger,
            "max_tokens": 100,
            "max_tool_calls": 1,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": utc(now + timedelta(seconds=45)),
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 1,
        },
    }
    ContractRegistry().validate("ConfigurationVerificationGrant", grant)
    raw = canonical_json(
        {
            "grant": grant,
            "profile": MODEL_PROFILE,
            "fence": 1,
            "policy_sha256": scenario.policy,
            "operation_id": scenario.operation,
            "fixture_manifest": {"request_sha256": digest(scenario.request)},
        }
    )
    stored = {
        **scope,
        "record": raw,
        "record_sha256": digest(raw),
        "verification_id": scenario.verification,
        "operation_id": scenario.operation,
        "request_sha256": digest(blob("issue-request")),
        "generation": 1,
        "root_ledger_id": scenario.ledger,
        "reservation_id": scenario.reservation,
        "state": "issued",
    }
    insert(connection, "configuration_verification_grants", stored)
    scenario.rows.update(
        configuration_publication_imports=original,
        configuration_publication_heads=head,
        configuration_verification_plans=plan,
        configuration_verification_grants=stored,
    )


@pytest.fixture
def scenario(database, record_property):
    nonce = uuid.uuid4().hex
    result = SimpleNamespace(
        **{
            name: name + "-" + nonce
            for name in (
                "deployment",
                "environment",
                "tenant",
                "project",
                "provider",
                "principal",
                "connection",
                "configuration",
                "model_operation",
                "unqualified_operation",
                "qualification",
                "import_operation",
                "operation",
                "verification",
                "reservation",
                "ledger",
                "recovery",
                "publication",
            )
        }
    )
    result.policy, result.request, result.rows = digest(blob("policy")), blob("bounded-request"), {}
    with migration(database) as connection:
        now = connection.execute("SELECT clock_timestamp()").fetchone()[0]
        seed_model(connection, result, now)
        seed_publication(connection, result, now)
    # Positive fixtures commit before each refusal control or competing transaction.
    assert database.observe(
        "SELECT count(*) FROM aep.configuration_verification_grants WHERE verification_id=%s",
        (result.verification,),
    ) == [(1,)]
    assert database.observe(
        "SELECT count(*) FROM aep.project_model_qualifications WHERE qualification_id=%s",
        (result.qualification,),
    ) == [(1,)]
    record_property("foundation_database", database.identity)
    return result


def snapshot(database, scenario):
    tables = (*PUBLICATION_TABLES, "project_model_operations", "project_model_qualifications")
    return {
        name: database.observe(
            sql.SQL(
                "SELECT row_to_json(t)::text FROM {} t WHERE {}=%s ORDER BY row_to_json(t)::text"
            )
            .format(
                sql.Identifier("aep", name),
                sql.Identifier("tenant_id" if name.startswith("project_") else "deployment_id"),
            )
            .as_string(),
            (scenario.tenant if name.startswith("project_") else scenario.deployment,),
        )
        for name in tables
    }


def transition(connection, scenario, **changes):
    return connection.execute(
        sql.SQL(
            "UPDATE aep.configuration_verification_grants SET {} WHERE verification_id=%s"
        ).format(
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(name)) for name in changes)
        ),
        (*changes.values(), scenario.verification),
    )


def claimed(connection, scenario):
    transition(
        connection,
        scenario,
        state="held",
        reservation_revision=2,
        reservation_request_sha256=digest(scenario.request),
        reservation_operation_id=scenario.operation,
    )
    transition(
        connection,
        scenario,
        state="claimed",
        reservation_revision=3,
        attempt_id="attempt-" + scenario.verification,
        claim_receipt=blob("original-claim"),
    )


def test_cross_environment_concurrency_consumes_only_one_final_allowance(database, scenario):
    policy = {
        "deployment_id": scenario.deployment,
        "tenant_id": scenario.tenant,
        "policy_id": "shared-policy",
        "window_id": "shared-window",
    }
    roots = [verification._budget_identity(policy, environment) for environment in ("one", "two")]
    assert roots[0] == roots[1]
    with migration(database) as connection:
        verification._debit_budget(
            connection,
            deployment_id=scenario.deployment,
            root_ledger=roots[0],
            policy_sha256=scenario.policy,
            caps=(20, 2, 0),
            amount=10,
            cost=0,
        )
    ready = threading.Barrier(2, timeout=2)

    def compete(root):
        try:
            with migration(database) as connection:
                ready.wait()
                verification._debit_budget(
                    connection,
                    deployment_id=scenario.deployment,
                    root_ledger=root,
                    policy_sha256=scenario.policy,
                    caps=(20, 2, 0),
                    amount=10,
                    cost=0,
                )
            return "committed"
        except ValueError as error:
            assert str(error) == "configuration_budget_exhausted"
            return "exhausted"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(compete, root) for root in roots]
        assert sorted(future.result(timeout=10) for future in futures) == ["committed", "exhausted"]
    assert database.observe(
        "SELECT max_tokens,max_calls,max_cost,tokens,calls,cost FROM aep.configuration_verification_budgets WHERE root_ledger_id=%s",
        (roots[0],),
    ) == [(20, 2, 0, 20, 2, 0)]
    with (
        pytest.raises(ValueError, match="configuration_budget_policy_changed"),
        migration(database) as connection,
    ):
        verification._debit_budget(
            connection,
            deployment_id=scenario.deployment,
            root_ledger=roots[1],
            policy_sha256=digest(blob("changed-policy")),
            caps=(200, 20, 0),
            amount=1,
            cost=0,
        )
    assert database.observe(
        "SELECT tokens,calls,cost FROM aep.configuration_verification_budgets WHERE root_ledger_id=%s",
        (roots[0],),
    ) == [(20, 2, 0)]


def seed_retained_facts(database, scenario):
    scope = {"deployment_id": scenario.deployment, "environment_id": scenario.environment}
    completion = recorded(
        "synthetic-completion-not-executed",
        **scope,
        verification_id=scenario.verification,
        reservation_id=scenario.reservation,
        report=blob("report"),
        report_sha256=digest(blob("report")),
        artifacts=blob("artifacts"),
        artifacts_sha256=digest(blob("artifacts")),
    )
    pending = recorded(
        "synthetic-pending-not-published",
        **scope,
        publication_id=scenario.publication,
        operation_id="publication-" + scenario.operation,
        request_sha256=digest(blob("pending-request")),
        generation=1,
        verification_id=scenario.verification,
        publisher_reference=blob("publisher"),
    )
    activation = recorded(
        "synthetic-activation-not-loaded",
        **scope,
        operation_id="activate-" + scenario.operation,
        request_sha256=digest(blob("activation-request")),
        generation=1,
        publication_id=scenario.publication,
    )
    with migration(database, scenario) as connection:
        claimed(connection, scenario)
        transition(
            connection,
            scenario,
            state="completed",
            reservation_revision=4,
            settled_cost_microunits=0,
        )
        for name, row in (
            ("configuration_verification_completions", completion),
            ("configuration_pending_publications", pending),
            ("configuration_publication_activations", activation),
        ):
            insert(connection, name, row)


def test_retained_publication_and_qualification_facts_are_immutable(database, scenario):
    seed_retained_facts(database, scenario)
    before = snapshot(database, scenario)
    assert all(before[table] for table in IMMUTABLE_TABLES)
    for table in IMMUTABLE_TABLES:
        key, value = (
            ("tenant_id", scenario.tenant)
            if table.startswith("project_")
            else ("deployment_id", scenario.deployment)
        )
        column = "qualification_bytes" if table.startswith("project_") else "record"
        for statement in (
            sql.SQL("UPDATE {} SET {}={} WHERE {}=%s").format(
                sql.Identifier("aep", table),
                sql.Identifier(column),
                sql.Identifier(column),
                sql.Identifier(key),
            ),
            sql.SQL("DELETE FROM {} WHERE {}=%s").format(
                sql.Identifier("aep", table), sql.Identifier(key)
            ),
        ):
            with (
                pytest.raises(RaiseException, match="Immutable"),
                migration(database, scenario) as connection,
            ):
                connection.execute(statement, (value,))
            assert snapshot(database, scenario) == before


def test_scoped_foreign_keys_uniqueness_and_hash_failure_roll_back(database, scenario):
    original = scenario.rows["configuration_publication_imports"]
    qualification = scenario.rows["project_model_qualifications"]
    fresh = {
        **qualification,
        "operation_id": scenario.unqualified_operation,
        "qualification_id": "fresh-" + scenario.qualification,
        "completion_sha256": digest(blob("fresh-" + scenario.qualification)),
    }
    controls = (
        (
            CheckViolation,
            "configuration_publication_imports",
            {
                **original,
                "generation": 2,
                "operation_id": "bad-hash-" + scenario.operation,
                "configuration_digest": digest(blob("other-config")),
                "record_sha256": "0" * 64,
            },
            False,
        ),
        (
            UniqueViolation,
            "configuration_publication_imports",
            {**original, "generation": 2, "operation_id": "duplicate-" + scenario.operation},
            False,
        ),
        (
            ForeignKeyViolation,
            "configuration_verification_grants",
            {
                **scenario.rows["configuration_verification_grants"],
                "environment_id": "foreign-environment",
                "verification_id": "foreign-" + scenario.verification,
                "operation_id": "foreign-" + scenario.operation,
                "reservation_id": "foreign-" + scenario.reservation,
            },
            False,
        ),
        (
            CheckViolation,
            "project_model_qualifications",
            {**fresh, "qualification_sha256": "0" * 64},
            False,
        ),
        (
            UniqueViolation,
            "project_model_qualifications",
            {**fresh, "operation_id": scenario.model_operation},
            False,
        ),
        (
            ForeignKeyViolation,
            "project_model_qualifications",
            {**fresh, "application_project_id": "foreign-project"},
            True,
        ),
    )
    before = snapshot(database, scenario)
    for error, table, row, foreign_scope in controls:
        with pytest.raises(error), migration(database, scenario) as connection:
            if foreign_scope:
                scoped(connection, scenario.tenant, "foreign-project")
            insert(connection, table, row)
        assert snapshot(database, scenario) == before
    # A valid earlier insert in the same transaction must also roll back.
    with pytest.raises(ForeignKeyViolation), migration(database, scenario) as connection:
        insert(
            connection,
            "configuration_publication_imports",
            {
                **original,
                "generation": 2,
                "operation_id": "atomic-" + scenario.operation,
                "configuration_digest": digest(blob("atomic-config")),
            },
        )
        insert(connection, "configuration_verification_grants", controls[2][2])
    assert snapshot(database, scenario) == before


def test_head_grant_and_budget_transitions_preserve_originals(database, scenario):
    before = snapshot(database, scenario)
    original = scenario.rows["configuration_publication_imports"]
    with migration(database, scenario) as connection:
        insert(
            connection,
            "configuration_publication_imports",
            {
                **original,
                "generation": 2,
                "operation_id": "second-" + scenario.operation,
                "configuration_digest": digest(blob("second-config")),
            },
        )
        connection.execute(
            "UPDATE aep.configuration_publication_heads SET revision=2,desired_generation=2,fence=2 WHERE deployment_id=%s",
            (scenario.deployment,),
        )
        connection.execute(
            "UPDATE aep.configuration_publication_heads SET revision=3,active_generation=2 WHERE deployment_id=%s",
            (scenario.deployment,),
        )
        claimed(connection, scenario)
        transition(connection, scenario, state="unknown", reservation_revision=4)
        transition(
            connection,
            scenario,
            state="completed",
            reservation_revision=5,
            settled_cost_microunits=0,
        )
        verification._debit_budget(
            connection,
            deployment_id=scenario.deployment,
            root_ledger=scenario.ledger,
            policy_sha256=scenario.policy,
            caps=(200, 2, 0),
            amount=100,
            cost=0,
        )
    assert database.observe(
        "SELECT revision,desired_generation,active_generation,fence FROM aep.configuration_publication_heads WHERE deployment_id=%s",
        (scenario.deployment,),
    ) == [(3, 2, 2, 2)]
    assert database.observe(
        "SELECT state,reservation_revision,record,record_sha256,claim_receipt,settled_cost_microunits FROM aep.configuration_verification_grants WHERE verification_id=%s",
        (scenario.verification,),
    ) == [
        (
            "completed",
            5,
            scenario.rows["configuration_verification_grants"]["record"],
            scenario.rows["configuration_verification_grants"]["record_sha256"],
            blob("original-claim"),
            0,
        )
    ]
    assert database.observe(
        "SELECT tokens,calls,cost FROM aep.configuration_verification_budgets WHERE root_ledger_id=%s",
        (scenario.ledger,),
    ) == [(200, 2, 0)]
    stable = snapshot(database, scenario)
    assert before["configuration_verification_plans"] == stable["configuration_verification_plans"]
    assert (
        before["configuration_publication_imports"][0]
        in stable["configuration_publication_imports"]
    )
    assert before["project_model_qualifications"] == stable["project_model_qualifications"]
    for statement in (
        "UPDATE aep.configuration_publication_heads SET revision=4,desired_generation=1 WHERE deployment_id=%s",
        "UPDATE aep.configuration_publication_heads SET revision=5 WHERE deployment_id=%s",
        "UPDATE aep.configuration_verification_grants SET reservation_revision=6,claim_receipt='rewritten'::bytea WHERE deployment_id=%s",
        "UPDATE aep.configuration_verification_grants SET reservation_revision=6,state='issued',settled_cost_microunits=NULL WHERE deployment_id=%s",
        "UPDATE aep.configuration_verification_budgets SET calls=0 WHERE deployment_id=%s",
        "UPDATE aep.configuration_verification_budgets SET max_tokens=201 WHERE deployment_id=%s",
    ):
        with (
            pytest.raises(RaiseException, match="transition rejected"),
            migration(database, scenario) as connection,
        ):
            connection.execute(statement, (scenario.deployment,))
        assert snapshot(database, scenario) == stable


def test_actual_runtime_login_cannot_write_protected_storage_or_cross_rls_scope(database, scenario):
    seed_retained_facts(database, scenario)
    protected = (*PUBLICATION_TABLES, "project_model_qualifications")
    before = snapshot(database, scenario)
    with psycopg.connect(database.runtime_urls["application_db"], autocommit=True) as connection:
        runtime = database.bindings["application"]["runtime_role"]
        assert connection.execute("SELECT session_user,current_user").fetchone() == (
            runtime,
            runtime,
        )
        assert connection.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False)
        for table in protected:
            assert (
                connection.execute(
                    "SELECT has_table_privilege(current_user,%s,'SELECT'),has_table_privilege(current_user,%s,'INSERT'),has_table_privilege(current_user,%s,'UPDATE'),has_table_privilege(current_user,%s,'DELETE')",
                    ("aep." + table,) * 4,
                ).fetchone()
                == (False,) * 4
            )
            for command in (
                sql.SQL("SELECT * FROM {}"),
                sql.SQL("UPDATE {} SET deployment_id=deployment_id"),
                sql.SQL("DELETE FROM {}"),
            ):
                with pytest.raises(InsufficientPrivilege), connection.transaction():
                    scoped(connection, scenario.tenant, scenario.project)
                    connection.execute(command.format(sql.Identifier("aep", table)))
        for table in (
            "configuration_publication_imports",
            "configuration_verification_grants",
            "project_model_qualifications",
        ):
            with pytest.raises(InsufficientPrivilege), connection.transaction():
                scoped(connection, scenario.tenant, scenario.project)
                insert(connection, table, scenario.rows[table])
        with connection.transaction():
            scoped(connection, scenario.tenant, scenario.project)
            assert connection.execute(
                "SELECT operation_id FROM aep.project_model_operations ORDER BY operation_id"
            ).fetchall() == sorted([(scenario.model_operation,), (scenario.unqualified_operation,)])
        for tenant, project in (
            (scenario.tenant, "foreign-project"),
            ("foreign-tenant", scenario.project),
        ):
            with connection.transaction():
                scoped(connection, tenant, project)
                assert (
                    connection.execute(
                        "SELECT operation_id FROM aep.project_model_operations"
                    ).fetchall()
                    == []
                )
            with pytest.raises(InsufficientPrivilege), connection.transaction():
                scoped(connection, tenant, project)
                insert(
                    connection,
                    "project_model_operations",
                    model_operation(scenario, "cross-scope-" + scenario.operation),
                )
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute(
                sql.SQL("SET ROLE {}").format(
                    sql.Identifier(database.bindings["application"]["owner_role"])
                )
            )
    assert snapshot(database, scenario) == before


def test_unpublished_allocation_refuses_concurrent_reservation_but_retains_history(
    database, scenario, monkeypatch
):
    # This remains a synthetic storage oracle, not issued Q/custody proof. The
    # reviewed dispatch fixture substitutes original-owner/peer authentication;
    # the product still creates, registers and joins each actual fixed invocation.
    # Only the attempt's phase transaction is replaced with a fresh real SQL
    # transaction. No ModelQualificationPhase or authority registry is fabricated.
    binding = database.bindings["application"]
    transactions, invocations = [], []
    prior_attempts = set(verification._ATTEMPTS)
    selector = encode_selector(
        tenant_id=scenario.tenant,
        application_project_id=scenario.project,
        operation_id=scenario.model_operation,
    )

    @contextmanager
    def storage_transaction(attempt):
        assert type(attempt) is verification.VerificationAttemptOwner
        assert attempt in verification._ATTEMPTS
        invocation = controller_authority._binding(attempt._invocation)
        connection = invocation.connection
        assert connection is attempt._connection is invocation.owner._opened_connection
        assert attempt._binding == binding
        try:
            with _transaction(connection, binding):
                transactions.append(
                    connection.execute(
                        "SELECT pg_backend_pid(),pg_current_xact_id()::text"
                    ).fetchone()
                )
                yield
        finally:
            assert connection.info.transaction_status == psycopg.pq.TransactionStatus.IDLE

    monkeypatch.setattr(verification.VerificationAttemptOwner, "_transaction", storage_transaction)

    async def invoke(body):
        with (
            contextmanager(dispatch_mechanics.__wrapped__)(monkeypatch) as mechanics,
            psycopg.connect(
                database.migration_urls["application_db"], autocommit=True
            ) as connection,
        ):
            owner, control, _, retained = mechanics
            owner._opened_connection = owner._connection = connection

            async def fixed(invocation):
                controller_authority._binding(invocation)
                invocations.append(invocation)
                # Constructor registration is real; these inert plan/trial facts
                # cannot issue a grant or own provider resources. Only reservation
                # read/replay/refusal mechanics are selected by this fixture.
                attempt = verification.VerificationAttemptOwner(
                    verification._ATTEMPT_TOKEN,
                    connection=connection,
                    binding=binding,
                    invocation=invocation,
                    raw_plan=b"",
                    plan=None,
                    trial=None,
                    deployment_id=scenario.deployment,
                    environment_id=scenario.environment,
                    original_operation={"synthetic_storage_fixture": True},
                )
                try:
                    body(connection, attempt, owner._cancel)
                    return b"synthetic storage checks complete"
                finally:
                    assert attempt._trial is None and attempt._attempt_bytes is None
                    verification._ATTEMPTS.remove(attempt)

            control._execute_fixed = fixed
            try:
                return await owner._execute_model_qualification(control, object(), selector)
            finally:
                assert not owner._workers and not retained
                assert owner._qualification_invocation is None
                assert id(owner) not in controller_authority._INVOCATIONS

    kwargs = dict(
        deployment_id=scenario.deployment,
        environment_id=scenario.environment,
        verification_id=scenario.verification,
        operation_id=scenario.operation,
        request_bytes=scenario.request,
    )
    before = snapshot(database, scenario)
    ready = threading.Barrier(2, timeout=2)

    def reserve_once(connection, attempt, cancel):
        ready.wait()
        verification.reserve_verification(
            connection, binding, attempt_owner=attempt, cancel_event=cancel, **kwargs
        )

    async def concurrent_reservations():
        return await asyncio.gather(
            invoke(reserve_once), invoke(reserve_once), return_exceptions=True
        )

    failures = asyncio.run(concurrent_reservations())
    assert all(
        isinstance(error, ValueError) and "configuration_current_policy_unavailable" in str(error)
        for error in failures
    )
    assert len(invocations) == 2 and invocations[0].owner is not invocations[1].owner
    assert invocations[0].connection is not invocations[1].connection
    assert snapshot(database, scenario) == before
    assert database.observe(
        "SELECT state,reservation_revision FROM aep.configuration_verification_grants WHERE verification_id=%s",
        (scenario.verification,),
    ) == [("issued", 1)]
    # Explicit historical storage fixture, never a genuine reservation or send.
    with migration(database) as connection:
        claimed(connection, scenario)
    claimed_rows = snapshot(database, scenario)

    def replay_history(connection, attempt, cancel):
        replay = verification.reserve_verification(
            connection, binding, attempt_owner=attempt, cancel_event=cancel, **kwargs
        )
        second = verification.reserve_verification(
            connection, binding, attempt_owner=attempt, cancel_event=cancel, **kwargs
        )
        assert replay.canonical_bytes == second.canonical_bytes
        assert replay.record["reservation_revision"] == 2
        for changes in (
            {"request_bytes": blob("different-request")},
            {"operation_id": "different-operation"},
        ):
            with pytest.raises(ValueError):
                verification.reserve_verification(
                    connection,
                    binding,
                    attempt_owner=attempt,
                    cancel_event=cancel,
                    **{**kwargs, **changes},
                )

    asyncio.run(invoke(replay_history))
    assert len(transactions) == 6 and len({xid for _, xid in transactions}) == 6
    assert len(invocations) == 3
    assert all(invocation.joined and not invocation.thread.is_alive() for invocation in invocations)
    assert prior_attempts == verification._ATTEMPTS
    assert snapshot(database, scenario) == claimed_rows
