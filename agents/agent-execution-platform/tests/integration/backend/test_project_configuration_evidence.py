"""Actual project sessions, signatures, controlled HTTPS approval and protected SQL.

Fixture setup creates identity/permissions and source signatures. The product
workflow is retain/read; injected revocation and storage faults are negative
trials. Independent full-row observations never refresh browser activity.
"""

import asyncio
import copy
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.exceptions import HTTPException
from tests.integration.backend import test_artifact_destinations as destinations
from tests.integration.backend import test_configuration_evidence as c10
from tests.integration.backend import test_native_profile_disablement as disablement
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.backend import test_native_review_compilation as compiler
from tests.integration.backend import test_repository_bindings as repositories
from tests.unit import test_configuration_review_evidence as reviews
from tests.unit.test_project_configuration_evidence import project_inputs, replace_project_profile

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.registry import _owner
from ai_support.native_profiles import review_evidence as owner

pytestmark = pytest.mark.local_network
database = profiles.database
connection_protocol = profiles.connection_protocol
protocol = profiles.protocol


@pytest.fixture
def scenario(protocol, tmp_path, monkeypatch, request):
    kind = getattr(request, "param", "native_integration_profile")
    reserved = None
    if kind in {"repository_binding", "artifact_destination"}:
        resource = repositories if kind == "repository_binding" else destinations
        reserved = resource.reserve(
            protocol, environment_id="production", identity_id=None, auth_profile="none"
        )
        config = resource.configuration(reserved)
        collection = "repositories" if kind == "repository_binding" else "artifact-destinations"
        protocol.base = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/{collection}"
        created = resource.create(protocol, config)
    else:
        config = profiles.configuration(environment_id="production")
        created = profiles.create(protocol, config)
    assert created.status_code == 201
    record = created.json()
    domain, request, _ = compiler.invocation(protocol)
    domain.pool.binding = protocol.database.bindings["application"]
    native = {
        "binding": {
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "environment_id": record["environment_id"],
            "resource_kind": kind,
            "resource_id": record[
                {
                    "repository_binding": "repository_id",
                    "artifact_destination": "destination_id",
                    "native_integration_profile": "profile_id",
                }[kind]
            ],
            "revision": record["revision"],
            "configuration_digest": record["configuration_digest"],
        },
        "configuration": config,
    }
    state = SimpleNamespace(
        kind=kind,
        connection=reserved,
        args=None,
        data=None,
        observe=lambda: None,
        observations=[],
        domain=domain,
        request=request,
        original=record,
        native=native,
    )

    class Routes(dict):
        def __getitem__(self, key):
            state.observe()
            return super().__getitem__(key)

    def prepared(ca):
        state.args, data = project_inputs(
            tmp_path,
            monkeypatch,
            ca,
            scope=(protocol.tenant, protocol.project, "production"),
            native=native,
            identity="review-" + uuid.uuid4().hex,
        )
        state.data = Routes(data)
        return state.args["review_inputs"], state.data, ()

    monkeypatch.setattr(c10.review_fixture, "fixture_data", prepared)
    with c10.review_fixture.fixture(tmp_path) as (review, calls, _):
        state.args["review_inputs"] = review
        state.calls = calls
        yield state
    assert not (tmp_path / "owned-merged-review-tls").exists()


def connection(protocol, runtime=False):
    urls = protocol.database.runtime_urls if runtime else protocol.database.migration_urls
    return psycopg.connect(urls["application_db"], autocommit=True)


def retain(protocol, scenario, *, db=None, args=None, cancel_event=None):
    if db is None:
        with connection(protocol) as selected:
            return retain(protocol, scenario, db=selected, args=args, cancel_event=cancel_event)
    return asyncio.run(
        owner.retain_project_configuration_evidence(
            db,
            protocol.database.bindings["application"],
            scenario.domain,
            scenario.request,
            tenant_id=protocol.tenant,
            application_project_id=protocol.project,
            environment_id="production",
            **(args or scenario.args),
            cancel_event=cancel_event or threading.Event(),
        )
    )


def resolve(protocol, scenario, db, **changes):
    scope = dict(
        tenant_id=protocol.tenant,
        application_project_id=protocol.project,
        environment_id="production",
        deployment_id=scenario.args["assembly_inputs"]["expected_deployment_id"],
        evidence_artifact_id=scenario.args["evidence_artifact_id"],
    )
    scope.update(changes)
    return owner.read_project_configuration_evidence(
        db,
        protocol.database.bindings["application"],
        scenario.domain,
        scenario.request,
        **scope,
        cancel_event=threading.Event(),
    )


