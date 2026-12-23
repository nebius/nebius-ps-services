"""Actual restricted PostgreSQL and TLS/SDK publication; no recovery opening.

The declared fixture provisions only the original locator/pin/genesis. Product
methods must attach, claim, conditionally publish and freeze. Fault injections
are explicit and are never counted as product provisioning or recovery proof.
"""

import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from time import monotonic
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures.component_journal import ComponentMigrationJournal
from tests.fixtures.foundation import DatabaseFixture, protected_file
from tests.fixtures.local_journal import JournalWorld, expires

from ai_support.contracts import canonical_json
from ai_support.db.migrate import migrate
from ai_support.local_operators.journal import FrozenPublishedPrefix, pin_name
from ai_support.local_operators.journal_storage import JournalStorage
from ai_support.s3_io import ObjectStoreBinding

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("action", ["pin", "observe"])
def test_observation_transaction_blocks_real_sql_writes(world, monkeypatch, action):
    """Component SQL guard proof; substitutes admission, not a genuine-original trial."""
    from ai_support.local_operators import runtime_journal_child as child

    world.attach()
    source(world)
    before = world.events()

    def admission(connection, _payload):
        assert connection.execute("SELECT current_setting('transaction_read_only')").fetchone() == (
            "on",
        )

    def forbidden_write(connection, *_):
        # The runtime role otherwise has this narrowly granted column UPDATE.
        connection.execute("UPDATE aep.local_outbox SET external_acknowledgment='verified'")

    monkeypatch.setattr(child, "verify_runtime_original", admission)
    monkeypatch.setattr(
        child.JournalTransactions,
        "from_payload",
        lambda _: SimpleNamespace(execute=forbidden_write),
    )
    with (
        psycopg.connect(
            world.base.database.runtime_urls["application_db"], autocommit=True
        ) as connection,
        pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
    ):
        child.transaction(
            connection,
            {"pin_record": {}},
            action,
            {} if action == "pin" else {"operation_id": "publish-1"},
            monotonic() + 10,
        )
    assert world.events() == before and not puts(world)


def test_reconciliation_refuses_newer_head_without_settlement_or_resend(world):
    world.attach()
    source(world)
    first, second = world.publish(), world.publish()
    assert first.state == second.state == "verified"
    rows = world.rows(
        "SELECT operation_id,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s ORDER BY operation_id"
    )
    objects, writes = copy.deepcopy(world.peer.objects), list(puts(world))
    with pytest.raises(ValueError):
        world.run(world.operator.reconcile_publication(first.operation_id, expires()))
    assert world.peer.objects == objects and puts(world) == writes
    assert (
        world.rows(
            "SELECT operation_id,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s ORDER BY operation_id"
        )
        == rows
    )


@pytest.fixture(scope="module")
def database():
    with DatabaseFixture() as owned:
        yield owned


@pytest.fixture
def world(database, tmp_path):
    value = JournalWorld(database, tmp_path)
    try:
        yield value
    finally:
        value.close()


def source(world):
    world.base.prepare()
    assert len(world.events()) == 3


def puts(world):
    return [row for row in world.peer.events if row[0] == "PUT"]


def storage(world):
    values = world.binding.values()
    transport = ObjectStoreBinding(
        storage_binding_id=values["service_binding_id"],
        endpoint_url=world.binding.endpoint,
        bucket=values["bucket"],
        namespace=values["key_prefix"],
        region=values["region"],
        **world.peer.credentials,
    )
    return JournalStorage(transport, world.peer.ca_file.read_bytes(), values["ca_sha256"])


