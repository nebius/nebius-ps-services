"""Explicit storage/enrollment doubles: state-machine mechanics, never authority."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace

import pytest
from tests.fixtures.domain_enrollment import authority, command
from tests.unit.test_allocation_assembly_records import synthetic_intent

from ai_support.deployment_control import allocation_assembly_records as records
from ai_support.deployment_control import allocation_enrollment as product
from ai_support.deployment_control.domain_enrollment_effects import EnrollmentReadback
from ai_support.domain_budgets.c10_tail_transitions import plan_enroll
from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    Capacity,
    EnrollmentError,
    decode,
    digest,
    encode,
)
from ai_support.domain_budgets.enrollment_transitions import plan_transition
from ai_support.local_operators.journal_storage import CurrentKeyObservation, StorageObservation


class VersionStore:
    """Test-only conditional object store, with deliberate ambiguous replies."""

    def __init__(self):
        self.history = {}
        self.puts = []
        self.fail_at = None
        self.fail_after = False
        self.current_unknown = False

    def seed(self, key, raw):
        rows = self.history.setdefault(key, [])
        version = str(sum(len(v) for v in self.history.values()) + 1)
        rows.append((version, raw, '"' + version + '"'))
        return records.object_reference(raw, version)

    def current_key(self, key, expires, *, cancel_event):
        if self.current_unknown:
            return CurrentKeyObservation("unknown", "unknown", True)
        if key not in self.history:
            return CurrentKeyObservation("no_such_key_response", "no_such_key", True)
        version, raw, etag = self.history[key][-1]
        return CurrentKeyObservation("object_response", "object", True, raw, version, etag)

    def get(self, key, expires, *, version_id=None):
        for version, raw, etag in self.history.get(key, []):
            if version == version_id:
                return StorageObservation("verified", True, raw, version, etag)
        return StorageObservation("unknown", True)

    def put(self, key, raw, expires, *, etag=None, create=False):
        self.puts.append((key, raw, etag, create))
        fault = len(self.puts) == self.fail_at
        if fault and not self.fail_after:
            return StorageObservation("unknown", True)
        previous = self.history.get(key, [])
        if (create and previous) or (not create and (not previous or previous[-1][2] != etag)):
            return StorageObservation("conflict", True)
        ref = self.seed(key, raw)
        if fault:
            return StorageObservation("unknown", True)
        return StorageObservation(
            "verified", True, raw, ref["version_id"], '"' + ref["version_id"] + '"'
        )


class EnrollmentDouble:
    def __init__(self, domain):
        self.domain = domain
        self.authority = authority(domain)
        self.request = command(self.authority, operation_id=domain + "-enroll")
        self.calls = self.effects = 0
        self.lost_reply = False
        self.closed = False
        self._cancel = Event()
        if domain == DOMAINS[0]:
            plan = plan_enroll(
                authority=self.authority,
                command=self.request,
                bindings=(),
                source_footprint={"sha256": "a" * 64, "rows": 0, "bytes": 0},
            )
            operation, tail = plan.operation_or_none, plan.appended_tails[-1]
        else:
            plan = plan_transition(
                authority=self.authority,
                command=self.request,
                capacity=Capacity(0, 0),
                inventory_sha256="a" * 64,
            )
            operation, tail = plan.operation, plan.tail
        head = decode(plan.head)
        self.observation = EnrollmentReadback(
            domain,
            self.authority.digest,
            self.request.digest,
            operation,
            plan.receipt,
            plan.head,
            head["inventory_sha256"],
            1,
            digest(tail),
            "a" * 64,
        )

    async def execute(self, raw):
        assert raw == self.request.canonical_bytes
        self.calls += 1
        self.effects = 1
        if self.lost_reply:
            self.lost_reply = False
            raise EnrollmentError("domain_enrollment_original_unavailable")
        return self.observation.receipt_bytes

    async def observe_command(self, raw):
        assert self.effects == 1 and raw == self.request.canonical_bytes
        if self.closed:
            raise EnrollmentError("allocation_assembly_closed")
        return self.observation


def mechanics(store=None):
    """Bypass only private original capture/gate and SQL ancestry explicitly."""
    value = object.__new__(product._Assembly)
    value.intent = synthetic_intent()
    value.intent_raw = encode(value.intent)
    value.intent_digest = digest(value.intent_raw)
    value.names = records.keys(
        getattr(store, "namespace", "journal"), value.intent["allocation_purpose_sha256"]
    )
    value.storage = store or VersionStore()
    value.owners = {domain: EnrollmentDouble(domain) for domain in DOMAINS}
    value.application = value.owners[DOMAINS[0]]

    async def threaded(operation, *args, **kwargs):
        return operation(*args, **kwargs)

    value.journal = SimpleNamespace(
        threaded=threaded, expires=lambda: datetime.now(UTC) + timedelta(seconds=20)
    )
    value._gate = lambda: None

    async def policies():
        pass

    value._policies = policies

    async def ancestry(domain, ack, observed):
        assert ack["head_sha256"] == digest(observed.head_bytes)
        assert ack["tail_sha256"] == observed.tail_sha256

    value._ancestry = ancestry
    genesis = encode(records.genesis(value.intent_digest))
    reference = value.storage.seed(value.names["head"], genesis)
    value.authority = {"genesis_head": {"key": value.names["head"], **reference}}
    value.confirmed = None
    return value


def run(value):
    return asyncio.run(value.run())


def test_complete_verification_retains_three_current_domain_references():
    from unittest.mock import AsyncMock

    value = mechanics()
    assert run(value).complete
    owner = SimpleNamespace(_refresh=AsyncMock())
    joint = SimpleNamespace(assembly=value, recheck=lambda: None)
    before = list(value.storage.puts)
    verified = asyncio.run(product._verify_complete(owner, joint))
    current = decode(verified.accounting)
    assert current["assembly_intent_sha256"] == value.intent_digest
    assert current["assembly_receipt_sha256"] == digest(value.confirmed)
    assert set(current["domains"]) == set(DOMAINS)
    for name in DOMAINS:
        reference = current["domains"][name]
        observed = value.owners[name].observation
        original = value.intent["domains"][name]
        assert reference == dict(
            enrollment_id=original["command"]["enrollment_id"],
            authority_sha256=observed.authority_sha256,
            command_sha256=observed.command_sha256,
            receipt_sha256=digest(observed.receipt_bytes),
            head_sha256=digest(observed.head_bytes),
            fence=decode(observed.head_bytes)["fence"],
            tail_sequence=observed.tail_sequence,
            tail_sha256=observed.tail_sha256,
            source_sha256=observed.source_sha256,
            inventory_sha256=observed.inventory_sha256,
            **{
                k: original[k]
                for k in ("database_origin_sha256", "schema_origin_sha256", "binding_sha256")
            },
        )
    assert value.storage.puts == before
    assert [owner.effects for owner in value.owners.values()] == [1, 1, 1]


def test_complete_verification_refuses_identical_bytes_under_a_new_head_version():
    from unittest.mock import AsyncMock

    value = mechanics()
    assert run(value).complete
    owner = SimpleNamespace(_refresh=AsyncMock())
    joint = SimpleNamespace(assembly=value, recheck=lambda: None)
    before = list(value.storage.puts)
    calls = [principal.calls for principal in value.owners.values()]
    acknowledgments = value._acknowledgments
    observed = []

    async def advance(head):
        verified = await acknowledgments(head)
        assert head["revision"] == 8 and set(verified) == set(DOMAINS)
        observed.append(head["revision"])
        value.storage.seed(value.names["head"], value.confirmed)
        return verified

    value._acknowledgments = advance
    with pytest.raises(product._Uncertain):
        asyncio.run(product._verify_complete(owner, joint))
    assert observed == [8]
    assert value.storage.puts == before
    assert [principal.calls for principal in value.owners.values()] == calls
    assert [principal.effects for principal in value.owners.values()] == [1, 1, 1]


def test_complete_history_has_only_eight_head_successors_and_three_effects():
    value = mechanics()
    result = run(value)
    assert result.complete and not result.qualified_for_runtime
    assert [
        decode(raw)["revision"] for _, raw, _ in value.storage.history[value.names["head"]]
    ] == list(range(9))
    assert [owner.effects for owner in value.owners.values()] == [1, 1, 1]
    before = list(value.storage.puts)
    assert run(value) == result
    assert value.storage.puts == before
    assert len(value.storage.history) == 5


def test_all_signed_policy_joins_finish_before_first_storage_send():
    value = mechanics()
    prepared = []

    async def policies():
        prepared.extend(DOMAINS)

    value._policies = policies
    original = value.storage.current_key

    def observe(*args, **kwargs):
        assert prepared == list(DOMAINS)
        return original(*args, **kwargs)

    value.storage.current_key = observe
    assert run(value).complete


def test_durable_complete_head_does_not_hide_uncertain_acknowledgment_read():
    value = mechanics()
    assert run(value).complete
    original = value.storage.get

    def unavailable(key, *args, **kwargs):
        if key == value.names[DOMAINS[0]]:
            return StorageObservation("unknown", True)
        return original(key, *args, **kwargs)

    value.storage.get = unavailable
    observed = run(value)
    assert decode(observed.head_bytes)["revision"] == 8
    assert not observed.complete


@pytest.mark.parametrize("write", range(1, 13))
@pytest.mark.parametrize("after", [False, True])
def test_lost_reply_at_each_object_boundary_resumes_same_commands(write, after):
    value = mechanics()
    value.storage.fail_at, value.storage.fail_after = write, after
    first = run(value)
    assert not first.complete
    retained = {k: tuple(rows) for k, rows in value.storage.history.items()}
    value.storage.fail_at = None
    assert run(value).complete
    assert all(tuple(value.storage.history[k][: len(rows)]) == rows for k, rows in retained.items())
    assert [owner.effects for owner in value.owners.values()] == [1, 1, 1]
    assert len(value.storage.history[value.names["head"]]) == 9


@pytest.mark.parametrize("domain", DOMAINS)
def test_lost_sql_commit_reply_replays_exact_original(domain):
    value = mechanics()
    value.owners[domain].lost_reply = True
    first = run(value)
    assert decode(first.head_bytes)["pending_domain"] == domain
    assert run(value).complete
    assert value.owners[domain].calls == 2 and value.owners[domain].effects == 1


@pytest.mark.parametrize("revision", range(9))
def test_resume_every_confirmed_phase_without_rewriting_acknowledgments(revision):
    value = mechanics()
    run(value)
    head_key = value.names["head"]
    value.storage.history[head_key] = value.storage.history[head_key][: revision + 1]
    acks = {
        key: tuple(value.storage.history[key]) for key in value.names.values() if "/ack/" in key
    }
    assert run(value).complete
    assert all(tuple(value.storage.history[key]) == rows for key, rows in acks.items())


@pytest.mark.parametrize(
    "fault", ["genesis", "previous", "intent", "ack", "closed", "unknown", "missing-version"]
)
def test_forged_or_unavailable_retained_history_never_completes(fault):
    value = mechanics()
    run(value)
    key = value.names["head"]
    if fault == "genesis":
        value.authority["genesis_head"]["version_id"] = "foreign"
    elif fault == "previous":
        version, raw, etag = value.storage.history[key][-1]
        changed = decode(raw)
        changed["previous"]["version_id"] = version
        value.storage.history[key][-1] = version, encode(changed), etag
    elif fault in ("intent", "ack"):
        target = value.names["intent" if fault == "intent" else DOMAINS[0]]
        version, raw, etag = value.storage.history[target][-1]
        value.storage.history[target][-1] = version, raw + b" ", etag
    elif fault == "closed":
        value.owners[DOMAINS[1]].closed = True
    elif fault == "unknown":
        value.storage.current_unknown = True
    else:
        value.storage.history[key].pop(3)
    value.confirmed = None
    if fault in ("unknown", "missing-version"):
        assert not run(value).complete
    else:
        with pytest.raises((EnrollmentError, AssertionError)):
            run(value)


def test_competing_head_change_withholds_next_domain_send():
    value = mechanics()
    original = value._still_current

    async def changed(reference):
        if value.confirmed and decode(value.confirmed)["revision"] == 2:
            raise product._Uncertain
        await original(reference)

    value._still_current = changed
    assert not run(value).complete
    assert [x.effects for x in value.owners.values()] == [0, 0, 0]


def test_public_input_boundary_has_no_callback_connection_or_receipt(tmp_path):
    tmp_path.chmod(0o700)
    with pytest.raises(EnrollmentError):
        asyncio.run(
            product.original_allocation_assembly(
                {},
                {},
                {},
                private_directory=tmp_path,
                cancel_event=Event(),
                expires_at=datetime.now(UTC) + timedelta(seconds=30),
            )
        )
    with pytest.raises(EnrollmentError):
        product._Assembly(dict.fromkeys(DOMAINS, object()))


@pytest.mark.parametrize("fault", [None, "cancel", "cleanup", "second-open"])
def test_public_owner_opens_fixed_domains_and_joins_all_cleanup(monkeypatch, tmp_path, fault):
    tmp_path.chmod(0o700)
    events = []

    @asynccontextmanager
    async def originals(**kwargs):
        domain = kwargs["domain"]
        events.append(("open", domain))
        if fault == "second-open" and domain == DOMAINS[1]:
            raise EnrollmentError()
        try:
            yield domain
        finally:
            events.append(("close", domain))
            if fault == "cleanup" and domain == DOMAINS[1]:
                raise RuntimeError("retained-cleanup")

    class Assembly:
        def __init__(self, owners):
            assert tuple(owners) == DOMAINS

        async def run(self):
            if fault == "cancel":
                raise asyncio.CancelledError
            return records.AssemblyObservation("assembly", None)

    monkeypatch.setattr(product, "original_domain_enrollment", originals)
    monkeypatch.setattr(product, "_Assembly", Assembly)
    inputs = product.DomainEnrollmentInputs(tmp_path, None, None, None, None, None, None)
    operation = product.original_allocation_assembly(
        inputs,
        inputs,
        inputs,
        private_directory=tmp_path,
        cancel_event=Event(),
        expires_at=datetime.now(UTC) + timedelta(seconds=30),
    )
    if fault:
        with pytest.raises((EnrollmentError, RuntimeError, asyncio.CancelledError)):
            asyncio.run(operation)
    else:
        assert asyncio.run(operation).qualified_for_runtime is False
    closed = [domain for action, domain in events if action == "close"]
    assert closed == ([DOMAINS[0]] if fault == "second-open" else list(reversed(DOMAINS)))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("first", [0, 1])
def test_two_competing_owners_preserve_one_conditional_chain(first):
    one = mechanics()
    # A second explicit mechanics double; actual custody remains noncopyable.
    two = object.__new__(product._Assembly)
    two.__dict__.update(one.__dict__)

    async def threaded(operation, *args, **kwargs):
        await asyncio.sleep(0)
        return operation(*args, **kwargs)

    one.journal.threaded = threaded

    async def compete():
        pair = [one, two]
        outcomes = await asyncio.gather(pair[first].run(), pair[1 - first].run())
        assert any(outcome.complete for outcome in outcomes)
        assert (await pair[1 - first].run()).complete

    asyncio.run(compete())
    assert len(one.storage.history[one.names["head"]]) == 9
    assert all(len(rows) == 1 for key, rows in one.storage.history.items() if "/ack/" in key)


@pytest.fixture
def protected_mechanics(monkeypatch, tmp_path):
    """Only original authentication is doubled; actual protected-file gates run."""
    from tests.unit.test_budget_allocation_authority import purpose

    from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
    from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord
    from ai_support.local_operators.journal_storage import JournalStorage

    owners, purposes = {}, {}
    intent = synthetic_intent()
    for domain in DOMAINS:
        root = tmp_path / domain
        root.mkdir(mode=0o700)
        original_value = {"intent": {"operation_id": "00000000-0000-0000-0000-000000000001"}}
        original = SimpleNamespace(raw=encode(original_value), value=original_value)
        locator = {"fixture": "locator"}
        payload = {
            "origin": {"identity": intent["identity"], "operation_id": "database-original"},
            "schema": {"origin": {"operation_id": "schema-original"}},
            "binding": {"database_name": domain},
            "pin_record": {"pin": {"fixture": "pin"}, "installation": locator},
        }
        journal = SimpleNamespace(
            installation=original,
            binding=SimpleNamespace(
                raw=b"original-binding", values=lambda: {"key_prefix": "journal"}
            ),
        )
        lineage = SimpleNamespace(
            payload_raw=encode(payload),
            locator_raw=encode(locator),
            originals=SimpleNamespace(root=root, journal=journal),
        )
        owner = SimpleNamespace(
            _lineage=lineage, _identity=_ConfigurationDatabase._identity, _local=lambda: None
        )
        value = authority(domain).record
        value.update(
            original_authority_sha256=digest(original.raw),
            database_origin_sha256=digest(encode(payload["origin"])),
            schema_origin_sha256=digest(encode(payload["schema"]["origin"])),
            binding_sha256=digest(encode(payload["binding"])),
            journal_pin_sha256=digest(encode(payload["pin_record"])),
        )
        record = EnrollmentAuthorityRecord(encode(value))
        purposes[domain] = SimpleNamespace(_owner=owner, record=record, recheck=lambda: None)
        selected = intent["domains"][domain]
        selected.update({k: value[k] for k in records.DOMAIN_FIELDS if k in value})
        selected.update(
            enrollment_authority_sha256=record.digest,
            database_payload_sha256=digest(lineage.payload_raw),
            command=command(record, operation_id=domain + "-enroll").record,
        )
        owners[domain] = owner
    app = owners[DOMAINS[0]]
    storage = object.__new__(JournalStorage)
    storage.binding = SimpleNamespace(namespace="journal")
    app._lineage.journal = SimpleNamespace(owners=SimpleNamespace(storage=storage))
    payload = decode(app._lineage.payload_raw)
    selected = purpose()
    selected.update({k: intent[k] for k in records.COMMON})
    selected.update(
        {
            k: purposes[DOMAINS[0]].record.record[k]
            for k in (
                "original_authority_sha256",
                "database_origin_sha256",
                "schema_origin_sha256",
                "binding_sha256",
                "installation_operation_id",
            )
        }
    )
    selected["operation_id"] = intent["assembly_id"]
    purpose_raw = encode(selected)
    intent["allocation_purpose_sha256"] = digest(purpose_raw)
    names = records.keys("journal", digest(purpose_raw))
    raw_genesis = encode(records.genesis(digest(encode(intent))))
    external = {
        "format": "aep.allocation-assembly-authority.v1",
        "purpose": "configuration-verification-allocation-v1",
        "intent": intent,
        "journal_binding_sha256": digest(b"original-binding"),
        "installation_locator_sha256": digest(app._lineage.locator_raw),
        "journal_pin_sha256": digest(encode(payload["pin_record"])),
        "genesis_head": {
            "key": names["head"],
            **records.object_reference(raw_genesis, "retained-genesis"),
        },
    }
    root = app._lineage.originals.root
    for name, raw in (
        (product._FILE, encode(external, records.AUTHORITY_LIMIT)),
        (product._PURPOSE, purpose_raw),
    ):
        path = root / name
        path.write_bytes(raw)
        path.chmod(0o600)
    monkeypatch.setattr(product, "_original_owner", lambda owner: None)
    monkeypatch.setattr(
        product, "_load", lambda owner: next(p for p in purposes.values() if p._owner is owner)
    )
    monkeypatch.setattr(product, "validate_payload", lambda payload: payload)
    return owners, external


def test_protected_capture_joins_real_file_bytes_and_refuses_replacement(protected_mechanics):
    owners, _ = protected_mechanics
    assembly = product._Assembly(owners)
    original = assembly.root / product._FILE
    raw = original.read_bytes()
    original.rename(original.with_suffix(".retained"))
    original.write_bytes(raw)
    original.chmod(0o600)
    with pytest.raises(EnrollmentError):
        assembly._gate()


@pytest.mark.parametrize(
    "field",
    [
        "journal_binding_sha256",
        "installation_locator_sha256",
        "journal_pin_sha256",
        "genesis_head",
        "allocation_purpose_sha256",
        "assembly_id",
        "domain_binding",
    ],
)
def test_exact_custody_joins_refuse_foreign_original_fields(protected_mechanics, field):
    owners, value = protected_mechanics
    if field == "genesis_head":
        value[field]["sha256"] = "0" * 64
    elif field in ("allocation_purpose_sha256", "assembly_id"):
        value["intent"][field] = "other" if field == "assembly_id" else "0" * 64
    elif field == "domain_binding":
        value["intent"]["domains"][DOMAINS[2]]["binding_sha256"] = "0" * 64
    else:
        value[field] = "0" * 64
    root = owners[DOMAINS[0]]._lineage.originals.root
    (root / product._FILE).write_bytes(encode(value, records.AUTHORITY_LIMIT))
    with pytest.raises(EnrollmentError):
        product._Assembly(owners)


def test_owner_does_not_accept_or_replace_missing_external_genesis(protected_mechanics):
    owners, _ = protected_mechanics
    (owners[DOMAINS[0]]._lineage.originals.root / product._FILE).unlink()
    with pytest.raises(FileNotFoundError):
        product._Assembly(owners)


def test_journal_thread_is_joined_before_cancellation_escapes():
    from time import monotonic

    from ai_support.deployment_control.installation_journal import _Initialization

    started, release, finished = Event(), Event(), Event()
    assembly = mechanics()
    journal = SimpleNamespace(cancel=Event(), stop=Event(), end=monotonic() + 10)
    journal.expires = lambda: datetime.now(UTC) + timedelta(seconds=5)
    journal.threaded = _Initialization.threaded.__get__(journal)
    assembly.journal = journal

    def slow_get(*args, **kwargs):
        started.set()
        assert release.wait(3)
        finished.set()
        return StorageObservation("unknown", True)

    assembly.storage.get = slow_get

    async def execute():
        task = asyncio.create_task(assembly._call("get", "journal/key", version_id="original"))
        while not started.is_set():
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()

    asyncio.run(execute())