def rows(protocol, scenario):
    return protocol.database.observe(
        "SELECT operation_id,request_sha256,metadata_bytes,metadata_sha256 "
        "FROM aep.project_configuration_evidence WHERE operation_id=%s",
        (scenario.args["operation_id"],),
    )


def snapshot(protocol):
    result = compiler.snapshot(protocol)
    for table in (
        "configuration_evidence",
        "configuration_publication_heads",
        "configuration_publication_imports",
    ):
        values = protocol.database.observe(
            f"SELECT row_to_json(r) FROM aep.{table} r ORDER BY row_to_json(r)::text"
        )
        result[table] = owner._sha(canonical_json([row[0] for row in values]))
    return result


@pytest.mark.parametrize(
    "scenario",
    ["native_integration_profile", "repository_binding", "artifact_destination"],
    indirect=True,
)
def test_actual_signed_project_approval_historical_pin_and_detached_storage(protocol, scenario):
    if scenario.kind in {"repository_binding", "artifact_destination"}:
        resource = repositories if scenario.kind == "repository_binding" else destinations
        change = (
            {"allowed_refs": ["refs/heads/review"]}
            if scenario.kind == "repository_binding"
            else {"visibility": "public", "conflict_control": "server_immutable"}
        )
        successor = resource.revise(
            protocol,
            scenario.original,
            {**scenario.native["configuration"], **change},
        )
        assert successor.status_code == 200
        assert resource.disconnect(protocol, scenario.connection).status_code == 202
        if scenario.kind == "artifact_destination":
            assert all(
                successor.json()[field] is None
                for field in (
                    "conflict_evidence_ref",
                    "publisher_ownership_evidence_ref",
                    "configuration_review_evidence_ref",
                )
            )
    else:
        successor = profiles.revise(
            protocol,
            scenario.original,
            profiles.configuration(environment_id="production", deadline_seconds=61),
        )
        assert successor.status_code == 200
        assert disablement.disable(protocol, successor.json()).status_code == 202
    before = snapshot(protocol)
    with (
        connection(protocol) as db,
        psycopg.connect(protocol.database.admin_url, autocommit=True) as observer,
    ):

        def observe():
            state = observer.execute(
                "SELECT state,xact_start FROM pg_stat_activity WHERE pid=%s", (db.info.backend_pid,)
            ).fetchone()
            advisory = observer.execute(
                "SELECT count(*) FROM pg_locks WHERE pid=%s AND locktype='advisory'",
                (db.info.backend_pid,),
            ).fetchone()
            scenario.observations.append(state == ("idle", None) and advisory == (0,))

        scenario.observe = observe
        receipt = retain(protocol, scenario, db=db)
        assert len(scenario.calls) == len(scenario.observations) == 42 and all(
            scenario.observations
        )
        assert db.info.transaction_status == TransactionStatus.IDLE
        assert db.execute("SELECT current_user,current_setting('role')").fetchone() == (
            protocol.database.bindings["application"]["migration_role"],
            "none",
        )
        ContractRegistry().validate("ConfigurationReviewEvidence", receipt["review_evidence"])
        result = resolve(protocol, scenario, db)
        assert result.receipt == receipt and result.native_declarations == [scenario.native]
        assert result.review_evidence["commit_sha"] == reviews.M
        assert len(rows(protocol, scenario)) == 1
        secret = scenario.args["review_inputs"]["reader_credential"]
        assert secret not in result.metadata_bytes
        assert all(secret not in raw for _, raw in result.original_bytes)
        for field in ("session_hash", "reader_credential", "cosign_executable"):
            assert field.encode() not in result.metadata_bytes
        result.receipt["review_evidence"]["review_status"] = "changed"
        assert result.receipt == receipt
        scenario.data.clear()
        assert retain(protocol, scenario, db=db) == receipt and len(scenario.calls) == 42
    assert snapshot(protocol) == before


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize(
    "scenario",
    ["native_integration_profile", "repository_binding", "artifact_destination"],
    indirect=True,
)
def test_new_and_replayed_evidence_require_both_current_grants(protocol, scenario, role, replay):
    if replay:
        retain(protocol, scenario)
    calls, original = len(scenario.calls), rows(protocol, scenario)
    profiles.revoke(protocol, role)
    before = snapshot(protocol)
    with pytest.raises(HTTPException) as denied:
        retain(protocol, scenario)
    assert denied.value.status_code == 403
    assert len(scenario.calls) == calls and rows(protocol, scenario) == original
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "case",
    ["integration-administrator", "credential-administrator", "expired", "tenant", "project"],
)
def test_resolver_requires_current_authority_and_exact_scope(protocol, scenario, case):
    retain(protocol, scenario)
    changes = {}
    if case.endswith("administrator"):
        profiles.revoke(protocol, case)
    elif case == "expired":
        with protocol.database.connect() as db:
            profiles.scoped(db, protocol)
            expiry = db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()-interval '1 second' "
                "WHERE tenant_id=%s RETURNING expires_at",
                (protocol.tenant,),
            ).fetchone()[0]
            db.execute(
                "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s",
                (expiry, protocol.tenant),
            )
    else:
        changes["tenant_id" if case == "tenant" else "application_project_id"] = "foreign"
    before, retained, calls = snapshot(protocol), rows(protocol, scenario), len(scenario.calls)
    with connection(protocol) as db, pytest.raises(HTTPException) as denied:
        resolve(protocol, scenario, db, **changes)
    assert denied.value.status_code in {401, 403, 404}
    assert snapshot(protocol) == before and rows(protocol, scenario) == retained
    assert len(scenario.calls) == calls