def test_attach_publish_freeze_and_exact_acknowledgment(world):
    before = world.events()
    observed = world.attach()
    assert observed.values()["sequence"] == 0 and not puts(world)
    assert world.events() == before
    assert world.attach().record() == observed.record()
    source(world)
    original = world.events()
    result = world.publish()
    assert result.state == "verified" and result.local_quiescent
    receipt = json.loads(result.receipt)
    assert receipt["sequence"] == 1 and receipt["event_sha256"] == original[0][1]
    assert world.rows(
        "SELECT external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
    ) == [("verified",), ("pending",), ("pending",)]
    head = world.attach()
    frozen = world.run(world.operator.freeze_published(head, "freeze-one", expires()))
    assert type(frozen) is FrozenPublishedPrefix
    assert frozen.observed_head.values()["sequence"] == 1
    assert frozen.observed_head.values()["phase"] == "frozen"
    assert not hasattr(frozen, "complete") and not hasattr(frozen, "writers_quiescent")
    count = len(puts(world))
    assert world.publish().state != "verified"
    assert len(puts(world)) == count and world.events() == original
    assert all(
        method == "GET" for method, _ in world.base.server.events if "/aep-local-journal." in _
    )


@pytest.mark.parametrize(
    "fault",
    [
        "head_missing",
        "pin_missing",
        "pin_uid",
        "genesis_tampered",
        "version_disabled",
        "null_version",
    ],
)
def test_attachment_failures_do_not_initialize_or_write(world, fault):
    if fault == "head_missing":
        world.peer.objects.pop(world.binding.head_key(world.scope))
    elif fault == "pin_missing":
        world.base.server.objects.pop(pin_name(world.scope))
    elif fault == "pin_uid":
        world._secret(pin_name(world.scope), "initialization.json", canonical_json(world.pin))
    elif fault == "genesis_tampered":
        world.peer.tamper_version = world.locator["genesis_head"]["version_id"]
    elif fault == "version_disabled":
        world.peer.enabled = False
    else:
        world.peer.null_version = True
    with pytest.raises(ValueError):
        world.attach()
    assert not puts(world)
    assert world.rows(
        "SELECT count(*) FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s"
    ) == [(0,)]


@pytest.mark.parametrize("kind", ["entry", "head"])
def test_lost_write_response_is_not_resent_and_reconcile_is_read_only(world, kind):
    world.attach()
    source(world)
    world.peer.drop_kind = kind
    result = world.publish()
    assert result.state == "unknown" and result.local_quiescent
    first = list(puts(world))
    assert sum(key.endswith("/entries/1") for _, key, _ in first) == 1
    if kind == "entry":
        assert world.publish().state == "unknown"
        with pytest.raises(ValueError):
            world.run(world.operator.reconcile_publication(result.operation_id, expires()))
    else:
        recovered = world.run(world.operator.reconcile_publication(result.operation_id, expires()))
        assert recovered.state == "verified" and recovered.local_quiescent
    assert puts(world) == first
    assert world.rows(
        "SELECT state FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
    ) == [("pending",)]
    assert (
        world.rows(
            "SELECT external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
        )
        == [("pending",)] * 3
    )


def test_lost_freeze_response_reconciles_without_second_cas(world):
    previous = world.attach()
    world.peer.drop_kind = "head"
    result = world.run(world.operator.freeze_published(previous, "lost-freeze", expires()))
    assert result.state == "unknown" and result.local_quiescent
    before = list(puts(world))
    recovered = world.run(world.operator.reconcile_publication(result.operation_id, expires()))
    assert recovered.state == "verified"
    assert json.loads(recovered.receipt)["observed_head"]["head"]["phase"] == "frozen"
    assert puts(world) == before


def test_create_only_same_and_conflicting_bytes_are_not_overwritten(world):
    peer = storage(world)
    try:
        key = world.binding.entry_key(world.scope, 1)
        first = peer.put(key, b"{}", expires(), create=True)
        assert first.state == "verified" and first.local_quiescent
        for raw in (b"{}", b'{"different":true}'):
            response = peer.put(key, raw, expires(), create=True)
            assert response.state == "conflict" and response.local_quiescent
        assert peer.get(key, expires(), version_id=first.version_id).raw == b"{}"
        assert len(world.peer.objects[key]) == 1
    finally:
        assert peer.close()


