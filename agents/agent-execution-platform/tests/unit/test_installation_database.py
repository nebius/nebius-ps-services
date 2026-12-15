"""Database orchestration unit models; actual SQL/transport qualification is separate."""

import asyncio
import copy
import dataclasses
from datetime import UTC, datetime, timedelta
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.fixtures.installation_schema import schema_authority, synthetic_capture
from tests.fixtures.lifecycle_identity import protected
from tests.unit import test_local_journal
from tests.unit.test_installation_issuer import issuance as issuance
from tests.unit.test_installation_journal import journal as journal
from tests.unit.test_installation_originals import original as original
from tests.unit.test_installation_originals import preflight as preflight
from tests.unit.test_installation_witness import witness_owner as witness_owner
from tests.unit.test_installation_witness import world as world

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database as owner
from ai_support.deployment_control import installation_journal as journal_owner
from ai_support.deployment_control.installation_database_custody import (
    InstallationDatabaseCleanupPending,
    _DatabaseOwners,
)
from ai_support.deployment_control.installation_journal_custody import (
    InstallationJournalCleanupPending,
)
from ai_support.deployment_control.installation_target import InstallationTargetCleanupPending
from ai_support.local_operators.journal import digest

journal_inputs = test_local_journal.inputs


class SqlModel:
    """Explicit unit transaction/readback model, never evidence of actual SQL behavior."""

    def __init__(self):
        self.calls = []
        self.rows = None
        self.quiet = True
        self.commit = True
        self.lost_reply = False
        self.after_create = None

    def close(self):
        return self.quiet

    def run(self, mode, payload, password, ca, end, cancel_event):
        from ai_support.deployment_control.installation_database_io import DatabaseObservation

        assert end > monotonic() and not cancel_event.is_set()
        assert isinstance(password, bytes) and ca
        self.calls.append(mode)
        expected = {"origin": payload["origin"], "pin_record": payload["pin_record"]}
        if mode == "preflight":
            state = "absent" if self.rows is None else "unresolved"
        elif mode == "create":
            if self.rows is None and self.commit:
                self.rows = {
                    **copy.deepcopy(expected),
                    "epoch": 0,
                    "sequence": 0,
                    "enrolled": False,
                }
            if self.after_create:
                self.after_create()
            state = "unresolved" if self.lost_reply or self.rows is None else "present"
        else:
            assert mode == "observe"
            state = (
                "present"
                if self.rows is not None and all(self.rows.get(k) == v for k, v in expected.items())
                else "unresolved"
            )
        return DatabaseObservation(state, self.quiet, "binary", 180006)


class SchemaModel(SqlModel):
    def run(self, mode, payload, captured, application_context, password, ca, end, cancel_event):
        from ai_support.db.application_installation_context import _wire_context

        self.context = _wire_context(application_context, payload)
        return super().run(
            mode,
            {"origin": payload["schema"]["origin"], "pin_record": payload["schema"]["units"]},
            password,
            ca,
            end,
            cancel_event,
        )


@pytest.fixture
def inputs(journal_inputs):
    """Select matching unit identities before the journal assembles original bytes."""
    values = copy.deepcopy(journal_inputs)
    values[0]["spec"]["application_service_database_binding"].update(
        deployment_id="deployment", environment_id="environment"
    )
    return values