@pytest.mark.parametrize(
    "case", ["configuration-signature", "release-signature", "payload", "scope", "approval"]
)
def test_original_authentication_and_review_failures_leave_no_history(protocol, scenario, case):
    before = snapshot(protocol)
    if case == "configuration-signature":
        scenario.args["assembly_inputs"]["configuration_bundle_bytes"] = b"{}"
    elif case == "release-signature":
        scenario.args["assembly_inputs"]["release_bundle_bytes"] = b"{}"
    elif case == "payload":
        scenario.args["assembly_inputs"]["raw_payload"] += b" "
    elif case == "scope":
        scenario.args["review_inputs"]["raw_expected_review_scope"] = canonical_json(
            {
                "kind": "project",
                "tenant_id": protocol.tenant,
                "application_project_id": "foreign",
            }
        )
    else:
        scenario.data[reviews.P + "/pulls/3/reviews"][0]["state"] = "CHANGES_REQUESTED"
    with pytest.raises(owner.ProjectConfigurationEvidenceError):
        retain(protocol, scenario)
    assert not rows(protocol, scenario)
    assert snapshot(protocol) == before
    if case != "approval":
        assert not scenario.calls


def test_current_permission_loss_during_provider_observation_prevents_commit(protocol, scenario):
    changed = []
    after_injection = []

    def revoke_once():
        if not changed:
            profiles.revoke(protocol, "credential-administrator")
            changed.append(True)
            after_injection.append(snapshot(protocol))

    scenario.observe = revoke_once
    with pytest.raises(HTTPException) as denied:
        retain(protocol, scenario)
    assert denied.value.status_code == 403 and changed == [True]
    assert not rows(protocol, scenario)
    assert snapshot(protocol) == after_injection[0]


def test_concurrent_identical_retention_and_conflicting_replay(protocol, scenario):
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(retain, protocol, scenario) for _ in range(2)]
        receipts = [future.result(timeout=30) for future in futures]
    assert receipts[0] == receipts[1] and len(rows(protocol, scenario)) == 1
    calls = len(scenario.calls)
    changed = copy.deepcopy(scenario.args)
    changed["evidence_artifact_id"] += "-other"
    with pytest.raises(owner.ProjectConfigurationEvidenceError):
        retain(protocol, scenario, args=changed)
    assert len(scenario.calls) == calls
    assert snapshot(protocol) == before


def test_concurrent_different_intents_commit_exactly_one_receipt(protocol, scenario):
    before = snapshot(protocol)
    changed = copy.deepcopy(scenario.args)
    changed["evidence_artifact_id"] += "-other"
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(retain, protocol, scenario, args=args)
            for args in (scenario.args, changed)
        ]
        receipts, denials = [], []
        for future in futures:
            try:
                receipts.append(future.result(timeout=30))
            except owner.ProjectConfigurationEvidenceError as error:
                denials.append(type(error))
    assert len(receipts) == len(denials) == len(rows(protocol, scenario)) == 1
    with connection(protocol) as db:
        result = resolve(
            protocol, scenario, db, evidence_artifact_id=receipts[0]["evidence_artifact_id"]
        )
        assert result.receipt == receipts[0]
    assert snapshot(protocol) == before