def test_two_actual_cas_writers_and_late_old_etag(world):
    head = world.attach()
    peers = [storage(world), storage(world)]
    barrier = threading.Barrier(2)
    target = world.binding.head_key(world.scope)

    def write(index):
        barrier.wait(5)
        return peers[index].put(
            target, canonical_json({"fixture_race": index}), expires(), etag=head.etag
        )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(write, (0, 1)))
        assert sorted(row.state for row in results) == ["conflict", "verified"]
        assert all(row.local_quiescent for row in results)
        late = peers[0].put(target, b"{}", expires(), etag=head.etag)
        assert late.state == "conflict" and late.local_quiescent
    finally:
        for peer in peers:
            assert peer.close()


def test_append_snapshot_loses_to_actual_product_freeze(world):
    initial = world.attach()
    source(world)
    fired = False

    def race(key):
        nonlocal fired
        if key.endswith("/entries/1") and not fired:
            fired = True
            # A distinct loop/owner is necessary: this hook runs in the peer's
            # request thread while the original product owner awaits its child.
            import asyncio

            from ai_support.local_operators.custody import LocalCustody
            from ai_support.login_credentials import KubernetesCredentialResolver

            resolver = KubernetesCredentialResolver(world.base.runtime)
            owner = ComponentMigrationJournal(
                world.scope,
                world.profile,
                world.binding_raw,
                world.locator_file,
                LocalCustody(resolver),
                migration_binding=world.base.database.bindings["application"],
                migration_url=world.base.database.migration_urls["application_db"],
            )

            async def freeze():
                try:
                    result = await owner.freeze_published(initial, "race-freeze", expires())
                    assert type(result) is FrozenPublishedPrefix
                finally:
                    owner.close()
                    await resolver.close()

            asyncio.run(freeze())

    world.peer.before_put = race
    result = world.publish()
    assert fired and result.state == "conflict" and result.local_quiescent
    assert world.attach().values()["phase"] == "frozen"
    assert world.attach().values()["sequence"] == 0
    assert len(world.peer.objects[world.binding.entry_key(world.scope, 1)]) == 1


def test_receipt_transaction_failure_preserves_external_effect_and_pending_claim(world):
    world.attach()
    source(world)
    name = "reject_receipt_" + world.scope.deployment_id.replace("-", "_")
    with world.base.database.connect() as connection:
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture receipt rollback'; END $$"
            ).format(sql.Identifier(name))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE UPDATE ON aep.local_journal_operations FOR EACH ROW WHEN (NEW.deployment_id={}) EXECUTE FUNCTION aep.{}()"
            ).format(
                sql.Identifier(name), sql.Literal(world.scope.deployment_id), sql.Identifier(name)
            )
        )
    try:
        result = world.publish()
        assert result.state == "unknown"
        assert world.attach().values()["sequence"] == 1
        before = list(puts(world))
        recovered = world.run(world.operator.reconcile_publication(result.operation_id, expires()))
        assert recovered.state == "verified" and puts(world) == before
        assert world.rows(
            "SELECT state FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
        ) == [("pending",)]
        assert (
            world.rows(
                "SELECT external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
            )
            == [("pending",)] * 3
        )
    finally:
        with world.base.database.connect() as connection:
            connection.execute(
                sql.SQL("DROP TRIGGER {} ON aep.local_journal_operations").format(
                    sql.Identifier(name)
                )
            )
            connection.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(name)))