@pytest.fixture
def database(journal, monkeypatch):
    w = journal
    binding = strict_json(w.originals.profile)["spec"]["domain_databases"]["application"]
    w.database_authority = {
        "format": "aep.installation-database-authority.v1",
        "original_authority_sha256": digest(w.originals.installation.raw),
        "journal_authority_sha256": digest(w.originals.raw),
        "identity": w.journal_authority["identity"],
        "operation_id": "original-database-operation",
        "profile_sha256": digest(w.originals.profile),
        "binding_sha256": digest(canonical_json(binding)),
        "target": {
            "hostname": "database.example.invalid",
            "port": 5432,
            "ca_sha256": digest(w.originals.ca),
        },
    }
    protected(w.root / "database-authority.json", canonical_json(w.database_authority))
    protected(w.root / "database-ca.pem", w.originals.ca)
    protected(w.root / "database-password", b"unit-only-password")
    w.sql = SqlModel()
    w.schema_sql = SchemaModel()
    w.captured = synthetic_capture(w.originals.installation.value["intent"]["release_sha256"])
    w.schema_authority = schema_authority(
        w.database_authority, w.captured.release_manifest_sha256, w.captured.manifest
    )
    protected(w.root / "application-schema-authority.json", canonical_json(w.schema_authority))
    monkeypatch.setattr(owner, "capture_migrations", lambda *args, **kwargs: w.captured)
    monkeypatch.setattr(owner, "_schema_owner", lambda directory: w.schema_sql)

    def child(directory):
        assert directory.name == "sql" and not any(directory.iterdir())
        return w.sql

    monkeypatch.setattr(owner, "_sql_owner", child)
    return w


def run(w):
    return asyncio.run(owner.initialize_original_database(**w.kwargs))


def replay(w):
    path = w.kwargs["private_directory"].parent / (
        "database-replay-" + str(len(list(w.kwargs["private_directory"].parent.iterdir())))
    )
    path.mkdir(mode=0o700)
    w.kwargs["private_directory"] = path
    return run(w)


def records(w):
    return [value for key, value in w.store.writes if "/database_initializations/" in key]


def test_actual_journal_path_then_single_sql_create_and_independent_readback(database):
    w = database
    result = run(w)
    assert result.state == "present" and result.operation_id == w.database_authority["operation_id"]
    assert (result.implementation, result.libpq_version) == ("binary", 180006)
    assert w.calls == ["issuer"] and w.posts == 1
    assert [r["phase"] for r in records(w)] == ["prepared", "sql_dispatched", "complete"]
    assert w.sql.calls == ["preflight", "create", "observe"]
    assert records(w)[-1]["origin"] == w.sql.rows["origin"]
    assert records(w)[-1]["pin_record"] == w.sql.rows["pin_record"]
    assert "unit-only-password" not in canonical_json(records(w)).decode()
    assert digest(b"unit-only-password") not in canonical_json(records(w)).decode()
    assert not (w.root / "database-installation.json").exists()


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize(
    "fault",
    [
        None,
        "database_collision",
        "schema_collision",
        "journal_collision",
        "orphan_schema",
        "domain",
        "binding",
        "schema_join",
        "unknown_field",
    ],
)
def test_available_original_pairs_are_closed_and_operation_distinct(database, domain, fault):
    """Unit originals cover only this supplied workspace, never a global inventory."""
    from ai_support.deployment_control.installation_domain_profiles import domain_profile

    w = database
    profile = domain_profile(domain)
    binding = strict_json(w.originals.profile)["spec"]["domain_databases"][profile.key]
    authority = copy.deepcopy(w.database_authority)
    authority.update(
        format=profile.format("database-authority"),
        domain=domain,
        operation_id=profile.key + "-database-operation",
        binding_sha256=digest(canonical_json(binding)),
    )
    schema = copy.deepcopy(w.schema_authority)
    schema.update(
        format=profile.format("schema-authority"),
        domain=domain,
        operation_id=profile.key + "-schema-operation",
        database_authority_sha256=digest(canonical_json(authority)),
    )
    if fault == "database_collision":
        authority["operation_id"] = w.database_authority["operation_id"]
    elif fault == "schema_collision":
        schema["operation_id"] = w.schema_authority["operation_id"]
    elif fault == "journal_collision":
        schema["operation_id"] = w.journal_authority["operation_id"]
    elif fault == "domain":
        authority["domain"] = "application_db"
    elif fault == "binding":
        authority["binding_sha256"] = w.database_authority["binding_sha256"]
    elif fault == "schema_join":
        schema["database_authority_sha256"] = "f" * 64
    elif fault == "unknown_field":
        schema["unknown"] = True
    if fault != "orphan_schema":
        protected(w.root / profile.file("database-authority"), canonical_json(authority))
    protected(w.root / profile.file("schema-authority"), canonical_json(schema))
    if fault is None:
        assert run(w).state == "present"
    else:
        with pytest.raises(owner.InstallationDatabaseError):
            run(w)
        assert w.sql.calls == w.schema_sql.calls == []