def test_runtime_connection_cannot_retain_or_access_project_evidence(protocol, scenario):
    before = snapshot(protocol)
    with connection(protocol, runtime=True) as db:
        with pytest.raises(owner.ProjectConfigurationEvidenceError):
            retain(protocol, scenario, db=db)
        for query in (
            "SELECT * FROM aep.project_configuration_evidence",
            "INSERT INTO aep.project_configuration_evidence DEFAULT VALUES",
            "DELETE FROM aep.project_configuration_evidence",
            "UPDATE aep.project_configuration_evidence SET operation_id='changed'",
            "TRUNCATE aep.project_configuration_evidence",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(query)
    assert not scenario.calls and not rows(protocol, scenario)
    assert snapshot(protocol) == before


def test_protected_history_rejects_update_delete_truncate_and_foreign_resolver(protocol, scenario):
    retain(protocol, scenario)
    before = rows(protocol, scenario)
    for query in (
        "UPDATE aep.project_configuration_evidence SET operation_id='changed'",
        "DELETE FROM aep.project_configuration_evidence",
        "TRUNCATE aep.project_configuration_evidence",
    ):
        with (
            connection(protocol) as db,
            pytest.raises(psycopg.errors.RaiseException),
            db.transaction(),
        ):
            _owner(db, protocol.database.bindings["application"])
            profiles.scoped(db, protocol)
            db.execute(query)
    with connection(protocol) as db:
        for change in ({"environment_id": "foreign"}, {"deployment_id": "foreign"}):
            with pytest.raises(owner.ProjectConfigurationEvidenceError):
                resolve(protocol, scenario, db, **change)
    assert rows(protocol, scenario) == before


def test_cancellation_after_provider_observation_never_inserts(protocol, scenario):
    event = threading.Event()
    scenario.observe = event.set
    before = snapshot(protocol)
    with pytest.raises(asyncio.CancelledError):
        retain(protocol, scenario, cancel_event=event)
    assert not rows(protocol, scenario) and event.is_set()
    assert snapshot(protocol) == before


@pytest.mark.parametrize("case", ["revision", "configuration", "resource"])
@pytest.mark.parametrize(
    "scenario",
    ["native_integration_profile", "repository_binding", "artifact_destination"],
    indirect=True,
)
def test_signed_approved_false_native_membership_is_rejected(protocol, scenario, case):
    profile = strict_json(scenario.args["assembly_inputs"]["raw_payload"])
    native = profile["spec"]["native_resource_reviews"][0]
    if case == "revision":
        native["binding"]["revision"] += 1
    elif case == "resource":
        native["binding"]["resource_id"] = "missing-native-profile"
    else:
        if scenario.kind == "repository_binding":
            native["configuration"]["allowed_refs"] = ["refs/heads/forged"]
        elif scenario.kind == "artifact_destination":
            native["configuration"]["visibility"] = "public"
        else:
            native["configuration"]["deadline_seconds"] += 1
        native["binding"]["configuration_digest"] = owner._sha(
            canonical_json(native["configuration"])
        )
    replace_project_profile(scenario.args, scenario.data, profile)
    before = snapshot(protocol)
    with pytest.raises((owner.ProjectConfigurationEvidenceError, HTTPException)):
        retain(protocol, scenario)
    assert len(scenario.calls) == 42 and not rows(protocol, scenario)
    assert snapshot(protocol) == before


def test_actual_session_expiry_during_final_operation_wait_rolls_back(
    protocol, scenario, monkeypatch
):
    original = owner.read_configuration_review_evidence
    expires = []

    async def expiring(**kwargs):
        observed = await original(**kwargs)
        # Declared negative fixture: expire only after signatures/provider work.
        with protocol.database.connect() as db:
            profiles.scoped(db, protocol)
            expiry = db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1200 milliseconds' "
                "WHERE tenant_id=%s RETURNING expires_at",
                (protocol.tenant,),
            ).fetchone()[0]
            db.execute(
                "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s",
                (expiry, protocol.tenant),
            )
            expires.append(expiry)
        return observed

    monkeypatch.setattr(owner, "read_configuration_review_evidence", expiring)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ("aep.project.configuration.evidence.operation:" + scenario.args["operation_id"],),
            )
            future = executor.submit(retain, protocol, scenario)
            profiles.connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            assert len(expires) == 1
            time.sleep(1.3)
        before = snapshot(protocol)
        with pytest.raises(HTTPException) as denied:
            future.result(timeout=5)
        assert denied.value.status_code == 401
    assert not rows(protocol, scenario) and snapshot(protocol) == before