def test_runtime_cannot_attach_freeze_replace_pin_or_forge_acknowledgment(world):
    head = world.attach()
    source(world)
    with pytest.raises(ValueError):
        world.run(world.runtime.attach_journal(expires()))
    with pytest.raises(ValueError):
        world.run(world.runtime.freeze_published(head, "forbidden", expires()))
    with world.base.pool.connection() as connection:
        for statement, parameters in (
            (
                "DELETE FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            ),
            (
                "UPDATE aep.local_journal_pins SET record=record WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            ),
            (
                "UPDATE aep.local_outbox SET external_acknowledgment='verified' WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            ),
        ):
            with pytest.raises(psycopg.Error), connection.transaction():
                connection.execute(statement, parameters)
    assert not puts(world)


@pytest.mark.parametrize("field", ["bucket", "key_prefix", "endpoint", "profile_sha256", "pin_uid"])
def test_same_scope_cannot_attach_alternate_original_pin(world, field):
    world.attach()
    record = world.rows(
        "SELECT record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s"
    )[0][0]
    changed = copy.deepcopy(record)
    if field == "pin_uid":
        changed["installation"][field] = "replacement"
    else:
        changed["pin"][field] = "f" * 64 if field == "profile_sha256" else "alternate"
    with (
        world.base.database.connect() as connection,
        pytest.raises(psycopg.Error),
        connection.transaction(),
    ):
        connection.execute(
            "INSERT INTO aep.local_journal_pins(deployment_id,environment_id,recovery_generation,record) VALUES(%s,%s,%s,%s)",
            (*world.scope.key(), world.scope.recovery_generation, Jsonb(changed)),
        )
    assert world.attach().values()["initialization_pin"] == record["pin"]
    assert not puts(world)


def test_read_rejects_tampered_exact_entry_after_publication(world):
    world.attach()
    source(world)
    result = world.publish()
    assert result.state == "verified"
    reference = json.loads(result.receipt)["entry"]
    raw = world.run(world.operator.read_verified_entry(reference, 1, expires()))
    assert json.loads(raw)["record"]["operation"] == "enrollment.prepare"
    world.peer.tamper_version = reference["version_id"]
    with pytest.raises(ValueError):
        world.run(world.operator.read_verified_entry(reference, 1, expires()))


def test_generation_change_cannot_reuse_original_locator(world):
    from tests.fixtures.component_journal import ComponentJournal

    with pytest.raises(ValueError):
        ComponentJournal(
            replace(world.scope, recovery_generation="other-generation"),
            world.profile,
            world.binding_raw,
            world.locator_file,
            world.base.owner.custody,
            pool=world.base.pool,
        )


def test_secondary_pin_restore_and_lost_attachment_reply_are_read_only(world):
    # Drop the first result, modeling loss only after the product attachment
    # completed. Repeating attachment must not send an external mutation.
    world.attach()
    original = world.attach().record()
    original_events = list(world.events())
    with world.base.database.connect() as connection, connection.transaction():
        # Explicit database-restore fault, not product deletion or initialization.
        connection.execute("ALTER TABLE aep.local_journal_pins DISABLE TRIGGER journal_publication")
        connection.execute(
            "DELETE FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
        connection.execute("ALTER TABLE aep.local_journal_pins ENABLE TRIGGER journal_publication")
    assert world.rows(
        "SELECT count(*) FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s"
    ) == [(0,)]
    assert world.attach().record() == original
    assert world.rows(
        "SELECT count(*) FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s"
    ) == [(1,)]
    assert world.events() == original_events and not puts(world)


def test_two_product_append_owners_share_one_durable_dispatch_claim(world):
    import asyncio

    from ai_support.local_operators.custody import LocalCustody
    from ai_support.login_credentials import KubernetesCredentialResolver

    world.attach()
    source(world)
    barrier = threading.Barrier(2)

    def append(_):
        from tests.fixtures.component_journal import ComponentJournal

        resolver = KubernetesCredentialResolver(world.base.runtime)
        owner = ComponentJournal(
            world.scope,
            world.profile,
            world.binding_raw,
            world.locator_file,
            LocalCustody(resolver),
            pool=world.base.pool,
        )

        async def run():
            try:
                return await owner.publish_next(expires())
            finally:
                try:
                    assert owner.close()
                finally:
                    await resolver.close()

        barrier.wait(5)
        return asyncio.run(run())

    # Freeze both initial head GETs at the same observation boundary, rather
    # than assuming scheduler timing makes the two calls select the same row.
    head_reads = threading.Barrier(2)
    read_lock = threading.Lock()
    count = 0

    def observed(key, version):
        nonlocal count
        if key != world.binding.head_key(world.scope) or version is not None:
            return
        with read_lock:
            count += 1
            wait = count <= 2
        if wait:
            head_reads.wait(8)

    world.peer.after_get_snapshot = observed
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(append, (0, 1)))
    finally:
        world.peer.after_get_snapshot = None
    assert sorted(row.state for row in results) == ["unknown", "verified"]
    assert all(row.local_quiescent for row in results)
    assert world.attach().values()["sequence"] == 1
    assert len(puts(world)) == 2
    assert world.rows(
        "SELECT count(*) FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
    ) == [(1,)]


def test_concurrent_attachments_cannot_choose_a_different_original_pin(world):
    import asyncio

    from ai_support.local_operators.custody import LocalCustody
    from ai_support.login_credentials import KubernetesCredentialResolver

    alternate = world.base.directory / "alternate-installation.json"
    protected_file(alternate, canonical_json({**world.locator, "pin_uid": "foreign-pin-uid"}))
    barrier = threading.Barrier(2)

    def attach(locator):
        resolver = KubernetesCredentialResolver(world.base.runtime)
        owner = ComponentMigrationJournal(
            world.scope,
            world.profile,
            world.binding_raw,
            locator,
            LocalCustody(resolver),
            migration_binding=world.base.database.bindings["application"],
            migration_url=world.base.database.migration_urls["application_db"],
        )

        async def run():
            try:
                try:
                    await owner.attach_journal(expires())
                    return "attached"
                except ValueError:
                    return "rejected"
            finally:
                try:
                    assert owner.close()
                finally:
                    await resolver.close()

        barrier.wait(5)
        return asyncio.run(run())

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attach, (world.locator_file, alternate)))
    assert results == ["attached", "rejected"]
    assert world.rows(
        "SELECT record->'installation'->>'pin_uid' FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s"
    ) == [(world.locator["pin_uid"],)]
    assert not puts(world)


def test_migration_repeat_preserves_existing_facts_receipts_and_other_domains(world):
    world.attach()
    source(world)
    assert world.publish().state == "verified"
    audit = world.events()
    outbox = world.rows(
        "SELECT sequence,event_sha256,external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
    )
    receipts = world.rows(
        "SELECT request,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
    )
    ledger = world.base.database.bindings["application"]["migration_ledger"]
    before = {}
    for name in ("knowledge", "memory"):
        binding = world.base.database.bindings[name]
        before[name] = world.base.database.observe(
            sql.SQL("SELECT * FROM {} ORDER BY version")
            .format(sql.Identifier("aep", binding["migration_ledger"].split(".")[-1]))
            .as_string(),
            domain=binding["database_name"],
        )
    migrate(world.base.database.migration_urls, world.base.database.bindings)
    assert world.events() == audit
    assert (
        world.rows(
            "SELECT sequence,event_sha256,external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
        )
        == outbox
    )
    assert (
        world.rows(
            "SELECT request,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
        )
        == receipts
    )
    assert world.base.database.observe(
        sql.SQL("SELECT count(*) FROM {} WHERE version=28")
        .format(sql.Identifier("aep", ledger.split(".")[-1]))
        .as_string()
    ) == [(1,)]
    for name, rows in before.items():
        binding = world.base.database.bindings[name]
        assert (
            world.base.database.observe(
                sql.SQL("SELECT * FROM {} ORDER BY version")
                .format(sql.Identifier("aep", binding["migration_ledger"].split(".")[-1]))
                .as_string(),
                domain=binding["database_name"],
            )
            == rows
        )


def test_runtime_receipt_shapes_reject_malformed_exact_versions_and_heads(world):
    world.attach()
    source(world)
    world.peer.drop_kind = "head"
    result = world.publish()
    assert result.state == "unknown"
    observed = world.run(world.operator.reconcile_publication(result.operation_id, expires()))
    receipt = json.loads(observed.receipt)
    before = list(puts(world))
    changes = (
        (("observed_head", "object_version", "bytes"), None),
        (("observed_head", "object_version", "bytes"), True),
        (("observed_head", "object_version", "bytes"), 16385),
        (("observed_head", "object_version", "extra"), "forbidden"),
        (("observed_head", "object_version", "version_id"), "null"),
        (("observed_head", "head", "format"), "other"),
        (("observed_head", "head", "extra"), "forbidden"),
        (("observed_head", "head", "revision"), "2"),
        (("observed_head", "etag"), "invalid\nheader"),
        (("observed_head", "etag"), ""),
        (("observed_head", "etag"), "x" * 1025),
        (("observed_head", "etag"), "\x7f"),
        (("observed_head", "etag"), "é"),
        (("observed_head", "etag"), None),
        (("entry", "extra"), "forbidden"),
        (("entry", "bytes"), True),
    )
    with world.base.pool.connection() as connection:
        for path, value in changes:
            invalid = copy.deepcopy(receipt)
            cursor = invalid
            for name in path[:-1]:
                cursor = cursor[name]
            cursor[path[-1]] = value
            with pytest.raises(psycopg.Error), connection.transaction():
                connection.execute(
                    "UPDATE aep.local_journal_operations SET state='verified',receipt=%s WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
                    (Jsonb(invalid), *world.scope.key(), result.operation_id),
                )

        # Positive SQL envelope controls are deliberately rolled back. They
        # are structural guard qualification, never an external observation.
        class RollbackProbe(Exception):
            pass

        for etag in (" ", "~", "x" * 255, "x" * 256, "x" * 1024):
            candidate = copy.deepcopy(receipt)
            candidate["observed_head"]["etag"] = etag
            with pytest.raises(RollbackProbe), connection.transaction():
                connection.execute(
                    "UPDATE aep.local_journal_operations SET state='verified',receipt=%s WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
                    (Jsonb(candidate), *world.scope.key(), result.operation_id),
                )
                raise RollbackProbe
    assert world.rows(
        "SELECT state FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s"
    ) == [("pending",)]
    assert (
        world.rows(
            "SELECT external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
        )
        == [("pending",)] * 3
    )
    assert puts(world) == before


def test_postgresql_metadata_bounds_preserve_printable_version_contract(database):
    # The literal is the retained failed migration28 expression. PostgreSQL's
    # bounded-repeat ceiling is 255; this causal control must stay invalid.
    with database.connect(runtime=True) as connection:
        with (
            pytest.raises(psycopg.errors.InvalidRegularExpression) as failure,
            connection.transaction(),
        ):
            connection.execute("SELECT %s ~ %s", ("opaque", "^[ -~]{1,1024}$"))
        assert failure.value.sqlstate == "2201B"
        # '-' binds before '->': retain the original erroneous extraction and
        # qualify key subtraction from the intended JSON object separately.
        for old, corrected, field in (
            (
                "SELECT %s::jsonb->'predecessor'-ARRAY['remove']",
                "SELECT (%s::jsonb->'predecessor')-ARRAY['remove']",
                "predecessor",
            ),
            (
                "SELECT %s::jsonb->'head'-ARRAY['remove']",
                "SELECT (%s::jsonb->'head')-ARRAY['remove']",
                "head",
            ),
        ):
            value = Jsonb({field: {"remove": True, "keep": 1}})
            with (
                pytest.raises(psycopg.errors.InvalidTextRepresentation) as extraction_failure,
                connection.transaction(),
            ):
                connection.execute(old, (value,))
            assert extraction_failure.value.sqlstate == "22P02"
            assert connection.execute(corrected, (value,)).fetchone() == ({"keep": 1},)
        for value, expected in (
            (" ", True),
            ("~", True),
            ("x" * 255, True),
            ("x" * 256, True),
            ("x" * 1024, True),
            ("", False),
            ("x" * 1025, False),
            (None, False),
            (True, False),
            ("null", False),
            ("invalid\nheader", False),
            ("\x7f", False),
            ("é", False),
        ):
            version = {"key": "journal/key", "version_id": value, "sha256": "a" * 64, "bytes": 1}
            assert connection.execute(
                "SELECT aep.local_journal_object_version(%s,%s)",
                (Jsonb(version), "journal/key"),
            ).fetchone() == (expected,)