def test_complete_replay_preserves_progressed_anchor_and_advanced_journal(database):
    w = database
    first = run(w)
    w.sql.rows.update(epoch=9, sequence=23, enrolled=True)
    head_key = w.originals.binding.head_key(w.originals.scope)
    raw = w.store.versions[head_key, w.store.latest[head_key]]
    advanced = strict_json(raw)
    advanced.update(sequence=23, revision=24, event_sha256="e" * 64)
    w.store.put(head_key, canonical_json(advanced), None, etag='"' + w.store.latest[head_key] + '"')
    before = copy.deepcopy(w.sql.rows)
    result = replay(w)
    assert result == first and w.sql.rows == before
    assert w.sql.calls == ["preflight", "create", "observe", "observe"]
    assert w.posts == 1 and len(records(w)) == 3


def test_lost_dispatch_cas_never_sends_sql_and_replay_observes_only(database):
    w = database
    # Target the anchor boundary after the schema's own dispatch has completed.
    w.schema_sql.after_create = lambda: setattr(w.store, "drop_phase", "sql_dispatched")
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert w.sql.calls == ["preflight"]
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.sql.calls == ["preflight", "observe"] and w.sql.rows is None
    assert [r["phase"] for r in records(w)] == ["prepared", "sql_dispatched"]


def test_lost_commit_reply_is_reconciled_by_separate_exact_readback(database):
    w = database
    w.sql.lost_reply = True
    assert run(w).state == "present"
    assert w.sql.calls == ["preflight", "create", "observe"]
    assert records(w)[-1]["phase"] == "complete"


def test_known_rollback_still_consumes_dispatch_and_never_retries_creation(database):
    w = database
    w.sql.commit = False
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    w.sql.commit = True
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.sql.calls == ["preflight", "create", "observe", "observe"]
    assert w.sql.rows is None and records(w)[-1]["phase"] == "sql_dispatched"


@pytest.mark.parametrize(
    "fault", ["missing", "partial", "unproven", "different_origin", "different_attachment"]
)
def test_restored_or_conflicting_rows_never_recreated_after_complete(database, fault):
    w = database
    run(w)
    if fault == "missing":
        w.sql.rows = None
    elif fault == "partial":
        del w.sql.rows["pin_record"]
    elif fault == "unproven":
        w.sql.rows["origin"] = None
    elif fault == "different_origin":
        w.sql.rows["origin"]["operation_id"] = "other"
    else:
        w.sql.rows["pin_record"]["installation"]["pin_uid"] = "other"
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.sql.calls.count("create") == 1 and w.sql.calls[-1] == "observe"


def test_existing_unproven_anchor_before_first_dispatch_is_not_adopted(database):
    w = database
    w.sql.rows = {"origin": None}
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert w.sql.calls == ["preflight"] and [r["phase"] for r in records(w)] == ["prepared"]


@pytest.mark.parametrize(
    "field",
    [
        "original_authority_sha256",
        "journal_authority_sha256",
        "profile_sha256",
        "binding_sha256",
        "operation_id",
        "identity",
        "extra",
    ],
)
def test_closed_original_database_authority_precedes_journal_effects(database, field):
    w = database
    value = copy.deepcopy(w.database_authority)
    value[field] = (
        {**value[field], "recovery_generation": "other"}
        if field == "identity"
        else w.journal_authority["operation_id"]
        if field == "operation_id"
        else "a" * 64
    )
    protected(w.root / "database-authority.json", canonical_json(value))
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert not w.calls and not w.store.writes and not w.sql.calls and w.posts == 0


