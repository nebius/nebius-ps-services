"""Historical retention controls; modeled SQL is not PostgreSQL qualification."""

import asyncio
import copy
import dataclasses
import inspect
import os
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.pq import TransactionStatus
from tests.unit import test_configuration_assembly as assembly_tests
from tests.unit import test_configuration_review_evidence as review_tests
from tests.unit.test_case_registration import Rows
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.configuration_evidence_inputs import ASSEMBLY_BYTES, REVIEW_BYTES
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control import configuration_evidence as owner
from ai_support.deployment_control import configuration_evidence_migration as migration

NOW = datetime(2026, 12, 4, tzinfo=UTC)


class Store:
    """Small transaction model exercising the actual protected identity dispatcher."""

    def __init__(self):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.rows, self.calls = [], []
        self.role, self.active_role = "migration", "migration"
        self.owner_flags, self.database_owner = (False,) * 7, "owner"
        self.commits = 0
        self.commit_error = self.insert_error = False
        self.on_guard = lambda: None

    @contextmanager
    def transaction(self):
        assert self.info.transaction_status == TransactionStatus.IDLE
        before = copy.deepcopy(self.rows)
        role = self.active_role
        self.info.transaction_status = TransactionStatus.INTRANS
        try:
            yield
            if self.commit_error:
                raise psycopg.OperationalError("private commit failure")
        except BaseException:
            self.rows = before
            raise
        else:
            self.commits += 1
        finally:
            self.info.transaction_status = TransactionStatus.IDLE
            self.active_role = role

    def execute(self, query, params=()):
        query = query.as_string(None) if hasattr(query, "as_string") else query
        self.calls.append((query, params))
        if query.startswith("SELECT current_user"):
            return Rows((self.role, "application_db", *(False,) * 6))
        if query.startswith("SELECT rolcanlogin"):
            return Rows(self.owner_flags)
        if query.startswith("SELECT pg_get_userbyid"):
            return Rows((self.database_owner,))
        if query.startswith("SET LOCAL ROLE"):
            self.active_role = "owner"
        elif query.startswith("SELECT pg_advisory"):
            self.on_guard()
        elif query == "SELECT clock_timestamp()":
            return Rows((NOW,))
        elif query.startswith("INSERT INTO aep.configuration_evidence"):
            self.rows.append(
                tuple(copy.deepcopy(v.obj if hasattr(v, "obj") else v) for v in params)
            )
            if self.insert_error:
                raise psycopg.IntegrityError("private write failure")
        elif "FROM aep.configuration_evidence" in query:
            records = [dict(zip(owner._COLUMNS, row, strict=True)) for row in self.rows]
            if "WHERE operation_id=" in query:
                selected = [i for i, row in enumerate(records) if row["operation_id"] == params[0]]
            elif query.startswith("SELECT 1"):
                selected = [
                    i
                    for i, row in enumerate(records)
                    if (row["deployment_id"], row["environment_id"]) == tuple(params[:2])
                    and (
                        row["review_evidence_id"] == params[2]
                        or row["evidence_artifact_id"] == params[3]
                    )
                ]
                return Rows((1,) if selected else None)
            else:
                selected = [
                    i
                    for i, row in enumerate(records)
                    if tuple(
                        row[k] for k in ("deployment_id", "environment_id", "evidence_artifact_id")
                    )
                    == tuple(params)
                ]
            return Rows(self.rows[selected[0]] if selected else None)
        else:
            assert query.startswith("SET LOCAL"), query
        return Rows()


def binding():
    return dict(
        database_name="application_db",
        cluster_binding_id="cluster",
        owner_role="owner",
        runtime_role="runtime",
        migration_role="migration",
        runtime_secret_ref="secret://runtime",
        migration_secret_ref="secret://migration",
        runtime_database_access=["application_db"],
        migration_database_access=["application_db"],
        migration_ledger="aep.schema_migrations",
        pool_limit=2,
        object_namespace="application-artifacts",
    )


