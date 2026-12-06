"""One-head fencing controls; real role/lock/HTTP evidence is integration-only."""

import copy
import hashlib
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from ai_support.cases.contracts import MAX_INTEGER
from ai_support.contracts import canonical_json
from ai_support.deployment_control import case_registration as owner

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def head(**changes):
    record = dict(
        schema_version=1,
        tenant_id="tenant",
        application_project_id="project",
        deployment_id="deployment",
        environment_id="environment",
        revision=7,
        recovery_generation="old-generation",
        observation_id="observation",
        observation_digest="a" * 64,
        updated_at=(NOW - timedelta(seconds=1)).isoformat(),
    )
    record.update(changes)
    raw = canonical_json(record)
    return record["revision"], record, raw, hashlib.sha256(raw).hexdigest()


class Rows:
    def __init__(self, row=None, count=1):
        self.row, self.rowcount = row, count

    def fetchone(self):
        return self.row


class Store:
    """Deterministic transaction model; no substitute for PostgreSQL fencing."""

    def __init__(self):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.row, self.calls, self.commits = head(), [], 0
        self.role, self.tenant, self.depth = "migration", "tenant", 0
        self.write_count, self.write_error, self.commit_error = 1, False, False
        self.owner_flags = (False,) * 7
        self.on_guard = lambda: None

    @contextmanager
    def transaction(self):
        old = copy.deepcopy(self.row)
        self.depth += 1
        self.info.transaction_status = TransactionStatus.INTRANS
        try:
            yield self
            if self.depth == 1 and self.commit_error:
                raise psycopg.OperationalError("private commit detail")
        except BaseException:
            self.row = old
            raise
        else:
            if self.depth == 1:
                self.commits += 1
        finally:
            self.depth -= 1
            if not self.depth:
                self.info.transaction_status = TransactionStatus.IDLE

    def execute(self, query, params=()):
        query = str(query)
        self.calls.append((query, params))
        if query.startswith("SELECT current_user"):
            return Rows((self.role, "application_db", *(False,) * 6))
        if query.startswith("SELECT rolcanlogin"):
            return Rows(self.owner_flags)
        if query.startswith("SELECT pg_get_userbyid"):
            return Rows(("owner",))
        if query.startswith("SELECT current_setting"):
            return Rows((None, None, None))
        if query.startswith("SELECT tenant_id"):
            assert query.endswith("FOR UPDATE")
            self.on_guard()
            return Rows((self.tenant,) if self.tenant else None)
        if query.startswith("SELECT revision,record"):
            return Rows(copy.deepcopy(self.row))
        if query == "SELECT clock_timestamp()":
            return Rows((NOW,))
        if query.startswith("UPDATE aep.case_registration_heads"):
            revision, record, raw, digest, *scope = params
            assert scope == ["tenant", "project", "deployment", "environment", 7]
            self.row = (revision, copy.deepcopy(record.obj), raw, digest)
            if self.write_error:
                raise psycopg.IntegrityError("private constraint detail")
            return Rows(count=self.write_count)
        assert query.startswith(("SET LOCAL", "Composed(", "SELECT set_config")), query
        return Rows()