@pytest.mark.parametrize(
    "change",
    [
        "empty_password",
        "nul_password",
        "invalid_utf8",
        "long_password",
        "wrong_ca",
        "literal_ip",
        "host_list",
        "url",
        "bool_port",
        "extra_target",
    ],
)
def test_closed_physical_target_and_credentials_precede_journal_effects(database, change):
    w = database
    if change in {"empty_password", "nul_password", "invalid_utf8", "long_password"}:
        protected(
            w.root / "database-password",
            {
                "empty_password": b"",
                "nul_password": b"a\0b",
                "invalid_utf8": b"\xff",
                "long_password": b"a" * 4097,
            }[change],
        )
    elif change == "wrong_ca":
        protected(w.root / "database-ca.pem", b"invalid-ca")
    else:
        value = copy.deepcopy(w.database_authority)
        if change == "bool_port":
            value["target"]["port"] = True
        elif change == "extra_target":
            value["target"]["service"] = "ambient"
        else:
            value["target"]["hostname"] = {
                "literal_ip": "127.0.0.1",
                "host_list": "one,two",
                "url": "postgres://hostname",
            }[change]
        protected(w.root / "database-authority.json", canonical_json(value))
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert not w.calls and not w.store.writes and not w.sql.calls


def test_changed_current_journal_head_refuses_first_database_create(database, monkeypatch):
    w = database
    initialize = owner._initialize_installation_journal_by

    async def changed(*args, **kwargs):
        locator = await initialize(*args, **kwargs)
        head_key = w.originals.binding.head_key(w.originals.scope)
        # Explicit unit fault: a new version, even with equal bytes, is not original genesis.
        w.store.put(head_key, w.originals.genesis, None, etag='"' + w.store.latest[head_key] + '"')
        return locator

    monkeypatch.setattr(owner, "_initialize_installation_journal_by", changed)
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert not w.sql.calls and not records(w)
    assert [v["phase"] for key, v in w.store.writes if "/schema_initializations/" in key] == [
        "prepared"
    ]


@pytest.mark.parametrize(
    "cutoff", ["cancel", "expiry", "deadline", "password_change", "authority_change"]
)
def test_cutoff_after_fresh_cas_withholds_sql_create(database, monkeypatch, cutoff):
    w = database
    transition = owner._DatabaseInitialization.transition

    def interrupted(session, current, phase):
        result = transition(session, current, phase)
        if phase == "sql_dispatched":
            if cutoff == "cancel":
                session.journal.cancel.set()
            elif cutoff == "expiry":
                session.journal.target = dataclasses.replace(
                    session.journal.target, expires_at=datetime.now(UTC) - timedelta(seconds=1)
                )
            elif cutoff == "deadline":
                session.journal.end = session.end = monotonic() - 1
            else:
                protected(
                    w.root
                    / (
                        "database-password"
                        if cutoff == "password_change"
                        else "database-authority.json"
                    ),
                    b"changed-original",
                )
        return result

    monkeypatch.setattr(owner._DatabaseInitialization, "transition", interrupted)
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert w.sql.calls == ["preflight"] and records(w)[-1]["phase"] == "sql_dispatched"


def test_sql_cleanup_uncertainty_retains_actual_child_and_blocks_result(database):
    w = database
    w.sql.after_create = lambda: setattr(w.sql, "quiet", False)
    with pytest.raises(InstallationDatabaseCleanupPending) as error:
        run(w)
    assert error.value.owner.sql is w.sql
    assert not asyncio.run(error.value.owner.close())
    assert w.sql.calls == ["preflight", "create"] and records(w)[-1]["phase"] == "sql_dispatched"
    w.sql.quiet = True
    assert asyncio.run(error.value.owner.close())
    assert replay(w).state == "present"
    assert w.sql.calls == ["preflight", "create", "observe"]


@pytest.mark.parametrize("outer_cancel", [False, True])
def test_nested_target_and_sql_cleanup_compose_without_owner_loss(
    database, monkeypatch, outer_cancel
):
    w = database
    target = SimpleNamespace(quiet=False)

    async def target_close():
        return target.quiet

    target.close = target_close

    async def fail(session):
        session.owners.sql.quiet = False
        raise InstallationTargetCleanupPending(target)

    monkeypatch.setattr(owner._DatabaseInitialization, "run", fail)
    close = _DatabaseOwners._close_thread
    first = True

    async def interrupted(owners, attribute, operation):
        nonlocal first
        result = await close(owners, attribute, operation)
        if first and outer_cancel:
            first = False
            return result[0], True
        return result

    monkeypatch.setattr(_DatabaseOwners, "_close_thread", interrupted)
    with pytest.raises(InstallationDatabaseCleanupPending) as error:
        run(w)
    w.sql.quiet = True
    assert not asyncio.run(error.value.owner.close())
    target.quiet = True
    assert asyncio.run(error.value.owner.close())