def inputs():
    """Raw bounded inputs for model-only tests, not valid cryptographic evidence."""
    scope = dict(
        expected_repository_binding_id="repository",
        expected_deployment_id="deployment",
        expected_environment_id="environment",
    )
    assembly = {name: b"{}" for name in ASSEMBLY_BYTES}
    assembly.update(
        scope,
        configuration_trust_policy={"keys": []},
        release_trust_policy={"keys": []},
        release_signature={"signature": "public"},
        configuration_signer_identity="signer",
        cosign_executable=Path("/synthetic/missing"),
    )
    assembly["raw_revision"] = canonical_json(
        dict(
            review_evidence_id="review",
            commit_sha="4" * 40,
            configuration_digest=owner._sha(assembly["raw_payload"]),
        )
    )
    review = {name: b"{}" for name in REVIEW_BYTES}
    review.update(
        scope,
        raw_manifest=assembly["raw_manifest"],
        reader_credential=b"synthetic-private-value",
        expected_tls_ca_sha256=owner._sha(review["tls_ca_pem"]),
        review_request_id="3",
        application_directory="environment/production",
        prior_desired_commit_sha=None,
    )
    review["raw_expected_review_scope"] = canonical_json(
        dict(kind="deployment", deployment_id="deployment", environment_id="environment")
    )
    return dict(
        operation_id="operation",
        review_evidence_id="review",
        evidence_artifact_id="artifact",
        assembly_inputs=assembly,
        review_inputs=review,
    )


def observations(args):
    assembly, review = args["assembly_inputs"], args["review_inputs"]
    intent = dict(
        source="direct_git",
        repository_binding_id=assembly["expected_repository_binding_id"],
        deployment_id=assembly["expected_deployment_id"],
        environment_id=assembly["expected_environment_id"],
        application_directory=review["application_directory"],
        review_request_id=review["review_request_id"],
        review_scope=strict_json(review["raw_expected_review_scope"]),
        configuration_digest=owner._sha(assembly["raw_payload"]),
        release_manifest_digest=owner._sha(assembly["raw_manifest"]),
        review_policy_digest=owner._sha(review["raw_policy"]),
        review_head_commit_sha="3" * 40,
    )
    raw_intent = canonical_json(intent)
    provenance = dict(
        schema_sha256="a" * 64,
        review_policy_digest=intent["review_policy_digest"],
        candidate_digest=owner._sha(raw_intent),
    )
    raw_evidence = canonical_json(provenance)
    assembled = SimpleNamespace(
        profile_bytes=b"{}",
        profile_sha256=owner._sha(b"{}"),
        schema_sha256="a" * 64,
        configuration=SimpleNamespace(
            payload_sha256=intent["configuration_digest"],
            payload_schema_sha256="a" * 64,
            verifier_sha256="c" * 64,
            trust_policy_sha256="d" * 64,
        ),
        release=SimpleNamespace(
            manifest=SimpleNamespace(manifest_sha256=intent["release_manifest_digest"])
        ),
    )
    observed = SimpleNamespace(
        intent_bytes=raw_intent,
        candidate_digest=owner._sha(raw_intent),
        evidence_bytes=raw_evidence,
        evidence_digest=owner._sha(raw_evidence),
        schema_sha256="a" * 64,
        review_policy_digest=intent["review_policy_digest"],
        release_manifest_digest=intent["release_manifest_digest"],
        merge_commit_sha="4" * 40,
        review_head_commit_sha="3" * 40,
        started_at=NOW.isoformat(),
        completed_at=NOW.isoformat(),
        provider_profile="synthetic-model-only",
    )
    return assembled, observed


def stub_io(monkeypatch, store, args):
    assembled, observed = observations(args)
    calls = []

    def check():
        assert store.info.transaction_status == TransactionStatus.IDLE
        assert store.active_role == "migration"

    def assembly(**kwargs):
        check()
        calls.append("assembly")
        return assembled

    async def review(**kwargs):
        check()
        calls.append("review")
        return observed

    monkeypatch.setattr(owner, "verify_and_assemble_configuration", assembly)
    monkeypatch.setattr(owner, "read_configuration_review_evidence", review)
    return calls, assembled, observed


def invoke(store, args):
    return asyncio.run(
        owner.retain_configuration_evidence(
            store, binding(), **args, cancel_event=threading.Event()
        )
    )


def resolve(store, args):
    return owner.read_configuration_evidence(
        store,
        binding(),
        deployment_id=args["assembly_inputs"]["expected_deployment_id"],
        environment_id=args["assembly_inputs"]["expected_environment_id"],
        evidence_artifact_id=args["evidence_artifact_id"],
    )


def reject(store, args):
    before = copy.deepcopy(store.rows)
    with pytest.raises(owner.ConfigurationEvidenceError, match="^Configuration evidence rejected$"):
        invoke(store, args)
    assert store.rows == before
    assert store.active_role == "migration"