def test_deferred_insert_failure_rolls_back_before_receipt_and_resets_role(protocol, scenario):
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.fixture_project_review_failure() RETURNS trigger LANGUAGE plpgsql "
            "AS 'BEGIN RAISE EXCEPTION ''declared fixture failure''; END'"
        )
        db.execute(
            "CREATE CONSTRAINT TRIGGER fixture_project_review_failure AFTER INSERT "
            "ON aep.project_configuration_evidence DEFERRABLE INITIALLY DEFERRED "
            "FOR EACH ROW EXECUTE FUNCTION aep.fixture_project_review_failure()"
        )
    try:
        with connection(protocol) as db:
            with pytest.raises(owner.ProjectConfigurationEvidenceError):
                retain(protocol, scenario, db=db)
            assert db.info.transaction_status == TransactionStatus.IDLE
            assert db.execute("SELECT current_user,current_setting('role')").fetchone() == (
                protocol.database.bindings["application"]["migration_role"],
                "none",
            )
        assert not rows(protocol, scenario) and snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute(
                "DROP TRIGGER fixture_project_review_failure ON aep.project_configuration_evidence"
            )
            db.execute("DROP FUNCTION aep.fixture_project_review_failure()")


@pytest.mark.parametrize("keep", ["review_evidence_id", "evidence_artifact_id"])
def test_new_operation_cannot_reuse_scoped_evidence_identity(protocol, scenario, keep):
    retain(protocol, scenario)
    before, calls = rows(protocol, scenario), len(scenario.calls)
    changed = copy.deepcopy(scenario.args)
    changed["operation_id"] += "-new"
    other = "evidence_artifact_id" if keep == "review_evidence_id" else "review_evidence_id"
    changed[other] += "-new"
    with pytest.raises(owner.ProjectConfigurationEvidenceError):
        retain(protocol, scenario, args=changed)
    assert rows(protocol, scenario) == before and len(scenario.calls) == calls


def test_protected_owner_force_rls_hides_foreign_project_evidence(protocol, scenario):
    retain(protocol, scenario)
    with connection(protocol) as db, db.transaction():
        _owner(db, protocol.database.bindings["application"])
        profiles.scoped(db, protocol, project="foreign-project")
        assert (
            db.execute("SELECT operation_id FROM aep.project_configuration_evidence").fetchall()
            == []
        )
    assert len(rows(protocol, scenario)) == 1


def test_protected_insert_rejects_missing_metadata_version(protocol, scenario):
    retain(protocol, scenario)
    before = rows(protocol, scenario)
    with connection(protocol) as db, db.transaction():
        _owner(db, protocol.database.bindings["application"])
        profiles.scoped(db, protocol)
        with db.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT * FROM aep.project_configuration_evidence WHERE operation_id=%s",
                (scenario.args["operation_id"],),
            ).fetchone()
        for key in ("operation_id", "review_evidence_id", "evidence_artifact_id"):
            row[key] += "-missing-version"
            row["metadata"][key] = row[key]
        del row["metadata"]["version"]
        row["metadata_bytes"] = canonical_json(row["metadata"])
        row["metadata_sha256"] = owner._sha(row["metadata_bytes"])
        row["metadata"] = Jsonb(row["metadata"])
        with pytest.raises(psycopg.errors.CheckViolation) as rejected, db.transaction():
            db.execute(
                sql.SQL("INSERT INTO aep.project_configuration_evidence ({}) VALUES ({})").format(
                    sql.SQL(",").join(map(sql.Identifier, row)),
                    sql.SQL(",").join(sql.Placeholder() for _ in row),
                ),
                list(row.values()),
            )
        assert rejected.value.diag.constraint_name == "project_evidence_metadata"
    assert rows(protocol, scenario) == before