def test_journal_pending_owner_is_preserved_before_any_sql_owner_exists(database, monkeypatch):
    retained = SimpleNamespace()

    async def pending(*args, **kwargs):
        raise InstallationJournalCleanupPending(retained)

    monkeypatch.setattr(owner, "_initialize_installation_journal_by", pending)
    with pytest.raises(InstallationJournalCleanupPending) as error:
        run(database)
    assert error.value.owner is retained and not database.sql.calls


def test_private_journal_deadline_composition_is_lower_only_and_resets_on_cancel(monkeypatch):
    observed = []

    async def actual(**kwargs):
        observed.append(journal_owner._PARENT_DEADLINE.get())
        raise asyncio.CancelledError

    monkeypatch.setattr(journal_owner, "initialize_installation_journal", actual)

    async def exercise():
        parent = monotonic() + 1
        token = journal_owner._PARENT_DEADLINE.set(parent)
        try:
            with pytest.raises(asyncio.CancelledError):
                await journal_owner._initialize_installation_journal_by(parent + 100)
            assert journal_owner._PARENT_DEADLINE.get() == parent
        finally:
            journal_owner._PARENT_DEADLINE.reset(token)
        assert journal_owner._PARENT_DEADLINE.get() is None
        assert observed == [parent]

    asyncio.run(exercise())


def test_aggregate_deadline_exhausted_by_journal_withholds_sql(database, monkeypatch):
    initialize = owner._initialize_installation_journal_by

    async def exhausted(end, **kwargs):
        result = await initialize(end, **kwargs)
        monkeypatch.setattr(owner, "monotonic", lambda: end + 1)
        return result

    monkeypatch.setattr(owner, "_initialize_installation_journal_by", exhausted)
    with pytest.raises(owner.InstallationDatabaseError):
        run(database)
    assert not database.sql.calls and not records(database)


def witness_session(w):
    from ai_support.deployment_control.installation_database_authority import _load

    locator = asyncio.run(journal_owner.initialize_installation_journal(**w.kwargs))
    originals, _, _ = _load(
        w.root,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        w.kwargs["original_inputs"],
        w.kwargs["selection"],
        w.kwargs["review_inputs"],
        w.kwargs["verifier"],
    )
    session = owner._DatabaseInitialization(
        originals,
        locator,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        w.kwargs["private_directory"],
        w.kwargs["cancel_event"],
        monotonic() + 60,
        schema=owner._load_schema(originals),
        captured=w.captured,
    )
    session.journal.target = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(seconds=55))
    return session


def test_stale_database_prepared_version_cannot_restore_dispatch(database):
    from ai_support.deployment_control.installation_intent_state import IntentError

    session = witness_session(database)
    prepared = session.record.prepare()
    session.record.transition(prepared, "sql_dispatched")
    database.store.stale = prepared.version_id
    assert session.record.read() == prepared
    with pytest.raises(IntentError):
        session.record.transition(prepared, "sql_dispatched")
    assert [r["phase"] for r in records(database)] == ["prepared", "sql_dispatched"]
    assert not database.sql.calls


def test_two_database_dispatch_cas_contenders_return_one_permission(database):
    import threading

    from ai_support.deployment_control.installation_intent_state import IntentError

    session = witness_session(database)
    prepared = session.record.prepare()
    barrier, results = threading.Barrier(2), []

    def contender():
        barrier.wait(timeout=2)
        try:
            results.append(session.record.transition(prepared, "sql_dispatched"))
        except IntentError:
            results.append(None)

    children = [threading.Thread(target=contender) for _ in range(2)]
    for child in children:
        child.start()
    for child in children:
        child.join(timeout=5)
        assert not child.is_alive()
    assert len(results) == 2 and results.count(None) == 1
    assert [r["phase"] for r in records(database)] == ["prepared", "sql_dispatched"]