def test_authenticated_historical_replay_resolver_and_detached_receipt(monkeypatch):
    store, args = Store(), inputs()
    calls, _, _ = stub_io(monkeypatch, store, args)
    receipt = invoke(store, args)
    assert calls == ["assembly", "review"] and len(store.rows) == 1 and store.commits == 2
    original = copy.deepcopy(receipt)
    receipt["review_evidence"]["commit_sha"] = "changed"
    assert invoke(store, args) == original and calls == ["assembly", "review"]
    retained = resolve(store, args)
    assert retained.receipt == original and retained.review_evidence == original["review_evidence"]
    assert retained.review_evidence["commit_sha"] == "4" * 40
    assert args["review_inputs"]["reader_credential"] not in retained.metadata_bytes
    assert b"/synthetic/missing" not in retained.metadata_bytes
    assert len([k for k, _ in retained.original_bytes if k == "raw_manifest"]) == 1
    assert all(
        args["review_inputs"]["reader_credential"] not in raw for _, raw in retained.original_bytes
    )
    assert not hasattr(retained, "qualified_for_runtime")
    with pytest.raises(dataclasses.FrozenInstanceError):
        retained.metadata_bytes = b"{}"
    sql = [q for q, _ in store.calls]
    assert sql.index(next(q for q in sql if q.startswith("SELECT current_user"))) < sql.index(
        next(q for q in sql if "FROM aep.configuration_evidence" in q)
    )
    locks = [params[0] for q, params in store.calls if q.startswith("SELECT pg_advisory")]
    assert locks == [
        "aep.configuration.evidence.operation:operation",
        '["aep.lifecycle","deployment","environment"]',
    ]


@pytest.mark.parametrize(
    "case", ["runtime", "owner", "unsafe-owner", "foreign-db-owner", "active-transaction"]
)
def test_actual_identity_dispatch_precedes_any_history_or_observation(monkeypatch, case):
    store, args = Store(), inputs()
    calls, _, _ = stub_io(monkeypatch, store, args)
    if case in {"runtime", "owner"}:
        store.role = case
    elif case == "unsafe-owner":
        store.owner_flags = (True,) + (False,) * 6
    elif case == "foreign-db-owner":
        store.database_owner = "other"
    else:
        store.info.transaction_status = TransactionStatus.INTRANS
    reject(store, args)
    assert not calls and not any("FROM aep.configuration_evidence" in q for q, _ in store.calls)


def test_replay_and_resolver_still_require_current_operator(monkeypatch):
    store, args = Store(), inputs()
    calls, _, _ = stub_io(monkeypatch, store, args)
    invoke(store, args)
    store.role = "runtime"
    reject(store, args)
    with pytest.raises(owner.ConfigurationEvidenceError):
        resolve(store, args)
    assert calls == ["assembly", "review"]


@pytest.mark.parametrize("field", list(migration.INPUT_LIMITS))
@pytest.mark.parametrize("case", ["empty", "mutable", "oversize"])
def test_original_byte_boundaries_precede_database(monkeypatch, field, case):
    args, store = inputs(), Store()
    source = args["assembly_inputs"] if field in ASSEMBLY_BYTES else args["review_inputs"]
    source[field] = (
        b""
        if case == "empty"
        else bytearray(b"x")
        if case == "mutable"
        else b"x" * (migration.INPUT_LIMITS[field] + 1)
    )
    reject(store, args)
    assert not store.calls


@pytest.mark.parametrize("side", ["assembly_inputs", "review_inputs"])
@pytest.mark.parametrize("field", ["verified", "configuration", "runtime_authorized"])
def test_no_preverified_input_or_permission_flags(side, field):
    args, store = inputs(), Store()
    args[side][field] = True
    reject(store, args)
    assert not store.calls


@pytest.mark.parametrize("field", ["reader_credential", "cosign_executable"])
def test_secret_rotation_or_local_executable_path_does_not_change_semantic_replay(
    monkeypatch, field
):
    args, store = inputs(), Store()
    calls, _, _ = stub_io(monkeypatch, store, args)
    original = invoke(store, args)
    if field == "reader_credential":
        args["review_inputs"][field] = b"rotated-synthetic-value"
    else:
        args["assembly_inputs"][field] = Path("/other/missing")
    assert invoke(store, args) == original and calls == ["assembly", "review"]