@pytest.fixture
def inputs(tmp_path):
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"new-generation"}')
    recovery.chmod(0o600)
    binding = dict(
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
    return binding, recovery


def invoke(store, inputs, **changes):
    binding, recovery = inputs
    arguments = dict(
        tenant_id="tenant",
        application_project_id="project",
        deployment_id="deployment",
        environment_id="environment",
        expected_revision=7,
        recovery_file=recovery,
    )
    arguments.update(changes)
    return owner.invalidate_case_registration(store, binding, **arguments)


def refused(store, inputs, **changes):
    before = copy.deepcopy(store.row)
    with pytest.raises(
        owner.CaseRegistrationError, match="^Case registration invalidation refused$"
    ):
        invoke(store, inputs, **changes)
    assert store.row == before and store.commits == 0


@pytest.mark.parametrize("already_clear", [False, True])
def test_atomic_clear_derives_canonical_record_and_returns_after_commit(inputs, already_clear):
    store = Store()
    if already_clear:
        store.row = head(observation_id=None, observation_digest=None)
    original = copy.deepcopy(store.row)
    result = invoke(store, inputs)
    assert store.commits == 1 and store.info.transaction_status == TransactionStatus.IDLE
    assert result == {
        **original[1],
        "revision": 8,
        "recovery_generation": "new-generation",
        "observation_id": None,
        "observation_digest": None,
        "updated_at": NOW.isoformat(),
    }
    assert store.row[2] == canonical_json(result)
    assert store.row[3] == hashlib.sha256(store.row[2]).hexdigest()
    assert original[1]["revision"] == 7
    result["revision"] = 900
    assert store.row[1]["revision"] == 8
    sql = [query for query, _ in store.calls]
    assert (
        sql.index(next(q for q in sql if q.startswith("SELECT current_user")))
        < sql.index(next(q for q in sql if q.startswith("SELECT tenant_id")))
        < sql.index(next(q for q in sql if q.startswith("SELECT revision,record")))
    )
    writes = [q for q in sql if q.startswith(("UPDATE", "INSERT", "DELETE"))]
    assert len(writes) == 1 and writes[0].endswith("AND revision=%s")
    assert "observation_id=NULL,observation_digest=NULL" in writes[0]
    assert not any("case_registration_observations" in q for q in sql)


@pytest.mark.parametrize(
    "value", [None, True, False, 0, -1, 1.0, "7", MAX_INTEGER, MAX_INTEGER + 1]
)
def test_invalid_or_exhausted_expected_revision_never_accesses_database(inputs, value):
    store = Store()
    refused(store, inputs, expected_revision=value)
    assert store.calls == []


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "deployment_id", "environment_id"]
)
@pytest.mark.parametrize("value", ["", None, "x" * 513, "bad\x00value"])
def test_invalid_scope_never_accesses_database(inputs, field, value):
    store = Store()
    refused(store, inputs, **{field: value})
    assert not store.calls


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "deployment_id", "environment_id"]
)
def test_foreign_stored_scope_cannot_be_rebound(inputs, field):
    store = Store()
    store.row = head(**{field: "foreign"})
    refused(store, inputs)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": True},
        {"extra": "unrecognized"},
        {"revision": True},
        {"recovery_generation": ""},
        {"observation_id": None},
        {"observation_digest": None},
        {"observation_digest": "g" * 64},
        {"observation_id": ""},
        {"updated_at": (NOW + timedelta(seconds=1)).isoformat()},
        {"updated_at": "2026-12-04 00:00:00+00:00"},
        {"updated_at": "2026-02-30T00:00:00Z"},
    ],
)
def test_malformed_retained_head_is_not_rewritten(inputs, change):
    store = Store()
    store.row = head(**change)
    refused(store, inputs)


@pytest.mark.parametrize(
    "fault", ["missing", "missing-tenant", "raw", "digest", "revision", "lost-cas"]
)
def test_absence_or_storage_identity_conflict_preserves_state(inputs, fault):
    store = Store()
    if fault == "missing":
        store.row = None
    elif fault == "missing-tenant":
        store.tenant = None
    elif fault == "raw":
        store.row = (*store.row[:2], b"{}", store.row[3])
    elif fault == "digest":
        store.row = (*store.row[:3], "b" * 64)
    elif fault == "revision":
        store.row = (6, *store.row[1:])
    else:
        store.write_count = 0
    refused(store, inputs)


@pytest.mark.parametrize(
    "fault", ["runtime", "owner", "super-owner", "nested", "write", "commit", "deadline"]
)
def test_wrong_authority_and_transaction_failures_never_publish(inputs, monkeypatch, fault):
    store = Store()
    if fault in ("runtime", "owner"):
        store.role = fault
    elif fault == "super-owner":
        store.owner_flags = (True, *(False,) * 6)
    elif fault == "nested":
        store.info.transaction_status = TransactionStatus.INTRANS
    elif fault == "write":
        store.write_error = True
    elif fault == "commit":
        store.commit_error = True
    else:
        ticks = iter([0.0, 11.0])
        monkeypatch.setattr(owner.time, "monotonic", lambda: next(ticks))
    refused(store, inputs)


def test_revision_changed_while_waiting_is_read_after_exclusive_guard(inputs):
    store = Store()
    store.on_guard = lambda: setattr(store, "row", head(revision=8))
    with pytest.raises(owner.CaseRegistrationError):
        invoke(store, inputs)
    assert not any(query.startswith("UPDATE") for query, _ in store.calls)


def test_lost_response_cannot_advance_the_same_expected_revision_twice(inputs):
    store = Store()
    invoke(store, inputs)
    stored = copy.deepcopy(store.row)
    with pytest.raises(owner.CaseRegistrationError):
        invoke(store, inputs)
    assert store.row == stored and store.commits == 1


@pytest.mark.parametrize("fault", ["missing", "symlink", "writable", "wrong-json", "wrong-domain"])
def test_invalid_protected_input_or_domain_fails_before_sql(inputs, fault):
    binding, recovery = inputs
    if fault == "missing":
        recovery.unlink()
    elif fault == "symlink":
        target = recovery.with_name("target.json")
        recovery.rename(target)
        recovery.symlink_to(target)
    elif fault == "writable":
        recovery.chmod(0o666)
    elif fault == "wrong-json":
        recovery.write_text('{"recovery_generation":"x","extra":true}')
    else:
        binding["database_name"] = "knowledge_db"
        binding["runtime_database_access"] = binding["migration_database_access"] = ["knowledge_db"]
    store = Store()
    refused(store, inputs)
    assert not store.calls