@pytest.mark.parametrize(
    "change", ["control_uid", "database_authority", "genesis_version", "witness_namespace"]
)
def test_complete_database_witness_requires_every_original_cross_field(database, change):
    w = database
    run(w)
    key, value = next(
        (key, value)
        for key, value in reversed(w.store.writes)
        if "/database_initializations/" in key
    )
    changed = copy.deepcopy(value)
    if change == "control_uid":
        changed["origin"]["original_target"]["control_namespace"]["uid"] = (
            "00000000-0000-4000-8000-000000000099"
        )
    elif change == "database_authority":
        changed["origin"]["database_authority_sha256"] = "a" * 64
    elif change == "genesis_version":
        changed["pin_record"]["installation"]["genesis_head"]["version_id"] = "substituted"
    else:
        changed["witness"]["namespace"] = "substituted"
    w.store.versions[key, w.store.latest[key]] = canonical_json(changed)
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.sql.calls == ["preflight", "create", "observe"]


def test_expiry_during_final_cleanup_withholds_success(database, monkeypatch):
    run_session = owner._DatabaseInitialization.run

    async def expiry(session):
        result = await run_session(session)
        session.journal.target = dataclasses.replace(
            session.journal.target, expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
        return result

    monkeypatch.setattr(owner._DatabaseInitialization, "run", expiry)
    with pytest.raises(owner.InstallationDatabaseError):
        run(database)
    assert records(database)[-1]["phase"] == "complete"
    assert database.sql.rows is not None and database.sql.calls.count("create") == 1


def schema_records(w):
    return [value for key, value in w.store.writes if "/schema_initializations/" in key]


def test_schema_dispatch_is_independent_and_precedes_anchor(database):
    w = database
    assert run(w).state == "present"
    assert w.schema_sql.calls == ["preflight", "create", "observe"]
    assert [v["phase"] for v in schema_records(w)] == ["prepared", "sql_dispatched", "complete"]
    writes = [(key, value["phase"]) for key, value in w.store.writes if "initializations/" in key]
    schema_complete = next(
        i
        for i, (key, phase) in enumerate(writes)
        if "/schema_initializations/" in key and phase == "complete"
    )
    anchor_prepare = next(
        i
        for i, (key, phase) in enumerate(writes)
        if "/database_initializations/" in key and phase == "prepared"
    )
    assert schema_complete < anchor_prepare


def test_lost_schema_dispatch_reply_never_sends_create(database):
    w = database
    w.store.drop_phase = "sql_dispatched"
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert w.schema_sql.calls == ["preflight"] and not w.sql.calls and not records(w)
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.schema_sql.calls == ["preflight", "observe"] and not records(w)


def test_schema_known_rollback_never_restores_dispatch(database):
    w = database
    w.schema_sql.commit = False
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    w.schema_sql.commit = True
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.schema_sql.calls == ["preflight", "create", "observe", "observe"]
    assert schema_records(w)[-1]["phase"] == "sql_dispatched" and not w.sql.calls


def test_lost_schema_commit_reply_requires_independent_observation(database):
    w = database
    w.schema_sql.lost_reply = True
    assert run(w).state == "present"
    assert w.schema_sql.calls == ["preflight", "create", "observe"]
    assert schema_records(w)[-1]["phase"] == "complete"


@pytest.mark.parametrize("fault", ["missing", "checksum", "origin"])
def test_schema_drift_blocks_even_complete_anchor_replay(database, fault):
    w = database
    run(w)
    anchor_calls = w.sql.calls.copy()
    if fault == "missing":
        w.schema_sql.rows = None
    elif fault == "checksum":
        w.schema_sql.rows["pin_record"][0]["checksum"] = "f" * 64
    else:
        w.schema_sql.rows["origin"]["authority_sha256"] = "f" * 64
    with pytest.raises(owner.InstallationDatabaseError):
        replay(w)
    assert w.sql.calls == anchor_calls and w.schema_sql.calls.count("create") == 1


@pytest.mark.parametrize("fault", ["missing", "database", "release", "manifest", "operation"])
def test_schema_authority_is_required_before_any_producer_effect(database, fault):
    w = database
    path = w.root / "application-schema-authority.json"
    if fault == "missing":
        path.unlink()
    else:
        value = copy.deepcopy(w.schema_authority)
        field = {
            "database": "database_authority_sha256",
            "release": "release_manifest_sha256",
            "manifest": "migration_manifest_sha256",
            "operation": "operation_id",
        }[fault]
        value[field] = w.database_authority["operation_id"] if fault == "operation" else "f" * 64
        protected(path, canonical_json(value))
    with pytest.raises(owner.InstallationDatabaseError):
        run(w)
    assert not w.sql.calls and not w.schema_sql.calls
    # The authenticated projection mismatch is detected before schema dispatch;
    # structural authority failures also precede the issuer/journal producer.
    assert not records(w) and not schema_records(w)
    if fault != "manifest":
        assert not w.calls and not w.store.writes


def test_schema_cleanup_uncertainty_retains_owner_and_withholds_anchor(database):
    w = database
    w.schema_sql.after_create = lambda: setattr(w.schema_sql, "quiet", False)
    with pytest.raises(InstallationDatabaseCleanupPending) as error:
        run(w)
    assert error.value.owner.schema is w.schema_sql and not w.sql.calls
    assert not asyncio.run(error.value.owner.close())
    w.schema_sql.quiet = True
    assert asyncio.run(error.value.owner.close())
    assert replay(w).state == "present"
    assert w.schema_sql.calls == ["preflight", "create", "observe"]


def test_borrowed_context_retains_complete_originals_and_capture(database):
    session = witness_session(database)
    context = owner._borrow_application_installation_context(session)
    payload = strict_json(session.payload_raw)
    value = context.values(payload)
    profile = strict_json(session.originals.journal.profile)
    intent = session.originals.journal.installation.value["intent"]
    assert value["domain_databases"] == profile["spec"]["domain_databases"]
    assert (
        value["application_service_database_binding"]
        == profile["spec"]["application_service_database_binding"]
    )
    assert value["profile_sha256"] == digest(session.originals.journal.profile)
    assert value["database_origin"] == payload["origin"]
    assert value["schema"] == session.schema.projection(payload["origin"], session.captured)
    assert (value["deployment_id"], value["environment_id"]) == (
        intent["deployment_id"],
        intent["environment_id"],
    )
    assert not database.sql.calls and not database.schema_sql.calls


@pytest.mark.parametrize("value", [None, {}, object(), SimpleNamespace()])
def test_arbitrary_lifecycle_object_cannot_borrow_context(value):
    with pytest.raises(ValueError):
        owner._borrow_application_installation_context(value)


@pytest.mark.parametrize("fault", ["profile", "schema", "cancel"])
def test_stale_lineage_refuses_context_before_schema_dispatch(database, fault):
    session = witness_session(database)
    session.owners.schema = database.schema_sql
    if fault == "cancel":
        session.journal.cancel.set()
    elif fault == "schema":
        protected(database.root / "application-schema-authority.json", b"changed")
    else:
        session.originals = dataclasses.replace(session.originals, journal=SimpleNamespace())
    expected = RuntimeError if fault == "cancel" else (ValueError, AttributeError)
    with pytest.raises(expected):
        session.schema_sql("create")
    assert not database.schema_sql.calls


@pytest.mark.parametrize("fault", ["authority", "cancel"])
def test_lineage_is_rechecked_after_joined_schema_child(database, fault):
    def change():
        if fault == "cancel":
            database.kwargs["cancel_event"].set()
        else:
            protected(database.root / "application-schema-authority.json", b"changed")

    database.schema_sql.after_create = change
    with pytest.raises(owner.InstallationDatabaseError):
        run(database)
    assert database.schema_sql.calls == ["preflight", "create"]
    assert not database.sql.calls
    assert schema_records(database)[-1]["phase"] == "sql_dispatched"