@pytest.mark.parametrize(
    "field",
    [
        "raw_policy",
        "raw_reader_secret_ref",
        "application_directory",
        "prior_desired_commit_sha",
        "raw_payload",
        "configuration_trust_policy",
        "evidence_artifact_id",
        "review_evidence_id",
        "scope",
    ],
)
def test_changed_semantic_intent_conflicts_before_fresh_io(monkeypatch, field):
    args, store = inputs(), Store()
    calls, _, _ = stub_io(monkeypatch, store, args)
    invoke(store, args)
    if field in {"evidence_artifact_id", "review_evidence_id"}:
        args[field] = "other"
    elif field == "scope":
        for side in ("assembly_inputs", "review_inputs"):
            args[side]["expected_environment_id"] = "other"
        args["review_inputs"]["raw_expected_review_scope"] = canonical_json(
            dict(kind="deployment", deployment_id="deployment", environment_id="other")
        )
    else:
        target = (
            args["assembly_inputs"]
            if field in {"raw_payload", "configuration_trust_policy"}
            else args["review_inputs"]
        )
        target[field] = (
            {"keys": ["changed"]}
            if field == "configuration_trust_policy"
            else "a" * 40
            if field == "prior_desired_commit_sha"
            else "different"
            if field == "application_directory"
            else b'{"different":true}'
        )
    reject(store, args)
    assert calls == ["assembly", "review"]


@pytest.mark.parametrize("keep", ["review_evidence_id", "evidence_artifact_id"])
def test_new_operation_cannot_reuse_either_scoped_evidence_identity(monkeypatch, keep):
    args, store = inputs(), Store()
    calls, _, _ = stub_io(monkeypatch, store, args)
    invoke(store, args)
    args["operation_id"] = "new-operation"
    args["evidence_artifact_id" if keep == "review_evidence_id" else "review_evidence_id"] = (
        "new-identity"
    )
    reject(store, args)
    assert calls == ["assembly", "review"]


@pytest.mark.parametrize("point", ["after-observation", "after-lock", "insert", "commit"])
def test_commit_reauthentication_wait_expiry_and_atomic_rollback(monkeypatch, point):
    args, store = inputs(), Store()
    _, _, _ = stub_io(monkeypatch, store, args)
    original = owner.read_configuration_review_evidence

    async def review(**kwargs):
        result = await original(**kwargs)
        if point == "after-observation":
            store.role = "runtime"
        elif point == "insert":
            store.insert_error = True
        elif point == "commit":
            store.commit_error = True
        return result

    monkeypatch.setattr(owner, "read_configuration_review_evidence", review)
    if point == "after-lock":
        store.on_guard = lambda: monkeypatch.setattr(
            owner, "_deadline", lambda started: (_ for _ in ()).throw(ValueError("expired"))
        )
    reject(store, args)
    assert not store.rows and store.info.transaction_status == TransactionStatus.IDLE


@pytest.mark.parametrize(
    "field",
    [
        "merge_commit_sha",
        "schema_sha256",
        "release_manifest_digest",
        "review_policy_digest",
        "candidate_digest",
        "evidence_digest",
        "review_head_commit_sha",
    ],
)
def test_independent_observation_joins_refuse_changed_evidence(monkeypatch, field):
    args, store = inputs(), Store()
    _, _, observed = stub_io(monkeypatch, store, args)
    setattr(observed, field, "9" * len(getattr(observed, field)))
    reject(store, args)
    assert not store.rows


@pytest.mark.parametrize(
    "field", ["metadata_bytes", "metadata_sha256", "request_sha256", *migration.BLOB_LIMITS]
)
def test_historical_storage_tamper_is_detected_before_return(monkeypatch, field):
    args, store = inputs(), Store()
    stub_io(monkeypatch, store, args)
    invoke(store, args)
    row = list(store.rows[0])
    row[owner._COLUMNS.index(field)] = (
        b"changed" if field in {"metadata_bytes", *migration.BLOB_LIMITS} else "a" * 64
    )
    store.rows[0] = tuple(row)
    with pytest.raises(owner.ConfigurationEvidenceError):
        resolve(store, args)


def test_project_review_scope_has_no_synthetic_deployment_resolver():
    args, store = inputs(), Store()
    args["review_inputs"]["raw_expected_review_scope"] = canonical_json(
        dict(kind="project", tenant_id="tenant", application_project_id="project")
    )
    reject(store, args)
    assert not store.calls


def test_retained_aggregate_includes_outputs_and_metadata(monkeypatch):
    args, store = inputs(), Store()
    _, assembled, observed = stub_io(monkeypatch, store, args)
    assembled.profile_bytes = b"x" * (1024 * 1024)
    observed.evidence_bytes = canonical_json(
        {
            "schema_sha256": observed.schema_sha256,
            "review_policy_digest": observed.review_policy_digest,
            "candidate_digest": observed.candidate_digest,
            "padding": "x" * (7 * 1024 * 1024),
        }
    )
    observed.evidence_digest = owner._sha(observed.evidence_bytes)
    monkeypatch.setattr(owner, "RETAINED_LIMIT", 8 * 1024 * 1024)
    reject(store, args)
    assert not store.rows


def actual_inputs(tmp_path, monkeypatch, ca, *, endpoint=None):
    """Actual independent signature inputs plus controlled merged-content routes."""
    review, data, files = review_tests.fixture_data(ca, endpoint)
    assembly = assembly_tests.inputs.__wrapped__(tmp_path, monkeypatch)
    assembly_tests.configuration(assembly, strict_json(dict(files)["application.yaml"]))
    revision = strict_json(assembly["raw_revision"])
    revision.update(commit_sha=review_tests.M, review_evidence_id="retained-review")
    raw_revision = canonical_json(revision)
    pem, digest, bundle = assembly_tests.signed(raw_revision)
    assembly.update(
        raw_revision=raw_revision,
        configuration_public_key_pem=pem,
        configuration_bundle_bytes=bundle,
    )
    assembly["configuration_trust_policy"]["trusted_keys"][0]["public_key_digest"] = digest
    review["raw_manifest"] = assembly["raw_manifest"]
    review["prior_desired_commit_sha"] = None
    release = canonical_json({"release_manifest_digest": owner._sha(assembly["raw_manifest"])})
    sha = review_tests.git_blob(release)
    data[review_tests.P + "/git/blobs/" + sha] = release
    for row in data[review_tests.P + "/git/trees/" + review_tests.FINAL]["tree"]:
        if row["path"] == "release.yaml":
            row["sha"] = sha
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("actual signature evidence requires AEP_COSIGN_EXECUTABLE")
    assembly["cosign_executable"] = Path(executable)
    return dict(
        operation_id="actual-operation",
        review_evidence_id="retained-review",
        evidence_artifact_id="c10-retained-artifact",
        assembly_inputs=assembly,
        review_inputs=review,
    ), data


@pytest.mark.parametrize(
    "case", ["positive", "signature", "release-signature", "merge-head", "payload", "review-id"]
)
def test_actual_signatures_and_original_reader_without_sql_transaction(tmp_path, monkeypatch, case):
    args, data = actual_inputs(tmp_path, monkeypatch, certificate_material()[0])
    store = Store()
    checks = []

    def verify_idle(request, value, calls):
        assert (
            store.info.transaction_status == TransactionStatus.IDLE
            and store.active_role == "migration"
        )
        checks.append(True)
        return value

    calls = review_tests.serve(monkeypatch, data, verify_idle)
    if case == "signature":
        args["assembly_inputs"]["configuration_bundle_bytes"] = b"{}"
    elif case == "release-signature":
        args["assembly_inputs"]["release_bundle_bytes"] = b"{}"
    elif case in {"merge-head", "review-id"}:
        revision = strict_json(args["assembly_inputs"]["raw_revision"])
        revision["commit_sha" if case == "merge-head" else "review_evidence_id"] = (
            review_tests.H if case == "merge-head" else "foreign"
        )
        raw = canonical_json(revision)
        pem, digest, bundle = assembly_tests.signed(raw)
        args["assembly_inputs"].update(
            raw_revision=raw, configuration_public_key_pem=pem, configuration_bundle_bytes=bundle
        )
        args["assembly_inputs"]["configuration_trust_policy"]["trusted_keys"][0][
            "public_key_digest"
        ] = digest
    elif case == "payload":
        args["assembly_inputs"]["raw_payload"] += b" "
    if case != "positive":
        reject(store, args)
        assert not store.rows
        assert bool(checks) is (case in {"merge-head", "review-id"})
        return
    receipt = invoke(store, args)
    assert len(store.rows) == 1 and sum(calls.values()) == len(checks) == 42
    ContractRegistry().validate("ConfigurationReviewEvidence", receipt["review_evidence"])
    retained = resolve(store, args)
    assert dict(retained.original_bytes)["raw_revision"] == args["assembly_inputs"]["raw_revision"]
    before = sum(calls.values())
    data.clear()  # Current provider is unavailable: exact historical replay is still local.
    assert invoke(store, args) == receipt and sum(calls.values()) == before


@pytest.mark.parametrize(
    "field",
    [
        "raw_manifest",
        "expected_environment_id",
        "expected_deployment_id",
        "expected_repository_binding_id",
    ],
)
def test_duplicate_review_inputs_are_concrete_and_identical_before_io(field):
    args, store = inputs(), Store()
    args["review_inputs"][field] = (
        bytearray(args["review_inputs"][field]) if field == "raw_manifest" else "different"
    )
    reject(store, args)
    assert not store.calls


def test_mutable_public_trust_is_detached_before_async_observation(monkeypatch):
    args, store = inputs(), Store()
    stub_io(monkeypatch, store, args)
    original = owner.read_configuration_review_evidence

    async def review(**kwargs):
        args["assembly_inputs"]["configuration_trust_policy"]["keys"].append("later-mutation")
        return await original(**kwargs)

    monkeypatch.setattr(owner, "read_configuration_review_evidence", review)
    invoke(store, args)
    metadata = strict_json(resolve(store, args).metadata_bytes)
    assert metadata["semantic_request"]["public_trust"]["configuration_trust_policy"] == {
        "keys": []
    }


def test_cancellation_during_provider_observation_has_no_transaction_or_row(monkeypatch):
    args, store = inputs(), Store()
    event = threading.Event()
    stub_io(monkeypatch, store, args)

    async def cancelled(**kwargs):
        assert store.info.transaction_status == TransactionStatus.IDLE
        raise asyncio.CancelledError

    monkeypatch.setattr(owner, "read_configuration_review_evidence", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            owner.retain_configuration_evidence(store, binding(), **args, cancel_event=event)
        )
    assert event.is_set()
    assert not store.rows and store.active_role == "migration"
    assert store.info.transaction_status == TransactionStatus.IDLE


def test_cancellation_during_final_sql_read_prevents_insert(monkeypatch):
    args, store, event = inputs(), Store(), threading.Event()
    stub_io(monkeypatch, store, args)

    def clock(connection):
        assert connection is store
        event.set()
        return NOW

    monkeypatch.setattr(owner, "_clock", clock)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            owner.retain_configuration_evidence(store, binding(), **args, cancel_event=event)
        )
    assert not any(query.startswith("INSERT INTO") for query, _ in store.calls)
    assert not store.rows and store.info.transaction_status == TransactionStatus.IDLE


@pytest.mark.parametrize("trigger", ["event", "task"])
def test_assembly_cancellation_joins_worker_without_retaining_event(monkeypatch, trigger):
    event, entered, release, exited = (threading.Event() for _ in range(4))
    arguments = {"raw_revision": b"synthetic"}
    before = copy.deepcopy(arguments)

    def verify(*, cancel_event, **kwargs):
        assert cancel_event is event and kwargs == before
        entered.set()
        try:
            assert release.wait(3)
            raise RuntimeError("verification_cancelled")
        finally:
            exited.set()

    monkeypatch.setattr(owner, "verify_and_assemble_configuration", verify)

    async def exercise():
        task = asyncio.create_task(owner._assemble_originals(arguments, cancel_event=event))
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                if trigger == "event":
                    event.set()
                else:
                    task.cancel()
                while not event.is_set():
                    await asyncio.sleep(0.001)
                await asyncio.sleep(0.06)
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done() and not exited.is_set()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert exited.is_set() and arguments == before

    asyncio.run(exercise())


def test_assembly_task_creation_failure_closes_coroutine(monkeypatch):
    event, pending = threading.Event(), []
    monkeypatch.setattr(
        owner, "verify_and_assemble_configuration", lambda **_: pytest.fail("no worker")
    )

    def refuse(coroutine):
        pending.append(coroutine)
        raise RuntimeError("task_creation_failed")

    async def exercise():
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", refuse)
            with pytest.raises(RuntimeError, match="^task_creation_failed$"):
                await owner._assemble_originals({}, cancel_event=event)

    asyncio.run(exercise())
    assert event.is_set() and len(pending) == 1
    assert inspect.getcoroutinestate(pending[0]) == inspect.CORO_CLOSED


def test_competing_committed_identical_receipt_is_returned_after_reverification(monkeypatch):
    args, store = inputs(), Store()
    stub_io(monkeypatch, store, args)
    original_receipt = invoke(store, args)
    committed_row = store.rows.pop()
    original = owner.read_configuration_review_evidence

    async def competing(**kwargs):
        observed = await original(**kwargs)
        observed.completed_at = "2026-12-04T00:00:01+00:00"
        store.rows.append(committed_row)
        return observed

    monkeypatch.setattr(owner, "read_configuration_review_evidence", competing)
    assert invoke(store, args) == original_receipt and len(store.rows) == 1
